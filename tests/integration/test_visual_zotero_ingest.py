"""Zotero PDF 视觉质量门接入的外部行为测试。"""

import base64
import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import pymupdf
import pytest
from click.testing import CliRunner

import paperbase.cli.commands.ingest as ingest_command
from paperbase.adapters.zotero_adapter import ZoteroItem
from paperbase.cli.main import main
from paperbase.config.loader import load_config
from paperbase.core.identity import generate_storage_id, normalize_paper_id
from paperbase.core.manifest import load_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.pdf_conversion import (
    AgentActionRequiredOutcome,
    FailedConversionOutcome,
    NeedsConfirmationOutcome,
    PdfConversionError,
    ReadyConversionOutcome,
)
from paperbase.core.registry import PaperRegistry
from paperbase.core.search_engine import SearchEngine
from paperbase.schemas.manifest import PaperState
from paperbase.utils.markdown import parse_frontmatter

PDF_BYTES = b"synthetic Zotero PDF fixture"


def _item(case_name: str) -> ZoteroItem:
    return ZoteroItem(
        key=f"ZOTERO-{case_name.upper()}",
        title="Zotero-authoritative title",
        authors=["Zotero Author"],
        year=2026,
        item_type="journalArticle",
        doi=f"10.1234/visual-zotero-{case_name}",
        arxiv_id=None,
        abstract="Zotero-authoritative abstract.",
        url="https://example.org/zotero-fixture",
    )


def _paths(base_dir: Path, item: ZoteroItem) -> PaperPaths:
    assert item.doi is not None
    paper_id = normalize_paper_id(item.doi)
    return PaperPaths(storage_id=generate_storage_id(paper_id), base_dir=base_dir)


def _write_visual_config(base_dir: Path) -> None:
    config_path = base_dir / "config" / "paperbase.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        """conversion:
  pdf:
    visual:
      mode: always
      model: host-model
      chunk_pages: 2
      retry: 0
