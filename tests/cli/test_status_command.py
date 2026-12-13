import json

from click.testing import CliRunner

from paperbase.cli.main import main
from paperbase.core.chunker import generate_chunks, write_chunks_jsonl
from paperbase.core.manifest import create_manifest, save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.core.search_engine import SearchEngine
from paperbase.schemas.manifest import PaperState


def test_status_reports_fts_and_graph_coverage_truthfully(tmp_path):
    p1 = PaperPaths(storage_id="p_stat00000001", base_dir=tmp_path)
    p2 = PaperPaths(storage_id="p_stat00000002", base_dir=tmp_path)
    p1.create_directories()
    p2.create_directories()

    md1 = "---\ntitle: Covered Paper\n---\n\n# Covered\n\nUnderwater SLAM method.\n"
    md2 = "---\ntitle: Uncovered Paper\n---\n\n# Uncovered\n\nAnother method.\n"
    p1.paper_md.write_text(md1, encoding="utf-8", newline="\n")
    p2.paper_md.write_text(md2, encoding="utf-8", newline="\n")
    save_manifest(create_manifest("doi:10.1234/s1", "p_stat00000001"), p1.manifest_json)
    save_manifest(create_manifest("doi:10.1234/s2", "p_stat00000002"), p2.manifest_json)
    write_chunks_jsonl(generate_chunks(md1, "doi:10.1234/s1"), p1.chunks_jsonl)

    registry_dir = tmp_path / "registry"
    registry_dir.mkdir(parents=True, exist_ok=True)
    with PaperRegistry(registry_dir / "papers.db") as registry:
        registry.register_paper(
            paper_id="doi:10.1234/s1",
            storage_id="p_stat00000001",
            state=PaperState.READY,
            title="Covered Paper",
            year=2025,
        )
        registry.register_paper(
            paper_id="doi:10.1234/s2",
            storage_id="p_stat00000002",
            state=PaperState.NORMALIZED,
            title="Uncovered Paper",
            year=2026,
        )

    with SearchEngine(tmp_path / "index" / "fts.db", tmp_path / "library" / "papers") as engine:
        engine.build_index()

    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text(
        json.dumps({"nodes": [{"id": "n1", "source_file": "p_stat00000001.md"}], "links": []}),
        encoding="utf-8",
    )

    runner = CliRunner()
    single_ready = runner.invoke(main, ["--base-dir", str(tmp_path), "status", "doi:10.1234/s1"])
    assert single_ready.exit_code == 0, single_ready.output
    assert "FTS Indexed: 是" in single_ready.output
    assert "Graph Covered: 是" in single_ready.output

    single_norm = runner.invoke(main, ["--base-dir", str(tmp_path), "status", "doi:10.1234/s2"])
    assert single_norm.exit_code == 0, single_norm.output
    assert "FTS Indexed: 否" in single_norm.output
    assert "Graph Covered: 否" in single_norm.output

    summary = runner.invoke(main, ["--base-dir", str(tmp_path), "status"])
    assert summary.exit_code == 0, summary.output
    assert "共 2 篇" in summary.output
    assert "READY 1 篇" in summary.output
    assert "全文索引 1 篇" in summary.output
    assert "图谱来源 1 篇" in summary.output


def test_status_displays_and_looks_up_zotero_key(tmp_path):
    registry_dir = tmp_path / "registry"
    registry_dir.mkdir(parents=True, exist_ok=True)
    with PaperRegistry(registry_dir / "papers.db") as registry:
        registry.register_paper(
            paper_id="doi:10.1234/zot-status",
            storage_id="p_zotstat0001",
            state=PaperState.NORMALIZED,
            title="Zotero Tracked Paper",
            year=2026,
            zotero_item_key="ABCDEF12",
        )

    runner = CliRunner()
    by_paper = runner.invoke(
        main, ["--base-dir", str(tmp_path), "status", "doi:10.1234/zot-status"]
    )
    assert by_paper.exit_code == 0, by_paper.output
    assert "Zotero Key: ABCDEF12" in by_paper.output

    by_zot = runner.invoke(
        main,
        [
            "--base-dir",
            str(tmp_path),
            "status",
            "--zotero-key",
            "zotero://select/library/items/ABCDEF12",
        ],
    )
    assert by_zot.exit_code == 0, by_zot.output
    assert "Paper ID: doi:10.1234/zot-status" in by_zot.output
    assert "Zotero Key: ABCDEF12" in by_zot.output

    missing = runner.invoke(
        main, ["--base-dir", str(tmp_path), "status", "--zotero-key", "MISSING1"]
    )
    assert missing.exit_code == 0, missing.output
    assert "未找到 Zotero 条目对应的论文: MISSING1" in missing.output
