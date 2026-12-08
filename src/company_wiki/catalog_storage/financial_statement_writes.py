"""Financial statement version, value, observation and coverage SQL.

Publishing is idempotent by business identity: identical normalized content
reuses the stored version and only refreshes provider freshness observations,
while changed content appends a new version.  These statements run inside the
caller's catalog transaction; the identity rules and the value objects stay
with the financial-statement repository.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import sqlite3
from typing import Any


__all__ = [
    "insert_observation_source",
    "insert_statement_observation",
    "insert_statement_values",
    "insert_statement_version",
    "select_archived_observation",
    "select_observation_transition",
    "select_source_content",
    "select_statement_version_by_content",
    "select_statement_version_ids",
    "touch_statement_versions",
    "update_statement_last_checked",
    "upsert_coverage_observation",
]


_STATEMENT_VERSION_COLUMNS = (
    "statement_version_id",
    "entity",
    "market",
    "security_id",
    "exchange",
    "code",
    "provider",
    "statement_type",
    "period_end",
    "period_kind",
    "period_start",
    "consolidation",
    "currency",
    "provider_rType",
    "provider_publish_date",
    "provider_update_time",
    "provider_is_audit",
    "provider_data_source",
    "provider_date_description",
    "provider_report_date_type",
    "canonical_report_sha256",
    "normalizer_version",
    "source_id",
    "document_id",
    "source_url",
    "row_count",
    "quality_flags_json",
    "captured_at",
    "first_seen_at",
)


def select_statement_version_ids(
    connection: sqlite3.Connection, version_ids: Sequence[str],
) -> list[Any]:
    """Return one row-or-``None`` per requested id, in the caller's order."""
    return [
        connection.execute(
            "SELECT statement_version_id FROM financial_statement_versions "
            "WHERE statement_version_id=?", (key,)
        ).fetchone()
        for key in version_ids
    ]


def touch_statement_versions(
    connection: sqlite3.Connection,
    version_ids: Sequence[str],
    *,
    retrieved_at: str,
) -> None:
    """Refresh ``last_checked_at`` for already-stored versions."""
    connection.executemany(
        "UPDATE financial_statement_versions SET last_checked_at=? "
        "WHERE statement_version_id=?",
        [(retrieved_at, key) for key in version_ids],
    )


def select_observation_transition(
    connection: sqlite3.Connection, version_id: str,
) -> Any | None:
    """Return the latest observation for the same logical report identity."""
    return connection.execute("""
        SELECT o.statement_version_id, o.order_verified FROM financial_statement_observations o
        JOIN financial_statement_versions v USING(statement_version_id)
        JOIN financial_statement_versions wanted
          ON wanted.statement_version_id=? AND v.security_id=wanted.security_id
         AND v.provider=wanted.provider AND v.statement_type=wanted.statement_type
         AND v.period_end=wanted.period_end AND v.consolidation=wanted.consolidation
        ORDER BY rtrim(o.observed_at, 'Z') DESC, o.observation_id DESC LIMIT 1
    """, (version_id,)).fetchone()


def insert_statement_observation(
    connection: sqlite3.Connection,
    *,
    version_id: str,
    observed_at: str,
    order_verified: bool,
) -> None:
    """Append one logical-report transition observation."""
    connection.execute(
        "INSERT INTO financial_statement_observations "
        "(statement_version_id,observed_at,order_verified) VALUES (?,?,?)",
        (version_id, observed_at, int(order_verified)),
    )


def select_statement_version_by_content(
    connection: sqlite3.Connection,
    *,
    security_id: str,
    provider: str,
    statement_type: str,
    period_end: str,
    consolidation: str,
    canonical_report_sha256: str,
) -> Any | None:
    """Return the stored version with this exact business identity."""
    return connection.execute(
        """
        SELECT statement_version_id FROM financial_statement_versions
        WHERE security_id=? AND provider=? AND statement_type=?
          AND period_end=? AND consolidation=?
          AND canonical_report_sha256=?
        """,
        (
            security_id,
            provider,
            statement_type,
            period_end,
            consolidation,
            canonical_report_sha256,
        ),
    ).fetchone()


def update_statement_last_checked(
    connection: sqlite3.Connection,
    version_id: str,
    *,
    retrieved_at: str,
) -> None:
    """Refresh one version's provider freshness observation."""
    connection.execute(
        "UPDATE financial_statement_versions SET last_checked_at=? "
        "WHERE statement_version_id=?",
        (retrieved_at, version_id),
    )


