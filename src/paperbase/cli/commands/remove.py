"""remove 命令实现 - 硬删除论文"""

import os
import shutil
import sqlite3
from pathlib import Path

import click
from rich.console import Console

from paperbase.core.manifest import load_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.core.search_engine import SearchEngine
from paperbase.core.visual_repair_run import isPathReparsePoint
from paperbase.schemas.manifest import ManifestSchema, PaperState


@click.command()
@click.argument("paper_id", metavar="IDENTIFIER", type=str)
@click.option("--yes", "-y", is_flag=True, help="已废弃（向后兼容，无效果）")
@click.option("--force", "-f", is_flag=True, help="已废弃（向后兼容，无效果）")
@click.option("--interactive", "-i", is_flag=True, help="启用交互式确认")
@click.pass_context
def remove(ctx, paper_id: str, yes: bool, force: bool, interactive: bool):
    """硬删除论文（包括所有文件和索引）

    接受 Paper ID 或 Storage ID（p_xxx），也可删除未入库残留目录。

    警告：此操作不可逆！默认直接删除，使用 --interactive 启用确认。
    """
    console = Console()
    base_dir = ctx.obj["base_dir"]
    identifier = paper_id
    console.print(f"[cyan]正在查找论文:[/cyan] {identifier}")

    registry = None
    paper_info = None
    registry_path = base_dir / "registry" / "papers.db"
    if registry_path.is_file():
        registry = ctx.with_resource(PaperRegistry(registry_path))
        paper_info = registry.get_paper(identifier) or registry.find_by_storage_id(identifier)

    manifest = None
    if paper_info:
        storage_id = paper_info["storage_id"]
        paths = PaperPaths(storage_id, base_dir) if _is_storage_id(storage_id) else None
    else:
        paths, manifest = _find_unregistered_paper(base_dir, identifier)

    if paths is None:
        console.print(f"[red]❌ 论文不存在: {identifier}[/red]")
        raise click.Abort()
    if isPathReparsePoint(paths.paper_dir):
        console.print(f"[red]❌ 拒绝删除链接或重解析点: {paths.paper_dir}[/red]")
        raise click.Abort()
    has_paper_dir = paths.paper_dir.is_dir()
    if not has_paper_dir:
        if paths.paper_dir.exists():
            console.print(f"[red]❌ 论文路径不是目录: {paths.paper_dir}[/red]")
            raise click.Abort()
        console.print(f"[yellow]⚠️  论文目录不存在: {paths.paper_dir}[/yellow]")

    if manifest is None and has_paper_dir:
        manifest = _read_manifest(paths.manifest_json, console)
    pdf_sha256 = manifest.source_pdf.sha256 if manifest and manifest.source_pdf else None
    metadata = paper_info or {}
    resolved_paper_id = metadata.get("paper_id") or (manifest.paper_id if manifest else None)
    state = metadata.get("state") or (manifest.state.value if manifest else None)
    needs_graph_update = state == PaperState.READY.value or bool(
        manifest and manifest.graph and manifest.graph.indexed
    )

    console.print("\n[yellow]⚠️  即将删除以下论文：[/yellow]")
    console.print(f"  Paper ID: [cyan]{resolved_paper_id or 'N/A'}[/cyan]")
    console.print(f"  Storage ID: [cyan]{paths.storage_id}[/cyan]")
    console.print(f"  标题: {metadata.get('title') or 'N/A'}")
    authors = metadata.get("authors")
    author_names = ", ".join(authors) if isinstance(authors, list) else authors
    console.print(f"  作者: {author_names or 'N/A'}")
    console.print(f"  年份: {metadata.get('year') or 'N/A'}")
    console.print(f"  状态: {state or 'N/A'}")
    console.print(f"  路径: {paths.paper_dir}")
    size_mb = _paper_size(paths) / (1024 * 1024)
    console.print(f"  占用空间: {size_mb:.2f} MB")

    console.print("\n[red bold]警告：此操作将永久删除论文，无法恢复！[/red bold]")
    if interactive:
        confirmation_id = resolved_paper_id or paths.storage_id
        id_label = "Paper ID" if resolved_paper_id else "Storage ID"
        prompt = f"请输入 {id_label} {confirmation_id} 以确认删除"
        if click.prompt(prompt, type=str) != confirmation_id:
            console.print("[yellow]❌ 确认失败，删除已取消[/yellow]")
            raise click.Abort()

    console.print("\n[yellow]开始删除...[/yellow]")
    _stash_visual_auto_audit(console, base_dir, paths)

    try:
        if has_paper_dir:
            shutil.rmtree(paths.paper_dir)
            console.print(f"   ✅ 已删除: {paths.paper_dir}")
        if paths.paper_md.exists() or paths.paper_md.is_symlink():
            paths.paper_md.unlink()
            console.print(f"   ✅ 已删除: {paths.paper_md}")
    except OSError as e:
        console.print(f"[red]❌ 删除论文文件失败: {e}[/red]")
        raise

    if registry is not None and paper_info:
        try:
            registry.delete_paper(paper_info["paper_id"])
            console.print(f"   ✅ 已删除 Registry 记录: {resolved_paper_id}")
        except sqlite3.Error as e:
            console.print(f"[red]❌ 删除 Registry 记录失败: {e}[/red]")

    if resolved_paper_id:
        try:
            deleted_rows = SearchEngine.remove_paper(
                base_dir / "index" / "fts.db", resolved_paper_id
            )
            if deleted_rows > 0:
                console.print(f"   ✅ 已清理全文索引（FTS）中的 {deleted_rows} 个分块")
        except sqlite3.Error as e:
            console.print(f"[yellow]⚠️  清理全文索引（FTS）失败: {e}[/yellow]")

    if pdf_sha256:
        console.print("[yellow]检查孤立的 PDF...[/yellow]")
        pdf_path = base_dir / "library" / "sources" / "pdf" / f"{pdf_sha256}.pdf"

        if pdf_path.exists():
            # 检查是否有其他论文引用
            is_orphaned = _check_pdf_orphaned(base_dir, pdf_sha256)

            if is_orphaned:
                try:
                    pdf_path.unlink()
                    console.print(f"   ✅ 已删除孤立 PDF: {pdf_sha256[:16]}...")
                except Exception as e:
                    console.print(f"[yellow]⚠️  删除 PDF 失败: {e}[/yellow]")
            else:
                console.print(f"   ℹ️  PDF 仍被其他论文引用，保留: {pdf_sha256[:16]}...")

    console.print("\n[green]✅ 删除完成！[/green]")
    if needs_graph_update:
        console.print("\n[yellow]⚠️  请按以下步骤通过 Agent 增量更新知识图谱：[/yellow]")
        console.print("   1. [cyan]paperbase graph preflight[/cyan]")
        console.print("   2. 在 library/papers 目录运行 [cyan]/graphify . --update --no-viz[/cyan]")
        console.print("   3. [cyan]paperbase graph adopt[/cyan]")
        console.print("   手动使用本地 LLM 的备用命令：[cyan]paperbase graph update --force[/cyan]")


