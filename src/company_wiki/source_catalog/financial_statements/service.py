"""Orchestration: identify once, reuse local versions, else bounded provider fetch.

One acquisition operation shares a single budget across every statement of the
request. Each fetched page is committed once as an immutable third-party
dataset original and publishes its normalized reports idempotently. Public
responses never contain database or filesystem paths.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..canonical_writer import (
    CanonicalImportStatus,
    CanonicalSourceWriter,
    ThirdPartyDatasetOriginal,
)
from ..download_budget import AcquisitionBudget, AcquisitionBudgetExceeded
from ..lock import CatalogOperationLockedError
from ..security_identity import (
    IdentityStatus,
)
from ...source_contract.source_manifest import SOURCE_ID_PREFIX
from ..catalog_facade import SourceCatalog as ComposedSourceCatalog
from ..service import SourceCatalog
from . import normalize
from .contracts import (
    HK_PROVIDER_ID,
    MARKET_PROVIDER_IDS,
    SINA_PROVIDER_ID,
    SINA_PUBLISHER,
    STATEMENT_PROVIDER_SOURCES,
    STATEMENTS_RESPONSE_SCHEMA_VERSION,
    StatementsRequest,
)
from .repository import (
    FinancialStatementRepository,
    StatementSecurity,
    StatementSource,
    StatementReadError,
)
from .provider_contracts import (
    StatementFetchResult,
    StatementProviderError,
    StatementsProvider,
    normalize_provider_page,
)
from .sina_captures import matches_replay_source, read_captured_pages
from ..source_reader import SourceVersionReader
from ..source_reader import SourceReadError
from ..reader import CatalogReaderUnavailable
from .canonical_metrics import (
    MAPPING_VERSION,
    canonical_row_fields,
    infer_fy_end_month,
    report_period_annotations,
    valid_iso_date,
)
from .sec_normalize import MAX_ANNUAL_SPAN_DAYS, MIN_ANNUAL_SPAN_DAYS

_STATEMENT_BY_PROVIDER_SOURCE = {key: name for name, key in STATEMENT_PROVIDER_SOURCES.items()}


def _matches_requested_report_types(
    *,
    statement_type: str,
    period_kind: str | None,
    period_start: str | None,
    period_end: str,
    report_types: Sequence[str],
) -> bool:
    """Whether a stored report's kind and duration span match ``report_types``.

    Guards read-side reuse against legacy SEC rows previously persisted under
    ``period_kind='annual'`` with a 90-day quarterly or multi-year span.
    """
    if period_kind not in report_types:
        return False
    if (
        period_kind == "annual"
        and statement_type != "balance_sheet"
        and valid_iso_date(period_start)
        and valid_iso_date(period_end)
    ):
        span_days = (date.fromisoformat(period_end) - date.fromisoformat(str(period_start))).days
        if not (MIN_ANNUAL_SPAN_DAYS <= span_days <= MAX_ANNUAL_SPAN_DAYS):
            return False
    return True


def _detect_statement_source(raw: bytes) -> str | None:
    """Read the provider's own ``item_source`` marker from committed bytes."""
    import json as _json

    try:
        payload = _json.loads(raw.decode("utf-8"))
        data = payload["result"]["data"]
        for entry in (data.get("report_list") or {}).values():
            for row in entry.get("data") or []:
                value = row.get("item_source")
                if isinstance(value, str) and value in _STATEMENT_BY_PROVIDER_SOURCE:
                    return value
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return None


DEFAULT_MAX_PAGES = 64
DEFAULT_PAGE_SIZE = 10
#: response row/byte bounds so one bounded stdout cannot be flooded by a
#: whole-market statement export; callers page with continuations.
DEFAULT_MAX_ROWS = 20000

