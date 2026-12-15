"""图谱工作流集成测试"""

import json
import subprocess
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from paperbase.adapters.graphify_adapter import check_graphify_installed
from paperbase.adapters.graphify_runtime import resolveGraphifyRuntime
from paperbase.cli.commands import ingest as ingest_command
from paperbase.cli.main import main
from paperbase.core.graph_updater import detect_changed_papers
from paperbase.core.manifest import load_manifest, save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.pdf_conversion import ReadyConversionOutcome
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import PaperState
from paperbase.utils.hash import sha256_markdown_file
from paperbase.utils.markdown import generate_canonical_markdown, parse_frontmatter


@pytest.fixture
def skip_if_no_graphify():
    """如果 graphify 未安装，跳过测试"""
    if not check_graphify_installed():
        pytest.skip("graphify 未安装，跳过集成测试")


@pytest.fixture(autouse=True)
def graph_workflow_uses_graphable_pdf_conversion(monkeypatch):
    """Keep graph workflow tests focused on graph behavior with valid Canonical text."""
    markdown = "# Full paper\n\n" + ("Detailed graphable content. " * 40)
    monkeypatch.setattr(
        ingest_command,
        "progressPdfConversion",
        lambda source_pdf, conversion_config: ReadyConversionOutcome(markdown),
    )


def test_graphify_installed(skip_if_no_graphify):
    """测试 graphify 是否可用"""
    from paperbase.adapters.graphify_adapter import check_graphify_installed

    assert check_graphify_installed() is True


def test_canonical_markdown_enters_semantic_queue_and_blocked_is_excluded(
    skip_if_no_graphify, tmp_path
):
    """正文 Markdown 必须进入 semantic queue，BLOCKED canonical 必须排除。"""
    papers_dir = tmp_path / "library" / "papers"
    papers_dir.mkdir(parents=True)
    blocked_path = papers_dir / "p_blocked.md"
    active_path = papers_dir / "p_active.md"
    blocked_path.write_text("# Blocked\n\nBlocked paper body.", encoding="utf-8")
    active_path.write_text(
        "# Active\n\n## Method\n\nSemantic processing must read this paper body.",
        encoding="utf-8",
    )
    (papers_dir / ".gitignore").write_text("p_*.md\n", encoding="utf-8")
    (papers_dir / ".graphifyignore").write_text(
        "!p_*.md\np_blocked.md\n",
        encoding="utf-8",
    )

    graphify_python = resolveGraphifyRuntime().python
    probe = subprocess.run(
        [
            str(graphify_python),
            "-c",
            (
                "import json,sys; from pathlib import Path; "
                "from graphify.detect import detect; "
                "from graphify.cache import check_semantic_cache; "
                "root=Path(sys.argv[1]); result=detect(root); "
                "semantic=[p for kind in ('document','paper','image') "
                "for p in result['files'].get(kind,[])]; "
                "cached_nodes,cached_edges,cached_hyperedges,uncached="
                "check_semantic_cache(semantic,root=root); "
                "print(json.dumps({'detected':[p for paths in result['files'].values() "
                "for p in paths],'semantic':semantic,'uncached':uncached}))"
            ),
            str(papers_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(probe.stdout)
    detected_files = {Path(path).resolve() for path in result["detected"]}
    semantic_files = {Path(path).resolve() for path in result["semantic"]}
    uncached_files = {Path(path).resolve() for path in result["uncached"]}

    assert active_path.resolve() in detected_files
    assert active_path.resolve() in semantic_files
    assert active_path.resolve() in uncached_files
    assert blocked_path.resolve() not in detected_files
    assert blocked_path.resolve() not in semantic_files
    assert blocked_path.resolve() not in uncached_files


def test_local_pdf_ingest_hands_off_graph_to_agent_by_default(monkeypatch, tmp_path):
    """本地 PDF 默认保持 NORMALIZED，并交给 Agent 语义建图。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    graph_calls = []

    @click.command()
    @click.option("--force", is_flag=True)
    def fake_graph_update(force):
        graph_calls.append(force)

    monkeypatch.setattr("paperbase.cli.commands.graph.update", fake_graph_update)

    result = CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path)],
    )

    assert result.exit_code == 0, result.output
    assert graph_calls == []
    assert "paperbase graph preflight" in result.output
    assert "/graphify . --update --no-viz" in result.output
    assert "paperbase graph adopt" in result.output


def test_graph_workflow_end_to_end(monkeypatch, tmp_path):
    """真实摄入 PDF，并用确定性 Graphify 边界验证状态投影。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    graphify_calls = []

    def fake_run_graphify(
        library_dir,
        graph_dir,
        force_rebuild,
        llm_config,
        process_timeout,
        api_timeout,
        runtime,
    ):
        graphify_calls.append(library_dir)
        assert library_dir == tmp_path / "library"
        assert graph_dir == tmp_path / "graph"
        assert process_timeout is None
        assert api_timeout == 600
        graph_dir.mkdir(parents=True, exist_ok=True)
        papers_dir = library_dir / "papers"
        nodes = [
            {
                "id": f"{p.stem}_node",
                "file_type": "paper",
                "source_file": p.name,
            }
            for p in sorted(papers_dir.glob("p_*.md"))
        ]
        (graph_dir / "graph.json").write_text(
            json.dumps(
                {
                    "directed": False,
                    "multigraph": False,
                    "graph": {},
                    "nodes": nodes,
                    "links": [],
                }
            ),
            encoding="utf-8",
        )
        return {"success": True, "output": "", "error": None}

    monkeypatch.setattr("paperbase.cli.commands.graph.run_graphify", fake_run_graphify)

    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    graph_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "update"],
    )
    assert graph_result.exit_code == 0, graph_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        papers = registry.list_papers()
        assert len(papers) == 1
        registered = registry.get_paper(papers[0]["paper_id"])

    paths = PaperPaths(storage_id=registered["storage_id"], base_dir=tmp_path)
    manifest = load_manifest(paths.manifest_json)
    assert manifest.state == PaperState.READY
    assert manifest.graph is not None
    assert manifest.graph.indexed is True
    assert registered["state"] == PaperState.READY.value
    assert (tmp_path / "graph" / "graph.json").exists()

    manifest.canonical_md.sha256 = "changed-canonical-sha256"
    save_manifest(manifest, paths.manifest_json)
    incremental_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "update", "--incremental"],
    )

    assert incremental_result.exit_code == 0, incremental_result.output
    assert "检测到 1 篇论文有更新" in incremental_result.output
    assert "已索引: 1 篇论文" in incremental_result.output
    assert graphify_calls == [tmp_path / "library", tmp_path / "library"]

    refreshed_manifest = load_manifest(paths.manifest_json)
    expected_sha256 = sha256_markdown_file(paths.paper_md)
    assert refreshed_manifest.canonical_md.sha256 == expected_sha256
    assert refreshed_manifest.graph.content_sha256_at_index == expected_sha256


