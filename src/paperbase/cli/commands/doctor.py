"""
PaperBase Doctor - Environment Diagnostics Tool

Checks system dependencies, configuration, and library health.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import List, Tuple

import click

from paperbase.adapters.graphify_adapter import (
    graph_manifest_path_issues,
    graph_source_files,
    graph_source_storage_ids,
    has_graph_source_path_prefix,
    read_graph_data,
)
from paperbase.adapters.graphify_runtime import GraphifyUnavailable, resolveGraphifyRuntime
from paperbase.core.search_engine import SearchEngine
from paperbase.schemas.manifest import PaperState
from paperbase.utils.markdown import find_local_absolute_image_paths


def check_python_version() -> Tuple[bool, str]:
    """Check Python version >= 3.11"""
    version = sys.version_info
    if version >= (3, 11):
        return True, f"Python {version.major}.{version.minor}.{version.micro}"
    else:
        return False, f"Python {version.major}.{version.minor}.{version.micro} (3.11+ required)"


def check_uv() -> Tuple[bool, str]:
    """Check if uv is available"""
    if shutil.which("uv"):
        try:
            result = subprocess.run(["uv", "--version"], capture_output=True, text=True, timeout=5)
            if result.returncode != 0:
                return False, f"uv command failed: {result.stderr.strip()}"
            version = result.stdout.strip().replace("uv ", "")
            return True, f"uv {version}"
        except Exception:
            return False, "uv found but version check failed"
    return False, "uv not found"


def check_graphify(graphify_options: dict | None = None) -> Tuple[bool, str]:
    """Check if graphify is available"""
    try:
        runtime = resolveGraphifyRuntime(**(graphify_options or {}))
        return True, f"graphify {runtime.version} ({runtime.source}; {runtime.python})"
    except GraphifyUnavailable as exc:
        return False, str(exc)


def check_sqlite_version() -> Tuple[bool, str]:
    """Check SQLite version for FTS5 support"""
    try:
        import sqlite3

        version = sqlite3.sqlite_version
        major, minor, patch = map(int, version.split("."))

        if (major, minor) >= (3, 41):
            return True, f"SQLite {version} (FTS5 supported)"
        else:
            return False, f"SQLite {version} (3.41+ required for FTS5)"
    except Exception as e:
        return False, f"SQLite check failed: {e}"


def check_library(base_dir: Path) -> Tuple[bool, str]:
    """Check if PaperBase library exists"""
    # 优先使用 Registry 统计论文数量
    registry_path = base_dir / "registry" / "papers.db"
    if registry_path.exists():
        try:
            from paperbase.core.registry import PaperRegistry

            with PaperRegistry(registry_path) as registry:
                paper_count = len(registry.list_papers())
            return True, f"Library found ({paper_count} papers)"
        except Exception:
            pass  # fallback to directory scanning

    # Fallback: 统计 Canonical Markdown 文件
    library_path = base_dir / "library"
    if library_path.exists():
        papers_dir = library_path / "papers"
        if papers_dir.exists():
            paper_count = len(list(papers_dir.glob("p_*.md")))
            return True, f"Library found ({paper_count} papers, no registry)"
        else:
            return False, "Library exists but papers/ directory missing"
    return False, "Library not found (run from PaperBase root or set PAPERBASE_LIBRARY)"


def check_registry(base_dir: Path) -> Tuple[bool, str]:
    """Check registry database"""
    registry_path = base_dir / "registry" / "papers.db"
    if registry_path.exists():
        size = registry_path.stat().st_size / 1024  # KB
        return True, f"Registry database found ({size:.1f} KB)"
    return False, "Registry database not found (will auto-create on first use)"


def check_library_consistency(base_dir: Path) -> Tuple[bool, str]:
    """Check that Registry records, manifests, and Canonical Markdown agree."""
    papers_dir = base_dir / "library" / "papers"
    registry_path = base_dir / "registry" / "papers.db"
    if not papers_dir.exists() or not registry_path.exists():
        return True, "Consistency check skipped (library or registry unavailable)"

    canonical_ids = {path.stem for path in papers_dir.glob("p_*.md")}
    missing_manifests = [
        sid for sid in canonical_ids if not (papers_dir / sid / "manifest.json").is_file()
    ]
    try:
        from paperbase.core.manifest import load_manifest
        from paperbase.core.registry import PaperRegistry

        with PaperRegistry(registry_path) as registry:
            rows = registry.list_papers()
    except Exception as e:
        return False, f"Consistency check failed: {e}"

    registry_ids = {paper["storage_id"] for paper in rows}
    sid_counts = Counter(paper["storage_id"] for paper in rows)
    duplicate_storage_ids = [sid for sid, count in sid_counts.items() if count > 1]
    zotero_key_counts = Counter(
        paper["zotero_item_key"] for paper in rows if paper.get("zotero_item_key")
    )
    duplicate_zotero_keys = [key for key, count in zotero_key_counts.items() if count > 1]

    zotero_key_mismatches = 0
    for paper in rows:
        manifest_path = papers_dir / paper["storage_id"] / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = load_manifest(manifest_path)
        except Exception:
            continue
        if manifest.zotero_item_key != paper.get("zotero_item_key"):
            zotero_key_mismatches += 1

    canonical_not_registered = canonical_ids - registry_ids
    registry_missing_canonical = registry_ids - canonical_ids

    issues: list[str] = []
    if canonical_not_registered or registry_missing_canonical:
        issues.append(
            f"Canonical not registered: {len(canonical_not_registered)}; "
            f"Registry missing canonical: {len(registry_missing_canonical)}"
        )
    if missing_manifests:
        issues.append(f"Missing manifest: {len(missing_manifests)}")
    if duplicate_storage_ids:
        issues.append(f"Duplicate storage_id: {len(duplicate_storage_ids)}")
    if duplicate_zotero_keys:
        issues.append(f"Duplicate zotero_item_key: {len(duplicate_zotero_keys)}")
    if zotero_key_mismatches:
        issues.append(f"Zotero key mismatch: {zotero_key_mismatches}")

    if issues:
        return False, "; ".join(issues)

    return True, "Registry and Canonical Markdown are consistent (manifests and storage IDs verified)"


def check_fts_index_coverage(base_dir: Path) -> Tuple[bool, str]:
    """Verify that index/fts.db covers every paper that has chunks.jsonl."""
    papers_dir = base_dir / "library" / "papers"
    if not papers_dir.is_dir():
        return True, "FTS index check skipped (library unavailable)"

    chunk_files = list(papers_dir.glob("*/chunks.jsonl"))
    if not chunk_files:
        return True, "FTS index check skipped (no chunks)"

    expected_paper_ids: set[str] = set()
    for chunks_file in chunk_files:
        try:
            with open(chunks_file, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    paper_id = record.get("paper_id")
                    if isinstance(paper_id, str) and paper_id:
                        expected_paper_ids.add(paper_id)
                    break
        except (OSError, json.JSONDecodeError) as exc:
            return False, f"Invalid chunks file ({chunks_file.parent.name}): {exc}"

    if not expected_paper_ids:
        return True, "FTS index check skipped (no chunks)"

    fts_path = base_dir / "index" / "fts.db"
    if not fts_path.is_file():
        return False, f"FTS index missing (expected {len(expected_paper_ids)} papers)"

    try:
        indexed_ids = SearchEngine.list_indexed_paper_ids(fts_path)
    except sqlite3.Error as exc:
        return False, f"FTS index unreadable: {exc}"

    missing = expected_paper_ids - indexed_ids
    if missing:
        return (
            False,
            f"FTS index missing {len(missing)}/{len(expected_paper_ids)} papers (run 'paperbase index')",
        )
    return True, f"FTS index covers {len(expected_paper_ids)}/{len(expected_paper_ids)} papers"


def check_graph_coverage(base_dir: Path) -> Tuple[bool, str]:
    """Check graph scan-root path hygiene and READY paper coverage in graph.json."""
    graph_dir = base_dir / "graph"
    graph_json = graph_dir / "graph.json"
    registry_path = base_dir / "registry" / "papers.db"
    if not graph_json.is_file() or not registry_path.is_file():
        return True, "Graph coverage check skipped (graph or registry unavailable)"

    issues: list[str] = []
    try:
        prefixed_keys, duplicate_stems = graph_manifest_path_issues(graph_dir / "manifest.json")
        if prefixed_keys:
            issues.append(
                f"graph manifest prefixed keys: {len(prefixed_keys)} "
                f"(duplicate stems: {len(duplicate_stems)})"
            )
    except (OSError, ValueError) as exc:
        return False, f"Graph manifest check failed: {exc}"

    try:
        graph_data = read_graph_data(graph_json)
    except (OSError, ValueError) as exc:
        return False, f"Graph coverage check failed: {exc}"

    prefixed_sources = [
        source for source in graph_source_files(graph_data) if has_graph_source_path_prefix(source)
    ]
    if prefixed_sources:
        issues.append(f"graph source_file prefixed entries: {len(prefixed_sources)}")

    covered_sids = graph_source_storage_ids(graph_data)
    try:
        from paperbase.core.registry import PaperRegistry

        with PaperRegistry(registry_path) as registry:
            ready_papers = registry.list_papers(state=PaperState.READY)
    except Exception as exc:
        return False, f"Graph coverage check failed: {exc}"

    uncovered_ready = [
        paper["storage_id"] for paper in ready_papers if paper["storage_id"] not in covered_sids
    ]
    if uncovered_ready:
        issues.append(
            f"READY papers missing in graph.json: {len(uncovered_ready)}/{len(ready_papers)}"
        )

    if issues:
        return False, "; ".join(issues)
    return True, f"Graph paths clean; {len(ready_papers)} READY papers covered"


def check_canonical_asset_paths(base_dir: Path) -> Tuple[bool, str]:
    """Reject machine-local absolute image paths in Canonical Markdown."""
    papers_dir = base_dir / "library" / "papers"
    if not papers_dir.is_dir():
        return True, "Canonical asset path check skipped (library unavailable)"

    violations: list[str] = []
    for paper_path in papers_dir.glob("p_*.md"):
        try:
            content = paper_path.read_text(encoding="utf-8")
        except OSError as e:
            return False, f"Canonical asset path check failed: {e}"

        if find_local_absolute_image_paths(content):
            violations.append(paper_path.name)

    if violations:
        return (
            False,
            f"Canonical Markdown contains local absolute asset paths: {len(violations)} files",
        )
    return True, "Canonical Markdown asset paths are portable"


def check_graph(base_dir: Path) -> Tuple[bool, str]:
    """Check knowledge graph"""
    graph_path = base_dir / "graph"
    if not graph_path.is_dir():
        return False, "Knowledge graph not found (run 'graph update' to create)"

    graph_json = graph_path / "graph.json"
    if not graph_json.is_file():
        return False, "Knowledge graph missing graph.json (run 'graph update' to create)"

    try:
        graph_data = json.loads(graph_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        return False, f"Knowledge graph graph.json is invalid: {e}"

    edges = (
        graph_data.get("links", graph_data.get("edges")) if isinstance(graph_data, dict) else None
    )
    if (
        not isinstance(graph_data, dict)
        or not isinstance(graph_data.get("nodes"), list)
        or not isinstance(edges, list)
    ):
        return False, "Knowledge graph graph.json has invalid node-link structure"

    return True, "Knowledge graph found (graph.json)"


def check_paper_fetch() -> Tuple[bool, str]:
    """Check if paper-fetch CLI is available"""
    if shutil.which("paper-fetch"):
        try:
            result = subprocess.run(
                ["paper-fetch", "--version"], capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                version = result.stdout.strip()
                return True, f"paper-fetch {version}"
            else:
                return True, "paper-fetch (version unknown)"
        except Exception:
            return True, "paper-fetch (version check failed)"
    return (
        False,
        "not installed (optional); install with: uv tool install git+https://github.com/Dictation354/paper-fetch-skill.git",
    )


def check_llm_config(base_dir: Path | None = None) -> Tuple[bool, str]:
    """Check LLM configuration"""
    try:
        from paperbase.config.loader import load_config

        config_path = base_dir / "config" / "paperbase.yaml" if base_dir else None
        config = load_config(config_path)

        if not config.llm.is_enabled():
            return True, "disabled (optional)"

        # LLM 已启用，检查必需字段
        model = config.llm.model
        base_url = config.llm.base_url

        if not model or not base_url:
            missing = []
            if not base_url:
                missing.append("base_url")
            if not model:
                missing.append("model")
            return False, f"enabled but missing: {', '.join(missing)}"

        return True, f"enabled ({model})"

    except Exception as e:
        return False, f"check failed: {e}"


def checkVisualPdfConfig(base_dir: Path) -> Tuple[bool, str]:  # noqa: N802
    """Check only local visual-PDF prerequisites; never contact a model host."""
    try:
        from paperbase.config.loader import load_config

        config = load_config(base_dir / "config" / "paperbase.yaml")
    except Exception as exc:
        return False, f"Visual PDF configuration is invalid: {exc}"

    visual_config = config.conversion.pdf.visual
    if visual_config.mode == "off":
        return True, "Visual PDF conversion is disabled (mode=off)"
    if not visual_config.model.strip():
        return False, (f"Visual PDF mode={visual_config.mode} requires a non-empty model")
    try:
        import pymupdf  # noqa: F401
    except Exception as exc:
        return False, f"Visual PDF requires PyMuPDF: {exc}"

    return True, (
        f"Visual PDF mode={visual_config.mode}, model={visual_config.model}, "
        f"chunk_pages={visual_config.chunk_pages}, retry={visual_config.retry}; "
        "model validity, visual inputs, and native subagent capability are "
        "validated by the Agent Host when it runs a task; doctor does not call "
        "vendor APIs or a local LLM"
    )


def checkVisualRuns(base_dir: Path) -> Tuple[bool, str]:  # noqa: N802
    """Safely summarize visual runs without recovering, modifying, or deleting them."""
    from paperbase.core.visual_repair_run import isPathReparsePoint, loadVisualRun

    papers_dir = base_dir / "library" / "papers"
    if not papers_dir.exists():
        return True, "Visual PDF runs: none (library unavailable)"
    if isPathReparsePoint(papers_dir) or not papers_dir.is_dir():
        return False, "Visual PDF runs root is unsafe or unavailable"

    counts = {state: 0 for state in ("prepared", "running", "failed", "ready_to_adopt")}
    try:
        with os.scandir(papers_dir) as paper_entries:
            for paper_entry in paper_entries:
                if not paper_entry.name.startswith("p_"):
                    continue
                paper_dir = Path(paper_entry.path)
                if isPathReparsePoint(paper_dir):
                    return False, f"Visual PDF paper directory is unsafe: {paper_entry.name}"
                if not paper_entry.is_dir(follow_symlinks=False):
                    continue

                runs_root = paper_dir / ".visual-runs"
                if not runs_root.exists() and not isPathReparsePoint(runs_root):
                    continue
                if isPathReparsePoint(runs_root) or not runs_root.is_dir():
                    return False, f"Visual PDF runs root is unsafe: {paper_entry.name}"

                with os.scandir(runs_root) as run_entries:
                    for run_entry in run_entries:
                        if run_entry.name == ".operations.lock":
                            continue
                        run_dir = Path(run_entry.path)
                        if isPathReparsePoint(run_dir):
                            return (
                                False,
                                f"Visual PDF run is unsafe: {paper_entry.name}/{run_entry.name}",
                            )
                        if not run_entry.is_dir(follow_symlinks=False):
                            return (
                                False,
                                f"Visual PDF run is invalid: {paper_entry.name}/{run_entry.name}",
                            )
                        try:
                            run = loadVisualRun(run_dir)
                        except (FileNotFoundError, OSError, ValueError) as exc:
                            return False, (
                                f"Visual PDF run is invalid: {paper_entry.name}/"
                                f"{run_entry.name}: {exc}"
                            )
                        counts[run.state] += 1
    except OSError as exc:
        return False, f"Visual PDF run scan failed: {exc}"

    summary = ", ".join(f"{state}={counts[state]}" for state in counts)
    if counts["prepared"] or counts["running"] or counts["failed"]:
        return False, f"Visual PDF runs need attention: {summary}"
    return True, f"Visual PDF runs: {summary}"


def main(base_dir: Path | None = None, graphify_options: dict | None = None):
    base_dir = base_dir or Path.cwd()
    print("🔍 PaperBase Doctor - Environment Diagnostics\n")
    print("=" * 60)

    checks: List[Tuple[str, Tuple[bool, str]]] = [
        ("Python Version", check_python_version()),
        ("uv Package Manager", check_uv()),
        ("graphify (optional)", check_graphify(graphify_options)),
        ("paper-fetch (optional)", check_paper_fetch()),
        ("SQLite Version", check_sqlite_version()),
        ("LLM Configuration", check_llm_config(base_dir)),
        ("Visual PDF Configuration", checkVisualPdfConfig(base_dir)),
        ("Visual PDF Runs", checkVisualRuns(base_dir)),
        ("PaperBase Library", check_library(base_dir)),
        ("Registry Database", check_registry(base_dir)),
        ("Library Consistency", check_library_consistency(base_dir)),
        ("FTS Index Coverage", check_fts_index_coverage(base_dir)),
        ("Canonical Asset Paths", check_canonical_asset_paths(base_dir)),
        ("Knowledge Graph", check_graph(base_dir)),
        ("Graph Coverage & Paths", check_graph_coverage(base_dir)),
    ]

    all_pass = True
    optional_fail = []

    for name, (passed, message) in checks:
        status = "✅" if passed else ("⚠️" if "optional" in name.lower() else "❌")
        print(f"{status} {name:25} {message}")

        if not passed:
            if "optional" in name.lower():
                optional_fail.append((name, message))
            else:
                all_pass = False

    print("=" * 60)

    if all_pass:
        print("\n✅ All required checks passed!")
        if optional_fail:
            print("\n⚠️  Optional components not installed:")
            for name, msg in optional_fail:
                print(f"   - {name}: {msg}")
            print("\n   Install with: uv tool install graphify")
    else:
        print("\n❌ Some checks failed. Please fix the issues above.")
        print("\nCommon solutions:")
        print("  - Python 3.11+: Download from https://www.python.org/downloads/")
        print("  - uv: Install with 'curl -LsSf https://astral.sh/uv/install.sh | sh'")
        print("  - Library not found: Run from PaperBase repository root")
        print("  - SQLite < 3.41: Upgrade Python or install system SQLite")
        sys.exit(1)

    print("\nDocumentation: https://github.com/Chi-hong22/PaperBase")
    print("Issues: https://github.com/Chi-hong22/PaperBase/issues")


@click.command()
@click.pass_context
def doctor(ctx):
    """Run environment diagnostics"""
    main(ctx.obj["base_dir"], ctx.obj.get("graphify_options"))


if __name__ == "__main__":
    main()