""",
        encoding="utf-8",
    )


def _install_pdf_file(monkeypatch, item: ZoteroItem, source_pdf: Path) -> Path:
    adapter = Mock()
    adapter.fetch_item.return_value = item
    adapter.get_pdf_path.return_value = str(source_pdf)
    monkeypatch.setattr(ingest_command, "_create_zotero_adapter", lambda ctx: adapter)
    monkeypatch.setattr(
        ingest_command,
        "extract_pdf_metadata",
        lambda path: {
            "title": "Conflicting PDF title",
            "authors": ["PDF Author"],
            "year": 1999,
            "doi": "10.9999/conflicting-pdf",
            "abstract": "Conflicting PDF abstract.",
        },
    )
    return source_pdf


def _install_pdf_adapter(monkeypatch, tmp_path: Path, item: ZoteroItem) -> Path:
    source_pdf = tmp_path / f"{item.key}.pdf"
    source_pdf.write_bytes(PDF_BYTES)
    return _install_pdf_file(monkeypatch, item, source_pdf)


def _invoke_key(base_dir: Path, item: ZoteroItem, *extra_args: str):
    return CliRunner().invoke(
        main,
        [
            "--base-dir",
            str(base_dir),
            "ingest",
            "--zotero-key",
            item.key,
            *extra_args,
        ],
    )


def _assert_incomplete(base_dir: Path, item: ZoteroItem, state: PaperState) -> None:
    paths = _paths(base_dir, item)
    manifest = load_manifest(paths.manifest_json)

    assert paths.source_pdf.read_bytes() == PDF_BYTES
    assert manifest.state == state
    assert manifest.canonical_md is None
    assert not paths.paper_md.exists()
    assert not paths.chunks_jsonl.exists()
    assert not (base_dir / "registry" / "papers.db").exists()
    assert not (base_dir / "index" / "fts.db").exists()
    assert not (base_dir / "graph").exists()


def test_zotero_pdf_is_saved_before_legacy_progress_action_handoff(monkeypatch, tmp_path):
    """默认无 flag 保持旧二参数 seam，并以已保存的 source.pdf 建立 Action 交接。"""
    base_dir = tmp_path / "paperbase"
    item = _item("action")
    _write_visual_config(base_dir)
    source_pdf = _install_pdf_adapter(monkeypatch, tmp_path, item)
    paths = _paths(base_dir, item)
    task_package = base_dir / "agent-task"
    task_package.mkdir(parents=True)
    calls: list[tuple[Path, object]] = []

    def legacy_action_progress(saved_source, conversion_config):
        calls.append((saved_source, conversion_config))
        assert saved_source == paths.source_pdf
        assert saved_source != source_pdf
        assert saved_source.read_bytes() == PDF_BYTES
        assert conversion_config.visual.mode == "always"
        return AgentActionRequiredOutcome(task_package)

    monkeypatch.setattr(ingest_command, "progressPdfConversion", legacy_action_progress)

    result = _invoke_key(base_dir, item, "--no-graph")

    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    _assert_incomplete(base_dir, item, PaperState.BLOCKED)
    assert str(task_package) in result.output.replace("\n", "")


@pytest.mark.parametrize(
    ("case_name", "outcome", "expected_state"),
    [
        (
            "needs",
            NeedsConfirmationOutcome(("Visual crop needs confirmation.",)),
            PaperState.NEEDS_REVIEW,
        ),
        (
            "retryable",
            FailedConversionOutcome(
                PdfConversionError("visual_progress_failed", "temporary failure")
            ),
            PaperState.FAILED_RETRYABLE,
        ),
    ],
)
def test_zotero_pdf_nonready_outcomes_save_only_incomplete_state(
    monkeypatch, tmp_path, case_name, outcome, expected_state
):
    """Needs 与 Failed 均不得采用 Canonical、Registry、索引或图谱。"""
    base_dir = tmp_path / case_name / "paperbase"
    item = _item(case_name)
    _write_visual_config(base_dir)
    _install_pdf_adapter(monkeypatch, tmp_path / case_name, item)
    cleanup = Mock()

    def legacy_nonready_progress(saved_source, conversion_config):
        assert saved_source == _paths(base_dir, item).source_pdf
        assert conversion_config.visual.mode == "always"
        return outcome

    monkeypatch.setattr(ingest_command, "progressPdfConversion", legacy_nonready_progress)
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(base_dir, item, "--no-graph")

    assert result.exit_code == 0, result.output
    _assert_incomplete(base_dir, item, expected_state)
    cleanup.assert_not_called()


def test_zotero_pdf_explicit_accept_adopts_safe_assets_and_keeps_zotero_metadata(
    monkeypatch, tmp_path
):
    """显式 flag 透传后采用已验证资产，且 Canonical 始终以 Zotero 元数据为准。"""
    base_dir = tmp_path / "paperbase"
    item = _item("ready")
    _write_visual_config(base_dir)
    _install_pdf_adapter(monkeypatch, tmp_path, item)
    paths = _paths(base_dir, item)
    cleanup = Mock(return_value=("run-001",))
    asset_reference = "./assets/visual-page-0001-formula-01.png"
    candidate_markdown = f"# Candidate\n\n![Visual crop]({asset_reference})\n\n" + (
        "body evidence. " * 120
    )
    forwarded: list[bool] = []

    def ready_after_accept(saved_source, conversion_config, *, accept_visual_warnings=False):
        assert saved_source == paths.source_pdf
        assert saved_source.read_bytes() == PDF_BYTES
        assert conversion_config.visual.mode == "always"
        forwarded.append(accept_visual_warnings)
        asset_path = saved_source.parent.parent / asset_reference.removeprefix("./")
        asset_path.parent.mkdir(exist_ok=True)
        asset_path.write_bytes(b"visual crop")
        return ReadyConversionOutcome(candidate_markdown, (asset_reference,))

    monkeypatch.setattr(ingest_command, "progressPdfConversion", ready_after_accept)
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(
        base_dir,
        item,
        "--accept-visual-warnings",
        "--no-graph",
    )

    assert result.exit_code == 0, result.output
    manifest = load_manifest(paths.manifest_json)
    frontmatter, _ = parse_frontmatter(paths.paper_md.read_text(encoding="utf-8"))
    assert forwarded == [True]
    assert manifest.state == PaperState.NORMALIZED
    assert frontmatter["title"] == item.title
    assert [author["name"] for author in frontmatter["authors"]] == item.authors
    assert frontmatter["year"] == item.year
    assert frontmatter["abstract"] == item.abstract
    assert asset_reference in paths.paper_md.read_text(encoding="utf-8")
    assert (paths.paper_dir / asset_reference.removeprefix("./")).read_bytes() == b"visual crop"
    cleanup.assert_called_once_with(paths.paper_dir)


def test_zotero_ready_candidate_failing_canonical_gate_stays_needs_review(monkeypatch, tmp_path):
    """Zotero PDF 与本地 PDF 共用采用前门，失败时不降级为元数据成功。"""
    base_dir = tmp_path / "paperbase"
    item = _item("canonical-gate")
    _write_visual_config(base_dir)
    _install_pdf_adapter(monkeypatch, tmp_path, item)
    cleanup = Mock()
    monkeypatch.setattr(
        ingest_command,
        "progressPdfConversion",
        lambda saved_source, conversion_config: ReadyConversionOutcome("short body"),
    )
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(base_dir, item, "--no-graph")

    assert result.exit_code == 0, result.output
    _assert_incomplete(base_dir, item, PaperState.NEEDS_REVIEW)
    assert "canonical_adoption_gate_failed" in result.output
    cleanup.assert_not_called()


@pytest.mark.parametrize("error_code", ["visual_boundary_review_invalid", "visual_quality_blocked"])
def test_zotero_pdf_accept_flag_cannot_bypass_invalid_or_quality_blocked_results(
    monkeypatch, tmp_path, error_code
):
    """accept 仅确认 warning，不能把非法或质量阻塞结果采用为 Canonical。"""
    base_dir = tmp_path / error_code / "paperbase"
    item = _item(error_code)
    _write_visual_config(base_dir)
    _install_pdf_adapter(monkeypatch, tmp_path / error_code, item)
    cleanup = Mock()
    forwarded: list[bool] = []

    def rejected_progress(saved_source, conversion_config, *, accept_visual_warnings=False):
        forwarded.append(accept_visual_warnings)
        return FailedConversionOutcome(PdfConversionError(error_code, "fixture"))

    monkeypatch.setattr(ingest_command, "progressPdfConversion", rejected_progress)
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(
        base_dir,
        item,
        "--accept-visual-warnings",
        "--no-graph",
    )

    assert result.exit_code == 0, result.output
    assert forwarded == [True]
    _assert_incomplete(base_dir, item, PaperState.NEEDS_REVIEW)
    cleanup.assert_not_called()


def test_zotero_pdf_ready_assets_must_exist_before_adoption(monkeypatch, tmp_path):
    """即使传入 accept，缺失的视觉资产也必须停在 NEEDS_REVIEW。"""
    base_dir = tmp_path / "paperbase"
    item = _item("missing-asset")
    _write_visual_config(base_dir)
    _install_pdf_adapter(monkeypatch, tmp_path, item)
    cleanup = Mock()

    def missing_asset_progress(saved_source, conversion_config, *, accept_visual_warnings=False):
        assert accept_visual_warnings
        return ReadyConversionOutcome("# Candidate", ("./assets/missing-figure.png",))

    monkeypatch.setattr(ingest_command, "progressPdfConversion", missing_asset_progress)
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(
        base_dir,
        item,
        "--accept-visual-warnings",
        "--no-graph",
    )

    assert result.exit_code == 0, result.output
    _assert_incomplete(base_dir, item, PaperState.NEEDS_REVIEW)
    cleanup.assert_not_called()


def test_zotero_metadata_only_never_enters_visual_progress(monkeypatch, tmp_path):
    """无 PDF 的 Zotero 条目保持元数据路径，不得触碰视觉转换或清理。"""
    base_dir = tmp_path / "paperbase"
    item = _item("metadata-only")
    adapter = Mock()
    adapter.fetch_item.return_value = item
    adapter.get_pdf_path.return_value = None
    progress = Mock(side_effect=AssertionError("metadata-only must not progress PDF"))
    cleanup = Mock()
    monkeypatch.setattr(ingest_command, "_create_zotero_adapter", lambda ctx: adapter)
    monkeypatch.setattr(ingest_command, "progressPdfConversion", progress)
    monkeypatch.setattr(ingest_command, "cleanupReadyVisualRuns", cleanup)

    result = _invoke_key(base_dir, item, "--accept-visual-warnings", "--no-graph")

    assert result.exit_code == 0, result.output
    assert _paths(base_dir, item).paper_md.exists()
    assert load_manifest(_paths(base_dir, item).manifest_json).zotero_item_key == item.key
    progress.assert_not_called()
    cleanup.assert_not_called()


def test_zotero_recent_forwards_accept_flag_and_counts_incomplete_separately(monkeypatch, tmp_path):
    """recent 将用户 flag 传给单篇导入，incomplete 单列统计、不计入失败。"""
    first_item = _item("recent-one")
    second_item = _item("recent-two")
    adapter = Mock()
    adapter.list_recent.return_value = [first_item, second_item]
    calls: list[tuple[str, bool, bool, bool, str | None, bool]] = []

    def incomplete_single(
        ctx,
        item_key,
        no_graph,
        headless_graph,
        *,
        accept_visual_warnings=False,
        pdf_parser=None,
        re_review=False,
    ):
        calls.append(
            (
                item_key,
                no_graph,
                headless_graph,
                accept_visual_warnings,
                pdf_parser,
                re_review,
            )
        )
        return "incomplete"

    monkeypatch.setattr(ingest_command, "_create_zotero_adapter", lambda ctx: adapter)
    monkeypatch.setattr(ingest_command, "_ingest_from_zotero", incomplete_single)

    result = CliRunner().invoke(
        main,
        [
            "--base-dir",
            str(tmp_path / "paperbase"),
            "ingest",
            "--zotero-recent",
            "2",
            "--accept-visual-warnings",
            "--pdf-parser",
            "remote",
            "--no-graph",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls == [
        (first_item.key, True, False, True, "remote", False),
        (second_item.key, True, False, True, "remote", False),
    ]
    assert "成功: 0 篇" in result.output
    assert "未完成: 2 篇" in result.output
    assert "失败: 0 篇" in result.output


PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c636000020000050001a5f645400000000049454e44ae426082"
)


def _write_conversion_config(
    base_dir: Path,
    *,
    parser: str | None,
    visual_mode: str,
    providers: list[dict[str, object]],
) -> Path:
    config_path = base_dir / "config" / "paperbase.yaml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["conversion:", "  pdf:"]
    if parser is not None:
        lines.append(f"    parser: {parser}")
    lines += [
        "    visual:",
        f'      mode: "{visual_mode}"',
        "      model: host-model",
        "      chunk_pages: 2",
        "      retry: 0",
        "    remote:",
        "      providers:",
    ]
    for provider in providers:
        lines.extend(
            [
                f"        - name: {provider['name']}",
                f"          provider: {provider['provider']}",
                f"          base_url: {provider['base_url']}",
                f"          api_key: {provider['api_key']}",
                f"          timeout: {provider['timeout']}",
            ]
        )
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_path


def _provider(
    base_url: str,
    *,
    name: str = "primary",
    api_key: str = "zotero-remote-key",
) -> dict[str, object]:
    return {
        "name": name,
        "provider": "oxr",
        "base_url": base_url,
        "api_key": api_key,
        "timeout": 5,
    }


def _local_conversion_markdown() -> str:
    return "# Local Zotero conversion\n\nLocal body content.\n\n" + (
        "Detailed full-text evidence. " * 24
    )


def _remote_response() -> dict[str, object]:
    image_ref = f"data:image/png;base64,{base64.b64encode(PNG_BYTES).decode('ascii')}"
    markdown = "# Remote Zotero paper\n\n" + ("Remote body content. " * 60)
    markdown += f"\n\n![figure]({image_ref})"
    return {
        "code": 0,
        "data": {
            "result": {
                "outputs": {
                    "markdown": markdown,
                    "json": {"pages": [{"page_num": 1, "blocks": []}]},
                }
            }
        },
    }


class _OxrService:
    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []
        self.response = _remote_response()
        self.fail_prefixes: list[str] = []
        self.all_fail = False

        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                service.requests.append(
                    {"path": self.path, "body": self.rfile.read(length)}
                )
                failing = service.all_fail or any(
                    prefix in self.path for prefix in service.fail_prefixes
                )
                if failing:
                    body = json.dumps(
                        {"code": 500, "message": "fixture failure"}
                    ).encode("utf-8")
                    self.send_response(500)
                else:
                    body = json.dumps(service.response).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format, *_args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def _write_real_pdf(path: Path, text: str = "Synthetic Zotero source page") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open()
    try:
        page = document.new_page(width=600, height=800)
        page.insert_text((72, 100), text)
        document.save(path)
    finally:
        document.close()


def test_zotero_pdf_remote_parser_upload_and_zotero_metadata(monkeypatch, tmp_path):
    """Zotero PDF 进入共享转换入口；远程成功仍以 Zotero 元数据生成 Canonical。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        item = _item("remote-primary")
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        _install_pdf_adapter(monkeypatch, tmp_path, item)
        local_converter = Mock(
            side_effect=AssertionError("remote parser must not call the local converter")
        )
        monkeypatch.setattr(
            "paperbase.core.pdf_conversion.convert_pdf_to_markdown", local_converter
        )

        result = _invoke_key(base_dir, item, "--no-graph")

        assert result.exit_code == 0, result.output
        assert len(service.requests) == 1
        request = service.requests[0]
        assert request["path"] == "/v1/parse/sync"
        assert PDF_BYTES in request["body"]
        assert b"zotero-remote-key" in request["body"]
        local_converter.assert_not_called()

        paths = _paths(base_dir, item)
        assert paths.source_pdf.read_bytes() == PDF_BYTES
        manifest = load_manifest(paths.manifest_json)
        canonical = paths.paper_md.read_text(encoding="utf-8")
        frontmatter, _ = parse_frontmatter(canonical)
        assert manifest.state == PaperState.NORMALIZED
        assert manifest.zotero_item_key == item.key
        assert manifest.pipeline.converter == "zotero+oxr:primary"
        with PaperRegistry(base_dir / "registry" / "papers.db") as registry:
            assert registry.find_by_zotero_key(item.key)["storage_id"] == paths.storage_id
        assert manifest.pipeline.converter_version == "unknown"
        assert frontmatter["provenance"]["converter"] == {
            "name": "zotero+oxr:primary",
            "version": "unknown",
        }
        assert frontmatter["title"] == item.title
        assert [author["name"] for author in frontmatter["authors"]] == item.authors
        assert frontmatter["year"] == item.year
        assert frontmatter["abstract"] == item.abstract
        asset_path = next((paths.paper_dir / "assets").glob("oxr-*.png"))
        assert f"./assets/{asset_path.name}" in canonical
        assert pymupdf.Pixmap(str(asset_path)).width == 1
    finally:
        service.close()


