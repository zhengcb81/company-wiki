"""Single-threaded SQLite catalog for source locations and derived artifacts."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterator
import uuid

from company_wiki.catalog_metadata import metadata_object as metadata_object, metadata_state as metadata_state
from company_wiki.catalog_storage import (
    canonical_json as canonical_json,
    CatalogDatabase,
    CatalogDatabaseSchema,
)

from .admission import processing_priority_sql
from .assertion_records import AssertionRecords, FactWriteTransaction
from .financial_statements.schema import FINANCIAL_STATEMENTS_DDL
from .fingerprint_storage_port import FingerprintLocationReadError, FingerprintSourceLocation
from .models import CATALOG_SCHEMA_VERSION, FingerprintStatus, NORMALIZER_VERSION
from .pipeline_status import read_pipeline_status as read_pipeline_status

# Schema versions that may be upgraded in place to CATALOG_SCHEMA_VERSION.
# Any other recorded value is rejected fail-closed (CW-2.28 §12.3 rule 12).
# W19: 1.2.0 became upgradeable when the financial statement long tables
# (schema 1.3.0) joined the single DDL chain above.
_UPGRADEABLE_SCHEMA_VERSIONS = frozenset({"1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"})


def _utc_iso(epoch: float | None = None) -> str:
    """UTC timestamp as a second-precision ISO-8601 string (sortable as text)."""
    if epoch is None:
        epoch = time.time()
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_iso_from(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")



# WU-400: single schema owner for source_metadata_assertions.  The CREATE
# definition and the v2 migration share these constants so the two historic
# hand-written definitions cannot drift again.
ASSERTION_V2_COLUMNS = {
    "published_at": "TEXT",
    "accepted_at": "TEXT",
    "period_end": "TEXT",
    "language": "TEXT",
    "is_amended": "INTEGER",
    "revision_id": "TEXT",
    "adapter_id": "TEXT",
    "adapter_version": "TEXT",
    "normalized_sha256": "TEXT",
    "normalization_status": "TEXT",
    "visibility_state": "TEXT NOT NULL DEFAULT 'legacy'",
    "activation_epoch": "TEXT",
    "cohort": "TEXT",
}

source_metadata_assertions_schema = """
CREATE TABLE IF NOT EXISTS source_metadata_assertions (
    assertion_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    entity TEXT,
    market TEXT,
    security_id TEXT,
    document_kind TEXT,
    form_type TEXT,
    fiscal_year INTEGER,
    fiscal_period TEXT,
    provider TEXT,
    provider_document_id TEXT,
    source_url TEXT,
    filing_date TEXT,
    content_sha256 TEXT NOT NULL,
    evidence_basis TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    decision TEXT NOT NULL,
    supersedes_assertion_id TEXT,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    published_at TEXT,
    accepted_at TEXT,
    period_end TEXT,
    language TEXT,
    is_amended INTEGER,
    revision_id TEXT,
    adapter_id TEXT,
    adapter_version TEXT,
    normalized_sha256 TEXT,
    normalization_status TEXT,
    visibility_state TEXT NOT NULL DEFAULT 'legacy',
    activation_epoch TEXT,
    cohort TEXT,
    FOREIGN KEY(source_id) REFERENCES sources(source_id),
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
"""

def ensure_assertion_v2_columns(connection) -> None:
    """Additive v2 migration for existing v1 catalogs (idempotent)."""
    existing = {
        row[1]
        for row in connection.execute("PRAGMA table_info(source_metadata_assertions)")
    }
    for column, column_type in ASSERTION_V2_COLUMNS.items():
        if column not in existing:
            connection.execute(
                f"ALTER TABLE source_metadata_assertions ADD COLUMN {column} {column_type}"
            )


_DDL = """
CREATE TABLE IF NOT EXISTS catalog_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL,
    report_json TEXT
);
CREATE TABLE IF NOT EXISTS roots (
    root_id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    kind TEXT NOT NULL,
    priority INTEGER NOT NULL,
    last_scan_run TEXT,
    last_scanned_at TEXT
);
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    content_sha256 TEXT NOT NULL UNIQUE,
    byte_size INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    first_seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    primary_source_id TEXT,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL,
    document_kind TEXT NOT NULL,
    published_date TEXT,
    source_status TEXT NOT NULL,
    metadata_priority INTEGER NOT NULL,
    metadata_json TEXT NOT NULL,
    text_fingerprint TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(primary_source_id) REFERENCES sources(source_id)
);
CREATE TABLE IF NOT EXISTS entities (
    entity_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    entity_kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document_entities (
    document_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    confidence REAL NOT NULL,
    method TEXT NOT NULL,
    PRIMARY KEY(document_id, entity_id),
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(entity_id) REFERENCES entities(entity_id)
);
CREATE TABLE IF NOT EXISTS locations (
    location_id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    absolute_path TEXT NOT NULL,
    source_id TEXT,
    document_id TEXT,
    role TEXT NOT NULL,
    location_status TEXT NOT NULL,
    observed_size INTEGER,
    observed_mtime_ns INTEGER,
    last_seen_run TEXT NOT NULL,
    manifest_json TEXT,
    metadata_json TEXT NOT NULL,
    error TEXT,
    UNIQUE(root_id, relative_path),
    FOREIGN KEY(root_id) REFERENCES roots(root_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id),
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    source_id TEXT,
    artifact_role TEXT NOT NULL,
    path TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    generator_name TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(document_id, artifact_role, generator_name, generator_version),
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE TABLE IF NOT EXISTS narrative_artifact_versions (
    artifact_version_id TEXT PRIMARY KEY,
    work_key TEXT NOT NULL UNIQUE,
    effect_id TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    artifact_role TEXT NOT NULL CHECK (artifact_role='narrative_bundle'),
    object_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    producer_name TEXT NOT NULL,
    producer_version TEXT NOT NULL,
    policy_sha256 TEXT NOT NULL,
    selection_status TEXT NOT NULL CHECK (
        selection_status IN (
            'selected', 'partial', 'skipped_no_narrative', 'needs_review', 'blocked'
        )
    ),
    quality_status TEXT NOT NULL CHECK (
        quality_status IN ('verified', 'needs_review', 'skipped_no_narrative')
    ),
    metadata_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('prepared', 'visible', 'retired', 'quarantined')
    ),
    created_at TEXT NOT NULL,
    activated_at TEXT,
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_narrative_versions_source_status
ON narrative_artifact_versions(document_id, source_id, status, created_at);
CREATE TABLE IF NOT EXISTS narrative_read_results (
    artifact_version_id TEXT PRIMARY KEY,
    work_key TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    object_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    producer_name TEXT NOT NULL,
    producer_version TEXT NOT NULL,
    policy_sha256 TEXT NOT NULL,
    selection_status TEXT NOT NULL CHECK (
        selection_status IN (
            'selected', 'partial', 'skipped_no_narrative', 'needs_review', 'blocked'
        )
    ),
    quality_status TEXT NOT NULL CHECK (
        quality_status IN ('verified', 'needs_review', 'skipped_no_narrative')
    ),
    metadata_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('prepared', 'visible', 'retired', 'quarantined')
    ),
    created_at TEXT NOT NULL,
    activated_at TEXT,
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_read_results_source_status
ON narrative_read_results(document_id, source_id, status, created_at);
CREATE TABLE IF NOT EXISTS llm_summary_failures (
    document_id TEXT NOT NULL,
    generator_name TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    failure_scope TEXT NOT NULL,
    error TEXT NOT NULL,
    attempt_count INTEGER NOT NULL,
    retry_after REAL NOT NULL,
    first_failed_at REAL NOT NULL,
    last_failed_at REAL NOT NULL,
    PRIMARY KEY(document_id, generator_name, generator_version),
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
CREATE TABLE IF NOT EXISTS evidence_spans (
    span_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    locator TEXT NOT NULL,
    page_number INTEGER,
    paragraph_index INTEGER,
    table_index INTEGER,
    raw_text TEXT,
    span_json TEXT NOT NULL,
    parser_name TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    parse_status TEXT NOT NULL,
    UNIQUE(source_id, locator),
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_locations_source ON locations(source_id);
CREATE INDEX IF NOT EXISTS idx_locations_document ON locations(document_id);
CREATE INDEX IF NOT EXISTS idx_locations_status ON locations(location_status);
CREATE INDEX IF NOT EXISTS idx_documents_kind ON documents(document_kind);
-- WU-3.2 (F-021/F-026): covering indexes for the filing-candidate pushdown.
CREATE INDEX IF NOT EXISTS idx_documents_status_kind ON documents(source_status, document_kind);
CREATE INDEX IF NOT EXISTS idx_document_entities_doc ON document_entities(document_id, entity_id);
CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_locations_root_role_status ON locations(root_id, role, location_status);
CREATE INDEX IF NOT EXISTS idx_artifacts_document ON artifacts(document_id);
CREATE INDEX IF NOT EXISTS idx_llm_summary_failures_retry
ON llm_summary_failures(generator_name, generator_version, retry_after);
CREATE INDEX IF NOT EXISTS idx_spans_document ON evidence_spans(document_id);
""" + source_metadata_assertions_schema + """
CREATE TABLE IF NOT EXISTS document_fingerprint_state (
    document_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN (
            'pending',
            'completed',
            'unsupported_terminal',
            'retryable_failed',
            'failed_terminal'
        )
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    terminal_reason TEXT,
    last_error_code TEXT,
    last_error_message_redacted TEXT,
    normalizer_version TEXT NOT NULL,
    last_attempt_at TEXT,
    next_retry_at TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(document_id),
    FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_fingerprint_state_dispatch
ON document_fingerprint_state(status, next_retry_at, document_id);
CREATE TABLE IF NOT EXISTS document_retire_audit (
    audit_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
CREATE TABLE IF NOT EXISTS document_restore_audit (
    audit_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
CREATE TABLE IF NOT EXISTS activation_journal (
    receipt_id TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('apply', 'rollback')),
    epoch TEXT NOT NULL,
    cohort TEXT NOT NULL,
    assertion_ids_json TEXT NOT NULL,
    policy_hash TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    applies_receipt_id TEXT,
    FOREIGN KEY(applies_receipt_id) REFERENCES activation_journal(receipt_id)
);
CREATE TABLE IF NOT EXISTS remediation_proposals (
    proposal_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    proposal_json TEXT NOT NULL,
    policy_hash TEXT NOT NULL,
    proposed_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed'
);
CREATE TABLE IF NOT EXISTS producer_events (
    event_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    artifact_role TEXT NOT NULL,
    producer_name TEXT NOT NULL,
    producer_version TEXT NOT NULL,
    event_type TEXT NOT NULL,
    created_at TEXT NOT NULL
    -- No FK on document_id: the journal is append-only history and must
    -- NEVER block artifact writes or document cleanup (focus_cleanup deletes
    -- orphan documents; a journal FK would raise IntegrityError).
);
CREATE INDEX IF NOT EXISTS idx_producer_events_document
    ON producer_events(document_id);
-- FC-905-a: every artifact INSERT is journaled (append-only trace) so
-- parser/LLM counts come from events, never inferred from output.  The
-- trigger cannot be bypassed by a producer forgetting to call a helper.
CREATE TRIGGER IF NOT EXISTS trg_artifact_producer_event
AFTER INSERT ON artifacts
BEGIN
    INSERT INTO producer_events(
        event_id, document_id, artifact_role, producer_name,
        producer_version, event_type, created_at)
    VALUES (
        'pe-' || NEW.artifact_id || '-' || hex(randomblob(8)),
        NEW.document_id, NEW.artifact_role, NEW.generator_name,
        NEW.generator_version,
        CASE WHEN NEW.artifact_role IN ('normalized', 'sections')
             THEN 'parser'
             WHEN NEW.artifact_role IN ('summary', 'consumer_analysis')
             THEN 'llm'
             ELSE 'other' END,
        datetime('now')
    );
END;
"""

# W19: the financial statement long tables (schema 1.3.0) ride the same DDL
# chain; their single definition owner is financial_statements.schema.
_DDL += FINANCIAL_STATEMENTS_DDL


def retire_document(
    store: "CatalogStore", *, document_id: str, reason: str, created_by: str
) -> dict[str, Any]:
    """Soft-delete a document (Phase 15.5): mark the document and its
    locations as ``retired`` and write an audit row with reason/actor/time.
    Nothing is physically deleted, and retired documents are excluded from
    default queries and the resolver."""
    if not document_id or not document_id.strip():
        raise ValueError("document_id must be non-empty text")
    if not reason or not reason.strip():
        raise ValueError("reason must be non-empty text")
    if not created_by or not created_by.strip():
        raise ValueError("created_by must be non-empty text")
    now = _utc_iso()
    audit_id = f"retire-{uuid.uuid4().hex}"
    with store.transaction() as conn:
        row = conn.execute(
            "SELECT document_id FROM documents WHERE document_id=?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"document not found: {document_id}")
        conn.execute(
            "UPDATE documents SET source_status='retired' WHERE document_id=?",
            (document_id,),
        )
        conn.execute(
            "UPDATE locations SET location_status='retired' WHERE document_id=?",
            (document_id,),
        )
        conn.execute(
            """INSERT INTO document_retire_audit
            (audit_id, document_id, reason, created_by, created_at)
            VALUES(?,?,?,?,?)""",
            (audit_id, document_id, reason, created_by, now),
        )
    return {
        "document_id": document_id,
        "source_status": "retired",
        "audit_id": audit_id,
        "created_at": now,
    }


def restore_document(
    store: "CatalogStore", *, document_id: str, reason: str, created_by: str
) -> dict[str, Any]:
    """Reverse of retire_document (Phase 16.6): reactivate a retired document
    and its locations, writing an audit row.  Nothing else is touched."""
    if not document_id or not document_id.strip():
        raise ValueError("document_id must be non-empty text")
    if not reason or not reason.strip():
        raise ValueError("reason must be non-empty text")
    if not created_by or not created_by.strip():
        raise ValueError("created_by must be non-empty text")
    now = _utc_iso()
    audit_id = f"restore-{uuid.uuid4().hex}"
    with store.transaction() as conn:
        row = conn.execute(
            "SELECT source_status FROM documents WHERE document_id=?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"document not found: {document_id}")
        if row["source_status"] != "retired":
            raise ValueError(
                f"document is not retired: {document_id} ({row['source_status']})"
            )
        conn.execute(
            "UPDATE documents SET source_status='active' WHERE document_id=?",
            (document_id,),
        )
        conn.execute(
            "UPDATE locations SET location_status='active' "
            "WHERE document_id=? AND location_status='retired'",
            (document_id,),
        )
        conn.execute(
            """INSERT INTO document_restore_audit
            (audit_id, document_id, reason, created_by, created_at)
            VALUES(?,?,?,?,?)""",
            (audit_id, document_id, reason, created_by, now),
        )
    return {
        "document_id": document_id,
        "source_status": "active",
        "audit_id": audit_id,
        "created_at": now,
    }


class CatalogStore(CatalogDatabase):
    def __init__(self, database_path: Path):
        from .identity_candidates import ensure_identity_projection, refresh_identity_projection

        super().__init__(
            database_path,
            schema=CatalogDatabaseSchema(
                version=CATALOG_SCHEMA_VERSION,
                upgradeable_versions=_UPGRADEABLE_SCHEMA_VERSIONS,
                ddl=_DDL,
                apply_additions=self._apply_additive_migrations,
            ),
            ensure_write_projection=ensure_identity_projection,
            refresh_write_projection=refresh_identity_projection,
        )

    @property
    def assertions(self) -> AssertionRecords:
        return AssertionRecords(self)

    @contextmanager
    def fact_write_transaction(self) -> Iterator[FactWriteTransaction]:
        with self.transaction() as connection:
            yield FactWriteTransaction(connection)

    def append_source_assertion(self, assertion: dict[str, Any]) -> None:
        with self.fact_write_transaction() as writer:
            writer.append_assertion(assertion)

    def registered_original(self, source_id: str) -> tuple[str, int, str] | None:
        row = self.fetchone("SELECT content_sha256,byte_size,mime_type FROM sources WHERE source_id=?", (source_id,))
        return (row["content_sha256"], row["byte_size"], row["mime_type"]) if row is not None else None

    def update_verified_original_mime(self, source_id: str, mime_type: str) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE sources SET mime_type=? WHERE source_id=?", (mime_type, source_id))

    def reactivate_retired_original(self, document_id: str) -> None:
        """Reacquire a documented original in the current registration transaction."""
        with self.transaction() as connection:
            connection.execute(
                "UPDATE documents SET source_status='active' WHERE document_id=? AND source_status='retired'",
                (document_id,),
            )
            connection.execute(
                "UPDATE locations SET location_status='active' WHERE document_id=? AND location_status='retired'",
                (document_id,),
            )

    def active_original_paths(self, root_id: str, content_sha256: str) -> tuple[str, ...]:
        return tuple(row["relative_path"] for row in self.fetchall(
            """SELECT l.relative_path FROM sources s JOIN locations l ON l.source_id=s.source_id
            WHERE s.content_sha256=? AND l.role='original_primary' AND l.location_status='active' AND l.root_id=?
            ORDER BY l.relative_path,l.location_id""",
            (content_sha256, root_id),
        ))

    @staticmethod
    def _apply_additive_migrations(connection: sqlite3.Connection) -> None:
        """Idempotent additive migrations from prior schema versions (CW-2.28 §12.3).

        Version handling:
          * fresh DB (no recorded version) — additive tables/columns created by
            ``_DDL``; no version bump here (``_initialize`` inserts it);
          * recorded in ``_UPGRADEABLE_SCHEMA_VERSIONS`` (1.0.0, 1.1.0) — run
            additive steps, seed fingerprint state, bump to current;
          * recorded == current — constructors skip this migration entirely;
          * any other (unknown/future) version — fail closed BEFORE any data
            write (§12.3 rule 12: zero partial writes).
        """
        existing = connection.execute(
            "SELECT value FROM catalog_meta WHERE key='schema_version'"
        ).fetchone()
        recorded = existing["value"] if existing is not None else None
        known = (
            recorded is None
            or recorded == CATALOG_SCHEMA_VERSION
            or recorded in _UPGRADEABLE_SCHEMA_VERSIONS
        )
        if not known:
            raise ValueError(
                f"unsupported source catalog schema version: {recorded!r} "
                f"(expected fresh, {sorted(_UPGRADEABLE_SCHEMA_VERSIONS)}, "
                f"or {CATALOG_SCHEMA_VERSION})"
            )

        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(documents)")
        }
        if "text_fingerprint" not in columns:
            connection.execute("ALTER TABLE documents ADD COLUMN text_fingerprint TEXT")
        # WU-5.3: artifacts gain the WU-5.1 validator's binding columns so the
        # fail-closed gates (schema_version, source_sha256) apply to real rows.
        artifact_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(artifacts)")
        }
        if "schema_version" not in artifact_columns:
            connection.execute("ALTER TABLE artifacts ADD COLUMN schema_version TEXT")
        if "source_sha256" not in artifact_columns:
            connection.execute("ALTER TABLE artifacts ADD COLUMN source_sha256 TEXT")
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "source_metadata_assertions" not in tables:
            connection.execute(source_metadata_assertions_schema)
        if "document_fingerprint_state" not in tables:
            # _DDL normally creates this for fresh DBs; older DBs reach here via
            # executescript(_DDL) too, but keep an explicit guard for safety.
            connection.execute(
                """CREATE TABLE IF NOT EXISTS document_fingerprint_state (
                    document_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending','completed','unsupported_terminal',
                                   'retryable_failed','failed_terminal')
                    ),
                    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                    terminal_reason TEXT,
                    last_error_code TEXT,
                    last_error_message_redacted TEXT,
                    normalizer_version TEXT NOT NULL,
                    last_attempt_at TEXT,
                    next_retry_at TEXT,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id),
                    FOREIGN KEY(source_id) REFERENCES sources(source_id)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_fingerprint_state_dispatch "
                "ON document_fingerprint_state(status, next_retry_at, document_id)"
            )
        if "document_retire_audit" not in tables:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS document_retire_audit (
                    audit_id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id)
                )"""
            )
        if "document_restore_audit" not in tables:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS document_restore_audit (
                    audit_id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id)
                )"""
            )
        if "narrative_read_results" not in tables:
            # 1.4.0 → 1.5.0: the local reading tier's additive product table.
            # _DDL normally creates it; keep the explicit guard for upgraded
            # catalogs the same way the fingerprint state table does.
            connection.execute(
                """CREATE TABLE IF NOT EXISTS narrative_read_results (
                    artifact_version_id TEXT PRIMARY KEY,
                    work_key TEXT NOT NULL UNIQUE,
                    document_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    object_key TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
                    producer_name TEXT NOT NULL,
                    producer_version TEXT NOT NULL,
                    policy_sha256 TEXT NOT NULL,
                    selection_status TEXT NOT NULL CHECK (
                        selection_status IN (
                            'selected', 'partial', 'skipped_no_narrative',
                            'needs_review', 'blocked'
                        )
                    ),
                    quality_status TEXT NOT NULL CHECK (
                        quality_status IN ('verified', 'needs_review', 'skipped_no_narrative')
                    ),
                    metadata_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('prepared', 'visible', 'retired', 'quarantined')
                    ),
                    created_at TEXT NOT NULL,
                    activated_at TEXT,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id),
                    FOREIGN KEY(source_id) REFERENCES sources(source_id)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_read_results_source_status "
                "ON narrative_read_results(document_id, source_id, status, created_at)"
            )

        CatalogStore._seed_fingerprint_state(connection)

        if recorded in _UPGRADEABLE_SCHEMA_VERSIONS:
            connection.execute(
                "UPDATE catalog_meta SET value=? WHERE key='schema_version'",
                (CATALOG_SCHEMA_VERSION,),
            )

    @staticmethod
    def _seed_fingerprint_state(connection: sqlite3.Connection) -> None:
        """Insert a fingerprint-state row for every document lacking one.

        Seed rule (§12.3 rules 2-3): non-NULL fingerprint → ``completed``; NULL
        → ``pending``. Idempotent: documents that already have a state row are
        left untouched. Only documents with a primary source are seeded (a
        document without a primary source has no SHA to bind the state to).
        """
        now = _utc_iso()
        connection.execute(
            """
            INSERT INTO document_fingerprint_state
                (document_id, source_id, source_sha256, status, attempt_count,
                 terminal_reason, last_error_code, last_error_message_redacted,
                 normalizer_version, last_attempt_at, next_retry_at, updated_at)
            SELECT d.document_id, d.primary_source_id, s.content_sha256,
                   CASE WHEN d.text_fingerprint IS NOT NULL THEN 'completed'
                        ELSE 'pending' END,
                   CASE WHEN d.text_fingerprint IS NOT NULL THEN 1 ELSE 0 END,
                   NULL, NULL, NULL, ?,
                   CASE WHEN d.text_fingerprint IS NOT NULL THEN ? ELSE NULL END,
                   NULL, ?
            FROM documents d
            JOIN sources s ON s.source_id = d.primary_source_id
            WHERE NOT EXISTS (
                SELECT 1 FROM document_fingerprint_state st
                WHERE st.document_id = d.document_id
            )
            """,
            (NORMALIZER_VERSION, now, now),
        )

    def existing_group_locations(
        self, root_id: str, relative_paths: set[str] | None,
    ) -> dict[str, sqlite3.Row]:
        """Find that root's registered locations without widening an explicit group."""
        columns = "relative_path,source_id,document_id,observed_size,observed_mtime_ns,manifest_json,location_status,error"
        if relative_paths is None:
            rows = self.fetchall(f"SELECT {columns} FROM locations WHERE root_id=?", (root_id,))
        else:
            rows = []
            paths = sorted(relative_paths)
            # Bounded SQL parameters; no full-root SELECT followed by Python filtering.
            for start in range(0, len(paths), 500):
                part = paths[start:start + 500]
                marks = ",".join("?" for _ in part)
                rows.extend(self.fetchall(
                    f"SELECT {columns} FROM locations WHERE root_id=? AND relative_path IN ({marks})",
                    (root_id, *part),
                ))
        return {row["relative_path"]: row for row in rows}

    def status(self) -> dict[str, int]:
        counts = {
            "sources": "SELECT COUNT(*) FROM sources",
            "documents": "SELECT COUNT(*) FROM documents",
            "active_locations": "SELECT COUNT(*) FROM locations WHERE location_status='active'",
            "missing_locations": "SELECT COUNT(*) FROM locations WHERE location_status='missing'",
            "normalized_artifacts": "SELECT COUNT(*) FROM artifacts WHERE artifact_role='normalized'",
            "summary_artifacts": "SELECT COUNT(*) FROM artifacts WHERE artifact_role='summary'",
            "llm_summary_artifacts": (
                "SELECT COUNT(*) FROM artifacts WHERE artifact_role='summary' "
                "AND generator_name='source_catalog_llm_summary'"
            ),
            "evidence_spans": "SELECT COUNT(*) FROM evidence_spans",
        }
        with self._read_session(snapshot=True) as reader:
            return {
                key: int(row[0]) if (row := reader.fetchone(sql)) is not None else 0
                for key, sql in counts.items()
            }

    def scan_health(self) -> dict[str, Any]:
        """Return scan-run health diagnostics from the catalog."""
        with self._read_session(snapshot=True) as reader:
            runs = reader.fetchall(
                "SELECT * FROM scan_runs ORDER BY started_at DESC,rowid DESC LIMIT 20"
            )
            latest_running = None
            latest_completed = None
            interrupted_count = 0
            for r in runs:
                if r["status"] == "running" and latest_running is None:
                    latest_running = {
                        "run_id": r["run_id"],
                        "started_at": r["started_at"],
                        "status": "running",
                    }
                if (
                    r["status"] in {"completed", "completed_with_errors"}
                    and latest_completed is None
                ):
                    latest_completed = {
                        "run_id": r["run_id"],
                        "started_at": r["started_at"],
                        "completed_at": r["completed_at"],
                        "status": r["status"],
                    }
                if r["status"] == "interrupted":
                    interrupted_count += 1
            stale_running = (
                latest_running is not None
                and latest_completed is not None
                and (
                    latest_running["started_at"]
                    > latest_completed.get("completed_at", "")
                )
            ) or (latest_running is not None and latest_completed is None)
            return {
                "latest_running_scan": latest_running,
                "last_completed_scan": latest_completed,
                "stale_running_scan": stale_running,
                "recent_interrupted_count": interrupted_count,
                "total_runs": len(runs),
            }

    def artifact_health(self) -> dict[str, Any]:
        """Return artifact health diagnostics."""
        with self._read_session(snapshot=True) as reader:
            artifacts = reader.fetchone("SELECT COUNT(*) FROM artifacts")
            evidence = reader.fetchone("SELECT COUNT(*) FROM evidence_spans")
        artifact_rows = int(artifacts[0]) if artifacts is not None else 0
        return {
            "artifact_rows": artifact_rows,
            "evidence_span_rows": int(evidence[0]) if evidence is not None else 0,
            "artifact_index_empty": artifact_rows == 0,
        }

    # ------------------------------------------------------------------
    # Fingerprint persistent state (CW-2.28 §12.3)
    # ------------------------------------------------------------------

    def fingerprint_state_counts(self) -> dict[str, int]:
        """Return ``{status: count}`` over all documents with a primary source.

        Documents with no ``document_fingerprint_state`` row yet are counted as
        ``pending`` (§12.3 rule 1: a newly seen document is implicitly pending
        until first processed).
        """
        rows = self.fetchall(
            """
            SELECT COALESCE(st.status, 'pending') AS status, COUNT(*) AS c
            FROM documents d
            LEFT JOIN document_fingerprint_state st ON st.document_id = d.document_id
            WHERE d.primary_source_id IS NOT NULL
            GROUP BY COALESCE(st.status, 'pending')
            """
        )
        return {str(row["status"]): int(row["c"]) for row in rows}

    def select_fingerprint_batch(
        self, *, limit: int | None, now_iso: str
    ) -> list[sqlite3.Row]:
        """Dispatch the next fingerprint batch (§12.3 rule 9).

        Selects documents whose fingerprint state is ``pending`` (including
        documents that have no state row yet — they are implicitly pending) plus
        ``retryable_failed`` rows whose backoff has expired. Terminal and
        completed rows are never re-selected. ``limit=None`` selects the whole
        due backlog.
        """
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive or None")
        base_sql = f"""
            SELECT d.document_id, d.primary_source_id AS source_id,
                   s.content_sha256 AS source_sha256,
                   COALESCE(st.attempt_count, 0) AS attempt_count
            FROM documents d
            JOIN sources s ON s.source_id = d.primary_source_id
            LEFT JOIN document_fingerprint_state st ON st.document_id = d.document_id
            WHERE st.document_id IS NULL
               OR st.status='pending'
               OR (st.status='retryable_failed'
                   AND (st.next_retry_at IS NULL OR st.next_retry_at <= ?))
            ORDER BY {processing_priority_sql("d")}, d.document_id
            """
        if limit is None:
            return self.fetchall(base_sql, (now_iso,))
        return self.fetchall(base_sql + " LIMIT ?", (now_iso, limit))

    def read_fingerprint_location(
        self, *, document_id: str, source_id: str,
    ) -> FingerprintSourceLocation | None:
        """Read the current first-ranked original location for a fingerprint job."""
        try:
            rows = self.fetchall(
                """SELECT l.*,r.path AS root_path FROM locations l JOIN roots r ON r.root_id=l.root_id
                WHERE l.document_id=? AND l.location_status='active' AND l.role='original_primary'
                AND l.source_id=? ORDER BY r.priority,l.relative_path""",
                (document_id, source_id),
            )
        except sqlite3.Error as exc:
            raise FingerprintLocationReadError(str(exc), error_type=type(exc).__name__) from exc
        if not rows:
            return None
        row = rows[0]
        return FingerprintSourceLocation(
            absolute_path=row["absolute_path"],
            root_path=row["root_path"],
            manifest_json=row["manifest_json"],
        )

    def record_fingerprint_outcome(
        self,
        *,
        document_id: str,
        source_id: str,
        source_sha256: str,
        fingerprint: str | None,
        status: str,
        attempt_count: int,
        terminal_reason: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        next_retry_at: str | None = None,
        normalizer_version: str = NORMALIZER_VERSION,
        updated_at: str | None = None,
    ) -> None:
        """Atomically write a fingerprint outcome (§12.3 rule 10).

        Updates ``documents.text_fingerprint`` and upserts the matching
        ``document_fingerprint_state`` row in a single transaction so a crash
        between them cannot leave the two tables inconsistent. The UPSERT also
        covers documents that have no state row yet (newly scanned).
        """
        try:
            FingerprintStatus(status)
        except ValueError as exc:
            raise ValueError(f"invalid fingerprint status: {status!r}") from exc
        stamp = updated_at or _utc_iso()
        with self.transaction() as connection:
            connection.execute(
                "UPDATE documents SET text_fingerprint=? WHERE document_id=?",
                (fingerprint, document_id),
            )
            connection.execute(
                """
                INSERT INTO document_fingerprint_state
                    (document_id, source_id, source_sha256, status, attempt_count,
                     terminal_reason, last_error_code, last_error_message_redacted,
                     normalizer_version, last_attempt_at, next_retry_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id) DO UPDATE SET
                    status=excluded.status,
                    attempt_count=excluded.attempt_count,
                    terminal_reason=excluded.terminal_reason,
                    last_error_code=excluded.last_error_code,
                    last_error_message_redacted=excluded.last_error_message_redacted,
                    normalizer_version=excluded.normalizer_version,
                    last_attempt_at=excluded.last_attempt_at,
                    next_retry_at=excluded.next_retry_at,
                    updated_at=excluded.updated_at
                """,
                (
                    document_id,
                    source_id,
                    source_sha256,
                    status,
                    attempt_count,
                    terminal_reason,
                    error_code,
                    _redact_message(error_message),
                    normalizer_version,
                    stamp,
                    next_retry_at,
                    stamp,
                ),
            )

    def fingerprint_status(self, *, now_iso: str) -> dict[str, int]:
        """Return global fingerprint backlog counts for status/UI (§12.3 rule 11)."""
        counts = self.fingerprint_state_counts()
        pending = counts.get("pending", 0)
        completed = counts.get("completed", 0)
        unsupported_terminal = counts.get("unsupported_terminal", 0)
        retryable_failed = counts.get("retryable_failed", 0)
        failed_terminal = counts.get("failed_terminal", 0)
        due_retry_row = self.fetchone(
            """SELECT COUNT(*) AS c FROM document_fingerprint_state
               WHERE status='retryable_failed'
               AND (next_retry_at IS NULL OR next_retry_at <= ?)""",
            (now_iso,),
        )
        due_retry = int(due_retry_row["c"]) if due_retry_row else 0
        terminal = unsupported_terminal + failed_terminal
        return {
            "eligible": pending + due_retry,
            "pending": pending,
            "due_retry": due_retry,
            "completed": completed,
            "terminal": terminal,
            "unsupported_terminal": unsupported_terminal,
            "retryable_failed": retryable_failed,
            "failed_terminal": failed_terminal,
        }


def _redact_message(message: str | None) -> str | None:
    """Truncate and sanitize an error message before persisting it."""
    if not message:
        return None
    truncated = str(message).strip()
    if len(truncated) > 200:
        truncated = truncated[:200]
    return truncated


__all__ = ["CatalogStore", "canonical_json", "read_pipeline_status"]
