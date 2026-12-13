from dataclasses import dataclass

import click
from click.testing import CliRunner

from paperbase.cli.main import main
from paperbase.core.online_ingest import PaperAlreadyExistsError


@dataclass
class FakeOnlineResult:
    paper_id: str = "doi:10.1234/example"
    storage_id: str = "p_example"


def test_ingest_routes_non_file_identifier_to_online_adapter(monkeypatch, tmp_path):
    calls = {}
    graph_calls = []

    class FakeAdapter:
        def fetch(self, query):
            calls["query"] = query
            return object()

    def fake_ingest_fetched_paper(base_dir, fetched):
        calls["base_dir"] = base_dir
        calls["fetched"] = fetched
        return FakeOnlineResult()

    @click.command()
    @click.option("--force", is_flag=True)
    def fake_graph_update(force):
        graph_calls.append(force)

    monkeypatch.setattr("paperbase.cli.commands.ingest.PaperFetchAdapter", FakeAdapter)
    monkeypatch.setattr(
        "paperbase.cli.commands.ingest.ingest_fetched_paper",
        fake_ingest_fetched_paper,
    )
    monkeypatch.setattr("paperbase.cli.commands.graph.update", fake_graph_update)

    runner = CliRunner()
    result = runner.invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "10.1234/example", "--no-graph"],
    )

    assert result.exit_code == 0
    assert calls["query"] == "10.1234/example"
    assert calls["base_dir"] == tmp_path
    assert graph_calls == []
    assert (tmp_path / "index" / "fts.db").is_file()
    assert "跳过语义图谱更新" in result.output
    assert "/graphify . --update --no-viz" not in result.output
    assert "doi:10.1234/example" in result.output
    # 新的用户友好输出不再显示 storage_id
    assert "论文标识" in result.output or "论文已成功添加" in result.output


def test_online_ingest_updates_fts_and_hands_off_graph_to_agent_by_default(
    monkeypatch, tmp_path
):
    calls = []

    class FakeAdapter:
        def fetch(self, query):
            return object()

    class FakeSearchEngine:
        def __init__(self, index_path, library_path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def build_index(self):
            calls.append("fts")

    @click.command()
    @click.option("--force", is_flag=True)
    def fake_graph_update(force):
        calls.append("graph")

    monkeypatch.setattr("paperbase.cli.commands.ingest.PaperFetchAdapter", FakeAdapter)
    monkeypatch.setattr(
        "paperbase.cli.commands.ingest.ingest_fetched_paper",
        lambda base_dir, fetched: FakeOnlineResult(),
    )
    monkeypatch.setattr("paperbase.core.search_engine.SearchEngine", FakeSearchEngine)
    monkeypatch.setattr("paperbase.cli.commands.graph.update", fake_graph_update)

    result = CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "10.1234/example"],
    )

    assert result.exit_code == 0, result.output
    assert calls == ["fts"]
    assert "paperbase graph preflight" in result.output
    assert "/graphify . --update --no-viz" in result.output
    assert "在本机 library/papers 目录下运行" in result.output
    assert "语义 Agent 必须调用 subagents 并行处理 Canonical Markdown" in result.output
    assert "paperbase graph adopt" in result.output


def test_online_ingest_runs_headless_graph_only_when_explicit(monkeypatch, tmp_path):
    calls = []

    class FakeAdapter:
        def fetch(self, query):
            return object()

    class FakeSearchEngine:
        def __init__(self, index_path, library_path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def build_index(self):
            calls.append("fts")

    @click.command()
    @click.option("--force", is_flag=True)
    def fake_graph_update(force):
        calls.append("graph")

    monkeypatch.setattr("paperbase.cli.commands.ingest.PaperFetchAdapter", FakeAdapter)
    monkeypatch.setattr(
        "paperbase.cli.commands.ingest.ingest_fetched_paper",
        lambda base_dir, fetched: FakeOnlineResult(),
    )
    monkeypatch.setattr("paperbase.core.search_engine.SearchEngine", FakeSearchEngine)
    monkeypatch.setattr("paperbase.cli.commands.graph.update", fake_graph_update)

    result = CliRunner().invoke(
        main,
        [
            "--base-dir",
            str(tmp_path),
            "ingest",
            "10.1234/example",
            "--headless-graph",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls == ["fts", "graph"]


def test_batch_ingest_updates_fts_once_and_hands_off_graph_to_agent(
    monkeypatch, tmp_path
):
    calls = []
    batch_file = tmp_path / "papers.txt"
    batch_file.write_text("10.1234/example\n", encoding="utf-8")

    class FakeAdapter:
        def fetch(self, query):
            return object()

    class FakeSearchEngine:
        def __init__(self, index_path, library_path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def build_index(self):
            calls.append("fts")

    @click.command()
    @click.option("--force", is_flag=True)
    def fake_graph_update(force):
        calls.append("graph")

    monkeypatch.setattr("paperbase.cli.commands.ingest.PaperFetchAdapter", FakeAdapter)
    monkeypatch.setattr(
        "paperbase.cli.commands.ingest.ingest_fetched_paper",
        lambda base_dir, fetched: FakeOnlineResult(),
    )
    monkeypatch.setattr("paperbase.core.search_engine.SearchEngine", FakeSearchEngine)
    monkeypatch.setattr("paperbase.cli.commands.graph.update", fake_graph_update)

    result = CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "ingest", "--batch", str(batch_file)],
    )

    assert result.exit_code == 0, result.output
    assert calls == ["fts"]
    assert "/graphify . --update --no-viz" in result.output


def test_online_duplicate_is_skipped_only_in_batch(monkeypatch, tmp_path):
    def duplicate(base_dir, fetched):
        raise PaperAlreadyExistsError("论文已存在")

    monkeypatch.setattr("paperbase.cli.commands.ingest.PaperFetchAdapter.fetch", lambda self, query: object())
    monkeypatch.setattr("paperbase.cli.commands.ingest.ingest_fetched_paper", duplicate)
    command = ["--base-dir", str(tmp_path), "ingest", "--no-graph"]
    runner = CliRunner()

    single = runner.invoke(main, [*command, "10.1234/example"])
    assert single.exit_code != 0
    assert isinstance(single.exception, PaperAlreadyExistsError)

    batch_file = tmp_path / "papers.txt"
    batch_file.write_text("10.1234/example\n", encoding="utf-8")
    batch = runner.invoke(main, [*command, "--batch", str(batch_file)])
    assert batch.exit_code == 0, batch.output
    assert "成功: 0 篇" in batch.output
    assert "跳过: 1 篇" in batch.output
    assert "未完成: 0 篇" in batch.output
    assert "失败: 0 篇" in batch.output
    assert not (tmp_path / "index" / "fts.db").exists()


def test_ingest_rejects_conflicting_graph_modes():
    result = CliRunner().invoke(
        main,
        [
            "ingest",
            "10.1234/example",
            "--no-graph",
            "--headless-graph",
        ],
    )

    assert result.exit_code == 2
    assert "--no-graph 和 --headless-graph 不能同时使用" in result.output
