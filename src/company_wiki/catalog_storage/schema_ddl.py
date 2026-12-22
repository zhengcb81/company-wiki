"""Single authoritative SQLite DDL owner for catalog, assertions, and financial statements."""

from __future__ import annotations

FINANCIAL_STATEMENTS_SCHEMA_NOTE = "catalog 1.4.0: statements with ordered content observations"

# Optional lineage projection created only by the archive writer. Keeping it
# out of the base DDL preserves the required shape of existing 1.4 stores.
FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL = """
CREATE TABLE IF NOT EXISTS financial_statement_observation_sources (
    observation_id INTEGER PRIMARY KEY REFERENCES financial_statement_observations(observation_id),
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    provider_update_time TEXT,
    provider_rType TEXT
)
"""

FINANCIAL_STATEMENTS_DDL = """
CREATE TABLE IF NOT EXISTS financial_statement_versions (
    statement_version_id TEXT PRIMARY KEY,
    entity TEXT NOT NULL,
    market TEXT NOT NULL,
    security_id TEXT NOT NULL,
    exchange TEXT NOT NULL,
    code TEXT NOT NULL,
    provider TEXT NOT NULL,
    statement_type TEXT NOT NULL CHECK (
        statement_type IN ('income_statement', 'balance_sheet', 'cash_flow')
    ),
    period_end TEXT NOT NULL,
    period_kind TEXT NOT NULL CHECK (
        period_kind IN ('annual', 'semi_annual', 'q1', 'q3')
    ),
    period_start TEXT,
    consolidation TEXT NOT NULL CHECK (
        consolidation IN ('consolidated', 'parent', 'unknown')
    ),
    currency TEXT,
    provider_rType TEXT,
    provider_publish_date TEXT,
    provider_update_time TEXT,
    provider_is_audit TEXT,
    provider_data_source TEXT,
    provider_date_description TEXT,
    provider_report_date_type INTEGER,
    canonical_report_sha256 TEXT NOT NULL,
    normalizer_version TEXT NOT NULL,
    source_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    source_url TEXT,
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    quality_flags_json TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_checked_at TEXT,
    UNIQUE (
        security_id, provider, statement_type, period_end, consolidation,
        canonical_report_sha256
    ),
    FOREIGN KEY(source_id) REFERENCES sources(source_id),
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);
CREATE INDEX IF NOT EXISTS idx_finstat_versions_query
ON financial_statement_versions(security_id, statement_type, period_end);
CREATE INDEX IF NOT EXISTS idx_finstat_versions_source
ON financial_statement_versions(source_id);
CREATE TABLE IF NOT EXISTS financial_statement_observations (
    observation_id INTEGER PRIMARY KEY,
    statement_version_id TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    order_verified INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY(statement_version_id)
        REFERENCES financial_statement_versions(statement_version_id)
);
CREATE INDEX IF NOT EXISTS idx_finstat_observation_version
ON financial_statement_observations(statement_version_id, observed_at);
-- Pre-release 1.3 captures remain readable; their within-second ordering was
-- never recorded. Do not pretend a hash ordering proves an observation order.
INSERT INTO financial_statement_observations(statement_version_id, observed_at, order_verified)
SELECT v.statement_version_id, v.captured_at, 0
FROM financial_statement_versions v
WHERE NOT EXISTS (SELECT 1 FROM financial_statement_observations o
                  WHERE o.statement_version_id=v.statement_version_id)
ORDER BY v.captured_at, v.statement_version_id;
CREATE TABLE IF NOT EXISTS financial_statement_values (
    statement_version_id TEXT NOT NULL,
    row_ordinal INTEGER NOT NULL CHECK (row_ordinal >= 1),
    provider_field TEXT NOT NULL,
    label TEXT NOT NULL,
    raw_value TEXT,
    value_decimal TEXT,
    value_kind TEXT NOT NULL CHECK (
        value_kind IN ('numeric', 'null', 'empty', 'non_numeric', 'group')
    ),
    unit TEXT,
    scale INTEGER,
    provider_precision TEXT,
    json_pointer TEXT NOT NULL,
    item_group_no INTEGER,
    item_display_type INTEGER,
    quality_flags_json TEXT NOT NULL,
    PRIMARY KEY (statement_version_id, row_ordinal),
    FOREIGN KEY (statement_version_id)
        REFERENCES financial_statement_versions(statement_version_id)
);
CREATE INDEX IF NOT EXISTS idx_finstat_values_field
ON financial_statement_values(statement_version_id, provider_field);
CREATE TABLE IF NOT EXISTS financial_statement_coverage (
    security_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    statement_type TEXT NOT NULL,
    advertised_report_count INTEGER,
    observed_periods INTEGER NOT NULL,
    first_period_end TEXT,
    last_period_end TEXT,
    terminal_reason TEXT,
    fetched_from TEXT,
    fetched_to TEXT,
    last_http_requests INTEGER,
    last_response_bytes INTEGER,
    observed_at TEXT NOT NULL,
    PRIMARY KEY (security_id, provider, statement_type)
);
"""

ASSERTION_V2_COLUMNS: dict[str, str] = {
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

SOURCE_METADATA_ASSERTIONS_DDL = """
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


CATALOG_CORE_DDL = (
    """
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
CREATE INDEX IF NOT EXISTS idx_documents_status_kind ON documents(source_status, document_kind);
CREATE INDEX IF NOT EXISTS idx_document_entities_doc ON document_entities(document_id, entity_id);
CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_locations_root_role_status ON locations(root_id, role, location_status);
CREATE INDEX IF NOT EXISTS idx_artifacts_document ON artifacts(document_id);
CREATE INDEX IF NOT EXISTS idx_llm_summary_failures_retry
ON llm_summary_failures(generator_name, generator_version, retry_after);
CREATE INDEX IF NOT EXISTS idx_spans_document ON evidence_spans(document_id);
"""
    + SOURCE_METADATA_ASSERTIONS_DDL
    + """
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
);
CREATE INDEX IF NOT EXISTS idx_producer_events_document
    ON producer_events(document_id);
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
    + FINANCIAL_STATEMENTS_DDL
)

__all__ = [
    "ASSERTION_V2_COLUMNS",
    "CATALOG_CORE_DDL",
    "FINANCIAL_STATEMENTS_DDL",
    "FINANCIAL_STATEMENTS_SCHEMA_NOTE",
    "FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL",
    "SOURCE_METADATA_ASSERTIONS_DDL",
    "ensure_assertion_v2_columns",
]
