"""Paper Registry 实现

使用 SQLite 存储论文索引和状态
"""

import json
import logging
import sqlite3
from pathlib import Path

from paperbase.schemas.manifest import PaperState
from paperbase.utils.timestamp import now_iso8601

logger = logging.getLogger(__name__)


class PaperRegistry:
    """论文索引 Registry"""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, timeout=10.0)
        self.conn.execute("PRAGMA journal_mode=WAL")  # 启用 WAL 模式提升并发性能
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def __enter__(self):
        """上下文管理器入口"""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器退出"""
        self.close()
        return False

    def _init_schema(self):
        """初始化数据库 schema"""
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS papers (
                paper_id TEXT PRIMARY KEY,
                storage_id TEXT NOT NULL,
                state TEXT NOT NULL,
                title TEXT,
                authors TEXT,  -- JSON array
                year INTEGER,
                doi TEXT,
                zotero_item_key TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        existing_columns = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(papers)").fetchall()
        }
        if "zotero_item_key" not in existing_columns:
            self.conn.execute("ALTER TABLE papers ADD COLUMN zotero_item_key TEXT")
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_papers_state ON papers(state)
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year)
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi)
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_papers_zotero_item_key ON papers(zotero_item_key)
        """)
        self.conn.commit()

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        result = dict(row)
        # 处理 authors 字段：可能是 JSON 数组或普通字符串（向后兼容）
        if result["authors"]:
            try:
                result["authors"] = json.loads(result["authors"])
            except (json.JSONDecodeError, TypeError):
                logger.debug(
                    "Authors field is not JSON for paper %s, keeping as-is",
                    result.get("paper_id"),
                )
        return result

    def register_paper(
        self,
        paper_id: str,
        storage_id: str,
        state: PaperState,
        title: str | None = None,
        authors: list[str] | None = None,
        year: int | None = None,
        doi: str | None = None,
        zotero_item_key: str | None = None,
    ):
        """注册或更新论文"""
        authors_json = json.dumps(authors or [])
        now = now_iso8601()

        self.conn.execute("""
            INSERT INTO papers (
                paper_id, storage_id, state, title, authors, year, doi, zotero_item_key, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(paper_id) DO UPDATE SET
                storage_id = excluded.storage_id,
                state = excluded.state,
                title = excluded.title,
                authors = excluded.authors,
                year = excluded.year,
                doi = excluded.doi,
                zotero_item_key = COALESCE(excluded.zotero_item_key, papers.zotero_item_key),
                updated_at = excluded.updated_at
        """, (paper_id, storage_id, state.value, title, authors_json, year, doi, zotero_item_key, now))
        self.conn.commit()

    def get_paper(self, paper_id: str) -> dict | None:
        """查询单篇论文"""
        cursor = self.conn.execute(
            "SELECT * FROM papers WHERE paper_id = ?",
            (paper_id,)
        )
        row = cursor.fetchone()
        return self._row_to_dict(row) if row else None

    def update_state(self, paper_id: str, state: PaperState):
        """更新论文状态"""
        now = now_iso8601()
        self.conn.execute(
            "UPDATE papers SET state = ?, updated_at = ? WHERE paper_id = ?",
            (state.value, now, paper_id)
        )
        self.conn.commit()

    def update_zotero_item_key(self, paper_id: str, zotero_item_key: str | None):
        """更新论文的 Zotero item key"""
        now = now_iso8601()
        self.conn.execute(
            "UPDATE papers SET zotero_item_key = ?, updated_at = ? WHERE paper_id = ?",
            (zotero_item_key, now, paper_id),
        )
        self.conn.commit()

    def list_papers(self, state: PaperState | None = None) -> list[dict]:
        """列出论文"""
        if state:
            cursor = self.conn.execute(
                "SELECT * FROM papers WHERE state = ? ORDER BY updated_at DESC",
                (state.value,)
            )
        else:
            cursor = self.conn.execute(
                "SELECT * FROM papers ORDER BY updated_at DESC"
            )

        return [self._row_to_dict(row) for row in cursor.fetchall()]

    def delete_paper(self, paper_id: str):
        """删除论文记录"""
        self.conn.execute(
            "DELETE FROM papers WHERE paper_id = ?",
            (paper_id,)
        )
        self.conn.commit()

    def find_by_doi(self, doi: str) -> dict | None:
        """通过 DOI 查找论文"""
        cursor = self.conn.execute(
            "SELECT * FROM papers WHERE doi = ?",
            (doi,)
        )
        row = cursor.fetchone()
        return self._row_to_dict(row) if row else None

    def find_by_title(self, title: str) -> dict | None:
        """通过标题精确匹配查找论文"""
        cursor = self.conn.execute(
            "SELECT * FROM papers WHERE title = ?",
            (title,)
        )
        row = cursor.fetchone()
        return self._row_to_dict(row) if row else None

    def find_by_storage_id(self, storage_id: str) -> dict | None:
        """通过 Storage ID 查找论文"""
        cursor = self.conn.execute(
            "SELECT * FROM papers WHERE storage_id = ?",
            (storage_id,)
        )
        row = cursor.fetchone()
        return self._row_to_dict(row) if row else None

    def find_by_zotero_key(self, zotero_item_key: str) -> dict | None:
        """通过 Zotero item key 查找论文"""
        cursor = self.conn.execute(
            "SELECT * FROM papers WHERE zotero_item_key = ?",
            (zotero_item_key,),
        )
        row = cursor.fetchone()
        return self._row_to_dict(row) if row else None

    def close(self):
        """关闭连接"""
        self.conn.close()
