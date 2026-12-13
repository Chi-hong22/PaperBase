import pytest
import json
from pathlib import Path
from paperbase.core.manifest import load_manifest, save_manifest, create_manifest
from paperbase.schemas.manifest import PaperState


def test_create_manifest():
    """测试创建 manifest"""
    manifest = create_manifest(
        paper_id="doi:10.1234/test",
        storage_id="p_abc123"
    )
    assert manifest.paper_id == "doi:10.1234/test"
    assert manifest.storage_id == "p_abc123"
    assert manifest.state == PaperState.NORMALIZED


def test_save_and_load_manifest(tmp_path):
    """测试保存和加载 manifest"""
    manifest = create_manifest(
        paper_id="doi:10.1234/test",
        storage_id="p_abc123"
    )

    manifest_path = tmp_path / "manifest.json"
    save_manifest(manifest, manifest_path)

    assert manifest_path.exists()

    loaded = load_manifest(manifest_path)
    assert loaded.paper_id == manifest.paper_id
    assert loaded.state == manifest.state


def test_manifest_json_format(tmp_path):
    """测试 manifest JSON 格式"""
    manifest = create_manifest(
        paper_id="doi:10.1234/test",
        storage_id="p_abc123"
    )
    manifest.state = PaperState.READY

    manifest_path = tmp_path / "manifest.json"
    save_manifest(manifest, manifest_path)

    with open(manifest_path, encoding="utf-8") as f:
        data = json.load(f)

    assert data["paper_id"] == "doi:10.1234/test"
    assert data["state"] == "ready"


def test_manifest_zotero_item_key_backward_compatible_and_roundtrips(tmp_path):
    """旧 manifest 缺省 zotero_item_key 仍可加载；显式写入后可完整读回。"""
    legacy_path = tmp_path / "legacy-manifest.json"
    legacy_path.write_text(
        json.dumps(
            {
                "paper_id": "doi:10.1234/legacy",
                "storage_id": "p_legacy01",
                "state": "normalized",
            }
        ),
        encoding="utf-8",
    )
    legacy_manifest = load_manifest(legacy_path)
    assert legacy_manifest.zotero_item_key is None

    manifest = create_manifest(paper_id="doi:10.1234/zotero", storage_id="p_zotero01")
    manifest.zotero_item_key = "ZOTKEY01"
    zotero_path = tmp_path / "zotero-manifest.json"
    save_manifest(manifest, zotero_path)

    loaded = load_manifest(zotero_path)
    assert loaded.zotero_item_key == "ZOTKEY01"