def test_graph_adopt_projects_agent_output_without_running_headless(monkeypatch, tmp_path):
    """Agent 先生成 graphify-out，PaperBase 只做确定性投影。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()

    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    papers_dir = tmp_path / "library" / "papers"
    md_files = sorted(papers_dir.glob("p_*.md"))
    assert len(md_files) == 1
    graphify_out = papers_dir / "graphify-out"
    graphify_out.mkdir()
    (graphify_out / "graph.json").write_text(
        json.dumps(
            {
                "nodes": [{"id": "agent", "source_file": md_files[0].name}],
                "links": [],
            }
        ),
        encoding="utf-8",
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("adopt 不应调用 headless graphify")

    monkeypatch.setattr("paperbase.cli.commands.graph.run_graphify", fail_if_called)

    adopt_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "adopt"],
    )

    assert adopt_result.exit_code == 0, adopt_result.output
    assert "已接纳 Graphify Agent 图谱" in adopt_result.output
    assert (tmp_path / "graph" / "graph.json").exists()


def test_graph_preflight_reports_metadata_only_canonical(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    metadata, body = parse_frontmatter(paths.paper_md.read_text(encoding="utf-8"))
    metadata["quality"]["fulltext"] = False
    paths.paper_md.write_text(
        generate_canonical_markdown(metadata, body),
        encoding="utf-8",
    )

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "可建图: 0" in result.output
    assert "需审核: 1" in result.output
    assert paper["storage_id"] in result.output
    assert "quality.fulltext=false" in result.output


def test_graph_preflight_skips_blocked_paper(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]
        registry.update_state(paper["paper_id"], PaperState.BLOCKED)

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    manifest = load_manifest(paths.manifest_json)
    manifest.state = PaperState.BLOCKED
    save_manifest(manifest, paths.manifest_json)

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "可建图: 0" in result.output
    assert "需审核: 0" in result.output
    assert paper["storage_id"] not in result.output


def test_graph_preflight_warns_on_stray_repo_root_graphify_out(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    stray_dir = tmp_path / "graphify-out"
    stray_dir.mkdir()
    (stray_dir / "manifest.json").write_text("{}", encoding="utf-8")

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "环境警告" in result.output
    assert "仓库根存在游离" in result.output


def test_graph_preflight_warns_on_foreign_scan_root_marker(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    marker_dir = tmp_path / "library" / "papers" / "graphify-out"
    marker_dir.mkdir(parents=True)
    (marker_dir / ".graphify_root").write_text(
        str(Path("D:/OtherHost/PaperBase/library/papers")),
        encoding="utf-8",
    )

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "环境警告" in result.output
    assert ".graphify_root" in result.output


def test_graph_preflight_hygiene_clean_has_no_warning(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "环境警告" not in result.output


@pytest.mark.parametrize(
    ("manifest_text", "warning_details"),
    [
        pytest.param(
            '{"p_example.md": 1.0, "library/papers/p_example.md": 2.0}',
            (
                "目录前缀键 1 项",
                "裸键与前缀键重复 1 项",
                "paperbase graph adopt 会拒绝接纳",
                "save_manifest(..., root='.')",
            ),
            id="prefixed-keys",
        ),
        pytest.param('{"p_example.md":', ("无法读取",), id="invalid-json"),
        pytest.param('{"p_example.md": 1.0}', (), id="bare-keys"),
    ],
)
def test_graph_preflight_manifest_hygiene(tmp_path, manifest_text, warning_details):
    graphify_out = tmp_path / "library" / "papers" / "graphify-out"
    graphify_out.mkdir(parents=True)
    (graphify_out / "manifest.json").write_text(manifest_text, encoding="utf-8")

    result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "graph", "preflight"])

    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert ("环境警告" in output) == bool(warning_details)
    if warning_details:
        assert "manifest.json" in output
        for detail in warning_details:
            assert detail in output


def test_graph_update_stops_before_graphify_for_blocked_canonical(monkeypatch, tmp_path):
    """质量门失败时保留旧图谱，避免把 metadata-only 送入 Graphify。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    metadata, body = parse_frontmatter(paths.paper_md.read_text(encoding="utf-8"))
    metadata["quality"]["fulltext"] = False
    paths.paper_md.write_text(
        generate_canonical_markdown(metadata, body),
        encoding="utf-8",
    )
    manifest = load_manifest(paths.manifest_json)
    manifest.canonical_md.sha256 = "changed-canonical-sha256"
    save_manifest(manifest, paths.manifest_json)

    graph_path = tmp_path / "graph" / "graph.json"
    graph_path.parent.mkdir(parents=True)
    graph_path.write_text('{"sentinel": true}', encoding="utf-8")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("质量门失败时不应调用 graphify")

    monkeypatch.setattr("paperbase.cli.commands.graph.run_graphify", fail_if_called)

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "update", "--incremental"],
    )

    assert result.exit_code != 0
    assert "未调用 Graphify" in result.output
    assert graph_path.read_text(encoding="utf-8") == '{"sentinel": true}'
    refreshed_manifest = load_manifest(paths.manifest_json)
    assert refreshed_manifest.state == PaperState.NEEDS_REVIEW
    assert refreshed_manifest.graph.indexed is False


