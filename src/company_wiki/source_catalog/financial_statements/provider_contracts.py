"""Provider-independent acquisition port and source-page observations; no I/O."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Mapping, Protocol, Sequence

import httpx

from ..bounded_http import BudgetedHTTPTransport
from ..download_budget import AcquisitionBudget
from .contracts import HK_PROVIDER_ID, SEC_PROVIDER_ID, SINA_PROVIDER_ID, SINA_PUBLISHER
from .hk_normalize import normalize_hk_page
from .normalize import NormalizedPage, normalize_page
from .sec_normalize import normalize_companyfacts


def build_provider_http_client(
    factory: Callable[[AcquisitionBudget], httpx.Client] | None,
    budget: AcquisitionBudget,
) -> httpx.Client:
    if factory is not None:
        return factory(budget)
    return httpx.Client(transport=BudgetedHTTPTransport(httpx.HTTPTransport(), budget))


def format_budget_cost(budget: AcquisitionBudget) -> str:
    return (
        str(budget.cost_usd_used.quantize(Decimal("0.01")))
        if budget.cost_usd_used
        else "0.00"
    )


def http_status_error(
    status_code: int, *, not_found_is_no_data: bool = False
) -> tuple[str, str | None, str | None] | None:
    if status_code == 200:
        return None
    if not_found_is_no_data and status_code == 404:
        return "no_data", None, None
    if status_code == 403:
        return "provider_error", "forbidden", None
    if status_code == 429:
        return "provider_error", "too_many_requests", None
    return "provider_error", "http_error", f"status={status_code}"


def normalize_provider_page(
    raw: bytes | str,
    *,
    statement_type: str,
    page_number: int,
    provider: str = SINA_PROVIDER_ID,
) -> NormalizedPage:
    if provider == SEC_PROVIDER_ID:
        return normalize_companyfacts(
            raw, statement_type=statement_type, page_number=page_number
        )
    if provider == HK_PROVIDER_ID:
        return normalize_hk_page(
            raw, statement_type=statement_type, page_number=page_number
        )
    return normalize_page(
        raw, statement_type=statement_type, page_number=page_number
    )

class StatementProviderError(RuntimeError):
    """Named provider refusal (never a payload echo)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FetchedPage:
    page_number: int
    url: str
    raw_bytes: bytes
    sha256: str
    statement_source: str
    report_count: int | None
    periods: tuple[str, ...]
    provider: str = SINA_PROVIDER_ID
    prevalidated_reports: tuple[Any, ...] | None = None

    def normalized(self, statement_type: str) -> NormalizedPage:
        return normalize_provider_page(
            self.raw_bytes,
            statement_type=statement_type,
            page_number=self.page_number,
            provider=self.provider,
        )


@dataclass(frozen=True)
class StatementFetchResult:
    statement_type: str
    provider: str = SINA_PROVIDER_ID
    publisher: str = SINA_PUBLISHER
    exchange: str = ""
    code: str = ""
    paper_code: str = ""
    pages: tuple[FetchedPage, ...] = ()
    observed_period_count: int | None = None
    terminal_reason: str = "complete"
    error_code: str | None = None
    http_exchanges: int = 0
    response_bytes: int = 0
    cost_usd: str = "0.00"
    detail: str | None = None

    @property
    def unique_periods_list(self) -> list[str]:
        seen: dict[str, None] = {}
        for page in self.pages:
            for period in page.periods:
                seen.setdefault(period, None)
        return sorted(seen, reverse=True)

    @property
    def unique_periods(self) -> int:
        return len(self.unique_periods_list)



class StatementsProvider(Protocol):
    def fetch_statement(self, *, exchange: str, code: str, statement_type: str,
        report_types: Sequence[str] | None = None, max_pages: int = 64,
        page_size: int = 10, budget: AcquisitionBudget,
        stop_before_period: str | None = None,
        identifiers: Mapping[str, str] | None = None) -> StatementFetchResult: ...
