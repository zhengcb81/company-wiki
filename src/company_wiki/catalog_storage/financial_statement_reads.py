"""Own native SQLite snapshots for versioned financial statements."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable, Iterator, Sequence

from company_wiki.source_contract import STATEMENT_TYPES

from .encoding import canonical_json
from .reader import ReadOnlyCatalogSession

__all__ = ["FinancialStatementReads", "StatementReadError", "query_financial_statements_readonly"]


class StatementReadError(RuntimeError):
    """Named storage read failure; callers need no SQLite dependency."""


class _FinancialStatementSnapshot:
    def __init__(self, session: ReadOnlyCatalogSession) -> None:
        self.__session = session

    def _fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        try:
            return self.__session.fetchone(sql, params)
        except sqlite3.Error as exc:
            raise StatementReadError("statements_read_unavailable") from exc

    def _fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        try:
            return self.__session.fetchall(sql, params)
        except sqlite3.Error as exc:
            raise StatementReadError("statements_read_unavailable") from exc

    def source_document_id(self, source_id: str) -> str | None:
        row = self._fetchone("SELECT document_id FROM documents WHERE primary_source_id=? "
            "AND source_status='active' ORDER BY document_id LIMIT 1", (source_id,))
        return str(row["document_id"]) if row is not None else None

    def _has_archived_sources(self) -> bool:
        return self._fetchone("""
            SELECT 1 FROM sqlite_master
            WHERE type='table' AND name='financial_statement_observation_sources'
        """) is not None

    def query_statement_rows(
        self,
        *,
        security_id: str,
        statement_type: str,
        provider: str | None = None,
        period_end_from: str | None = None,
        period_end_to: str | None = None,
        fields: Iterable[str] | None = None,
        max_rows: int | None = None,
        continuation: str | None = None,
        knowledge_mode: str | None = None,
        as_of_date: str | None = None,
        report_types: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        if statement_type not in STATEMENT_TYPES:
            raise ValueError(f"unknown statement_type: {statement_type!r}")
        field_filter = tuple(fields) if fields is not None else None
        if field_filter is not None and not field_filter:
            raise ValueError("fields filter must not be empty")
        resume_version: str | None = None
        resume_ordinal: int | None = None
        if continuation:
            try:
                resume_version, ordinal_text = continuation.split(":", 1)
                resume_ordinal = int(ordinal_text)
            except ValueError as exc:
                raise ValueError("malformed continuation token") from exc
        versions = self._fetchall(
            """
            SELECT * FROM financial_statement_versions
            WHERE security_id=? AND statement_type=?
              AND (? IS NULL OR provider=?)
              AND (? IS NULL OR period_end>=?)
              AND (? IS NULL OR period_end<=?)
            ORDER BY period_end DESC, consolidation, captured_at DESC, statement_version_id DESC
            """,
            (
                security_id,
                statement_type,
                provider,
                provider,
                period_end_from,
                period_end_from,
                period_end_to,
                period_end_to,
            ),
        )
        if report_types is not None:
            versions = [v for v in versions if v["period_kind"] in report_types]
        uncertain_order: set[int] = set()
        if knowledge_mode in {"current_snapshot", "point_in_time"}:
            if self._has_archived_sources():
                source_join = "LEFT JOIN financial_statement_observation_sources captured USING (observation_id)"
                source_projection = """
                    captured.source_id AS capture_source_id,
                    captured.document_id AS capture_document_id,
                    captured.provider_update_time AS capture_provider_update_time,
                    captured.provider_rType AS capture_provider_rType
                """
            else:
                source_join = ""
                source_projection = "NULL AS capture_source_id"
            observations = self._fetchall(f"""
                SELECT o.*, v.provider, v.period_end, v.consolidation, {source_projection}
                FROM financial_statement_observations o
                JOIN financial_statement_versions v USING(statement_version_id)
                {source_join}
                WHERE v.security_id=? AND v.statement_type=?
                  AND (? IS NULL OR v.provider=?)
                  AND (? IS NULL OR substr(o.observed_at,1,10)<=?)
                ORDER BY rtrim(o.observed_at, 'Z') DESC, o.observation_id DESC
            """, (security_id, statement_type, provider, provider,
                as_of_date if knowledge_mode == "point_in_time" else None, as_of_date))
            if knowledge_mode == "point_in_time" and as_of_date is None:
                observations = []
            first_in_scope: dict[tuple[str, str, str], sqlite3.Row] = {}
            chosen: dict[str, sqlite3.Row] = {}
            for observation in observations:
                key = (observation["provider"], observation["period_end"], observation["consolidation"])
                first = first_in_scope.setdefault(key, observation)
                if first is observation:
                    chosen[observation["statement_version_id"]] = observation
                elif (first["observed_at"] == observation["observed_at"]
                      and first["statement_version_id"] != observation["statement_version_id"]
                      and (first["capture_source_id"] is not None or observation["capture_source_id"] is not None)):
                    # Recovery order cannot settle conflicting archive versions
                    # with no capture time to distinguish them.
                    uncertain_order.add(first["observation_id"])
            versions = [v for v in versions if v["statement_version_id"] in chosen]
        else:
            chosen = {}
        emitted: list[dict[str, Any]] = []
        remaining_budget = max_rows
        next_continuation: str | None = None
        skipping = resume_version is not None
        for version in versions:
            if skipping and version["statement_version_id"] != resume_version:
                continue
            rows = self._fetchall(
                """
                SELECT * FROM financial_statement_values
                WHERE statement_version_id=?
                  AND (? IS NULL OR provider_field IN (SELECT value FROM json_each(?)))
                ORDER BY row_ordinal
                """,
                (
                    version["statement_version_id"],
                    None if field_filter is None else 1,
                    None if field_filter is None
                    else canonical_json(list(field_filter)),
                ),
            )
            version_payload = _version_public(version, rows=[_row_public(r) for r in rows])
            if version["statement_version_id"] in chosen:
                observation = chosen[version["statement_version_id"]]
                version_payload["observed_at"] = observation["observed_at"]
                version_payload["observation_order_verified"] = bool(observation["order_verified"]) and (
                    observation["observation_id"] not in uncertain_order
                )
                if observation["capture_source_id"] is not None:
                    version_payload.update(
                        source_id=observation["capture_source_id"],
                        document_id=observation["capture_document_id"],
                        captured_at=observation["observed_at"],
                        provider_update_time=observation["capture_provider_update_time"],
                        provider_rType=observation["capture_provider_rType"],
                    )
            if skipping:
                # resume strictly after the saved position within this version
                version_payload["rows"] = [
                    row
                    for row in version_payload["rows"]
                    if row["row_ordinal"] > resume_ordinal
                ]
                skipping = False
            if remaining_budget is None:
                emitted.append(version_payload)
                continue
            kept = version_payload["rows"][: remaining_budget]
            remaining_budget -= len(kept)
            if kept or not version_payload["rows"]:
                partial = dict(version_payload)
                partial["rows"] = kept
                partial["truncated"] = len(kept) < len(version_payload["rows"])
                emitted.append(partial)
            if remaining_budget == 0:
                last_ordinal = kept[-1]["row_ordinal"] if kept else resume_ordinal
                next_continuation = (
                    f"{version['statement_version_id']}:{last_ordinal}"
                )
                break
        return {
            "security_id": security_id,
            "statement_type": statement_type,
            "versions": emitted,
            "continuation": next_continuation,
            "truncated": next_continuation is not None,
        }

    def local_coverage(
        self,
        *,
        security_id: str,
        statement_type: str,
        provider: str | None = None,
        as_of_date: str | None = None,
    ) -> dict[str, Any]:
        source_coverage = ""
        scope: tuple[str | None, ...] = (
            security_id,
            statement_type,
            provider,
            provider,
            as_of_date,
            as_of_date,
        )
        if as_of_date is not None and self._has_archived_sources():
            source_coverage = """
                OR EXISTS (
                    SELECT 1 FROM financial_statement_observations o
                    JOIN financial_statement_observation_sources captured USING (observation_id)
                    WHERE o.statement_version_id=v.statement_version_id AND substr(o.observed_at,1,10)<=?
                )
            """
            scope += (as_of_date,)
        rows = self._fetchall(
            f"""
            SELECT v.period_end, v.period_kind, v.period_start, v.captured_at, v.statement_version_id
            FROM financial_statement_versions v
            WHERE v.security_id=? AND v.statement_type=?
              AND (? IS NULL OR v.provider=?)
              AND (? IS NULL OR substr(v.captured_at,1,10)<=? {source_coverage})
            ORDER BY v.period_end, v.captured_at DESC, v.statement_version_id DESC
            """,
            scope,
        )
        period_kinds: dict[str, str] = {}
        period_starts: dict[str, str | None] = {}
        for row in rows:
            # First row per period is its latest captured version; its stored
            # kind is authoritative (issuer-specific fiscal calendars).
            if row["period_end"] not in period_kinds:
                period_kinds[row["period_end"]] = row["period_kind"]
                period_starts[row["period_end"]] = row["period_start"]
        return {
            "period_ends": sorted(period_kinds),
            "periods": len(period_kinds),
            "period_kinds": period_kinds,
            "period_starts": period_starts,
        }

    def coverage_observation(
        self, *, security_id: str, provider: str, statement_type: str
    ) -> dict[str, Any] | None:
        row = self._fetchone(
            """
            SELECT * FROM financial_statement_coverage
            WHERE security_id=? AND provider=? AND statement_type=?
            """,
            (security_id, provider, statement_type),
        )
        return dict(row) if row is not None else None

    def statement_type_of_version(self, statement_version_id: str) -> str | None:
        row = self._fetchone(
            "SELECT statement_type FROM financial_statement_versions "
            "WHERE statement_version_id=?",
            (statement_version_id,),
        )
        return row["statement_type"] if row is not None else None


class FinancialStatementReads:
    """Offer domain reads over a private, committed snapshot per operation."""

    def __init__(self, database_path: Path, *, timeout: float) -> None:
        self.__database_path = database_path
        self.__timeout = timeout

    @contextmanager
    def __snapshot(self) -> Iterator[_FinancialStatementSnapshot]:
        try:
            with ReadOnlyCatalogSession(
                self.__database_path, timeout=self.__timeout, snapshot=True,
            ) as session:
                yield _FinancialStatementSnapshot(session)
        except sqlite3.Error as exc:
            raise StatementReadError("statements_read_unavailable") from exc

    def source_document_id(self, source_id: str) -> str | None:
        with self.__snapshot() as statements:
            return statements.source_document_id(source_id)

    def query_statement_rows(
        self,
        *,
        security_id: str,
        statement_type: str,
        provider: str | None = None,
        period_end_from: str | None = None,
        period_end_to: str | None = None,
        fields: Iterable[str] | None = None,
        max_rows: int | None = None,
        continuation: str | None = None,
        knowledge_mode: str | None = None,
        as_of_date: str | None = None,
        report_types: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        with self.__snapshot() as statements:
            return statements.query_statement_rows(
                security_id=security_id,
                statement_type=statement_type,
                provider=provider,
                period_end_from=period_end_from,
                period_end_to=period_end_to,
                fields=fields,
                max_rows=max_rows,
                continuation=continuation,
                knowledge_mode=knowledge_mode,
                as_of_date=as_of_date,
                report_types=report_types,
            )

    def local_coverage(
        self,
        *,
        security_id: str,
        statement_type: str,
        provider: str | None = None,
        as_of_date: str | None = None,
    ) -> dict[str, Any]:
        with self.__snapshot() as statements:
            return statements.local_coverage(
                security_id=security_id,
                statement_type=statement_type,
                provider=provider,
                as_of_date=as_of_date,
            )

    def coverage_observation(
        self, *, security_id: str, provider: str, statement_type: str,
    ) -> dict[str, Any] | None:
        with self.__snapshot() as statements:
            return statements.coverage_observation(
                security_id=security_id, provider=provider, statement_type=statement_type,
            )

    def statement_type_of_version(self, statement_version_id: str) -> str | None:
        with self.__snapshot() as statements:
            return statements.statement_type_of_version(statement_version_id)


_VERSION_COLUMNS: dict[str, str] = {
    key: key for key in (
        "statement_version_id", "entity", "market", "security_id", "exchange",
        "code", "provider", "statement_type", "period_end", "period_kind",
        "period_start", "consolidation", "currency", "provider_rType",
        "provider_publish_date", "provider_update_time", "provider_is_audit",
        "provider_data_source", "provider_date_description",
        "provider_report_date_type", "canonical_report_sha256",
        "normalizer_version", "source_id", "document_id", "source_url",
        "row_count", "captured_at", "first_seen_at", "last_checked_at",
    )
}


def _version_public(version: sqlite3.Row, *, rows: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {key: version[key] for key in _VERSION_COLUMNS}
    payload["report_hash"] = payload["canonical_report_sha256"]
    try:
        payload["quality_flags"] = json.loads(version["quality_flags_json"])
    except (json.JSONDecodeError, TypeError):
        payload["quality_flags"] = []
    payload["rows"] = rows
    return payload


def _row_public(row: sqlite3.Row) -> dict[str, Any]:
    payload = {
        "row_ordinal": row["row_ordinal"],
        "provider_field": row["provider_field"],
        "label": row["label"],
        "raw_value": row["raw_value"],
        "value_decimal": row["value_decimal"],
        "value_kind": row["value_kind"],
        "unit": row["unit"],
        "scale": row["scale"],
        "provider_precision": row["provider_precision"],
        "json_pointer": row["json_pointer"],
        "item_group_no": row["item_group_no"],
        "item_display_type": row["item_display_type"],
    }
    try:
        payload["quality_flags"] = json.loads(row["quality_flags_json"])
    except (json.JSONDecodeError, TypeError):
        payload["quality_flags"] = []
    return payload


def query_financial_statements_readonly(
    database_path: Path,
    *,
    security_id: str,
    statement_type: str,
    provider: str | None = None,
    period_end_from: str | None = None,
    period_end_to: str | None = None,
    fields: Iterable[str] | None = None,
    max_rows: int | None = None,
    continuation: str | None = None,
) -> dict[str, Any]:
    """Read-only query: never creates, migrates or writes the catalog.

    Returns a named gap when the database or the long tables are absent.
    """
    if not isinstance(database_path, Path):
        raise TypeError("database_path must be pathlib.Path")
    if not database_path.is_file():
        return {
            "available": False,
            "reason": "catalog_database_missing",
            "security_id": security_id,
            "statement_type": statement_type,
            "versions": [],
        }
    try:
        with ReadOnlyCatalogSession(
            database_path, timeout=30.0, snapshot=True, strict_text=True,
        ) as session:
            tables = {
                row[0]
                for row in session.fetchall("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "financial_statement_versions" not in tables or (
                "financial_statement_values" not in tables
            ):
                return {
                    "available": False,
                    "reason": "financial_statements_unavailable",
                    "security_id": security_id,
                    "statement_type": statement_type,
                    "versions": [],
                }
            statements = _FinancialStatementSnapshot(session)
            return {"available": True, **statements.query_statement_rows(
                security_id=security_id, statement_type=statement_type,
                provider=provider,
                period_end_from=period_end_from, period_end_to=period_end_to,
                fields=fields, max_rows=max_rows, continuation=continuation)}
    except (OSError, sqlite3.Error, StatementReadError) as exc:
        return {
            "available": False,
            "reason": f"catalog_read_failed:{type(exc).__name__}",
            "security_id": security_id,
            "statement_type": statement_type,
            "versions": [],
        }