def test_graph_preflight_accepts_embedded_fulltext_over_stale_quality(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    metadata, _body = parse_frontmatter(paths.paper_md.read_text(encoding="utf-8"))
    metadata["quality"]["fulltext"] = False
    metadata["quality"]["needs_review"] = True
    fulltext_body = "---\ncontent_kind: fulltext\nhas_fulltext: true\n---\n\n# Full paper\n\n" + (
        "Detailed canonical content. " * 40
    )
    paths.paper_md.write_text(
        generate_canonical_markdown(metadata, fulltext_body),
        encoding="utf-8",
    )

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )

    assert result.exit_code == 0, result.output
    assert "可建图: 1" in result.output
    assert "需审核: 0" in result.output


def test_graph_adopt_keeps_metadata_only_paper_in_needs_review(tmp_path):
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    metadata, body = parse_frontmatter(paths.paper_md.read_text(encoding="utf-8"))
    metadata["quality"]["fulltext"] = False
    paths.paper_md.write_text(
        generate_canonical_markdown(metadata, body),
        encoding="utf-8",
    )

    graphify_out = tmp_path / "library" / "papers" / "graphify-out"
    graphify_out.mkdir()
    (graphify_out / "graph.json").write_text(
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "canonical_title",
                        "source_file": f"{paper['storage_id']}.md",
                        "source_location": "lines 1-4",
                    }
                ],
                "links": [],
            }
        ),
        encoding="utf-8",
    )

    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "adopt"],
    )

    assert result.exit_code != 0
    assert "发现 1 篇论文需要审核" in result.output
    assert "本次未接纳 Graphify 输出" in result.output
    assert not (tmp_path / "graph").exists()
    manifest = load_manifest(paths.manifest_json)
    assert manifest.state == PaperState.NEEDS_REVIEW
    assert manifest.graph.indexed is False
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper["paper_id"])["state"] == PaperState.NEEDS_REVIEW.value
    assert detect_changed_papers(tmp_path / "library" / "papers") == []

    preflight_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "preflight"],
    )
    assert preflight_result.exit_code == 0, preflight_result.output
    assert "需审核: 1" in preflight_result.output