def test_zotero_pdf_defaults_to_local_parser_and_honors_one_shot_override(
    monkeypatch, tmp_path
):
    """默认解析方式保持本机；单次 --pdf-parser 覆盖不写回配置文件。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        config_path = _write_conversion_config(
            base_dir,
            parser="local",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        local_calls: list[Path] = []

        def local_converter(source_pdf):
            local_calls.append(source_pdf)
            return _local_conversion_markdown()

        monkeypatch.setattr(
            "paperbase.core.pdf_conversion.convert_pdf_to_markdown", local_converter
        )

        local_item = _item("default-local")
        _install_pdf_adapter(monkeypatch, tmp_path, local_item)

        local_result = _invoke_key(base_dir, local_item, "--no-graph")

        assert local_result.exit_code == 0, local_result.output
        assert local_calls == [_paths(base_dir, local_item).source_pdf]
        assert service.requests == []
        assert (
            load_manifest(_paths(base_dir, local_item).manifest_json).state
            == PaperState.NORMALIZED
        )
        assert load_config(config_path).conversion.pdf.parser == "local"

        remote_item = replace(
            _item("remote-override"), title="Zotero remote override title"
        )
        _install_pdf_adapter(monkeypatch, tmp_path, remote_item)

        remote_result = _invoke_key(
            base_dir,
            remote_item,
            "--pdf-parser",
            "remote",
            "--no-graph",
        )

        assert remote_result.exit_code == 0, remote_result.output
        assert len(service.requests) == 1
        assert local_calls == [_paths(base_dir, local_item).source_pdf]
        remote_manifest = load_manifest(_paths(base_dir, remote_item).manifest_json)
        assert remote_manifest.state == PaperState.NORMALIZED
        assert remote_manifest.pipeline.converter == "zotero+oxr:primary"
        assert load_config(config_path).conversion.pdf.parser == "local"
    finally:
        service.close()


def test_zotero_pdf_uses_default_config_parser_when_key_is_omitted(monkeypatch, tmp_path):
    """配置未写 parser 键时保持默认 local，Zotero 路径不访问远程服务。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        config_path = _write_conversion_config(
            base_dir,
            parser=None,
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        local_calls: list[Path] = []

        def local_converter(source_pdf):
            local_calls.append(source_pdf)
            return _local_conversion_markdown()

        monkeypatch.setattr(
            "paperbase.core.pdf_conversion.convert_pdf_to_markdown", local_converter
        )
        item = _item("default-config-parser")
        _install_pdf_adapter(monkeypatch, tmp_path, item)

        result = _invoke_key(base_dir, item, "--no-graph")

        assert result.exit_code == 0, result.output
        assert service.requests == []
        assert local_calls == [_paths(base_dir, item).source_pdf]
        assert load_config(config_path).conversion.pdf.parser == "local"
        assert (
            load_manifest(_paths(base_dir, item).manifest_json).state
            == PaperState.NORMALIZED
        )
    finally:
        service.close()


def test_zotero_pdf_remote_failover_and_all_fail_never_fall_back_local(
    monkeypatch, tmp_path
):
    """前项失败顺延后项；全链失败停在可重试状态，不切回本地解析。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        service.fail_prefixes = ["/primary-bad"]
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="off",
            providers=[
                _provider(service.base_url + "/primary-bad", name="primary"),
                _provider(service.base_url + "/secondary-ok", name="secondary"),
            ],
        )
        local_converter = Mock(
            side_effect=AssertionError("remote failure must not fall back to local")
        )
        monkeypatch.setattr(
            "paperbase.core.pdf_conversion.convert_pdf_to_markdown", local_converter
        )

        failover_item = replace(_item("failover"), title="Zotero failover title")
        _install_pdf_adapter(monkeypatch, tmp_path, failover_item)

        failover_result = _invoke_key(base_dir, failover_item, "--no-graph")

        assert failover_result.exit_code == 0, failover_result.output
        assert [request["path"] for request in service.requests] == [
            "/v1/primary-bad/parse/sync",
            "/v1/secondary-ok/parse/sync",
        ]
        failover_manifest = load_manifest(_paths(base_dir, failover_item).manifest_json)
        assert failover_manifest.state == PaperState.NORMALIZED
        assert failover_manifest.pipeline.converter == "zotero+oxr:secondary"
        frontmatter, _ = parse_frontmatter(
            _paths(base_dir, failover_item).paper_md.read_text(encoding="utf-8")
        )
        assert frontmatter["provenance"]["converter"] == {
            "name": "zotero+oxr:secondary",
            "version": "unknown",
        }

        service.all_fail = True
        all_fail_item = replace(_item("all-fail"), title="Zotero all fail title")
        _install_pdf_adapter(monkeypatch, tmp_path, all_fail_item)

        all_fail_result = _invoke_key(base_dir, all_fail_item, "--no-graph")

        assert all_fail_result.exit_code == 0, all_fail_result.output
        assert "remote_transient_failure" in all_fail_result.output
        assert len(service.requests) == 4
        local_converter.assert_not_called()
        all_fail_paths = _paths(base_dir, all_fail_item)
        assert (
            load_manifest(all_fail_paths.manifest_json).state
            == PaperState.FAILED_RETRYABLE
        )
        assert not all_fail_paths.paper_md.exists()
    finally:
        service.close()


def test_zotero_remote_candidate_reused_by_visual_audit_and_cleaned_after_adoption(
    monkeypatch, tmp_path
):
    """远程候选进入现有视觉审查；重复推进不重复上传，采用后清理候选缓存。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        item = replace(_item("remote-auto"), title="Zotero remote auto title")
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="auto",
            providers=[_provider(service.base_url)],
        )
        source_pdf = tmp_path / f"{item.key}.pdf"
        _write_real_pdf(source_pdf)
        _install_pdf_file(monkeypatch, item, source_pdf)
        paths = _paths(base_dir, item)

        first_result = _invoke_key(base_dir, item, "--no-graph")

        assert first_result.exit_code == 0, first_result.output
        assert load_manifest(paths.manifest_json).state == PaperState.BLOCKED
        task_paths = sorted(
            (paths.paper_dir / ".visual-auto-audit").glob("*/task.json")
        )
        assert len(task_paths) == 1
        task = json.loads(task_paths[0].read_text(encoding="utf-8"))
        schema = task["worker_output"]["schema"]
        cache_path = paths.paper_dir / ".remote-candidate.json"
        assert cache_path.exists()

        pending_result = _invoke_key(base_dir, item, "--no-graph")

        assert pending_result.exit_code == 0, pending_result.output
        assert load_manifest(paths.manifest_json).state == PaperState.BLOCKED
        assert len(service.requests) == 1

        (task_paths[0].parent / "result.json").write_text(
            json.dumps(
                {
                    "kind": schema["kind"],
                    "version": schema["version"],
                    "source_pdf_sha256": schema["source_pdf_sha256"],
                    "candidate_sha256": schema["candidate_sha256"],
                    "decision": "pass",
                    "layout": "single_column",
                    "flagged_pages": [],
                    "reasons": ["Single-column reading order verified."],
                }
            ),
            encoding="utf-8",
        )

        second_result = _invoke_key(base_dir, item, "--no-graph")

        assert second_result.exit_code == 0, second_result.output
        assert len(service.requests) == 1
        adopted_manifest = load_manifest(paths.manifest_json)
        assert adopted_manifest.state == PaperState.NORMALIZED
        assert adopted_manifest.pipeline.converter == "zotero+oxr:primary"
        assert not cache_path.exists()
        canonical = paths.paper_md.read_text(encoding="utf-8")
        asset_path = next((paths.paper_dir / "assets").glob("oxr-*.png"))
        assert f"./assets/{asset_path.name}" in canonical
        assert asset_path.exists()
    finally:
        service.close()


