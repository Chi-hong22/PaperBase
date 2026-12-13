# tests/integration/test_doctor_command.py
import pytest
from click.testing import CliRunner

from paperbase.cli.commands.doctor import check_canonical_asset_paths, check_graph, check_llm_config
from paperbase.cli.main import main
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import PaperState


def test_doctor_command_runs():
    """doctor 命令应该能正常运行"""
    runner = CliRunner()
    result = runner.invoke(main, ["doctor"])

    assert result.exit_code == 0 or result.exit_code == 1  # 可能因为缺少依赖而失败
    assert "检查" in result.output or "Doctor" in result.output or "PaperBase" in result.output


def test_doctor_checks_python():
    """应该检查 Python 版本"""
    runner = CliRunner()
    result = runner.invoke(main, ["doctor"])

    assert "Python" in result.output


def test_doctor_provides_suggestions():
    """应该提供建议或诊断信息"""
    runner = CliRunner()
    result = runner.invoke(main, ["doctor"])

    # 应该有某种状态指示
    assert "✅" in result.output or "❌" in result.output or "⚠️" in result.output


def test_doctor_uses_explicit_base_dir(tmp_path):
    result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "doctor"])

    assert result.exit_code == 1
    assert "Library not found" in result.output
    assert "Registry database not found" in result.output
    assert "Knowledge graph not found" in result.output


def test_doctor_llm_check_uses_target_base_dir_config(monkeypatch, tmp_path):
    cwd_dir = tmp_path / "cwd"
    target_dir = tmp_path / "target"
    for base_dir, model in [(cwd_dir, "cwd-model"), (target_dir, "target-model")]:
        config_dir = base_dir / "config"
        config_dir.mkdir(parents=True)
        (config_dir / "paperbase.yaml").write_text(
            f"llm:\n  base_url: https://example.test/v1\n  model: {model}\n",
            encoding="utf-8",
        )

    monkeypatch.chdir(cwd_dir)

    passed, message = check_llm_config(target_dir)

    assert passed is True
    assert message == "enabled (target-model)"


def test_doctor_graph_check_requires_valid_graph_json(tmp_path):
    passed, _ = check_graph(tmp_path)
    assert passed is False

    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    passed, _ = check_graph(tmp_path)
    assert passed is False

    (graph_dir / "other.json").write_text("{}", encoding="utf-8")
    passed, _ = check_graph(tmp_path)
    assert passed is False

    graph_json = graph_dir / "graph.json"
    graph_json.write_text("{invalid", encoding="utf-8")
    passed, _ = check_graph(tmp_path)
    assert passed is False

    graph_json.write_text('{"nodes": [], "links": []}', encoding="utf-8")
    passed, message = check_graph(tmp_path)
    assert passed is True
    assert message == "Knowledge graph found (graph.json)"


def test_doctor_rejects_machine_local_asset_paths(tmp_path):
    papers_dir = tmp_path / "library" / "papers"
    papers_dir.mkdir(parents=True)
    paper_path = papers_dir / "p_example.md"
    paper_path.write_text(
        "---\ntitle: Example\n---\n\n![Figure](C:\\Temp\\figure.png)\n",
        encoding="utf-8",
    )

    passed, message = check_canonical_asset_paths(tmp_path)

    assert passed is False
    assert "1 files" in message

    paper_path.write_text(
        "---\ntitle: Example\n---\n\n![Figure](./assets/figure.png)\n",
        encoding="utf-8",
    )

    passed, message = check_canonical_asset_paths(tmp_path)

    assert passed is True
    assert message == "Canonical Markdown asset paths are portable"

    paper_path.write_text(
        "---\ntitle: Example\n---\n\n![Figure](https://example.org/figure.png)\n",
        encoding="utf-8",
    )

    passed, _ = check_canonical_asset_paths(tmp_path)

    assert passed is True


@pytest.mark.parametrize("target", ["/tmp/figure.png", r"\assets\figure.png"])
def test_doctor_rejects_cross_platform_local_asset_paths(tmp_path, target):
    papers_dir = tmp_path / "library" / "papers"
    papers_dir.mkdir(parents=True)
    (papers_dir / "p_example.md").write_text(
        f"---\ntitle: Example\n---\n\n![Figure]({target})\n",
        encoding="utf-8",
    )

    passed, _ = check_canonical_asset_paths(tmp_path)

    assert passed is False


def test_doctor_reports_registry_and_canonical_mismatches(tmp_path):
    canonical_paths = PaperPaths(storage_id="p_present0001", base_dir=tmp_path)
    canonical_paths.paper_md.parent.mkdir(parents=True)
    canonical_paths.paper_md.write_text("# Unregistered canonical", encoding="utf-8")

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id="doi:10.1234/missing",
            storage_id="p_missing0001",
            state=PaperState.NORMALIZED,
            title="Missing canonical",
        )

    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text("{}", encoding="utf-8")

    result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "doctor"])

    assert result.exit_code == 1
    assert "Canonical not registered: 1" in result.output
    assert "Registry missing canonical: 1" in result.output
    assert "All required checks passed" not in result.output