def test_graph_adopt_keeps_uncovered_paper_normalized(tmp_path):
    """graph.json 未包含某篇论文的 source_file 时，不得将其标为 READY。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    graphify_out = tmp_path / "library" / "papers" / "graphify-out"
    graphify_out.mkdir()
    (graphify_out / "graph.json").write_text(
        json.dumps({"nodes": [], "links": []}),
        encoding="utf-8",
    )

    adopt_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "adopt"],
    )

    assert adopt_result.exit_code == 0, adopt_result.output
    assert "已索引: 0 篇论文" in adopt_result.output
    assert "保持 NORMALIZED" in adopt_result.output
    assert paper["storage_id"] in adopt_result.output
    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    assert load_manifest(paths.manifest_json).state == PaperState.NORMALIZED
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper["paper_id"])["state"] == PaperState.NORMALIZED.value


def test_graph_adopt_syncs_edited_markdown_lf_hash_without_repeat_changes(tmp_path):
    """手工修改磁盘 .md 后，graph adopt 应同步刷新哈希，避免 detect_changed_papers 死循环。"""
    pdf_path = Path(__file__).parents[1] / "fixtures" / "sample_liu2025.pdf"
    runner = CliRunner()
    ingest_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--file", str(pdf_path), "--no-graph"],
    )
    assert ingest_result.exit_code == 0, ingest_result.output

    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        paper = registry.list_papers()[0]

    paths = PaperPaths(storage_id=paper["storage_id"], base_dir=tmp_path)
    original_text = paths.paper_md.read_text(encoding="utf-8")
    edited_text = original_text.replace("\n", "\r\n") + "\r\n## Follow-up Note\r\nEdited on disk.\r\n"
    paths.paper_md.write_bytes(edited_text.encode("utf-8"))
    expected_sha256 = sha256_markdown_file(paths.paper_md)

    graphify_out = tmp_path / "library" / "papers" / "graphify-out"
    graphify_out.mkdir()
    (graphify_out / "graph.json").write_text(
        json.dumps(
            {
                "nodes": [
                    {
                        "id": f"{paper['storage_id']}_root",
                        "source_file": f"{paper['storage_id']}.md",
                        "source_location": "lines 1-4",
                    }
                ],
                "links": [],
            }
        ),
        encoding="utf-8",
    )

    adopt_result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "graph", "adopt"],
    )
    assert adopt_result.exit_code == 0, adopt_result.output

    refreshed_manifest = load_manifest(paths.manifest_json)
    assert refreshed_manifest.state == PaperState.READY
    assert refreshed_manifest.canonical_md is not None
    assert refreshed_manifest.canonical_md.sha256 == expected_sha256
    assert refreshed_manifest.graph.content_sha256_at_index == expected_sha256
    assert detect_changed_papers(tmp_path / "library" / "papers") == []
