"""Storage-owned facts for catalog capacity and cross-root discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .reader import ReadOnlyCatalogSession


_QUERY_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class CatalogCapacity:
    database_bytes: int
    page_count: int
    freelist_count: int
    documents_total: int
    documents_retired: int
    evidence_spans_total: int


@dataclass(frozen=True, slots=True)
class ActiveContentLocations:
    content_sha256: str
    root_id: str
    locations: int


def _count(reader: ReadOnlyCatalogSession, query: str) -> int:
    row = reader.fetchone(query)
    assert row is not None  # SQLite scalar COUNT and page count PRAGMA rows always exist.
    return int(row[0])


def read_catalog_capacity(database_path: Path) -> CatalogCapacity:
    """Read physical capacity and row counts from the existing catalog."""
    database_bytes = database_path.stat().st_size
    with ReadOnlyCatalogSession(database_path, timeout=_QUERY_TIMEOUT_SECONDS, snapshot=True) as reader:
        return CatalogCapacity(
            database_bytes=database_bytes,
            page_count=_count(reader, "PRAGMA page_count"),
            freelist_count=_count(reader, "PRAGMA freelist_count"),
            documents_total=_count(reader, "SELECT COUNT(*) FROM documents"),
            documents_retired=_count(reader, "SELECT COUNT(*) FROM documents WHERE source_status='retired'"),
            evidence_spans_total=_count(reader, "SELECT COUNT(*) FROM evidence_spans"),
        )


def read_catalog_object_counts(database_path: Path) -> tuple[int, int, int]:
    """Return document, source and location counts from one read snapshot."""
    with ReadOnlyCatalogSession(database_path, timeout=_QUERY_TIMEOUT_SECONDS, snapshot=True) as reader:
        return (
            _count(reader, "SELECT COUNT(*) FROM documents"),
            _count(reader, "SELECT COUNT(*) FROM sources"),
            _count(reader, "SELECT COUNT(*) FROM locations"),
        )


def _active_root_filter(root_ids: tuple[str, ...]) -> str:
    placeholders = ",".join("?" for _ in root_ids)
    return f"""FROM locations l JOIN sources s ON s.source_id=l.source_id
                WHERE l.root_id IN ({placeholders}) AND l.location_status='active'"""


def has_active_content_in_roots(
    database_path: Path, *, content_sha256: str, root_ids: tuple[str, ...],
) -> bool:
    """Check existing presence without exposing locations or counting all matches."""
    if not root_ids:
        return False
    with ReadOnlyCatalogSession(database_path, timeout=_QUERY_TIMEOUT_SECONDS) as reader:
        return reader.fetchone(
            "SELECT 1 " + _active_root_filter(root_ids) + " AND s.content_sha256=? LIMIT 1",
            (*root_ids, content_sha256),
        ) is not None


def read_active_content_location_counts(
    database_path: Path, *, content_sha256s: tuple[str, ...], root_ids: tuple[str, ...],
) -> tuple[ActiveContentLocations, ...]:
    """Return persisted matching counts by content and root."""
    if not content_sha256s or not root_ids:
        return ()
    hashes = ",".join("?" for _ in content_sha256s)
    with ReadOnlyCatalogSession(database_path, timeout=_QUERY_TIMEOUT_SECONDS) as reader:
        rows = reader.fetchall(
            "SELECT s.content_sha256, l.root_id, COUNT(*) " + _active_root_filter(root_ids)
            + f" AND s.content_sha256 IN ({hashes}) GROUP BY s.content_sha256,l.root_id"
              " ORDER BY s.content_sha256,l.root_id",
            (*root_ids, *content_sha256s),
        )
    return tuple(ActiveContentLocations(row[0], row[1], row[2]) for row in rows)


__all__ = [
    "ActiveContentLocations", "CatalogCapacity", "has_active_content_in_roots",
    "read_active_content_location_counts", "read_catalog_capacity", "read_catalog_object_counts",
]
