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
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Protocol, Sequence

from company_wiki.catalog_storage import (
    FinancialStatementReads,
    StatementReadError as StatementReadError,
    insert_observation_source,
    insert_statement_observation,
    insert_statement_observation_returning_id,
    insert_statement_values,
    insert_statement_version,
    query_financial_statements_readonly as query_financial_statements_readonly,
    select_archived_observation,
    select_observation_transition,
    select_source_content,
    select_statement_version_by_content,
    select_statement_version_ids,
    touch_statement_versions,
    update_statement_last_checked,
    upsert_coverage_observation,
)

from ..store import CatalogStore
from .normalize import NormalizedReport
from .contracts import SINA_PROVIDER_ID
from .schema import FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL

if TYPE_CHECKING:
    import sqlite3

@dataclass(frozen=True)
class StatementSecurity:
    """One resolved issuer identity; no directory or file semantics."""

    entity: str
    market: str
    security_id: str
    exchange: str
    code: str
    identifiers: Mapping[str, str] = field(default_factory=dict)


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

    def reuse_known_reports(
        self,
        *,
        security_id: str,
        reports: Sequence[NormalizedReport],
        retrieved_at: str,
        provider_observed: bool = True,
        provider: str = SINA_PROVIDER_ID,
    ) -> PublishOutcome | None:
        ids = [
            statement_version_id(
                security_id=security_id, provider=provider, report=r
            )
            for r in reports
        ]
        if not ids:
            return None
        with self._writable_store().transaction() as connection:
            known = select_statement_version_ids(connection, ids)
            if not all(known):
                return None
            if provider_observed:
                touch_statement_versions(connection, ids, retrieved_at=retrieved_at)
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
        current = select_observation_transition(connection, version_id)
        if (current is None or current["statement_version_id"] != version_id
                or order_verified and not current["order_verified"]):
            insert_statement_observation(
                connection,
                version_id=version_id,
                observed_at=observed_at,
                order_verified=order_verified,
            )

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
                existing = select_statement_version_by_content(
                    connection,
                    security_id=security.security_id,
                    provider=source.provider,
                    statement_type=report.statement_type,
                    period_end=report.period_end,
                    consolidation=report.consolidation,
                    canonical_report_sha256=report.report_hash,
                )
                if existing is not None:
                    # Same business content: refresh provider observations only.
                    if archived_observation:
                        self._record_archived_observation(
                            connection, existing["statement_version_id"], retrieved_at, source, report,
                        )
                    elif provider_observed:
                        update_statement_last_checked(
                            connection,
                            existing["statement_version_id"],
                            retrieved_at=retrieved_at,
                        )
                        self._observe_transition(connection, existing["statement_version_id"], retrieved_at)
                    reused_ids.append(existing["statement_version_id"])
                    continue
                insert_statement_version(connection, {
                    "statement_version_id": version_id,
                    "entity": security.entity,
                    "market": security.market,
                    "security_id": security.security_id,
                    "exchange": security.exchange,
                    "code": security.code,
                    "provider": source.provider,
                    "statement_type": report.statement_type,
                    "period_end": report.period_end,
                    "period_kind": report.period_kind,
                    "period_start": report.period_start,
                    "consolidation": report.consolidation,
                    "currency": report.currency,
                    "provider_rType": report.provider_rType,
                    "provider_publish_date": report.provider_publish_date,
                    "provider_update_time": report.provider_update_time,
                    "provider_is_audit": report.provider_is_audit,
                    "provider_data_source": report.provider_data_source,
                    "provider_date_description": report.provider_date_description,
                    "provider_report_date_type": report.provider_report_date_type,
                    "canonical_report_sha256": report.report_hash,
                    "normalizer_version": report.normalizer_version,
                    "source_id": source.source_id,
                    "document_id": source.document_id,
                    "source_url": source.url,
                    "row_count": len(report.rows),
                    "quality_flags_json": canonical_json_bytes(
                        list(report.quality_flags)
                    ).decode("utf-8"),
                    "captured_at": retrieved_at,
                    "first_seen_at": retrieved_at,
                })
                insert_statement_values(connection, [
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
                ])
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
        known = select_archived_observation(
            connection,
            version_id=version_id,
            observed_at=observed_at,
            source_id=source.source_id,
            document_id=source.document_id,
        )
        if known is not None:
            return
        observation_id = insert_statement_observation_returning_id(
            connection, version_id=version_id, observed_at=observed_at
        )
        insert_observation_source(
            connection,
            observation_id=observation_id,
            source_id=source.source_id,
            document_id=source.document_id,
            provider_update_time=report.provider_update_time,
            provider_rType=report.provider_rType,
        )

    @staticmethod
    def _require_source(connection: sqlite3.Connection, source: StatementSource) -> None:
        source_row = select_source_content(connection, source.source_id)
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
            upsert_coverage_observation(
                connection,
                security_id=security_id,
                provider=provider,
                statement_type=statement_type,
                advertised_report_count=advertised_report_count,
                observed_periods=observed_periods,
                first_period_end=first_period_end,
                last_period_end=last_period_end,
                terminal_reason=terminal_reason,
                fetched_from=fetched_from,
                fetched_to=fetched_to,
                http_requests=http_requests,
                response_bytes=response_bytes,
                observed_at=observed_at,
            )

__all__ = [
    "FinancialStatementRepository",
    "PublishOutcome",
    "StatementSecurity",
    "StatementSource",
    "query_financial_statements_readonly",
    "statement_version_id",
]
