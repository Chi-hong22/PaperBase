"""Persist an adopted Canonical paper and its derived records."""

from pathlib import Path

from paperbase.core.chunker import generate_chunks, write_chunks_jsonl
from paperbase.core.manifest import create_manifest, load_manifest, save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import (
    CanonicalMD,
    ManifestSchema,
    PaperState,
    PipelineInfo,
    SourceArtifact,
    SourcePDF,
)
from paperbase.utils.hash import normalize_lf, sha256_text_lf


def persist_canonical_paper(
    *,
    base_dir: Path,
    paths: PaperPaths,
    paper_id: str,
    storage_id: str,
    canonical_md: str,
    title: str,
    authors: list[str],
    year: int | None,
    doi: str | None,
    converter: str,
    converter_version: str,
    normalizer_version: str = "1.0.0",
    source_pdf: SourcePDF | None = None,
    source_artifacts: list[SourceArtifact] | None = None,
    state: PaperState = PaperState.NORMALIZED,
    zotero_item_key: str | None = None,
) -> ManifestSchema:
    paths.create_directories()
    if zotero_item_key is None and paths.manifest_json.exists():
        zotero_item_key = load_manifest(paths.manifest_json).zotero_item_key
    normalized_md = normalize_lf(canonical_md)
    paths.paper_md.write_text(normalized_md, encoding="utf-8", newline="\n")
    canonical_sha256 = sha256_text_lf(normalized_md)

    chunks = generate_chunks(normalized_md, paper_id)
    if chunks:
        write_chunks_jsonl(chunks, paths.chunks_jsonl)

    manifest = create_manifest(paper_id, storage_id)
    manifest.state = state
    manifest.zotero_item_key = zotero_item_key
    manifest.source_pdf = source_pdf
    manifest.canonical_md = CanonicalMD(
        path=f"../{storage_id}.md",
        sha256=canonical_sha256,
        schema_version="1.0",
    )
    manifest.pipeline = PipelineInfo(
        converter=converter,
        converter_version=converter_version,
        normalizer_version=normalizer_version,
    )
    if source_artifacts:
        manifest.source_artifacts.extend(source_artifacts)
    save_manifest(manifest, paths.manifest_json)

    registry_path = base_dir / "registry" / "papers.db"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id=paper_id,
            storage_id=storage_id,
            state=state,
            title=title,
            authors=authors,
            year=year,
            doi=doi,
            zotero_item_key=zotero_item_key,
        )

    return manifest
