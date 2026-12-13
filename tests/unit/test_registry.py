import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import PaperState


@pytest.fixture
def registry(tmp_path):
    """创建临时 registry"""
    db_path = tmp_path / "test.db"
    reg = PaperRegistry(db_path)
    yield reg
    reg.close()


def test_registry_init(registry):
    """测试 registry 初始化"""
    assert registry.conn is not None


def test_register_paper(registry):
    """测试注册论文"""
    registry.register_paper(
        paper_id="doi:10.1234/test",
        storage_id="p_abc123",
        state=PaperState.NORMALIZED,
        title="Test Paper",
        authors=["John Smith"],
        year=2026
    )

    paper = registry.get_paper("doi:10.1234/test")
    assert paper is not None
    assert paper["paper_id"] == "doi:10.1234/test"
    assert paper["state"] == "normalized"
    assert paper["title"] == "Test Paper"


def test_get_paper_not_found(registry):
    """测试查询不存在的论文"""
    paper = registry.get_paper("doi:10.1234/notexist")
    assert paper is None


def test_update_state(registry):
    """测试更新状态"""
    registry.register_paper(
        paper_id="doi:10.1234/test",
        storage_id="p_abc123",
        state=PaperState.NORMALIZED,
        title="Test",
        authors=[],
        year=2026
    )

    registry.update_state("doi:10.1234/test", PaperState.READY)

    paper = registry.get_paper("doi:10.1234/test")
    assert paper["state"] == "ready"


def test_list_papers_by_state(registry):
    """测试按状态查询"""
    registry.register_paper(
        paper_id="doi:10.1234/test1",
        storage_id="p_abc123",
        state=PaperState.READY,
        title="Test1",
        authors=[],
        year=2026
    )
    registry.register_paper(
        paper_id="doi:10.1234/test2",
        storage_id="p_abc124",
        state=PaperState.NORMALIZED,
        title="Test2",
        authors=[],
        year=2026
    )

    ready_papers = registry.list_papers(state=PaperState.READY)
    assert len(ready_papers) == 1
    assert ready_papers[0]["paper_id"] == "doi:10.1234/test1"


def test_registry_upgrades_legacy_table_and_preserves_zotero_item_key(tmp_path):
    """旧库缺少 zotero_item_key 列时自动平滑升级，支持按 key 反查且默认不覆盖旧值。"""
    db_path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("""
            CREATE TABLE papers (
                paper_id TEXT PRIMARY KEY,
                storage_id TEXT NOT NULL,
                state TEXT NOT NULL,
                title TEXT,
                authors TEXT,
                year INTEGER,
                doi TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            "INSERT INTO papers (paper_id, storage_id, state, title, authors, year) VALUES (?, ?, ?, ?, ?, ?)",
            ("doi:10.1234/old", "p_old001", "normalized", "Legacy Paper", "[]", 2024),
        )
        conn.commit()

    with PaperRegistry(db_path) as reg:
        legacy = reg.get_paper("doi:10.1234/old")
        assert legacy is not None
        assert legacy["zotero_item_key"] is None

        reg.register_paper(
            paper_id="doi:10.1234/zot",
            storage_id="p_zot001",
            state=PaperState.NORMALIZED,
            title="Zotero Paper",
            authors=["Ada Lovelace"],
            year=2025,
            zotero_item_key="ZOT12345",
        )
        found = reg.find_by_zotero_key("ZOT12345")
        assert found is not None
        assert found["paper_id"] == "doi:10.1234/zot"

        reg.register_paper(
            paper_id="doi:10.1234/zot",
            storage_id="p_zot001",
            state=PaperState.READY,
            title="Zotero Paper Updated",
            authors=["Ada Lovelace"],
            year=2025,
        )
        preserved = reg.find_by_zotero_key("ZOT12345")
        assert preserved is not None
        assert preserved["title"] == "Zotero Paper Updated"
        assert preserved["state"] == "ready"

        reg.update_zotero_item_key("doi:10.1234/zot", "ZOT99999")
        assert reg.find_by_zotero_key("ZOT12345") is None
        assert reg.find_by_zotero_key("ZOT99999")["paper_id"] == "doi:10.1234/zot"
