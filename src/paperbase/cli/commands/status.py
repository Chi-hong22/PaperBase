"""status 命令实现"""

from pathlib import Path
from sqlite3 import Error as SQLiteError

import click
from rich.console import Console
from rich.table import Table

from paperbase.adapters.graphify_adapter import extract_graph_source_storage_ids
from paperbase.core.registry import PaperRegistry
from paperbase.core.search_engine import SearchEngine
from paperbase.schemas.manifest import PaperState


def _get_fts_paper_ids(base_dir: Path) -> set[str] | None:
    fts_path = base_dir / "index" / "fts.db"
    if not fts_path.is_file():
        return None
    try:
        return SearchEngine.list_indexed_paper_ids(fts_path)
    except SQLiteError:
        return None


def _get_graph_covered_storage_ids(base_dir: Path) -> set[str] | None:
    graph_json = base_dir / "graph" / "graph.json"
    if not graph_json.is_file():
        return None
    return extract_graph_source_storage_ids(graph_json)


@click.command()
@click.argument("paper_id", required=False)
@click.option("--year", type=int, help="按年份过滤")
@click.option("--state", type=str, help="按状态过滤（raw/normalized/ready）")
@click.option("--zotero-key", type=str, help="按 Zotero item key 查询论文")
@click.pass_context
def status(
    ctx,
    paper_id: str | None,
    year: int | None,
    state: str | None,
    zotero_key: str | None,
):
    """查询论文状态"""
    console = Console()
    base_dir = ctx.obj["base_dir"]
    registry_path = base_dir / "registry" / "papers.db"

    if not registry_path.exists():
        console.print("[yellow]Registry 不存在，请先摄入论文[/yellow]")
        return

    with PaperRegistry(registry_path) as registry:
        fts_ids = _get_fts_paper_ids(base_dir)
        graph_ids = _get_graph_covered_storage_ids(base_dir)

        if paper_id or zotero_key:
            # 查询单篇
            if zotero_key:
                lookup_key = (
                    zotero_key.split("/items/")[-1].strip()
                    if zotero_key.startswith("zotero://") and "/items/" in zotero_key
                    else zotero_key.strip()
                )
                paper = registry.find_by_zotero_key(lookup_key)
                not_found_msg = f"未找到 Zotero 条目对应的论文: {lookup_key}"
            else:
                paper = registry.get_paper(paper_id)
                not_found_msg = f"未找到论文: {paper_id}"
            if paper:
                fts_status = (
                    "未知（索引不存在）"
                    if fts_ids is None
                    else ("是" if paper["paper_id"] in fts_ids else "否")
                )
                graph_status = (
                    "未知（图谱不存在）"
                    if graph_ids is None
                    else ("是" if paper["storage_id"] in graph_ids else "否")
                )
                console.print(f"[bold]Paper ID:[/bold] {paper['paper_id']}")
                console.print(f"[bold]Storage ID:[/bold] {paper['storage_id']}")
                if paper.get("zotero_item_key"):
                    console.print(f"[bold]Zotero Key:[/bold] {paper['zotero_item_key']}")
                console.print(f"[bold]State:[/bold] {paper['state']}")
                console.print(f"[bold]FTS Indexed:[/bold] {fts_status}")
                console.print(f"[bold]Graph Covered:[/bold] {graph_status}")
                console.print(f"[bold]Title:[/bold] {paper['title']}")
                console.print(f"[bold]Year:[/bold] {paper['year']}")
            else:
                console.print(f"[red]{not_found_msg}[/red]")
            return

        # 列出所有
        papers = registry.list_papers()
        if not papers:
            console.print("[yellow]知识库为空[/yellow]")
            return

        # 应用过滤条件
        if year is not None:
            papers = [p for p in papers if p.get("year") == year]
        if state is not None:
            papers = [p for p in papers if p.get("state") == state]

        if not papers:
            console.print("[yellow]未找到符合条件的论文[/yellow]")
            return

        table = Table(title="PaperBase 论文列表")
        table.add_column("Paper ID", style="cyan")
        table.add_column("Title", style="white")
        table.add_column("Year", style="magenta")
        table.add_column("State", style="green")

        for paper in papers[:20]:  # 限制 20 条
            table.add_row(
                paper["paper_id"],
                paper["title"] or "N/A",
                str(paper["year"]) if paper["year"] else "N/A",
                paper["state"],
            )

        console.print(table)
        if len(papers) > 20:
            console.print(f"\n[dim]... 还有 {len(papers) - 20} 篇论文[/dim]")

        ready_count = sum(1 for p in papers if p.get("state") == PaperState.READY.value)
        fts_text = (
            "索引不存在"
            if fts_ids is None
            else f"{sum(1 for p in papers if p['paper_id'] in fts_ids)} 篇"
        )
        graph_text = (
            "图谱不存在"
            if graph_ids is None
            else f"{sum(1 for p in papers if p['storage_id'] in graph_ids)} 篇"
        )
        console.print(
            f"\n[cyan]覆盖情况（共 {len(papers)} 篇）：[/cyan]"
            f"READY {ready_count} 篇 | 全文索引 {fts_text} | 图谱来源 {graph_text}"
        )