def insert_statement_version(
    connection: sqlite3.Connection, values: Mapping[str, Any],
) -> None:
    """Insert one normalized statement version row."""
    marks = ",".join("?" for _ in _STATEMENT_VERSION_COLUMNS)
    connection.execute(
        f"""
        INSERT INTO financial_statement_versions (
            statement_version_id, entity, market, security_id, exchange,
            code, provider, statement_type, period_end, period_kind,
            period_start, consolidation, currency, provider_rType,
            provider_publish_date, provider_update_time, provider_is_audit,
            provider_data_source, provider_date_description,
            provider_report_date_type, canonical_report_sha256,
            normalizer_version, source_id, document_id, source_url,
            row_count, quality_flags_json, captured_at, first_seen_at
        ) VALUES ({marks})
        """,
        tuple(values[column] for column in _STATEMENT_VERSION_COLUMNS),
    )


def insert_statement_values(
    connection: sqlite3.Connection, rows: Sequence[Sequence[Any]],
) -> None:
    """Insert the normalized value rows of one statement version."""
    connection.executemany(
        """
        INSERT INTO financial_statement_values (
            statement_version_id, row_ordinal, provider_field, label,
            raw_value, value_decimal, value_kind, unit, scale,
            provider_precision, json_pointer, item_group_no,
            item_display_type, quality_flags_json
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )


def select_archived_observation(
    connection: sqlite3.Connection,
    *,
    version_id: str,
    observed_at: str,
    source_id: str,
    document_id: str,
) -> Any | None:
    """Return an existing observation for this exact evidence pair."""
    return connection.execute("""
        SELECT 1 FROM financial_statement_observations AS o
        JOIN financial_statement_observation_sources AS captured USING (observation_id)
        WHERE o.statement_version_id=? AND o.observed_at=?
          AND captured.source_id=? AND captured.document_id=?
    """, (version_id, observed_at, source_id, document_id)).fetchone()


def insert_statement_observation_returning_id(
    connection: sqlite3.Connection,
    *,
    version_id: str,
    observed_at: str,
) -> int | None:
    """Append an archived observation and return its new row id.

    The driver's ``lastrowid`` is returned unchanged: a ``None`` therefore binds
    as SQL NULL exactly as the pre-migration caller did, rather than being
    silently coerced to ``0``.
    """
    cursor = connection.execute("""
        INSERT INTO financial_statement_observations (statement_version_id, observed_at, order_verified)
        VALUES (?, ?, 1)
    """, (version_id, observed_at))
    return cursor.lastrowid


def insert_observation_source(
    connection: sqlite3.Connection,
    *,
    observation_id: int | None,
    source_id: str,
    document_id: str,
    provider_update_time: str | None,
    provider_rType: str | None,
) -> None:
    """Bind one archived observation to the exact provider page evidence."""
    connection.execute("""
        INSERT INTO financial_statement_observation_sources
            (observation_id, source_id, document_id, provider_update_time, provider_rType)
        VALUES (?, ?, ?, ?, ?)
    """, (observation_id, source_id, document_id, provider_update_time, provider_rType))


def select_source_content(
    connection: sqlite3.Connection, source_id: str,
) -> Any | None:
    """Return the registered content hash and byte size of one source."""
    return connection.execute(
        "SELECT content_sha256, byte_size FROM sources WHERE source_id=?",
        (source_id,),
    ).fetchone()


def upsert_coverage_observation(
    connection: sqlite3.Connection,
    *,
    security_id: str,
    provider: str,
    statement_type: str,
    advertised_report_count: int | None,
    observed_periods: int,
    first_period_end: str | None,
    last_period_end: str | None,
    terminal_reason: str,
    fetched_from: str | None,
    fetched_to: str | None,
    http_requests: int,
    response_bytes: int,
    observed_at: str,
) -> None:
    """Persist one fetch envelope for a security/provider/statement scope."""
    connection.execute(
        """
        INSERT INTO financial_statement_coverage (
            security_id, provider, statement_type, advertised_report_count,
            observed_periods, first_period_end, last_period_end,
            terminal_reason, fetched_from, fetched_to,
            last_http_requests, last_response_bytes, observed_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(security_id, provider, statement_type) DO UPDATE SET
            advertised_report_count=excluded.advertised_report_count,
            observed_periods=excluded.observed_periods,
            first_period_end=excluded.first_period_end,
            last_period_end=excluded.last_period_end,
            terminal_reason=excluded.terminal_reason,
            fetched_from=excluded.fetched_from,
            fetched_to=excluded.fetched_to,
            last_http_requests=excluded.last_http_requests,
            last_response_bytes=excluded.last_response_bytes,
            observed_at=excluded.observed_at
        """,
        (
            security_id,
            provider,
            statement_type,
            advertised_report_count,
            observed_periods,
            first_period_end,
            last_period_end,
            terminal_reason,
            fetched_from,
            fetched_to,
            http_requests,
            response_bytes,
            observed_at,
        ),
    )
