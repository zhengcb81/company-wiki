"""Persistence and query for financial statement versions/values.

Publishing is idempotent by business identity: same normalized content reuses
the stored version and only refreshes provider freshness observations; changed
content keeps the old version and adds a new one. Query paths never create or
migrate a catalog — the read-only helper opens ``mode=ro`` and returns named
gaps when the database or the long tables are missing.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence, Protocol

from company_wiki.catalog_storage import (
    FinancialStatementReads,
    StatementReadError as StatementReadError,
    query_financial_statements_readonly as query_financial_statements_readonly,
)

from ..store import CatalogStore
from .normalize import NormalizedReport
from .contracts import SINA_PROVIDER_ID
from .schema import FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL

@dataclass(frozen=True)
class StatementSecurity:
    """One resolved issuer identity; no directory or file semantics."""

    entity: str
    market: str
    security_id: str
    exchange: str
    code: str


@dataclass(frozen=True)
class StatementSource:
    """The committed provider page backing a set of statement versions."""

    source_id: str
    document_id: str
    content_sha256: str
    page_number: int
    url: str
    provider: str = SINA_PROVIDER_ID


@dataclass(frozen=True)
class PublishOutcome:
    new_version_ids: tuple[str, ...] = ()
    reused_version_ids: tuple[str, ...] = ()


def statement_version_id(
    *, security_id: str, provider: str, report: NormalizedReport
) -> str:
    key = canonical_json_bytes(
        {
            "security_id": security_id,
            "provider": provider,
            "statement_type": report.statement_type,
            "period_end": report.period_end,
            "consolidation": report.consolidation,
            "canonical_report_sha256": report.report_hash,
        }
    )
    return "fsv-" + hashlib.sha256(key).hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


class _StatementDatabase(Protocol):
    @property
    def database_path(self) -> Path: ...


class FinancialStatementRepository(FinancialStatementReads):
    """Publish statement data and read it through the storage owner's snapshots."""

    def __init__(self, store: _StatementDatabase):
        super().__init__(store.database_path, timeout=30.0 if isinstance(store, CatalogStore) else 5.0)
        self.store = store

    def _writable_store(self) -> CatalogStore:
        if not isinstance(self.store, CatalogStore):
            raise TypeError("statement reader cannot publish")
        return self.store

    def reuse_known_reports(self, *, security_id: str, reports: Sequence[NormalizedReport],
                           retrieved_at: str, provider_observed: bool = True) -> PublishOutcome | None:
        ids = [statement_version_id(security_id=security_id, provider=SINA_PROVIDER_ID, report=r) for r in reports]
        if not ids:
            return None
        with self._writable_store().transaction() as connection:
            known = [connection.execute("SELECT statement_version_id FROM financial_statement_versions "
                     "WHERE statement_version_id=?", (key,)).fetchone() for key in ids]
            if not all(known):
                return None
            if provider_observed:
                connection.executemany("UPDATE financial_statement_versions SET last_checked_at=? "
                                       "WHERE statement_version_id=?", [(retrieved_at,key) for key in ids])
                for key in ids:
                    self._observe_transition(connection, key, retrieved_at)
        return PublishOutcome(reused_version_ids=tuple(ids))

    @staticmethod
    def _observe_transition(connection: sqlite3.Connection, version_id: str, observed_at: str,
                            *, order_verified: bool = True) -> None:
        """Append a tiny observation only when the logical report changes.

        Returning to an older business version is a new observation, not a
        mutation of that version's original source/capture. Row sequence makes
        same-second transitions deterministic without timestamp fabrication.
        """
        current = connection.execute("""
            SELECT o.statement_version_id, o.order_verified FROM financial_statement_observations o
            JOIN financial_statement_versions v USING(statement_version_id)
            JOIN financial_statement_versions wanted
              ON wanted.statement_version_id=? AND v.security_id=wanted.security_id
             AND v.provider=wanted.provider AND v.statement_type=wanted.statement_type
             AND v.period_end=wanted.period_end AND v.consolidation=wanted.consolidation
            ORDER BY rtrim(o.observed_at, 'Z') DESC, o.observation_id DESC LIMIT 1
        """, (version_id,)).fetchone()
        if (current is None or current["statement_version_id"] != version_id
                or order_verified and not current["order_verified"]):
            connection.execute("INSERT INTO financial_statement_observations "
                "(statement_version_id,observed_at,order_verified) VALUES (?,?,?)",
                (version_id, observed_at, int(order_verified)))

    # -- publish -----------------------------------------------------------

    def publish_reports(
        self,
        *,
        security: StatementSecurity,
        source: StatementSource,
        reports: Sequence[NormalizedReport],
        retrieved_at: str,
        provider_observed: bool = True,
        archived_observation: bool = False,
    ) -> PublishOutcome:
        if not reports:
            return PublishOutcome()
        with self._writable_store().transaction() as connection:
            self._require_source(connection, source)
            if archived_observation:
                # Older 1.4 catalogs gain this optional table only on a writer.
                connection.execute(FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL)
            new_ids: list[str] = []
            reused_ids: list[str] = []
            for report in reports:
                version_id = statement_version_id(
                    security_id=security.security_id,
                    provider=source.provider,
                    report=report,
                )
                existing = connection.execute(
                    """
                    SELECT statement_version_id FROM financial_statement_versions
                    WHERE security_id=? AND provider=? AND statement_type=?
                      AND period_end=? AND consolidation=?
                      AND canonical_report_sha256=?
                    """,
                    (
                        security.security_id,
                        source.provider,
                        report.statement_type,
                        report.period_end,
                        report.consolidation,
                        report.report_hash,
                    ),
                ).fetchone()
                if existing is not None:
                    # Same business content: refresh provider observations only.
                    if archived_observation:
                        self._record_archived_observation(
                            connection, existing["statement_version_id"], retrieved_at, source, report,
                        )
                    elif provider_observed:
                        connection.execute(
                            "UPDATE financial_statement_versions SET last_checked_at=? "
                            "WHERE statement_version_id=?",
                            (retrieved_at, existing["statement_version_id"]),
                        )
                        self._observe_transition(connection, existing["statement_version_id"], retrieved_at)
                    reused_ids.append(existing["statement_version_id"])
                    continue
                connection.execute(
                    """
                    INSERT INTO financial_statement_versions (
                        statement_version_id, entity, market, security_id, exchange,
                        code, provider, statement_type, period_end, period_kind,
                        period_start, consolidation, currency, provider_rType,
                        provider_publish_date, provider_update_time, provider_is_audit,
                        provider_data_source, provider_date_description,
                        provider_report_date_type, canonical_report_sha256,
                        normalizer_version, source_id, document_id, source_url,
                        row_count, quality_flags_json, captured_at, first_seen_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        version_id,
                        security.entity,
                        security.market,
                        security.security_id,
                        security.exchange,
                        security.code,
                        source.provider,
                        report.statement_type,
                        report.period_end,
                        report.period_kind,
                        report.period_start,
                        report.consolidation,
                        report.currency,
                        report.provider_rType,
                        report.provider_publish_date,
                        report.provider_update_time,
                        report.provider_is_audit,
                        report.provider_data_source,
                        report.provider_date_description,
                        report.provider_report_date_type,
                        report.report_hash,
                        report.normalizer_version,
                        source.source_id,
                        source.document_id,
                        source.url,
                        len(report.rows),
                        canonical_json_bytes(list(report.quality_flags)).decode("utf-8"),
                        retrieved_at,
                        retrieved_at,
                    ),
                )
                connection.executemany(
                    """
                    INSERT INTO financial_statement_values (
                        statement_version_id, row_ordinal, provider_field, label,
                        raw_value, value_decimal, value_kind, unit, scale,
                        provider_precision, json_pointer, item_group_no,
                        item_display_type, quality_flags_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    [
                        (
                            version_id,
                            row.row_ordinal,
                            row.provider_field,
                            row.label,
                            row.raw_value,
                            row.value_decimal,
                            row.value_kind,
                            row.unit,
                            row.scale,
                            row.provider_precision,
                            row.json_pointer,
                            row.item_group_no,
                            row.item_display_type,
                            canonical_json_bytes(list(row.quality_flags)).decode("utf-8"),
                        )
                        for row in report.rows
                    ],
                )
                new_ids.append(version_id)
                if archived_observation:
                    self._record_archived_observation(connection, version_id, retrieved_at, source, report)
                else:
                    self._observe_transition(connection, version_id, retrieved_at, order_verified=provider_observed)
            return PublishOutcome(
                new_version_ids=tuple(new_ids), reused_version_ids=tuple(reused_ids)
            )

    @staticmethod
    def _record_archived_observation(
        connection: sqlite3.Connection, version_id: str, observed_at: str,
        source: StatementSource, report: NormalizedReport,
    ) -> None:
        # An archive can corroborate the same normalized version from other
        # original bytes or at an earlier time. Keep this exact evidence pair.
        known = connection.execute("""
            SELECT 1 FROM financial_statement_observations AS o
            JOIN financial_statement_observation_sources AS captured USING (observation_id)
            WHERE o.statement_version_id=? AND o.observed_at=?
              AND captured.source_id=? AND captured.document_id=?
        """, (version_id, observed_at, source.source_id, source.document_id)).fetchone()
        if known is not None:
            return
        observation = connection.execute("""
            INSERT INTO financial_statement_observations (statement_version_id, observed_at, order_verified)
            VALUES (?, ?, 1)
        """, (version_id, observed_at))
        connection.execute("""
            INSERT INTO financial_statement_observation_sources
                (observation_id, source_id, document_id, provider_update_time, provider_rType)
            VALUES (?, ?, ?, ?, ?)
        """, (observation.lastrowid, source.source_id, source.document_id,
              report.provider_update_time, report.provider_rType))

    @staticmethod
    def _require_source(connection: sqlite3.Connection, source: StatementSource) -> None:
        source_row = connection.execute(
            "SELECT content_sha256, byte_size FROM sources WHERE source_id=?",
            (source.source_id,),
        ).fetchone()
        if source_row is None:
            raise ValueError(
                "provider page source is not registered in the catalog"
            )
        if source_row["content_sha256"] != source.content_sha256:
            raise ValueError("provider page source SHA does not match registration")

    def record_coverage_observation(
        self,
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
        """Persist the fetch envelope with the observation.

        ``fetched_from`` is NULL when the fetch exhausted the provider's older
        history (end_of_data) — i.e. the older direction is covered for any
        future range. ``fetched_to`` is the request's upper bound that this
        exhausted envelope answered (W19-R10).
        """
        with self._writable_store().transaction() as connection:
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

__all__ = [
    "FinancialStatementRepository",
    "PublishOutcome",
    "StatementSecurity",
    "StatementSource",
    "query_financial_statements_readonly",
    "statement_version_id",
]
