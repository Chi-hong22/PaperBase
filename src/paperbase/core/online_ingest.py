"""Persist online-fetched papers into the PaperBase library layout."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from paperbase.adapters.paper_fetch_adapter import FetchedPaper
from paperbase.core.adoption import persist_canonical_paper
from paperbase.core.identity import generate_storage_id, normalize_paper_id
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import ManifestSchema, SourceArtifact
from paperbase.schemas.paper import PaperMetadata
from paperbase.utils.hash import normalize_lf, sha256_file, sha256_string, sha256_text_lf
from paperbase.utils.markdown import find_local_absolute_image_paths, generate_canonical_markdown
from paperbase.utils.timestamp import now_iso8601


class PaperAlreadyExistsError(ValueError):
    pass


@dataclass(frozen=True)
class OnlineIngestResult:
    paper_id: str
    storage_id: str
    manifest: ManifestSchema


def _paper_id_for_fetched(fetched: FetchedPaper) -> str:
    if fetched.doi:
        return normalize_paper_id(fetched.doi)

    query_paper_id = normalize_paper_id(fetched.query)
    if not query_paper_id.startswith("fallback:"):
        return query_paper_id

    # Use full SHA256 hash to prevent collisions
    return normalize_paper_id(f"fallback:{sha256_string(fetched.title)}")


def _write_references(path: Path, fetched: FetchedPaper) -> None:
    with path.open("w", encoding="utf-8") as f:
        for reference in fetched.references:
            f.write(json.dumps(reference.__dict__, ensure_ascii=False) + "\n")


def _copy_assets(
    paths: PaperPaths,
    fetched: FetchedPaper,
    acquired_at: str,
) -> list[SourceArtifact]:
    """Copy assets with unified timestamp."""
    artifacts: list[SourceArtifact] = []
    for index, asset in enumerate(fetched.assets, start=1):
        if asset.source_path is None or not asset.source_path.exists():
            continue
        # Sanitize asset.kind to prevent directory traversal
        safe_kind = asset.kind.replace("/", "_").replace("\\", "_").replace("..", "_")
        suffix = asset.source_path.suffix or ".bin"
        target = paths.assets_dir / f"{safe_kind}-{index:03d}{suffix}"
        shutil.copy2(asset.source_path, target)

        # Verify write completed successfully by checking file size
        if target.exists() and target.stat().st_size != asset.source_path.stat().st_size:
            raise IOError(f"Asset copy incomplete: {target} size mismatch")

        relative_path = f"./assets/{target.name}"
        artifacts.append(
            SourceArtifact(
                path=relative_path,
                kind=asset.kind,
                provider=fetched.provider,
                original_url=asset.original_url,
                acquired_at=acquired_at,
                sha256=sha256_file(target),
            )
        )

    return artifacts


def _rewrite_asset_paths(markdown: str, path_replacements: dict[str, str]) -> str:
    for source_path in sorted(path_replacements, key=len, reverse=True):
        markdown = markdown.replace(source_path, path_replacements[source_path])
    return markdown


def _plan_asset_path_replacements(fetched: FetchedPaper) -> dict[str, str]:
    path_replacements: dict[str, str] = {}
    for index, asset in enumerate(fetched.assets, start=1):
        if asset.source_path is None:
            continue

        safe_kind = asset.kind.replace("/", "_").replace("\\", "_").replace("..", "_")
        suffix = asset.source_path.suffix or ".bin"
        replacement = (
            f"./assets/{safe_kind}-{index:03d}{suffix}"
            if asset.source_path.exists()
            else asset.original_url
        )
        if not replacement:
            continue

        source_references = {str(asset.source_path), asset.source_path.as_posix()}
        if asset.source_path.is_absolute():
            source_references.add(asset.source_path.as_uri())
        for source_reference in source_references:
            path_replacements[source_reference] = replacement

    return path_replacements


def ingest_fetched_paper(base_dir: Path, fetched: FetchedPaper) -> OnlineIngestResult:
    paper_id = _paper_id_for_fetched(fetched)

    # 查重检查
    registry_path = base_dir / "registry" / "papers.db"
    if registry_path.exists():
        with PaperRegistry(registry_path) as registry:
            existing = registry.get_paper(paper_id)
            if existing:
                raise PaperAlreadyExistsError(
                    f"论文已存在: {paper_id}\n"
                    f"标题: {existing.get('title', 'N/A')}\n"
                    "提示：论文已在知识库中，无需重复摄入"
                )

            if fetched.doi:
                existing = registry.find_by_doi(fetched.doi)
                if existing and existing["paper_id"] != paper_id:
                    raise PaperAlreadyExistsError(
                        f"论文已存在（DOI 重复）: {existing['paper_id']}\n"
                        f"DOI: {fetched.doi}\n"
                        f"标题: {existing.get('title', 'N/A')}"
                    )

    storage_id = generate_storage_id(paper_id)
    paths = PaperPaths(storage_id=storage_id, base_dir=base_dir)

    # Use unified timestamp for all operations
    now = now_iso8601()

    path_replacements = _plan_asset_path_replacements(fetched)
    canonical_body = normalize_lf(_rewrite_asset_paths(fetched.markdown, path_replacements))
    unresolved_asset_paths = find_local_absolute_image_paths(canonical_body)
    if unresolved_asset_paths:
        raise ValueError(
            "在线论文包含无法解析的本机资产路径: "
            f"{unresolved_asset_paths[0]}"
        )

    paths.create_directories()
    asset_artifacts = _copy_assets(paths, fetched, now)
    _write_references(paths.references_jsonl, fetched)

    # Step 1: Generate preliminary canonical markdown without hash in metadata
    preliminary_metadata_dict = {
        "schema_version": "1.0",
        "paper_id": paper_id,
        "storage_id": storage_id,
        "title": fetched.title,
        "authors": [{"name": name} for name in fetched.authors],
        "year": fetched.year,
        "abstract": fetched.abstract or "No abstract available",
        "source": {
            "discovery": "search",
            "fulltext_provider": fetched.provider,
            "original_url": fetched.original_url,
        },
        "provenance": {
            "ingested_at": now,
            "converter": {"name": "paper-fetch-skill", "version": "3.0.1"},
            "normalizer": {"name": "paperbase-online-ingest", "version": "1.0.0"},
            # canonical_content_sha256 will be added after computing hash
        },
        "references": {
            "path": "./references.jsonl",
            "count": len(fetched.references),
        },
        "quality": {
            "fulltext": fetched.has_fulltext,
            "metadata_complete": bool(fetched.title and fetched.authors),
            "references_parsed": bool(fetched.references),
            "needs_review": not fetched.has_fulltext,
        },
    }

    preliminary_canonical_md = generate_canonical_markdown(
        preliminary_metadata_dict,
        canonical_body,
    )

    # Step 2: Compute hash of the preliminary canonical markdown
    canonical_sha256 = sha256_text_lf(preliminary_canonical_md)

    # Step 3: Create final metadata with the computed hash
    preliminary_metadata_dict["provenance"]["canonical_content_sha256"] = canonical_sha256

    # Step 4: Generate final canonical markdown and validate with PaperMetadata
    metadata = PaperMetadata(**preliminary_metadata_dict)
    canonical_md = generate_canonical_markdown(
        metadata.model_dump(mode="json", exclude_none=True),
        canonical_body,
    )
    persisted = persist_canonical_paper(
        base_dir=base_dir,
        paths=paths,
        paper_id=paper_id,
        storage_id=storage_id,
        canonical_md=canonical_md,
        title=fetched.title,
        authors=fetched.authors,
        year=fetched.year,
        doi=fetched.doi,
        converter="paper-fetch-skill",
        converter_version="3.0.1",
        source_artifacts=asset_artifacts,
    )

    return OnlineIngestResult(
        paper_id=paper_id,
        storage_id=storage_id,
        manifest=persisted.manifest,
    )
