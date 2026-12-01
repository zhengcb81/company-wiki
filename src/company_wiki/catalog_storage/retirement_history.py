"""Read retirement history and record a single catalog metadata transition."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from .reader import ReadOnlyCatalogSession


@dataclass(frozen=True, slots=True)
class PendingRetirement:
    document_id: str
    retire_audit_id: str


@dataclass(frozen=True, slots=True)
class RetirementHistory:
    already_retired: int = 0
    pending: tuple[PendingRetirement, ...] = ()
    unordered_history: int = 0


def observe_retirement_history(fetchall: Callable[[str], list[sqlite3.Row]]) -> RetirementHistory:
    tables = {row[0] for row in fetchall(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('document_retire_audit', 'document_restore_audit')"
    )}
    if "document_retire_audit" not in tables:
        return RetirementHistory()
    restores = (
        """SELECT document_id, MAX(julianday(created_at)) AS latest_restore,
                  SUM(julianday(created_at) IS NULL) AS unordered_restore
           FROM document_restore_audit GROUP BY document_id"""
        if "document_restore_audit" in tables
        else "SELECT NULL AS document_id, NULL AS latest_restore, 0 AS unordered_restore WHERE 0"
    )
    rows = fetchall(f"""
        WITH retire AS (
            SELECT document_id, audit_id, julianday(created_at) AS retired_at,
                   SUM(julianday(created_at) IS NULL) OVER (
                       PARTITION BY document_id
                   ) AS unordered_retire,
                   ROW_NUMBER() OVER (
                       PARTITION BY document_id ORDER BY julianday(created_at) DESC, rowid DESC
                   ) AS sequence
            FROM document_retire_audit
        ),
        restore AS ({restores})
        SELECT d.document_id, d.source_status, a.audit_id, a.retired_at, a.unordered_retire,
               r.latest_restore, r.unordered_restore
        FROM retire AS a
        JOIN documents AS d ON d.document_id = a.document_id
        LEFT JOIN restore AS r ON r.document_id = a.document_id
        WHERE a.sequence = 1
        ORDER BY d.document_id
    """)
    pending = []
    already_retired = unordered_history = 0
    for row in rows:
        if row["source_status"] == "retired":
            already_retired += 1
        elif row["unordered_retire"] or row["unordered_restore"]:
            # An unorderable lifecycle event leaves the current document status in place.
            unordered_history += 1
        elif row["latest_restore"] is None or row["latest_restore"] < row["retired_at"]:
            pending.append(PendingRetirement(row["document_id"], row["audit_id"]))
    return RetirementHistory(already_retired, tuple(pending), unordered_history)


def read_catalog_retirement_history(database_path: Path) -> RetirementHistory:
    """Observe historical transitions through a read-only catalog snapshot."""
    if not database_path.exists():
        return RetirementHistory()
    with ReadOnlyCatalogSession(database_path, timeout=5.0, snapshot=True) as reader:
        return observe_retirement_history(reader.fetchall)


def record_retirement(
    connection: sqlite3.Connection, *, document_id: str, audit_id: str, reason: str,
    created_by: str, created_at: str,
) -> None:
    """Record retirement of one registered document and its locations."""
    if connection.execute(
        "UPDATE documents SET source_status='retired' WHERE document_id=?", (document_id,),
    ).rowcount == 0:
        raise KeyError(f"document not found: {document_id}")
    connection.execute(
        "UPDATE locations SET location_status='retired' WHERE document_id=?", (document_id,),
    )
    connection.execute(
        """INSERT INTO document_retire_audit
           (audit_id, document_id, reason, created_by, created_at)
           VALUES(?,?,?,?,?)""",
        (audit_id, document_id, reason, created_by, created_at),
    )