def _is_storage_id(value: str) -> bool:
    return (
        value.startswith("p_")
        and len(value) > 2
        and not any(part in value for part in ("/", "\\", ".."))
    )


def _is_real_dir(path: Path) -> bool:
    return not isPathReparsePoint(path) and path.is_dir()


def _read_manifest(path: Path, console: Console | None = None) -> ManifestSchema | None:
    if isPathReparsePoint(path) or not path.is_file():
        return None
    try:
        return load_manifest(path)
    except (OSError, ValueError) as e:
        if console is not None:
            console.print(f"[yellow]⚠️  读取 manifest 失败: {e}[/yellow]")
        return None


def _find_unregistered_paper(
    base_dir: Path, identifier: str
) -> tuple[PaperPaths | None, ManifestSchema | None]:
    if _is_storage_id(identifier):
        paths = PaperPaths(identifier, base_dir)
        if isPathReparsePoint(paths.paper_dir) or paths.paper_dir.is_dir():
            return paths, None
        return None, None

    for paper_dir in (base_dir / "library" / "papers").glob("p_*"):
        if not _is_storage_id(paper_dir.name) or not _is_real_dir(paper_dir):
            continue
        paths = PaperPaths(paper_dir.name, base_dir)
        manifest = _read_manifest(paths.manifest_json)
        if manifest and manifest.paper_id == identifier:
            return paths, manifest
    return None, None


def _paper_size(paths: PaperPaths) -> int:
    total_size = 0
    if not isPathReparsePoint(paths.paper_md) and paths.paper_md.is_file():
        total_size += paths.paper_md.stat().st_size
    for root, dirs, files in os.walk(paths.paper_dir):
        directory = Path(root)
        dirs[:] = [name for name in dirs if not isPathReparsePoint(directory / name)]
        for name in files:
            path = directory / name
            if not isPathReparsePoint(path) and path.is_file():
                total_size += path.stat().st_size
    return total_size


def _stash_visual_auto_audit(console: Console, base_dir: Path, paths: PaperPaths) -> None:
    """删除论文目录前，将视觉审计缓存移到 library/audits-stash 保留

    缓存目录 paper_dir/.visual-auto-audit/ 按 source_pdf_sha256 键控，重摄入同一 PDF
    时移回原位即可复用审计结果。仅处理真实目录（排除 symlink/reparse point）。
    """
    audit_dir = paths.paper_dir / ".visual-auto-audit"
    if isPathReparsePoint(audit_dir) or not audit_dir.is_dir():
        return

    stash_root = base_dir / "library" / "audits-stash"
    target = stash_root / paths.storage_id
    try:
        stash_root.mkdir(parents=True, exist_ok=True)
        if target.exists():
            suffix = 2
            while (stash_root / f"{paths.storage_id}-{suffix}").exists():
                suffix += 1
            target = stash_root / f"{paths.storage_id}-{suffix}"
        shutil.move(str(audit_dir), str(target))
    except Exception as e:
        console.print(f"[yellow]⚠️  视觉审计缓存暂存失败，将继续删除论文目录: {e}[/yellow]")
        return

    console.print(f"[green]✅ 视觉审计缓存已保留: {target}[/green]")
    console.print(
        f"   重摄入同一 PDF 前，把该目录移回"
        f" `library/papers/{paths.storage_id}/.visual-auto-audit` 即可复用审计结果"
    )


def _check_pdf_orphaned(base_dir: Path, pdf_sha256: str) -> bool:
    """检查 PDF 是否被其他论文引用

    遍历所有 manifest.json，检查是否有其他论文使用相同的 PDF SHA256
    """
    papers_dir = base_dir / "library" / "papers"
    if not papers_dir.exists():
        return True

    for paper_dir in papers_dir.iterdir():
        if not paper_dir.is_dir():
            continue

        manifest_path = paper_dir / "manifest.json"
        if not manifest_path.exists():
            continue

        try:
            manifest = load_manifest(manifest_path)
            if manifest.source_pdf and manifest.source_pdf.sha256 == pdf_sha256:
                return False  # 仍被引用
        except Exception:
            continue

    return True  # 孤立
