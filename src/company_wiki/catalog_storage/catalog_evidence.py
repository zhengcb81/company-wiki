"""Read legacy evidence through a single read-only catalog observation."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .reader import ReadOnlyCatalogSession

__all__ = ["CatalogEvidenceSnapshot", "read_section_artifact"]

_EVIDENCE_QUERY = """SELECT e.span_id,e.document_id,e.source_id,e.locator,e.raw_text,
    e.span_json,e.parser_name,e.parser_version,e.parse_status,
    d.title,d.source_type,d.document_kind,d.published_date,d.source_status,
    s.content_sha256,s.byte_size,s.mime_type
    FROM evidence_spans e
    JOIN documents d ON d.document_id=e.document_id
    JOIN sources s ON s.source_id=e.source_id"""


class CatalogEvidenceSnapshot:
    """Owner of evidence rows, without exporting SQLite connections or cursors."""

    def __init__(self, database_path: Path) -> None:
        self.__session = ReadOnlyCatalogSession(
            database_path, timeout=30.0, snapshot=True, strict_text=True,
        )

    def __enter__(self) -> CatalogEvidenceSnapshot:
        return self

    def __exit__(self, *exc: object) -> None:
        self.__session.close()

    def locations(self, *, source_id: str, document_id: str) -> list[dict[str, Any]]:
        rows = self.__session.fetchall(
            """SELECT l.location_id,l.root_id,l.relative_path,l.absolute_path,
            l.role,l.location_status,l.observed_size,l.observed_mtime_ns,r.priority
            FROM locations l JOIN roots r ON r.root_id=l.root_id
            WHERE l.source_id=? AND l.document_id=?
            ORDER BY CASE l.location_status WHEN 'active' THEN 0
                WHEN 'missing' THEN 1 WHEN 'quarantined' THEN 2 ELSE 3 END,
                r.priority,l.root_id,l.relative_path,l.location_id""",
            (source_id, document_id),
        )
        return [dict(row) for row in rows]

    def exact(self, source_id: str, locator: str) -> dict[str, Any] | None:
        row = self.__session.fetchone(
            _EVIDENCE_QUERY + " WHERE e.source_id=? AND e.locator=?",
            (source_id, locator),
        )
        return dict(row) if row is not None else None

    def page(
        self, *, source_id: str | None, document_id: str | None, limit: int, offset: int,
    ) -> tuple[int, Sequence[dict[str, Any]]]:
        where = "e.source_id=?" if source_id is not None else "e.document_id=?"
        identity = source_id if source_id is not None else document_id
        count = self.__session.fetchone(
            "SELECT COUNT(*) FROM evidence_spans e WHERE " + where, (identity,),
        )
        total = int(count[0]) if count is not None else 0
        if not total:
            return total, ()
        rows = self.__session.fetchall(
            _EVIDENCE_QUERY + " WHERE " + where
            + " ORDER BY e.source_id,e.locator,e.span_id LIMIT ? OFFSET ?",
            (identity, limit, offset),
        )
        return total, [dict(row) for row in rows]

    def archived(self, *, source_id: str | None, document_id: str | None) -> bool:
        retention = self.__session.fetchone(
            "SELECT value FROM catalog_meta WHERE key='legacy_evidence_retention'"
        )
        if retention is None or retention[0] != "active_only":
            return False
        field = "primary_source_id" if source_id is not None else "document_id"
        identity = source_id if source_id is not None else document_id
        return self.__session.fetchone(
            f"SELECT 1 FROM documents WHERE {field}=? "
            "AND source_status<>'active' LIMIT 1",
            (identity,),
        ) is not None


def read_section_artifact(database_path: Path, document_id: str) -> dict[str, Any] | None:
    with ReadOnlyCatalogSession(database_path, timeout=5.0, strict_text=True) as session:
        row = session.fetchone(
            """SELECT a.document_id, a.path, a.metadata_json,
                      d.document_kind, d.title
               FROM artifacts a
               JOIN documents d ON d.document_id = a.document_id
               WHERE a.artifact_role = 'sections'
                 AND a.generator_name = 'source_catalog_section_extractor'
                 AND a.document_id = ?""",
            (document_id,),
        )
    return dict(row) if row is not None else None
