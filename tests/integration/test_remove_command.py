import sqlite3
from contextlib import closing

import pytest
from click.testing import CliRunner

from paperbase.cli.main import main
from paperbase.core.manifest import save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.core.search_engine import SearchEngine
from paperbase.schemas.manifest import GraphInfo, ManifestSchema, PaperState


def _write_fts_rows(tmp_path, *paper_ids):
    index_path = tmp_path / "index" / "fts.db"
    with SearchEngine(index_path, tmp_path / "library" / "papers") as engine:
        engine.build_index()
        engine.conn.executemany(
            "INSERT INTO chunks_fts (chunk_id, paper_id, content, position) VALUES (?, ?, ?, ?)",
            [(str(i), paper_id, "Sample chunk", i) for i, paper_id in enumerate(paper_ids)],
        )
        engine.conn.commit()
    return index_path


def test_remove_by_storage_id_cleans_canonical_files_registry_and_fts(tmp_path):
    paper_id = "doi:10.1234/remove"
    paths = PaperPaths(storage_id="p_remove000001", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id=paper_id,
            storage_id=paths.storage_id,
            state=PaperState.NORMALIZED,
            title="Paper to remove",
        )

    other_paper_id = "doi:10.1234/keep"
    index_path = _write_fts_rows(tmp_path, paper_id, other_paper_id, paper_id)

    result = CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "remove", paths.storage_id, "--yes"],
    )

    assert result.exit_code == 0, result.output
    assert f"Paper ID: {paper_id}" in result.output
    assert f"Storage ID: {paths.storage_id}" in result.output
    assert "状态: normalized" in result.output
    assert "2 个分块" in result.output
    assert "更新知识图谱" not in result.output
    assert not paths.paper_dir.exists()
    assert not paths.paper_md.exists()
    with PaperRegistry(registry_path) as registry:
        assert registry.get_paper(paper_id) is None
        assert registry.find_by_storage_id(paths.storage_id) is None
    assert SearchEngine.list_indexed_paper_ids(index_path) == {other_paper_id}


def test_remove_deletes_canonical_when_resource_directory_is_missing(tmp_path):
    paper_id = "doi:10.1234/remove-flat-only"
    paths = PaperPaths(storage_id="p_remove000002", base_dir=tmp_path)
    paths.paper_md.parent.mkdir(parents=True)
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id=paper_id,
            storage_id=paths.storage_id,
            state=PaperState.NORMALIZED,
            title="Flat-only paper",
        )

    index_path = _write_fts_rows(tmp_path, paper_id)

    result = CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "remove", paper_id, "--yes"],
    )

    assert result.exit_code == 0, result.output
    assert "删除完成" in result.output
    assert "仅 Registry" not in result.output
    assert not paths.paper_md.exists()
    with PaperRegistry(registry_path) as registry:
        assert registry.get_paper(paper_id) is None
    assert SearchEngine.list_indexed_paper_ids(index_path) == set()


@pytest.mark.parametrize(
    ("state", "graph_indexed"),
    [(PaperState.READY, False), (PaperState.NORMALIZED, True)],
)
def test_remove_indexed_paper_prints_graph_update_steps(tmp_path, state, graph_indexed):
    paper_id = "doi:10.1234/remove-indexed"
    paths = PaperPaths(storage_id="p_remove_indexed", base_dir=tmp_path)
    paths.create_directories()
    if graph_indexed:
        save_manifest(
            ManifestSchema(
                paper_id=paper_id,
                storage_id=paths.storage_id,
                state=state,
                graph=GraphInfo(indexed=True),
            ),
            paths.manifest_json,
        )

    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir()
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(paper_id, paths.storage_id, state)

    result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "remove", paper_id])

    assert result.exit_code == 0, result.output
    assert "Agent 增量更新知识图谱" in result.output
    assert "paperbase graph preflight" in result.output
    assert "在 library/papers 目录运行 /graphify . --update --no-viz" in result.output
    assert "paperbase graph adopt" in result.output
    assert "paperbase graph update --force" in result.output


@pytest.mark.parametrize("index_exists", [False, True])
def test_remove_paper_without_fts_table_returns_zero(tmp_path, index_exists):
    index_path = tmp_path / "fts.db"
    if index_exists:
        with closing(sqlite3.connect(index_path)) as conn:
            conn.execute("CREATE TABLE unrelated (id INTEGER)")

    assert SearchEngine.remove_paper(index_path, "doi:10.1234/remove") == 0
    assert index_path.exists() == index_exists


def test_remove_continues_when_fts_database_is_corrupt(tmp_path):
    paper_id = "doi:10.1234/corrupt-index"
    paths = PaperPaths(storage_id="p_corrupt_index", base_dir=tmp_path)
    paths.create_directories()
    save_manifest(
        ManifestSchema(paper_id=paper_id, storage_id=paths.storage_id, state=PaperState.BLOCKED),
        paths.manifest_json,
    )
    index_path = tmp_path / "index" / "fts.db"
    index_path.parent.mkdir()
    index_path.write_bytes(b"invalid database")

    result = CliRunner().invoke(main, ["--base-dir", str(tmp_path), "remove", paper_id])

    assert result.exit_code == 0, result.output
    assert "清理全文索引（FTS）失败" in result.output
    assert "删除完成" in result.output
    assert not paths.paper_dir.exists()
