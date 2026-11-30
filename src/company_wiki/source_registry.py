"""
source_registry.py — 来源注册表

管理所有原始来源的注册、去重、状态和元数据。
路径只作为 location，不作为身份；SHA-256 为来源身份。
"""

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from company_wiki.catalog_storage import LegacySQLiteDatabase

from .domain import SourceRecord, SourceKind


# ── Schema ──────────────────────────────

_SCHEMA_VERSION = 1

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    publisher TEXT DEFAULT '',
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    size INTEGER DEFAULT 0,
    url TEXT DEFAULT '',
    license TEXT DEFAULT '',
    quality_score REAL DEFAULT 0.0,
    status TEXT DEFAULT 'registered',  -- registered/processing/completed/quarantined
    entity_hints TEXT DEFAULT '[]',    -- JSON array
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_aliases (
    alias_path TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES sources(source_id)
);

CREATE INDEX IF NOT EXISTS idx_sources_status ON sources(status);
CREATE INDEX IF NOT EXISTS idx_sources_content_hash ON sources(content_hash);
CREATE INDEX IF NOT EXISTS idx_source_aliases_source_id ON source_aliases(source_id);
"""


class SourceRegistry:
    """
    来源注册表。

    使用 SQLite 管理所有来源的状态和元数据。
    来源身份 = SHA-256(content)；路径仅为 location。
    """

    def __init__(self, db_path: Path, *, read_only: bool = False):
        self.__database = LegacySQLiteDatabase(db_path, read_only=read_only)
        self.__database.initialize(_SCHEMA_SQL, version=_SCHEMA_VERSION, wal=True)

    def close(self):
        """关闭数据库连接"""
        self.__database.close()

    # ── 注册 ──────────────────────────────

    def register(
        self,
        path: Path,
        source_kind: SourceKind,
        publisher: str = "",
        published_at: Optional[datetime] = None,
        url: str = "",
        entity_hints: list[str] | None = None,
    ) -> SourceRecord:
        """
        注册一个来源。如果已存在（相同 content_hash），返回现有记录。

        Args:
            path: 文件路径
            source_kind: 来源类型
            publisher: 发布者
            published_at: 发布时间
            url: 来源 URL
            entity_hints: 关联实体提示

        Returns:
            SourceRecord
        """
        # 计算 content hash
        content_hash = self._hash_file(path)
        size = path.stat().st_size if path.exists() else 0

        with self.__database.write() as connection:
            row = connection.execute(
                "SELECT * FROM sources WHERE content_hash = ?", (content_hash,)
            ).fetchone()
            if row is not None:
                existing = self._row_to_record(row)
                try:
                    connection.execute(
                        "INSERT OR IGNORE INTO source_aliases (alias_path, source_id) VALUES (?, ?)",
                        (str(path), existing.source_id),
                    )
                except sqlite3.IntegrityError:
                    pass
                return existing

            # 创建新记录
            source_id = content_hash  # 用 content hash 作为 source_id
            now = datetime.now().isoformat()

            connection.execute(
                """INSERT INTO sources (source_id, path, source_kind, publisher,
                   published_at, fetched_at, content_hash, size, url, quality_score,
                   status, entity_hints, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?, ?, ?)""",
                (
                    source_id, str(path), source_kind.value, publisher,
                    published_at.isoformat() if published_at else None,
                    now, content_hash, size, url, 0.0,
                    json.dumps(entity_hints or []), now, now,
                ),
            )

            return SourceRecord(
                source_id=source_id,
                path=str(path),
                source_kind=source_kind,
                publisher=publisher,
                published_at=published_at,
                fetched_at=datetime.now(),
                content_hash=content_hash,
                size=size,
                url=url,
                entity_hints=entity_hints or [],
            )

    def get(self, source_id: str) -> Optional[SourceRecord]:
        """根据 source_id 获取来源记录"""
        row = self.__database.fetchone(
            "SELECT * FROM sources WHERE source_id = ?", (source_id,)
        )
        if not row:
            return None
        return self._row_to_record(row)

    def get_by_path(self, path: str) -> Optional[SourceRecord]:
        """根据路径获取来源记录"""
        row = self.__database.fetchone(
            "SELECT * FROM sources WHERE source_id = COALESCE("
            "(SELECT source_id FROM sources WHERE path = ? LIMIT 1),"
            "(SELECT source_id FROM source_aliases WHERE alias_path = ?))",
            (path, path),
        )
        return self._row_to_record(row) if row is not None else None

    def list_by_status(self, status: str, limit: int = 100) -> list[SourceRecord]:
        """按状态列出来源"""
        rows = self.__database.fetchall(
            "SELECT * FROM sources WHERE status = ? LIMIT ?", (status, limit)
        )
        return [self._row_to_record(r) for r in rows]

    def count_by_status(self) -> dict[str, int]:
        """统计各状态的来源数量"""
        rows = self.__database.fetchall(
            "SELECT status, COUNT(*) as cnt FROM sources GROUP BY status"
        )
        return {row["status"]: row["cnt"] for row in rows}

    def update_status(self, source_id: str, status: str):
        """更新来源状态"""
        with self.__database.write() as connection:
            now = datetime.now().isoformat()
            connection.execute(
                "UPDATE sources SET status = ?, updated_at = ? WHERE source_id = ?",
                (status, now, source_id),
            )

    def quarantine(self, source_id: str, reason: str = ""):
        """隔离来源（不删除，保留内容和原因）"""
        self.update_status(source_id, "quarantined")

    def exists(self, content_hash: str) -> bool:
        """检查是否已有相同内容的来源"""
        row = self.__database.fetchone(
            "SELECT 1 FROM sources WHERE content_hash = ?", (content_hash,)
        )
        return row is not None

    # ── 内部方法 ──────────────────────────────

    def _hash_file(self, path: Path) -> str:
        """计算文件 SHA-256"""
        h = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    h.update(chunk)
        except (OSError, FileNotFoundError):
            h.update(str(path).encode())
        return h.hexdigest()

    def _row_to_record(self, row: sqlite3.Row) -> SourceRecord:
        """将数据库行转换为 SourceRecord"""
        return SourceRecord(
            source_id=row["source_id"],
            path=row["path"],
            source_kind=SourceKind(row["source_kind"]),
            publisher=row["publisher"],
            published_at=datetime.fromisoformat(row["published_at"]) if row["published_at"] else None,
            fetched_at=datetime.fromisoformat(row["fetched_at"]),
            content_hash=row["content_hash"],
            size=row["size"],
            url=row["url"],
            quality_score=row["quality_score"],
            entity_hints=json.loads(row["entity_hints"]) if row["entity_hints"] else [],
        )