def test_doctor_reports_fts_missing_graph_coverage_and_duplicate_storage(tmp_path):
    from paperbase.adapters.graphify_adapter import adopt_graphify_output
    from paperbase.core.chunker import generate_chunks, write_chunks_jsonl
    from paperbase.core.manifest import create_manifest, save_manifest
    from paperbase.core.search_engine import SearchEngine

    paths = PaperPaths(storage_id="p_aaa000000001", base_dir=tmp_path)
    paths.create_directories()
    md_text = "---\ntitle: Paper A\n---\n\n# Paper A\n\nSome content for indexing.\n"
    paths.paper_md.write_text(md_text, encoding="utf-8", newline="\n")
    save_manifest(create_manifest("doi:10.1234/a", "p_aaa000000001"), paths.manifest_json)
    write_chunks_jsonl(generate_chunks(md_text, "doi:10.1234/a"), paths.chunks_jsonl)

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id="doi:10.1234/a",
            storage_id="p_aaa000000001",
            state=PaperState.READY,
            title="Paper A",
        )
        registry.register_paper(
            paper_id="fallback:dup",
            storage_id="p_aaa000000001",
            state=PaperState.READY,
            title="Paper A Dup",
        )

    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text('{"nodes": [], "links": []}', encoding="utf-8")
    (graph_dir / "manifest.json").write_text('{"library/papers/p_aaa000000001.md": 1.0}', encoding="utf-8")

    bad_result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "doctor"])
    assert bad_result.exit_code == 1
    assert "Duplicate storage_id: 1" in bad_result.output
    assert "FTS index missing" in bad_result.output
    assert "READY papers missing in graph.json: 2/2" in bad_result.output
    assert "graph manifest prefixed keys: 1" in bad_result.output

    with PaperRegistry(registry_path) as registry:
        registry.delete_paper("fallback:dup")
    with SearchEngine(tmp_path / "index" / "fts.db", tmp_path / "library" / "papers") as engine:
        engine.build_index()

    graphify_out = tmp_path / "library" / "papers" / "graphify-out"
    graphify_out.mkdir()
    (graphify_out / "graph.json").write_text(
        '{"nodes": [{"id": "n1", "source_file": "p_aaa000000001.md"}], "links": []}',
        encoding="utf-8",
    )
    (graphify_out / "manifest.json").write_text('{"p_aaa000000001.md": 1.0}', encoding="utf-8")
    assert adopt_graphify_output(tmp_path / "library", graph_dir)["success"] is True

    from paperbase.cli.commands.doctor import (
        check_fts_index_coverage,
        check_graph_coverage,
        check_library_consistency,
    )

    assert check_library_consistency(tmp_path)[0] is True
    assert check_fts_index_coverage(tmp_path)[0] is True
    assert check_graph_coverage(tmp_path)[0] is True


def test_doctor_detects_zotero_key_mismatch_and_duplicate_zotero_key(tmp_path):
    from paperbase.core.chunker import generate_chunks, write_chunks_jsonl
    from paperbase.core.manifest import create_manifest, save_manifest
    from paperbase.core.search_engine import SearchEngine

    for paper_id, sid, zkey in (
        ("doi:10.1234/z1", "p_zotdoc00001", "ZOTDUP01"),
        ("doi:10.1234/z2", "p_zotdoc00002", "ZOTONE02"),
    ):
        paths = PaperPaths(storage_id=sid, base_dir=tmp_path)
        paths.create_directories()
        md_text = f"---\ntitle: {paper_id}\n---\n\n# {paper_id}\n\nIndexed content.\n"
        paths.paper_md.write_text(md_text, encoding="utf-8", newline="\n")
        manifest = create_manifest(paper_id, sid)
        manifest.zotero_item_key = zkey
        save_manifest(manifest, paths.manifest_json)
        write_chunks_jsonl(generate_chunks(md_text, paper_id), paths.chunks_jsonl)

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id="doi:10.1234/z1",
            storage_id="p_zotdoc00001",
            state=PaperState.NORMALIZED,
            title="Z1",
            zotero_item_key="ZOTDUP01",
        )
        registry.register_paper(
            paper_id="doi:10.1234/z2",
            storage_id="p_zotdoc00002",
            state=PaperState.NORMALIZED,
            title="Z2",
            zotero_item_key="ZOTDUP01",
        )

    with SearchEngine(tmp_path / "index" / "fts.db", tmp_path / "library" / "papers") as engine:
        engine.build_index()

    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text('{"nodes": [], "links": []}', encoding="utf-8")

    runner = CliRunner()
    bad = runner.invoke(main, ["--base-dir", str(tmp_path), "doctor"])
    assert bad.exit_code == 1
    assert "Duplicate zotero_item_key: 1" in bad.output
    assert "Zotero key mismatch: 1" in bad.output

    assert runner.invoke(main, ["--base-dir", str(tmp_path), "sync", "--yes"]).exit_code == 0
    fixed = runner.invoke(main, ["--base-dir", str(tmp_path), "doctor"])
    assert fixed.exit_code == 0, fixed.output
