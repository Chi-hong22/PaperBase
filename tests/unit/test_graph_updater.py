from pathlib import Path

from paperbase.core.graph_updater import detect_changed_papers, should_update_graph
from paperbase.core.manifest import create_manifest, save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.schemas.manifest import CanonicalMD, GraphInfo, PaperState
from paperbase.utils.hash import sha256_text_lf


def test_crlf_disk_markdown_does_not_trigger_false_graph_update(tmp_path: Path):
    papers_dir = tmp_path / "library" / "papers"
    storage_id = "p_crlf00000001"
    paths = PaperPaths(storage_id=storage_id, base_dir=tmp_path)
    paths.create_directories()

    lf_text = "---\ntitle: CRLF Test\n---\n\n# Body\n\nLine two.\n"
    lf_hash = sha256_text_lf(lf_text)
    paths.paper_md.write_bytes(lf_text.replace("\n", "\r\n").encode("utf-8"))

    manifest = create_manifest("doi:10.1234/crlf", storage_id)
    manifest.state = PaperState.READY
    manifest.canonical_md = CanonicalMD(path=f"../{storage_id}.md", sha256=lf_hash, schema_version="1.0")
    manifest.graph = GraphInfo(indexed=True, content_sha256_at_index=lf_hash)
    save_manifest(manifest, paths.manifest_json)

    assert should_update_graph(manifest, paper_md_path=paths.paper_md) is False
    assert detect_changed_papers(papers_dir) == []

    paths.paper_md.write_bytes((lf_text + "Edited line.\n").replace("\n", "\r\n").encode("utf-8"))
    assert should_update_graph(manifest, paper_md_path=paths.paper_md) is True
    changed = detect_changed_papers(papers_dir)
    assert len(changed) == 1
    assert changed[0]["storage_id"] == storage_id