def _write_warning_visual_worker_results(run_dir: Path) -> None:
    task_dirs = sorted((run_dir / "tasks").iterdir())
    assert task_dirs
    candidate_images = "\n".join(
        line
        for line in (run_dir / "candidate.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("![")
    )
    for index, task_dir in enumerate(task_dirs):
        task = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
        run = task["run"]
        chunk = task["chunk"]
        core_pages = chunk["core_pages"]
        result = {
            "schema_version": "visual-chunk-result-v1",
            "run_id": run["run_id"],
            "candidate_sha256": run["candidate_sha256"],
            "chunk_id": chunk["chunk_id"],
            "core_pages": core_pages,
            "status": "completed",
            "covered_pages": core_pages,
            "warnings": ["Formula requires explicit confirmation."] if index == 0 else [],
            "unresolved_issues": [],
            "failure_code": None,
            "crop_requests": (
                [{"page": 1, "bbox": [0.1, 0.2, 0.8, 0.9], "kind": "formula"}]
                if index == 0
                else []
            ),
        }
        markdown = "".join(
            f"<!-- paperbase:visual-page-start page={number} -->\n"
            f"Page {number} corrected content. "
            + ("Verified visual evidence. " * 24)
            + candidate_images
            + "\n"
            f"<!-- paperbase:visual-page-end page={number} -->\n"
            for number in core_pages
        )
        (task_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")
        (task_dir / "result.md").write_text(markdown, encoding="utf-8")


def _write_boundary_pass_result(boundary_dir: Path) -> None:
    task = json.loads((boundary_dir / "task.json").read_text(encoding="utf-8"))
    run = task["run"]
    result = {
        "schema_version": "visual-boundary-review-result-v1",
        "run_id": run["run_id"],
        "candidate_sha256": run["candidate_sha256"],
        "decision": "pass",
        "checked_item_ids": [entry["item_id"] for entry in task["items"]],
        "affected_chunk_ids": [],
        "unresolved_issues": [],
        "warnings": [],
    }
    (boundary_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")


def test_zotero_remote_canonical_gate_failure_records_actual_converter_in_manifest(
    monkeypatch, tmp_path
):
    """远程候选未过 Canonical 门禁时，Manifest 必须记录实际 converter 与版本而非 markitdown。"""
    service = _OxrService()
    service.response = {
        "code": 0,
        "data": {
            "result": {
                "outputs": {
                    "markdown": "# Short\n\nToo short.",
                    "json": {"pages": [{"page_num": 1, "blocks": []}]},
                }
            }
        },
    }
    try:
        base_dir = tmp_path / "paperbase"
        item = _item("remote-gate-fail")
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        _install_pdf_adapter(monkeypatch, tmp_path, item)

        result = _invoke_key(base_dir, item, "--no-graph")

        assert result.exit_code == 0, result.output
        paths = _paths(base_dir, item)
        manifest = load_manifest(paths.manifest_json)
        assert manifest.state == PaperState.NEEDS_REVIEW
        assert manifest.zotero_item_key == item.key
        assert manifest.pipeline.converter == "zotero+oxr:primary"
        assert manifest.pipeline.converter_version == "unknown"
        assert (paths.paper_dir / ".remote-candidate.json").is_file()
        assert not paths.paper_md.exists()
    finally:
        service.close()


def test_zotero_pdf_outer_exception_falls_back_to_metadata_but_never_overwrites_persisted_pdf(
    monkeypatch, tmp_path
):
    """落盘前 PDF 异常可降级为元数据导入；正式落盘后异常绝不能退回纯元数据覆盖正文。"""
    case_a_dir = tmp_path / "case_a"
    case_a_dir.mkdir()
    base_dir_a = case_a_dir / "paperbase"
    item_a = replace(_item("outer-fallback"), title="Outer Fallback Metadata Paper")
    _install_pdf_adapter(monkeypatch, case_a_dir, item_a)
    with monkeypatch.context() as ctx_patch:
        ctx_patch.setattr(
            ingest_command.shutil,
            "copy2",
            Mock(side_effect=OSError("disk full")),
        )
        fallback_result = _invoke_key(base_dir_a, item_a, "--no-graph")

    assert fallback_result.exit_code == 0, fallback_result.output
    assert "降级为元数据导入" in fallback_result.output
    paths_a = _paths(base_dir_a, item_a)
    assert paths_a.paper_md.is_file()
    assert load_manifest(paths_a.manifest_json).pipeline.converter == "zotero"
    frontmatter_a, _ = parse_frontmatter(paths_a.paper_md.read_text(encoding="utf-8"))
    assert frontmatter_a["title"] == item_a.title
    assert frontmatter_a["abstract"] == item_a.abstract

    service = _OxrService()
    try:
        case_b_dir = tmp_path / "case_b"
        case_b_dir.mkdir()
        base_dir_b = case_b_dir / "paperbase"
        item_b = replace(_item("post-persist"), title="Post Persist Protected Paper")
        _write_conversion_config(
            base_dir_b,
            parser="remote",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        _install_pdf_adapter(monkeypatch, case_b_dir, item_b)
        monkeypatch.setattr(
            ingest_command,
            "_run_post_ingest_updates",
            Mock(side_effect=RuntimeError("fts busy")),
        )

        protected_result = _invoke_key(base_dir_b, item_b, "--no-graph")

        assert protected_result.exit_code != 0
        assert "降级为元数据导入" not in protected_result.output
        paths_b = _paths(base_dir_b, item_b)
        assert "Remote body content." in paths_b.paper_md.read_text(encoding="utf-8")
        assert load_manifest(paths_b.manifest_json).pipeline.converter == "zotero+oxr:primary"
    finally:
        service.close()


def test_zotero_remote_visual_warning_accept_adopts_without_reupload(monkeypatch, tmp_path):
    """Zotero 远程视觉 warning 经边界复核与 --accept-visual-warnings 采用，全程不重复上传。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        item = replace(_item("remote-warning"), title="Zotero Remote Visual Warning")
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="always",
            providers=[_provider(service.base_url)],
        )
        source_pdf = tmp_path / f"{item.key}.pdf"
        _write_real_pdf(source_pdf)
        _install_pdf_file(monkeypatch, item, source_pdf)
        paths = _paths(base_dir, item)
        cache_path = paths.paper_dir / ".remote-candidate.json"

        first_result = _invoke_key(base_dir, item, "--no-graph")
        assert first_result.exit_code == 0, first_result.output
        assert len(service.requests) == 1
        assert cache_path.is_file()
        run_dir = next(
            path
            for path in (paths.paper_dir / ".visual-runs").iterdir()
            if (path / "run.json").is_file()
        )
        _write_warning_visual_worker_results(run_dir)

        boundary_result = _invoke_key(base_dir, item, "--no-graph")
        assert boundary_result.exit_code == 0, boundary_result.output
        assert len(service.requests) == 1
        boundary_dir = run_dir / "boundary-review"
        assert boundary_dir.is_dir()
        _write_boundary_pass_result(boundary_dir)

        warning_result = _invoke_key(base_dir, item, "--no-graph")
        assert warning_result.exit_code == 0, warning_result.output
        assert "待确认警告" in warning_result.output
        assert cache_path.is_file()
        assert len(service.requests) == 1

        adopted_result = _invoke_key(
            base_dir, item, "--accept-visual-warnings", "--no-graph"
        )
        assert adopted_result.exit_code == 0, adopted_result.output
        assert len(service.requests) == 1
        manifest = load_manifest(paths.manifest_json)
        assert manifest.state == PaperState.NORMALIZED
        assert manifest.pipeline.converter == "zotero+oxr:primary"
        assert manifest.pipeline.converter_version == "unknown"
        canonical = paths.paper_md.read_text(encoding="utf-8")
        frontmatter, _ = parse_frontmatter(canonical)
        assert frontmatter["title"] == item.title
        assert [author["name"] for author in frontmatter["authors"]] == item.authors
        assert frontmatter["year"] == item.year
        assert frontmatter["abstract"] == item.abstract
        assert not cache_path.exists()
        assert not list((paths.paper_dir / ".visual-runs").glob("*/run.json"))
        remote_asset = next((paths.paper_dir / "assets").glob("oxr-*.png"))
        assert remote_asset.is_file()
        assert f"./assets/{remote_asset.name}" in canonical
    finally:
        service.close()


def test_zotero_recent_remote_end_to_end_mixes_pdf_and_metadata_and_indexes_fts(
    monkeypatch, tmp_path
):
    """--zotero-recent 混合有 PDF 与纯元数据条目并透传 --pdf-parser remote，统一刷新 FTS。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        config_path = _write_conversion_config(
            base_dir,
            parser="local",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        pdf_item = replace(_item("recent-e2e-pdf"), title="Recent Remote PDF Paper")
        meta_item = replace(_item("recent-e2e-meta"), title="Recent Metadata Only Paper")
        source_pdf = tmp_path / f"{pdf_item.key}.pdf"
        source_pdf.write_bytes(PDF_BYTES)

        adapter = Mock()
        adapter.list_recent.return_value = [pdf_item, meta_item]
        adapter.fetch_item.side_effect = lambda key: {
            pdf_item.key: pdf_item,
            meta_item.key: meta_item,
        }[key]
        adapter.get_pdf_path.side_effect = lambda key: (
            str(source_pdf) if key == pdf_item.key else None
        )
        monkeypatch.setattr(ingest_command, "_create_zotero_adapter", lambda ctx: adapter)
        monkeypatch.setattr(
            ingest_command,
            "extract_pdf_metadata",
            lambda _path: {
                "title": "Conflicting PDF Title",
                "authors": ["PDF Author"],
                "year": 1999,
                "doi": "10.9999/pdf-conflict",
                "abstract": "Conflicting PDF abstract.",
            },
        )

        result = CliRunner().invoke(
            main,
            [
                "--base-dir",
                str(base_dir),
                "ingest",
                "--zotero-recent",
                "2",
                "--pdf-parser",
                "remote",
                "--no-graph",
            ],
        )

        assert result.exit_code == 0, result.output
        assert len(service.requests) == 1
        assert "成功: 2 篇" in result.output
        assert "未完成: 0 篇" in result.output
        assert "失败: 0 篇" in result.output
        assert load_config(config_path).conversion.pdf.parser == "local"

        pdf_paths = _paths(base_dir, pdf_item)
        meta_paths = _paths(base_dir, meta_item)
        pdf_manifest = load_manifest(pdf_paths.manifest_json)
        meta_manifest = load_manifest(meta_paths.manifest_json)
        assert pdf_manifest.state == PaperState.NORMALIZED
        assert pdf_manifest.zotero_item_key == pdf_item.key
        assert pdf_manifest.pipeline.converter == "zotero+oxr:primary"
        assert meta_manifest.state == PaperState.NORMALIZED
        assert meta_manifest.zotero_item_key == meta_item.key
        assert meta_manifest.pipeline.converter == "zotero"

        pdf_canonical = pdf_paths.paper_md.read_text(encoding="utf-8")
        pdf_fm, _ = parse_frontmatter(pdf_canonical)
        assert pdf_fm["title"] == pdf_item.title
        assert any(pdf_paths.paper_dir.glob("assets/oxr-*.png"))
        asset_name = next((pdf_paths.paper_dir / "assets").glob("oxr-*.png")).name
        assert f"./assets/{asset_name}" in pdf_canonical

        indexed_ids = SearchEngine.list_indexed_paper_ids(base_dir / "index" / "fts.db")
        assert normalize_paper_id(pdf_item.doi) in indexed_ids
        assert normalize_paper_id(meta_item.doi) in indexed_ids
        with PaperRegistry(base_dir / "registry" / "papers.db") as registry:
            assert registry.find_by_zotero_key(pdf_item.key)["storage_id"] == pdf_paths.storage_id
            assert registry.find_by_zotero_key(meta_item.key)["storage_id"] == meta_paths.storage_id
    finally:
        service.close()


def test_zotero_re_review_refreshes_existing_doi_paper_and_keeps_identity_and_zotero_key(
    monkeypatch, tmp_path
):
    """DOI 论文通过 --zotero-key --re-review 原位刷新附件后，paper_id/storage_id 不变且保留 zotero_item_key。"""
    service = _OxrService()
    try:
        base_dir = tmp_path / "paperbase"
        item = replace(_item("inplace-refresh"), title="Zotero In-Place Refresh")
        _write_conversion_config(
            base_dir,
            parser="remote",
            visual_mode="off",
            providers=[_provider(service.base_url)],
        )
        source_pdf = tmp_path / f"{item.key}.pdf"
        source_pdf.write_bytes(PDF_BYTES)
        _install_pdf_file(monkeypatch, item, source_pdf)

        first = _invoke_key(base_dir, item, "--no-graph")
        assert first.exit_code == 0, first.output
        paths = _paths(base_dir, item)
        original_manifest = load_manifest(paths.manifest_json)
        assert original_manifest.zotero_item_key == item.key

        source_pdf.write_bytes(PDF_BYTES + b"-v2")
        service.response = {
            "code": 0,
            "data": {
                "result": {
                    "outputs": {
                        "markdown": "# Refreshed\n\n" + ("Refreshed PDF attachment content. " * 40),
                        "json": {"pages": [{"page_num": 1, "blocks": []}]},
                    }
                }
            },
        }

        refreshed = _invoke_key(base_dir, item, "--re-review", "--no-graph")
        assert refreshed.exit_code == 0, refreshed.output
        assert len(service.requests) == 2

        new_manifest = load_manifest(paths.manifest_json)
        assert new_manifest.paper_id == original_manifest.paper_id
        assert new_manifest.storage_id == original_manifest.storage_id
        assert new_manifest.zotero_item_key == item.key
        assert "Refreshed PDF attachment content." in paths.paper_md.read_text(encoding="utf-8")
        with PaperRegistry(base_dir / "registry" / "papers.db") as registry:
            found = registry.find_by_zotero_key(item.key)
            assert found is not None
            assert found["paper_id"] == original_manifest.paper_id
            assert found["storage_id"] == original_manifest.storage_id
    finally:
        service.close()
