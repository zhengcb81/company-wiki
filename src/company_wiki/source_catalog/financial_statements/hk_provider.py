"""East Money HK F10 statement provider: fixed endpoint, bounded pagination.

One :class:`~company_wiki.source_catalog.download_budget.AcquisitionBudget` is
shared by every page request of one acquisition operation. The provider only
builds URLs from one fixed public endpoint and one verified exchange+code
identity; the host is validated (https, no private/reserved address) before
every dispatch. Every termination is named; no hidden retries exist.

Each committed page is a self-describing document (``financial-statements-
eastmoney-hk-page/1``): the provider's response for one statement page embedded
verbatim (parsed) beside the report metadata the rows need (report type,
currency, accounting standard, fiscal year, period start). The wrapper also
records the raw response's sha256 so byte provenance stays checkable.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlencode, urlsplit

import httpx

from company_wiki.source_catalog.bounded_http import ProviderBudgetStop
from company_wiki.source_catalog.download_budget import AcquisitionBudget

from . import hk_normalize
from .contracts import HK_PUBLISHER, HK_PROVIDER_ID, REPORT_TYPES
from .provider_contracts import (
    FetchedPage,
    StatementFetchResult,
    StatementProviderError,
    build_provider_http_client,
    format_budget_cost,
    http_status_error,
)

#: single source of truth in contracts; re-exported for provider callers
EASTMONEY_PROVIDER_ID = HK_PROVIDER_ID
EASTMONEY_PUBLISHER = HK_PUBLISHER

EASTMONEY_ENDPOINT = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
EASTMONEY_HOST = "datacenter.eastmoney.com"

SUMMARY_REPORT_NAME = "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY"
#: one report name per statement type (the ``_PC`` consolidated family)
STATEMENT_REPORT_NAMES = {
    "income_statement": "RPT_HKF10_FN_INCOME_PC",
    "balance_sheet": "RPT_HKF10_FN_BALANCE_PC",
    "cash_flow": "RPT_HKF10_FN_CASHFLOW_PC",
}

#: provider DATE_TYPE_CODE -> statement period kind
DATE_TYPE_CODES = {
    "annual": "001",
    "semi_annual": "002",
    "q1": "003",
    "q3": "004",
}

_DATE_TYPE_CODE_TO_REPORT_TYPE = {
    "001": "年报",
    "002": "中报",
    "003": "一季报",
    "004": "三季报",
}

_ALL_REPORT_TYPES = tuple(REPORT_TYPES)

#: rows per request; the endpoint paginates by rows and its natural report
#: size (~30-60 rows per period) would make tiny pages exceed max_pages.
EASTMONEY_PAGE_SIZE = 500

PROBE_USER_AGENT = "Mozilla/5.0 (research probe W19)"

_ALLOWED_EXCHANGES = frozenset({"HKEX", "SEHK"})


def eastmoney_secucode(exchange: str, code: str) -> str:
    if not isinstance(exchange, str) or exchange.upper() not in _ALLOWED_EXCHANGES:
        raise StatementProviderError(
            "unsupported_exchange", f"exchange {exchange!r} has no East Money HK code"
        )
    if not isinstance(code, str) or not code.isdigit() or not 1 <= len(code) <= 6:
        raise StatementProviderError(
            "invalid_security_code", "code must be 1-6 digits"
        )
    return f"{code}.HK"


def _date_text(value: Any) -> str | None:
    if isinstance(value, str) and len(value) >= 10 and value[4] == "-" and value[7] == "-":
        return value[:10]
    return None


def _guarded_url(params: dict[str, str]) -> str:
    url = f"{EASTMONEY_ENDPOINT}?{urlencode(params)}"
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != EASTMONEY_HOST:
        raise StatementProviderError(
            "invalid_endpoint", "statement endpoint must be the fixed https host"
        )
    return url


class EastMoneyHKStatementsProvider:
    """Bounded multi-page reader for one HK company statement (East Money F10)."""

    def __init__(
        self,
        http_client_factory: Callable[[AcquisitionBudget], httpx.Client] | None = None,
    ):
        self._http_client_factory = http_client_factory
        self._summary_cache: dict[str, dict[str, dict[str, Any]]] = {}

    def _client(self, budget: AcquisitionBudget) -> httpx.Client:
        return build_provider_http_client(self._http_client_factory, budget)

    # -- report metadata ---------------------------------------------------

    def _fetch_summary(
        self, client: httpx.Client, secucode: str
    ) -> dict[str, dict[str, Any]]:
        """REPORT_DATE -> {report_type, currency, account_standard, fiscal_year}."""
        cached = self._summary_cache.get(secucode)
        if cached is not None:
            return cached
        params = {
            "reportName": SUMMARY_REPORT_NAME,
            "columns": (
                "SECUCODE,START_DATE,REPORT_DATE,FISCAL_YEAR,CURRENCY,"
                "ACCOUNT_STANDARD,REPORT_TYPE"
            ),
            "filter": f'(SECUCODE="{secucode}")',
            "pageNumber": "1",
            "pageSize": "500",
            "sortTypes": "-1",
            "sortColumns": "REPORT_DATE",
            "source": "F10",
            "client": "PC",
        }
        payload = self._get_json(client, _guarded_url(params), require_success=True)
        data = (payload.get("result") or {}).get("data") or []
        meta: dict[str, dict[str, Any]] = {}
        for entry in data:
            if not isinstance(entry, dict):
                continue
            for report in entry.get("REPORT_LIST") or []:
                if not isinstance(report, dict):
                    continue
                report_date = report.get("REPORT_DATE")
                if not isinstance(report_date, str) or len(report_date) < 10:
                    continue
                period = report_date[:10].replace("-", "")
                meta[period] = {
                    "report_type": report.get("REPORT_TYPE"),
                    "currency": report.get("CURRENCY"),
                    "account_standard": report.get("ACCOUNT_STANDARD"),
                    "fiscal_year": report.get("FISCAL_YEAR"),
                    "start_date": _date_text(report.get("START_DATE")),
                }
        self._summary_cache[secucode] = meta
        return meta

    def _get_json(self, client: httpx.Client, url: str, *,
                  require_success: bool) -> dict[str, Any]:
        try:
            response = client.get(url, headers={"user-agent": PROBE_USER_AGENT})
        except ProviderBudgetStop:
            raise
        except httpx.HTTPError as exc:
            raise StatementProviderError(
                "http_error", f"{type(exc).__name__}"
            ) from exc
        status_err = http_status_error(response.status_code)
        if status_err is not None:
            _, code, detail = status_err
            raise StatementProviderError(code or "http_error", detail or f"provider returned {response.status_code}")
        try:
            payload = json.loads(response.content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StatementProviderError(
                "protocol_error", f"response is not valid JSON: {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise StatementProviderError(
                "protocol_error", "response must be a JSON object"
            )
        if require_success and (
            payload.get("success") is not True or payload.get("code") != 0
        ):
            raise StatementProviderError(
                "provider_refused", str(payload.get("message") or "provider refused")
            )
        return payload

    # -- one statement -----------------------------------------------------

    def fetch_statement(
        self,
        *,
        exchange: str,
        code: str,
        statement_type: str,
        report_types: Sequence[str] | None = None,
        max_pages: int = 64,
        page_size: int = EASTMONEY_PAGE_SIZE,
        budget: AcquisitionBudget,
        stop_before_period: str | None = None,
        identifiers: Mapping[str, str] | None = None,
    ) -> StatementFetchResult:
        del identifiers  # the East Money wire is keyed by the SEHK code alone
        secucode = eastmoney_secucode(exchange, code)
        report_name = STATEMENT_REPORT_NAMES.get(statement_type)
        if report_name is None:
            raise StatementProviderError(
                "unsupported_statement", f"statement {statement_type!r} unknown"
            )
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer")
        if stop_before_period is not None and (
            not isinstance(stop_before_period, str) or len(stop_before_period) != 8
        ):
            raise ValueError("stop_before_period must be YYYYMMDD")
        requested = _ALL_REPORT_TYPES if report_types is None else tuple(report_types)
        unknown = [kind for kind in requested if kind not in _ALL_REPORT_TYPES]
        if unknown:
            raise ValueError(f"unsupported report types: {unknown}")

        pages: list[FetchedPage] = []
        seen_periods: set[str] = set()
        previous_count: int | None = None
        terminal = "complete"
        error_code: str | None = None
        detail: str | None = None
        advertised: int | None = None

        def usage(**overrides: Any) -> StatementFetchResult:
            return StatementFetchResult(
                statement_type=statement_type,
                provider=EASTMONEY_PROVIDER_ID,
                publisher=EASTMONEY_PUBLISHER,
                exchange=exchange.upper(),
                code=code,
                paper_code=secucode,
                pages=tuple(pages),
                observed_period_count=advertised,
                terminal_reason=terminal,
                error_code=error_code,
                http_exchanges=budget.http_exchanges_used,
                response_bytes=budget.response_bytes_used,
                cost_usd=format_budget_cost(budget),
                detail=detail,
                **overrides,
            )

        client = self._client(budget)
        try:
            try:
                meta = self._fetch_summary(client, secucode)
            except ProviderBudgetStop as exc:
                terminal = "budget_stopped"
                error_code = exc.error_code
                detail = str(exc)
                return usage()
            except StatementProviderError as exc:
                terminal = "provider_error"
                error_code = exc.code
                detail = str(exc)
                return usage()
            wanted_codes = sorted(
                {DATE_TYPE_CODES[kind] for kind in requested}
            )
            advertised = sum(
                1
                for entry in meta.values()
                if isinstance((report_type := entry.get("report_type")), str)
                and hk_normalize.REPORT_TYPE_KINDS.get(report_type) in requested
            )
            date_type_filter = ""
            if set(wanted_codes) != set(DATE_TYPE_CODES.values()):
                # The endpoint's filter grammar has no single-element ``in``:
                # one code needs equality, two or more need the in-list form.
                if len(wanted_codes) == 1:
                    date_type_filter = f'(DATE_TYPE_CODE="{wanted_codes[0]}")'
                else:
                    listed = ",".join(f'"{item}"' for item in wanted_codes)
                    date_type_filter = f"(DATE_TYPE_CODE in ({listed}))"
            page_number = 1
            while page_number <= max_pages:
                if pages and stop_before_period is not None:
                    if min(pages[-1].periods) < stop_before_period:
                        terminal = "period_boundary"
                        return usage()
                params = {
                    "reportName": report_name,
                    "columns": "ALL",
                    "filter": f'(SECUCODE="{secucode}")' + date_type_filter,
                    "pageNumber": str(page_number),
                    "pageSize": str(EASTMONEY_PAGE_SIZE),
                    "sortTypes": "-1,1",
                    "sortColumns": "REPORT_DATE,STD_ITEM_CODE",
                    "source": "F10",
                    "client": "PC",
                }
                url = _guarded_url(params)
                try:
                    response = client.get(url, headers={"user-agent": PROBE_USER_AGENT})
                except ProviderBudgetStop as exc:
                    terminal = "budget_stopped"
                    error_code = exc.error_code
                    detail = str(exc)
                    return usage()
                except httpx.HTTPError as exc:
                    terminal = "provider_error"
                    error_code = "http_error"
                    detail = f"{type(exc).__name__}"
                    return usage()
                status_err = http_status_error(response.status_code)
                if status_err is not None:
                    terminal, error_code, detail = status_err
                    return usage()
                raw = response.content
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    terminal = "provider_error"
                    error_code = "protocol_error"
                    detail = str(exc)
                    return usage()
                if not isinstance(payload, dict):
                    terminal = "provider_error"
                    error_code = "protocol_error"
                    detail = "response must be a JSON object"
                    return usage()
                if payload.get("success") is not True or payload.get("code") != 0:
                    # A structured provider refusal is a named error, never a
                    # silent no_data (e.g. the filter grammar's parser errors).
                    terminal = "provider_error"
                    error_code = "provider_refused"
                    detail = str(payload.get("message") or "provider refused")
                    return usage()
                result = payload.get("result")
                if result is not None and not isinstance(result, dict):
                    terminal = "provider_error"
                    error_code = "protocol_error"
                    detail = "result must be an object or null"
                    return usage()
                data = (result or {}).get("data")
                total_count = (result or {}).get("count")
                if data is None or (isinstance(data, list) and not data):
                    terminal = "no_data" if page_number == 1 else "end_of_data"
                    return usage()
                if not isinstance(data, list):
                    terminal = "provider_error"
                    error_code = "protocol_error"
                    detail = "result.data is not a list"
                    return usage()
                if previous_count is not None and total_count != previous_count:
                    # The provider's advertised history changed mid-pagination;
                    # committing this page against the old count would be a lie.
                    terminal = "count_changed"
                    detail = f"result.count {previous_count}->{total_count}"
                    return usage()
                previous_count = total_count
                summary_currencies = {
                    val
                    for entry in meta.values()
                    if isinstance((val := entry.get("currency")), str) and val.strip()
                }
                summary_standards = {
                    val
                    for entry in meta.values()
                    if isinstance((val := entry.get("account_standard")), str) and val.strip()
                }
                default_currency = next(iter(summary_currencies)) if len(summary_currencies) == 1 else None
                default_standard = next(iter(summary_standards)) if len(summary_standards) == 1 else None
                page_meta: dict[str, dict[str, Any]] = {}
                for row in data:
                    if not isinstance(row, dict):
                        continue
                    report_date = row.get("REPORT_DATE")
                    if not isinstance(report_date, str) or len(report_date) < 10:
                        continue
                    period = report_date[:10].replace("-", "")
                    if period in meta:
                        page_meta[period] = meta[period]
                    elif period not in page_meta:
                        # HK banks and quarterly-P&L issuers (e.g. 02888.HK) publish
                        # Q1/Q3 income and balance-sheet rows that have no cash-flow
                        # summary entry; derive metadata from the row's own provider
                        # fields plus the issuer's single consistent summary currency.
                        report_type = _DATE_TYPE_CODE_TO_REPORT_TYPE.get(str(row.get("DATE_TYPE_CODE") or ""))
                        if report_type is not None:
                            page_meta[period] = {
                                "report_type": report_type,
                                "currency": default_currency,
                                "account_standard": default_standard,
                                "fiscal_year": row.get("FISCAL_YEAR"),
                                "start_date": _date_text(row.get("START_DATE")),
                            }
                wrapper: dict[str, Any] = {
                    "schema_version": hk_normalize.PAGE_SCHEMA_VERSION,
                    "provider_response": payload,
                    "provider_response_sha256": hashlib.sha256(raw).hexdigest(),
                    "report_meta": page_meta,
                }
                wrapper_bytes = json.dumps(
                    wrapper, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                try:
                    normalized = hk_normalize.normalize_hk_page(
                        wrapper_bytes, statement_type=statement_type,
                        page_number=page_number,
                    )
                except hk_normalize.NormalizeProtocolError as exc:
                    terminal = "provider_error"
                    error_code = "protocol_error"
                    detail = str(exc)
                    return usage()
                if not normalized.page_had_data or not normalized.reports:
                    terminal = "no_data" if page_number == 1 else "end_of_data"
                    return usage()
                page_periods = frozenset(
                    report.period_end_compact for report in normalized.reports
                )
                new_periods = page_periods - seen_periods
                pages.append(FetchedPage(
                    page_number=page_number,
                    url=url,
                    raw_bytes=wrapper_bytes,
                    sha256=hashlib.sha256(wrapper_bytes).hexdigest(),
                    statement_source=report_name,
                    report_count=len(page_periods),
                    periods=tuple(sorted(page_periods, reverse=True)),
                    provider=EASTMONEY_PROVIDER_ID,
                    prevalidated_reports=normalized.reports,
                ))
                if page_number > 1 and not new_periods:
                    terminal = "no_progress"
                    return usage()
                seen_periods |= page_periods
                if len(data) < EASTMONEY_PAGE_SIZE:
                    # The server returned a short page: older history is done.
                    terminal = "end_of_data"
                    return usage()
                page_number += 1
            terminal = "max_pages"
            return usage()
        finally:
            client.close()


__all__ = [
    "DATE_TYPE_CODES",
    "EASTMONEY_ENDPOINT",
    "EASTMONEY_PAGE_SIZE",
    "EASTMONEY_PROVIDER_ID",
    "EASTMONEY_PUBLISHER",
    "EastMoneyHKStatementsProvider",
    "SUMMARY_REPORT_NAME",
    "STATEMENT_REPORT_NAMES",
    "eastmoney_secucode",
]
