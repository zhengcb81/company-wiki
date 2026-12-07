"""Catalog scan writes: scan runs, roots, sources, documents, entities, locations.

A scan publishes one root at a time inside the caller's catalog transaction.
Identity resolution, retirement rules and metadata merge policy stay with the
scanner; this module owns the row statements it executes.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import sqlite3
from typing import Any


__all__ = [
    "begin_scan_run",
    "delete_document_entities",
    "delete_document_row",
    "insert_document",
    "insert_entity_if_absent",
    "insert_source_if_absent",
    "interrupt_running_scan_runs",
    "mark_missing_locations",
    "select_document_merge_row",
    "select_removable_document",
    "touch_document_last_seen",
    "update_document_merge_columns",
    "update_document_metadata_last_seen",
    "upsert_completed_scan_run",
    "upsert_document_entity",
    "upsert_interrupted_scan_run",
    "upsert_location",
    "upsert_root",
]


def interrupt_running_scan_runs(connection: sqlite3.Connection, scan_time: str) -> None:
    """Close any run left ``running`` by an interrupted process."""
    connection.execute(
        "UPDATE scan_runs SET completed_at=?,status='interrupted' WHERE status='running'",
        (scan_time,),
    )


def begin_scan_run(
    connection: sqlite3.Connection, *, run_id: str, started_at: str,
) -> None:
    """Record a new ``running`` scan run."""
    connection.execute(
        "INSERT INTO scan_runs(run_id,started_at,status) VALUES(?,?,?)",
        (run_id, started_at, "running"),
    )


def upsert_interrupted_scan_run(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    started_at: str,
    completed_at: str,
) -> None:
    """Record an interruption without reviving an already finished run."""
    connection.execute(
        """INSERT INTO scan_runs(run_id,started_at,completed_at,status)
        VALUES(?,?,?,'interrupted') ON CONFLICT(run_id) DO UPDATE SET
        completed_at=excluded.completed_at,status=excluded.status
        WHERE scan_runs.status='running'""",
        (run_id, started_at, completed_at),
    )


def upsert_completed_scan_run(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    started_at: str,
    completed_at: str,
    status: str,
    report_json: str,
) -> None:
    """Finish (or re-finish) a scan run with its report payload."""
    connection.execute(
        """INSERT INTO scan_runs(run_id,started_at,completed_at,status,report_json)
        VALUES(?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET
        completed_at=excluded.completed_at,status=excluded.status,report_json=excluded.report_json""",
        (run_id, started_at, completed_at, status, report_json),
    )


def insert_source_if_absent(
    connection: sqlite3.Connection,
    *,
    source_id: str,
    content_sha256: str | None,
    byte_size: int,
    mime_type: str | None,
    first_seen_at: str,
) -> None:
    """Register immutable source bytes without ever rewriting an existing row."""
    connection.execute(
        "INSERT OR IGNORE INTO sources(source_id,content_sha256,byte_size,mime_type,first_seen_at) VALUES(?,?,?,?,?)",
        (source_id, content_sha256, byte_size, mime_type, first_seen_at),
    )


def select_document_merge_row(
    connection: sqlite3.Connection, document_id: str,
) -> Any | None:
    """Return the stored columns a merge decision needs."""
    return connection.execute(
        "SELECT metadata_priority, source_status, metadata_json, title, source_type,"
        " document_kind, published_date, primary_source_id"
        " FROM documents WHERE document_id=?", (document_id,)
    ).fetchone()


def insert_entity_if_absent(
    connection: sqlite3.Connection,
    *,
    entity_id: str,
    name: str,
    entity_kind: str,
) -> None:
    """Register an entity identity once."""
    connection.execute(
        "INSERT OR IGNORE INTO entities(entity_id,name,entity_kind) VALUES(?,?,?)",
        (entity_id, name, entity_kind),
    )


def upsert_document_entity(
    connection: sqlite3.Connection,
    *,
    document_id: str,
    entity_id: str,
    confidence: float,
    method: str,
) -> None:
    """Bind a document to an entity, keeping the strongest confidence."""
    connection.execute(
        """INSERT INTO document_entities(document_id,entity_id,confidence,method) VALUES(?,?,?,?)
        ON CONFLICT(document_id,entity_id) DO UPDATE SET confidence=MAX(confidence,excluded.confidence),method=excluded.method""",
        (document_id, entity_id, confidence, method),
    )


def upsert_location(
    connection: sqlite3.Connection,
    *,
    location_id: str,
    root_id: str,
    relative_path: str,
    absolute_path: str,
    source_id: str | None,
    document_id: str,
    role: str,
    location_status: str,
    observed_size: int,
    observed_mtime_ns: int,
    last_seen_run: str,
    manifest_json: str | None,
    metadata_json: str,
    error: str | None,
) -> None:
    """Record one root-relative observation; retirement is never revived here."""
    connection.execute(
        """INSERT INTO locations(location_id,root_id,relative_path,absolute_path,source_id,document_id,
        role,location_status,observed_size,observed_mtime_ns,last_seen_run,manifest_json,metadata_json,error)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(root_id,relative_path) DO UPDATE SET
        absolute_path=excluded.absolute_path,source_id=excluded.source_id,document_id=excluded.document_id,
        role=excluded.role,
        location_status=CASE WHEN locations.location_status='retired'
                             THEN locations.location_status
                             ELSE excluded.location_status END,
        observed_size=excluded.observed_size,
        observed_mtime_ns=excluded.observed_mtime_ns,last_seen_run=excluded.last_seen_run,
        manifest_json=excluded.manifest_json,metadata_json=excluded.metadata_json,error=excluded.error""",
        (
            location_id,
            root_id,
            relative_path,
            absolute_path,
            source_id,
            document_id,
            role,
            location_status,
            observed_size,
            observed_mtime_ns,
            last_seen_run,
            manifest_json,
            metadata_json,
            error,
        ),
    )


def select_removable_document(
    connection: sqlite3.Connection, document_id: str,
) -> Any | None:
    """Return a row only when the obsolete document has no remaining evidence."""
    return connection.execute(
        """SELECT 1 FROM documents d
        WHERE d.document_id=?
        AND d.primary_source_id IS NULL
        AND d.source_status IN ('quarantined','incomplete')
        AND NOT EXISTS (
            SELECT 1 FROM locations l WHERE l.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM artifacts a WHERE a.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM llm_summary_failures f
            WHERE f.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM evidence_spans e
            WHERE e.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM document_fingerprint_state s
            WHERE s.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM source_metadata_assertions a
            WHERE a.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM document_retire_audit a
            WHERE a.document_id=d.document_id
        )
        AND NOT EXISTS (
            SELECT 1 FROM document_restore_audit a
            WHERE a.document_id=d.document_id
        )""",
        (document_id,),
    ).fetchone()


def delete_document_entities(connection: sqlite3.Connection, document_id: str) -> None:
    """Delete the entity links of a removable obsolete document."""
    connection.execute(
        "DELETE FROM document_entities WHERE document_id=?",
        (document_id,),
    )


def delete_document_row(connection: sqlite3.Connection, document_id: str) -> None:
    """Delete a removable obsolete document row."""
    connection.execute(
        "DELETE FROM documents WHERE document_id=?",
        (document_id,),
    )


def upsert_root(
    connection: sqlite3.Connection,
    *,
    root_id: str,
    path: str,
    kind: str,
    priority: int,
    last_scan_run: str | None,
    last_scanned_at: str | None,
    full_scan: bool,
) -> None:
    """Upsert one configured root, advancing its scan markers only on a full scan."""
    connection.execute(
        """INSERT INTO roots(root_id,path,kind,priority,last_scan_run,last_scanned_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(root_id) DO UPDATE SET
        path=excluded.path,kind=excluded.kind,priority=excluded.priority,
        last_scan_run=excluded.last_scan_run,last_scanned_at=excluded.last_scanned_at
        WHERE ?""",
        (root_id, path, kind, priority, last_scan_run, last_scanned_at, full_scan),
    )


def mark_missing_locations(
    connection: sqlite3.Connection,
    rows: Iterable[Sequence[Any]],
) -> None:
    """Mark only locations whose registered observation is unchanged.

    Each row is ``(root_id, relative_path, last_seen_run, location_status)``.
    """
    connection.executemany(
        """UPDATE locations SET location_status='missing'
        WHERE root_id=? AND relative_path=? AND last_seen_run=? AND location_status=?""",
        rows,
    )


def insert_document(
    connection: sqlite3.Connection,
    *,
    document_id: str,
    primary_source_id: str | None,
    title: str | None,
    source_type: str | None,
    document_kind: str | None,
    published_date: str | None,
    source_status: str,
    metadata_priority: int,
    metadata_json: str,
    first_seen_at: str,
    last_seen_at: str,
) -> None:
    """Insert a newly discovered document row."""
    connection.execute(
        """INSERT INTO documents(document_id,primary_source_id,title,source_type,document_kind,
        published_date,source_status,metadata_priority,metadata_json,first_seen_at,last_seen_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (
            document_id,
            primary_source_id,
            title,
            source_type,
            document_kind,
            published_date,
            source_status,
            metadata_priority,
            metadata_json,
            first_seen_at,
            last_seen_at,
        ),
    )


def touch_document_last_seen(
    connection: sqlite3.Connection, *, document_id: str, scan_time: str,
) -> None:
    """Advance only the freshness marker of an unchanged document."""
    connection.execute(
        "UPDATE documents SET last_seen_at=? WHERE document_id=?",
        (scan_time, document_id),
    )


def update_document_merge_columns(
    connection: sqlite3.Connection,
    *,
    columns: Mapping[str, Any],
    metadata_priority: int,
    metadata_json: str,
    scan_time: str,
    document_id: str,
) -> None:
    """Write the merged identity columns of a higher-priority observation."""
    connection.execute(
        """UPDATE documents SET primary_source_id=?,title=?,source_type=?,
        document_kind=?,published_date=?,source_status=?,metadata_priority=?,
        metadata_json=?,last_seen_at=? WHERE document_id=?""",
        (
            columns["primary_source_id"],
            columns["title"],
            columns["source_type"],
            columns["document_kind"],
            columns["published_date"],
            columns["source_status"],
            metadata_priority,
            metadata_json,
            scan_time,
            document_id,
        ),
    )


def update_document_metadata_last_seen(
    connection: sqlite3.Connection,
    *,
    metadata_json: str,
    scan_time: str,
    document_id: str,
) -> None:
    """Record a lower-priority observation's provenance without changing facts."""
    connection.execute(
        "UPDATE documents SET metadata_json=?,last_seen_at=? WHERE document_id=?",
        (metadata_json, scan_time, document_id),
    )