_TERMINAL_EXHAUSTED = frozenset({"end_of_data", "period_boundary", "no_data"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class _StatementOutcome:
    status: str
    payload: dict[str, Any]


class FinancialStatementsService:
    def __init__(
        self,
        *,
        catalog: SourceCatalog,
        writer: CanonicalSourceWriter | None,
        provider: StatementsProvider | None,
        providers: Mapping[str, StatementsProvider] | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
        page_size: int = DEFAULT_PAGE_SIZE,
        clock=time.time,
        repository: FinancialStatementRepository | None = None,
    ):
        self.catalog = catalog
        self.writer = writer
        self.provider = provider
        # Per-market provider wiring; ``provider`` stays the CN/legacy default.
        self._providers: dict[str, StatementsProvider] = dict(providers or {})
        self.max_pages = max_pages
        self.page_size = page_size
        self._repository = repository
        self.reader = SourceVersionReader(catalog)
        self._refs: dict[str, Any] = {}

    def _provider_for_market(self, market: str) -> StatementsProvider | None:
        if market in self._providers:
            return self._providers[market]
        if market == "CN" or not self._providers:
            return self.provider
        return None

    @property
    def repository(self) -> FinancialStatementRepository:
        if self._repository is None:
            reader = self.catalog.reader if self.writer is None else self.catalog.store
            self._repository = FinancialStatementRepository(reader)
        return self._repository

    # -- identity ----------------------------------------------------------

    def _identify(
        self, request: StatementsRequest
    ) -> tuple[dict[str, Any] | None, Any]:
        result = self.catalog.identify_company(
            request.company_query, market=request.market
        )
        if result.status is not IdentityStatus.RESOLVED or result.resolved is None:
            return None, result
        resolved = result.resolved
        return {
            "canonical_name": resolved.canonical_name,
            "market": resolved.market,
            "exchange": resolved.exchange,
            "security_id": resolved.security_id,
            "code": resolved.ticker,
            "match_basis": resolved.match_basis,
            "identifiers": dict(resolved.identifiers or {}),
        }, result

    # -- request entry -----------------------------------------------------

    def handle_request(self, request: StatementsRequest) -> dict[str, Any]:
        retrieved_at = _utc_now()
        response: dict[str, Any] = {
            "schema_version": STATEMENTS_RESPONSE_SCHEMA_VERSION,
            "request": request.to_public_dict(),
            "retrieved_at": retrieved_at,
            "company_identity": None,
            "status": "not_found",
            "statements": [],
            "usage": {"http_requests": 0, "response_bytes": 0, "cost_usd": "0.00"},
        }
        identity, identity_result = self._identify(request)
        if identity is None:
            response["status"] = "not_found"
            _apply_identity_gap(response, identity_result)
            return response
        response["company_identity"] = {
            key: identity[key]
            for key in ("canonical_name", "market", "exchange", "security_id")
        }
        security = StatementSecurity(
            entity=identity["canonical_name"],
            market=identity["market"],
            security_id=identity["security_id"],
            exchange=identity["exchange"],
            code=identity["code"],
            identifiers=identity.get("identifiers") or {},
        )
        budget = self._budget(request)
        outcomes: list[_StatementOutcome] = []
        for statement_type in request.statements:
            outcomes.append(
                self._handle_statement(
                    request=request,
                    security=security,
                    statement_type=statement_type,
                    budget=budget,
                    retrieved_at=retrieved_at,
                )
            )
        response["statements"] = [outcome.payload for outcome in outcomes]
        response["status"] = self._overall_status(outcomes)
        response["usage"] = {
            "http_requests": budget.http_exchanges_used,
            "response_bytes": budget.response_bytes_used,
            "cost_usd": str(budget.cost_usd_used) if budget.cost_usd_used else "0.00",
        }
        return response

    def _budget(self, request: StatementsRequest) -> AcquisitionBudget:
        limits = request.acquisition_limits
        if limits is None:
            # reuse-only request: no network budget is ever needed; a shared
            # inert ceiling still keeps the aggregate usage honest.
            return AcquisitionBudget.from_limits(
                max_response_bytes=1, max_seconds=1.0, max_cost_usd="0.00"
            )
        return AcquisitionBudget.from_limits(
            max_response_bytes=limits.max_bytes,
            max_seconds=limits.timeout_seconds,
            max_cost_usd=limits.max_cost_usd,
        )

    @staticmethod
    def _overall_status(outcomes: list[_StatementOutcome]) -> str:
        statuses = [outcome.status for outcome in outcomes]
        if all(status == "complete" for status in statuses):
            return "complete"
        if all(status == "not_found" for status in statuses):
            return "not_found"
        if all(status == "unavailable" for status in statuses):
            return "unavailable"
        return "partial"

    # -- one statement ----------------------------------------------------

    def _handle_statement(
        self,
        *,
        request: StatementsRequest,
        security: StatementSecurity,
        statement_type: str,
        budget: AcquisitionBudget,
        retrieved_at: str,
    ) -> _StatementOutcome:
        provider = MARKET_PROVIDER_IDS[request.market]
        observation = self.repository.coverage_observation(
            security_id=security.security_id, provider=provider,
            statement_type=statement_type,
        )
        local = self.repository.local_coverage(
            security_id=security.security_id, statement_type=statement_type,
            provider=provider,
            as_of_date=request.as_of_date if request.knowledge_mode == "point_in_time" else None,
        )
        historical_coverage_unknown = (request.knowledge_mode == "point_in_time"
            and observation is not None and request.as_of_date is not None
            and observation["observed_at"][:10] > request.as_of_date)
        if historical_coverage_unknown:
            observation = None
        period_from = request.effective_period_from
        period_to = request.period_end_to
        selected = self._selected_periods(
            local["period_ends"], request, period_from, period_to,
            statement_type=statement_type,
            stored_kinds=local.get("period_kinds"),
            stored_starts=local.get("period_starts"),
        )
        coverage = {
            "observed_periods": len(selected),
            "pages": 0,
            "first_period_end": selected[0] if selected else None,
            "last_period_end": selected[-1] if selected else None,
            "advertised_report_count": (
                observation["advertised_report_count"] if observation else None
            ),
            "terminal_reason": (
                observation["terminal_reason"] if observation else None
            ),
        }
        usage = {"http_requests": 0, "response_bytes": 0, "cost_usd": "0.00"}
        if historical_coverage_unknown:
            coverage["quality"] = "historical_coverage_unverifiable"
        error_code: str | None = None
        fetched = None
        historical_only = (request.knowledge_mode == "point_in_time"
            and request.as_of_date is not None and request.as_of_date < retrieved_at[:10])
        if not historical_only and self._needs_fetch(request, selected, observation, local):
            exchange_before = budget.http_exchanges_used
            bytes_before = budget.response_bytes_used
            try:
                fetched = self._fetch_statement(
                    request=request, security=security,
                    statement_type=statement_type, budget=budget,
                )
            except (AcquisitionBudgetExceeded, CatalogOperationLockedError) as exc:
                usage = {
                    "http_requests": max(0, budget.http_exchanges_used - exchange_before),
                    "response_bytes": max(0, budget.response_bytes_used - bytes_before),
                    "cost_usd": str(budget.cost_usd_used) if budget.cost_usd_used else "0.00",
                }
                error_code = (
                    "catalog_locked"
                    if isinstance(exc, CatalogOperationLockedError)
                    else "acquisition_budget_exceeded"
                )
                status = "partial" if selected else "unavailable"
                coverage["terminal_reason"] = error_code
                fetched = None
            else:
                if fetched is not None:
                    usage = {
                        "http_requests": fetched.http_exchanges - exchange_before,
                        "response_bytes": fetched.response_bytes - bytes_before,
                        "cost_usd": fetched.cost_usd,
                    }
                    if fetched.terminal_reason == "provider_error":
                        status = "unavailable"
                        error_code = fetched.error_code
                        fetched_pages = 0
                    elif fetched.terminal_reason == "no_data":
                        status = "not_found"
                        fetched_pages = len(fetched.pages)
                    else:
                        try:
                            self._persist_statement(
                                security=security, statement_type=statement_type,
                                fetched=fetched, retrieved_at=retrieved_at,
                                fetch_from=period_from, fetch_to=period_to,
                                budget=budget,
                            )
                        except (AcquisitionBudgetExceeded, CatalogOperationLockedError) as exc:
                            error_code = (
                                "catalog_locked"
                                if isinstance(exc, CatalogOperationLockedError)
                                else "acquisition_budget_exceeded"
                            )
                            local = self.repository.local_coverage(
                                security_id=security.security_id,
                                statement_type=statement_type,
                                provider=provider,
                                as_of_date=(
                                    request.as_of_date
                                    if request.knowledge_mode == "point_in_time"
                                    else None
                                ),
                            )
                            selected = self._selected_periods(
                                local["period_ends"], request, period_from, period_to,
                                statement_type=statement_type,
                                stored_kinds=local.get("period_kinds"),
                                stored_starts=local.get("period_starts"),
                            )
                            fetched_pages = len(fetched.pages)
                            status = "partial" if selected else "unavailable"
                        else:
                            local = self.repository.local_coverage(
                                security_id=security.security_id,
                                statement_type=statement_type,
                                provider=provider,
                                as_of_date=(
                                    request.as_of_date
                                    if request.knowledge_mode == "point_in_time"
                                    else None
                                ),
                            )
                            selected = self._selected_periods(
                                local["period_ends"], request, period_from, period_to,
                                statement_type=statement_type,
                                stored_kinds=local.get("period_kinds"),
                                stored_starts=local.get("period_starts"),
                            )
                            fetched_pages = len(fetched.pages)
                            status = (
                                "complete"
                                if fetched.terminal_reason in _TERMINAL_EXHAUSTED
                                and selected
                                else "partial"
                            )
                    coverage.update(
                        {
                            "observed_periods": len(selected),
                            "pages": fetched_pages,
                            "first_period_end": selected[0] if selected else None,
                            "last_period_end": selected[-1] if selected else None,
                            "advertised_report_count": fetched.observed_period_count,
                            "terminal_reason": error_code or fetched.terminal_reason,
                        }
                    )
                else:  # provider unavailable object or fetch not possible
                    status = "unavailable"
                    error_code = "provider_unavailable"
        elif selected:
            status = "complete" if _coverage_satisfies(request, selected, observation, local) else "partial"
        else:
            status = "not_found"
        if fetched is None and observation is not None:
            coverage["advertised_report_count"] = observation["advertised_report_count"]
            coverage["terminal_reason"] = observation["terminal_reason"]

        point_in_time_quality = self._point_in_time_quality(request)
        continuation = request.continuation
        if continuation is not None:
            # A continuation token names one version of one statement; other
            # statements in the same request start from their first version
            # instead of being silently skipped (W19-R12).
            head = continuation.split(":", 1)[0]
            if self.repository.statement_type_of_version(head) != statement_type:
                continuation = None
        query = self.repository.query_statement_rows(
            security_id=security.security_id,
            statement_type=statement_type,
            provider=provider,
            period_end_from=period_from,
            period_end_to=period_to,
            fields=request.fields,
            max_rows=DEFAULT_MAX_ROWS,
            continuation=continuation, knowledge_mode=request.knowledge_mode,
            as_of_date=request.as_of_date, report_types=request.report_types,
        )
        fy_end_month = infer_fy_end_month(query["versions"])
        reports = [
            self._report_payload(version, request, fy_end_month=fy_end_month)
            for version in query["versions"]
            if _matches_requested_report_types(
                statement_type=statement_type,
                period_kind=version["period_kind"],
                period_start=version.get("period_start"),
                period_end=version["period_end"],
                report_types=request.report_types,
            )
        ]
        selection_quality = "observed_order"
        if any(report["observation_order_verified"] is False for report in reports):
            selection_quality = "legacy_observation_order_unverified"
            status = "partial"
        if request.knowledge_mode == "point_in_time":
            if reports and all(
                report["pit_verified"] is True for report in reports
            ):
                point_in_time_quality = "pit_verified"
            else:
                point_in_time_quality = "historical_asof_unverifiable"
                status = "not_found" if not reports else "partial"
        payload = {
            "statement_type": statement_type,
            "status": status,
            "provider": provider,
            "knowledge_mode": request.knowledge_mode,
            "point_in_time_quality": point_in_time_quality,
            "version_selection_quality": selection_quality,
            "coverage": coverage,
            "usage": usage,
            "reports": reports,
            "continuation": query.get("continuation"),
            "truncated": bool(query.get("truncated")),
        }
        if error_code:
            payload["error_code"] = error_code
        return _StatementOutcome(status=status, payload=payload)

    @staticmethod
    def _selected_periods(
        period_ends: list[str],
        request: StatementsRequest,
        period_from: str | None,
        period_to: str | None,
        *,
        statement_type: str = "income_statement",
        stored_kinds: dict[str, str] | None = None,
        stored_starts: dict[str, str | None] | None = None,
    ) -> list[str]:
        selected = [
            period
            for period in period_ends
            if (period_from is None or period >= period_from)
            and (period_to is None or period <= period_to)
        ]
        compact_kinds: dict[str, str | None] = {}
        for period in selected:
            stored = (stored_kinds or {}).get(period)
            if stored is not None:
                # The version's own kind wins: providers with issuer-specific
                # fiscal calendars (HK 03-31 annuals) must not be re-derived
                # from the period end's month-day.
                compact_kinds[period] = stored
                continue
            compact = period.replace("-", "")
            try:
                compact_kinds[period] = normalize.parse_period_kind(
                    compact, market=request.market
                )
            except normalize.NormalizeProtocolError:
                compact_kinds[period] = None
        return [
            p
            for p in selected
            if _matches_requested_report_types(
                statement_type=statement_type,
                period_kind=compact_kinds[p],
                period_start=(stored_starts or {}).get(p),
                period_end=p,
                report_types=request.report_types,
            )
        ]

    @staticmethod
    def _needs_fetch(
        request: StatementsRequest,
        selected: list[str],
        observation: dict[str, Any] | None,
        local: dict[str, Any],
    ) -> bool:
        """fetch_if_missing reuse decision, per pagination direction (W19-R10).

        The stored observation records the exhausted fetch envelope:
        ``fetched_from`` NULL means the provider's older history is exhausted
        (terminating null page reached), covering any older or unbounded
        request; ``fetched_to`` is the upper bound that this exhausted
        envelope already answered. budget_stopped / max_pages / count_changed
        / duplicate_page / no_progress always re-fetch.
        """
        if request.intent == "reuse_only":
            return False
        if request.intent == "refresh":
            return True
        return not _coverage_satisfies(request, selected, observation, local)

    def _fetch_statement(
        self,
        *,
        request: StatementsRequest,
        security: StatementSecurity,
        statement_type: str,
        budget: AcquisitionBudget,
    ) -> StatementFetchResult | None:
        provider = self._provider_for_market(request.market)
        if provider is None:
            return None
        try:
            return provider.fetch_statement(
                exchange=security.exchange,
                code=security.code,
                statement_type=statement_type,
                report_types=request.report_types,
                max_pages=self.max_pages,
                page_size=self.page_size,
                budget=budget,
                stop_before_period=(
                    request.effective_period_from.replace("-", "")
                    if request.effective_period_from
                    else None
                ),
                identifiers=security.identifiers or None,
            )
        except StatementProviderError:
            return None

    def _commit_and_publish_page(
        self,
        *,
        security: StatementSecurity,
        statement_type: str,
        raw_bytes: bytes,
        sha256: str,
        page_number: int,
        url: str | None,
        paper_code: str,
        source_key: str,
        retrieved_at: str,
        prevalidated_reports: tuple[normalize.NormalizedReport, ...] | None = None,
        archived_observation: bool = False,
        provider: str = SINA_PROVIDER_ID,
        publisher: str = SINA_PUBLISHER,
        budget: AcquisitionBudget | None = None,
    ):
        """Commit an observed page once, then publish its normalized reports."""
        if self.writer is None:
            raise TypeError("read-only statement service cannot store originals")
        reports = prevalidated_reports
        if reports is None:
            try:
                reports = normalize_provider_page(
                    raw_bytes,
                    statement_type=statement_type,
                    page_number=page_number,
                    provider=provider,
                ).reports
            except normalize.NormalizeProtocolError:
                # Retain a genuine fetched original even if today's normalizer
                # cannot read it, so the same bytes can be replayed offline.
                reports = None
        if reports is not None and not archived_observation:
            reused = self.repository.reuse_known_reports(
                security_id=security.security_id, reports=reports,
                retrieved_at=retrieved_at, provider=provider,
            )
            if reused is not None:
                return None, reused
        if provider == SINA_PROVIDER_ID:
            page_title = f"Sina {source_key} {paper_code} page {page_number}"
            provider_document_id = f"sina:{paper_code}:{source_key}:page{page_number}"
        else:
            page_title = f"{publisher} {source_key} {paper_code} page {page_number}"
            provider_document_id = f"{provider}:{paper_code}:{source_key}:page{page_number}"
        original = ThirdPartyDatasetOriginal(
            entity=security.entity,
            market=security.market,
            security_id=security.security_id,
            title=page_title,
            source_url=url,
            document_kind="financial_statement_dataset",
            publisher=publisher,
            provider=provider,
            provider_document_id=provider_document_id,
        )
        result = self.writer.import_third_party_dataset_bytes(
            request_id=f"{security.security_id}-{statement_type}-{page_number}",
            original=original,
            data=raw_bytes,
            content_sha256=sha256,
            mime_type="application/json",
            # The raw SourceManifest's public clock is second-precision.
            # Statement observations preserve the provider's full UTC instant.
            retrieved_at=retrieved_at[:19] + "Z" if archived_observation else retrieved_at,
            capture_receipt={
                "http_status": 200 if url else None,
                "url": url,
                "statement_type": statement_type,
                "page_number": page_number,
                "replayed": archived_observation or url is None,
                **({"observed_at": retrieved_at} if archived_observation else {}),
            },
            budget=budget,
        )
        if reports is None:
            raise normalize.NormalizeProtocolError("original saved; statement normalization failed")
        publish = self.repository.publish_reports(
            security=security,
            source=StatementSource(
                source_id=result.source_id,
                document_id=result.source_ref.document_id,
                content_sha256=result.content_sha256,
                page_number=page_number,
                url=url or "",
                provider=provider,
            ),
            reports=reports,
            retrieved_at=retrieved_at,
            archived_observation=archived_observation,
        )
        return result, publish

    def import_capture(self, request: StatementsRequest, observations: Path) -> dict[str, Any]:
        """Publish local captured pages without opening a provider transport."""
        if self.provider is not None:
            raise TypeError("capture import must be offline")
        identity, identity_result = self._identify(request)
        response: dict[str, Any] = {
            "schema_version": STATEMENTS_RESPONSE_SCHEMA_VERSION,
            "request": request.to_public_dict(),
            "status": "not_found",
            "company_identity": None,
            "statements": [],
            "usage": {"http_requests": 0, "response_bytes": 0, "cost_usd": "0.00"},
            "retrieved_at": _utc_now(),
        }
        if identity is None:
            _apply_identity_gap(response, identity_result)
            return response
        security = StatementSecurity(
            entity=identity["canonical_name"], market=identity["market"],
            security_id=identity["security_id"], exchange=identity["exchange"], code=identity["code"],
            identifiers=identity.get("identifiers") or {},
        )
        response["company_identity"] = {
            key: identity[key] for key in ("canonical_name", "market", "exchange", "security_id")
        }
        pages = read_captured_pages(
            observations, exchange=security.exchange, code=security.code, statements=request.statements,
        )
        prepared = []
        for page in pages:
            normalized = normalize.normalize_page(
                page.data, statement_type=page.statement_type, page_number=page.page,
            )
            periods = set(self._selected_periods(
                [report.period_end for report in normalized.reports], request,
                request.effective_period_from, request.period_end_to,
            ))
            reports = tuple(report for report in normalized.reports if report.period_end in periods)
            if reports:
                prepared.append((page, reports))
        # Validate every selected capture before mutating the owner catalog.
        # A bad later page must not make an earlier page visible partway.
        for page, reports in prepared:
            result, publish = self._commit_and_publish_page(
                security=security, statement_type=page.statement_type, raw_bytes=page.data,
                sha256=page.sha256, page_number=page.page, url=page.url, paper_code=page.paper_code,
                source_key=page.source_key, retrieved_at=page.observed_at,
                prevalidated_reports=reports, archived_observation=True,
            )
            if publish is not None:
                restored = {
                    "statement_type": page.statement_type, "status": "complete",
                    "provider": SINA_PROVIDER_ID, "capture_sha256": page.sha256,
                    "new_version_ids": list(publish.new_version_ids),
                    "reused_version_ids": list(publish.reused_version_ids),
                    "observed_at": page.observed_at,
                }
                if result is not None:
                    restored["replayed_source_id"] = result.source_id
                response["statements"].append(restored)
        scope = {page["statement_type"] for page in response["statements"]}
        if scope:
            response["status"] = "complete" if scope == set(request.statements) else "partial"
        return response

    def _persist_statement(
        self,
        *,
        security: StatementSecurity,
        statement_type: str,
        fetched: StatementFetchResult,
        retrieved_at: str,
        fetch_from: str | None,
        fetch_to: str | None,
        budget: AcquisitionBudget | None = None,
    ) -> None:
        published_new: list[str] = []
        for page in fetched.pages:
            result, _ = self._commit_and_publish_page(
                security=security,
                statement_type=statement_type,
                raw_bytes=page.raw_bytes,
                sha256=page.sha256,
                page_number=page.page_number,
                url=page.url,
                paper_code=fetched.paper_code,
                source_key=page.statement_source,
                retrieved_at=retrieved_at,
                prevalidated_reports=page.prevalidated_reports,
                provider=fetched.provider,
                publisher=fetched.publisher,
                budget=budget,
            )
            if result is not None and result.status is CanonicalImportStatus.IMPORTED_NEW:
                published_new.append(result.source_id)
        periods = fetched.unique_periods_list
        # Exhausted older direction (terminating null page reached) covers
        # ANY future older/unbounded request; a boundary stop records the
        # boundary it actually stopped at (W19-R10).
        fetched_from = None if fetched.terminal_reason == "end_of_data" else fetch_from
        self.repository.record_coverage_observation(
            security_id=security.security_id,
            provider=fetched.provider,
            statement_type=statement_type,
            advertised_report_count=fetched.observed_period_count,
            observed_periods=len(periods),
            first_period_end=normalize.iso_period(periods[-1]) if periods else None,
            last_period_end=normalize.iso_period(periods[0]) if periods else None,
            terminal_reason=fetched.terminal_reason,
            fetched_from=fetched_from,
            fetched_to=fetch_to,
            http_requests=fetched.http_exchanges,
            response_bytes=fetched.response_bytes,
            observed_at=retrieved_at,
        )

    def _source_ref(self, document_id: str, source_id: str):
        if source_id not in self._refs:
            self._refs[source_id] = self.reader.query_ref(document_id, source_id,
                source_id[len(SOURCE_ID_PREFIX):])
        return self._refs[source_id]

    def _report_payload(self, version: dict[str, Any], request: StatementsRequest,
                        *, fy_end_month: int | None = None) -> dict[str, Any]:
        payload = _report_payload(version, request, fy_end_month=fy_end_month)
        payload["source_ref"] = asdict(self._source_ref(version["document_id"], version["source_id"]))
        return payload

    def replay_source(
        self, *, request: StatementsRequest, source_id: str
    ) -> dict[str, Any]:
        """W19-R8: re-normalize one committed provider page with zero network.

        The statement type is detected from the provider's own ``item_source``
        marker inside the committed bytes (lrb/fzb/llb); no caller guess.
        """

        prefix = SOURCE_ID_PREFIX
        if not isinstance(source_id, str) or not source_id.startswith(prefix):
            raise ValueError("source_id must be a canonical company-wiki source id")
        identity, _ = self._identify(request)
        if identity is None:
            return {"status": "not_found", "reason": "company_identity_not_resolved"}
        document_id = self.repository.source_document_id(source_id)
        if document_id is None:
            raise ValueError("source is not an active document primary source")
        try:
            ref = self._source_ref(document_id, source_id)
            metadata = self.reader.describe_version(ref)
        except (ValueError, RuntimeError) as exc:
            raise ValueError("cannot verify source ownership; refusing replay") from exc
        owner = metadata.get("security_id")
        if not isinstance(owner, str) or not owner:
            raise ValueError("cannot verify source ownership; refusing replay")
        if owner != identity["security_id"]:
            raise ValueError(
                "committed source belongs to a different security; refusing replay"
            )
        try:
            content = self.reader.open_version(ref, purpose="source_export")
        except SourceReadError as exc:
            raise ValueError("committed source bytes are unreadable") from exc
        captured_at = metadata.get("retrieved_at")
        if not isinstance(captured_at, str) or not captured_at:
            raise ValueError("original_capture_time_unavailable")
        source_key = _detect_statement_source(content.data)
        if source_key is None:
            raise ValueError("committed page carries no provider statement marker")
        url = metadata.get("source_url")
        if not matches_replay_source(metadata.get("provider"), url, exchange=identity["exchange"],
                                     code=identity["code"], source_key=source_key):
            raise ValueError("committed source provider or statement scope does not match")
        statement_type = _STATEMENT_BY_PROVIDER_SOURCE[source_key]
        normalized = normalize.normalize_page(
            content.data, statement_type=statement_type, page_number=0
        )
        security = StatementSecurity(
            entity=identity["canonical_name"],
            market=identity["market"],
            security_id=identity["security_id"],
            exchange=identity["exchange"],
            code=identity["code"],
            identifiers=identity.get("identifiers") or {},
        )
        publish = self.repository.publish_reports(
            security=security,
            source=StatementSource(
                source_id=ref.source_id, document_id=ref.document_id,
                content_sha256=ref.content_sha256, page_number=0,
                url=url if isinstance(url, str) else "",
            ),
            reports=normalized.reports,
            retrieved_at=captured_at,
            provider_observed=False,
        )
        return {
            "status": "complete",
            "company_identity": {
                key: identity[key]
                for key in ("canonical_name", "market", "exchange", "security_id")
            },
            "statements": [
                {
                    "statement_type": statement_type,
                    "status": "complete",
                    "provider": SINA_PROVIDER_ID,
                    "replayed_source_id": source_id,
                    "new_version_ids": list(publish.new_version_ids),
                    "reused_version_ids": list(publish.reused_version_ids),
                    "usage": {
                        "http_requests": 0, "response_bytes": 0, "cost_usd": "0.00",
                    },
                }
            ],
            "usage": {"http_requests": 0, "response_bytes": 0, "cost_usd": "0.00"},
            "retrieved_at": _utc_now(),
        }

    @staticmethod
    def _point_in_time_quality(request: StatementsRequest) -> str:
        if request.knowledge_mode == "point_in_time":
            return "historical_asof_unverifiable"
        return "current_snapshot"


def _coverage_satisfies(request: StatementsRequest, selected: list[str],
        observation: dict[str, Any] | None, local: dict[str, Any]) -> bool:
    """One envelope rule for fetch and zero-write reuse; no permissions."""
    if request.period_end_to is not None and request.period_end_to == request.effective_period_from:
        # A verified report for the single requested date does not require
        # proof that every older provider page was visited.
        return selected == [request.period_end_to]
    if not observation or not selected or observation.get("observed_periods") != len(local["period_ends"]):
        return False
    terminal = observation.get("terminal_reason")
    if terminal not in {"end_of_data", "period_boundary"}:
        return False
    lower, upper = observation.get("fetched_from"), observation.get("fetched_to")
    wanted_lower, wanted_upper = request.effective_period_from, request.period_end_to
    if terminal == "period_boundary" and lower is None:
        return False
    if lower is not None and (wanted_lower is None or wanted_lower < lower):
        return False
    latest = observation.get("last_period_end") or ""
    if wanted_upper is None:
        return upper is None
    return not (wanted_upper > latest and (upper is None or wanted_upper > upper))


def _apply_identity_gap(response: dict[str, Any], identity_result: Any) -> None:
    """Name the identity gap honestly instead of collapsing every failure.

    ``missing`` stays the generic not-resolved refusal; ``ambiguous`` carries
    the verified candidates so callers can disambiguate by ticker/security_id
    (e.g. BSE companies carrying both legacy 4xxxxx and 92xxxx codes).
    """
    status = getattr(identity_result, "status", None)
    if getattr(identity_result, "reason", None) == "company_identity_snapshot_unavailable":
        response["reason"] = "company_identity_snapshot_unavailable"
    elif status is IdentityStatus.AMBIGUOUS:
        response["reason"] = "company_identity_ambiguous"
        response["candidates"] = [
            {
                "canonical_name": candidate.canonical_name,
                "market": candidate.market,
                "exchange": candidate.exchange,
                "ticker": candidate.ticker,
                "security_id": candidate.security_id,
                "match_basis": candidate.match_basis,
            }
            for candidate in getattr(identity_result, "candidates", ())[:10]
        ]
    elif status is IdentityStatus.CONFLICT:
        response["reason"] = "company_identity_conflict"
    else:
        response["reason"] = "company_identity_not_resolved"


def _report_payload(version: dict[str, Any], request: StatementsRequest,
                    *, fy_end_month: int | None = None) -> dict[str, Any]:
    """One public report — the single builder shared by service and reuse-only."""
    # Compare by DATE only: a version captured on as_of_date itself (even a
    # later clock time that same day) is point-in-time-valid.
    pit_verified: bool | None
    if request.knowledge_mode == "point_in_time":
        pit_verified = bool(request.as_of_date is not None
            and version["captured_at"][:10] <= request.as_of_date
            and version.get("observed_at", version["captured_at"])[:10] <= request.as_of_date
            and version.get("observation_order_verified", True))
    else:
        pit_verified = None
    period_semantics = (
        "instant" if version["statement_type"] == "balance_sheet" else "duration"
    )
    period = report_period_annotations(
        statement_type=version["statement_type"],
        period_kind=version["period_kind"],
        period_start=version["period_start"],
        period_end=version["period_end"],
        fy_end_month=fy_end_month,
    )
    rows = []
    for row in version["rows"]:
        metric_id, unit, preference = canonical_row_fields(
            version["statement_type"], row["provider_field"]
        )
        rows.append({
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
            "quality_flags": row["quality_flags"],
            # Canonical annotations are read-face derivations of the frozen
            # stored content: originals and report hashes never change.
            "canonical_metric_id": metric_id,
            "canonical_unit": unit,
            "canonical_preference": preference,
            "canonical_period_kind": period.period_kind,
            "canonical_fiscal_year": period.fiscal_year,
            "mapping_version": MAPPING_VERSION,
        })
    return {
        "statement_version_id": version["statement_version_id"],
        "statement_type": version["statement_type"],
        "period_end": version["period_end"],
        "period_kind": version["period_kind"],
        "period_start": version["period_start"],
        "consolidation": version["consolidation"],
        "currency": version["currency"],
        "provider_rType": version["provider_rType"],
        "provider_publish_date": version["provider_publish_date"],
        "provider_update_time": version["provider_update_time"],
        "provider_is_audit": version["provider_is_audit"],
        "provider_data_source": version.get("provider_data_source"),
        "provider_date_description": version.get("provider_date_description"),
        "report_hash": version["report_hash"],
        "normalizer_version": version["normalizer_version"],
        "quality_flags": version["quality_flags"],
        "period_semantics": period_semantics,
        "retrieved_at": version["captured_at"],
        "observed_at": version.get("observed_at", version["captured_at"]),
        "observation_order_verified": version.get("observation_order_verified", True),
        "pit_verified": pit_verified,
        "source_locator": _source_locator_for(version),
        "rows": rows,
    }


def _source_locator_for(version: dict[str, Any]) -> str:
    """Per-provider prefix of the committed original the rows point into."""
    data_source = version.get("provider_data_source") or ""
    if data_source.startswith("xbrl:"):
        # SEC companyfacts: rows live under the issuer's XBRL taxonomy tree.
        return "/facts/" + data_source.split(":", 1)[1]
    if version.get("provider") == HK_PROVIDER_ID:
        # East Money pages are self-describing wrappers; the rows live in the
        # embedded response's data array.
        return "/provider_response/result/data"
    return "/result/data/report_list/" + version["period_end"].replace("-", "")


def handle_reuse_only_request(request: StatementsRequest, config) -> dict[str, Any]:
    """Zero-write reuse-only response: no CatalogStore, no database creation.

    Identity comes from the security master snapshots; statement data from
    the read-only query helper that reports named gaps instead of creating
    or migrating anything.
    """
    catalog = ComposedSourceCatalog(config)
    try:
        service = FinancialStatementsService(catalog=catalog, writer=None, provider=None)
        return service.handle_request(request)
    except (CatalogReaderUnavailable, StatementReadError):
        return {"schema_version": STATEMENTS_RESPONSE_SCHEMA_VERSION,
            "request": request.to_public_dict(), "retrieved_at": _utc_now(), "company_identity": None,
            "status": "not_found", "statements": [], "reason": "financial_statements_unavailable",
            "usage": {"http_requests": 0, "response_bytes": 0, "cost_usd": "0.00"}}
    finally:
        catalog.close()


__all__ = [
    "DEFAULT_MAX_PAGES",
    "DEFAULT_MAX_ROWS",
    "DEFAULT_PAGE_SIZE",
    "FinancialStatementsService",
    "handle_reuse_only_request",
]
