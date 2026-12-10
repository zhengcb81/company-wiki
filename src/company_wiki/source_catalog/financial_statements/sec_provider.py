"""SEC EDGAR XBRL companyfacts provider: one bounded document per issuer.

``https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`` carries the
issuer's entire tagged history, so one GET answers every statement of one
request: the provider memoizes the document per CIK and later statements of
the same request reuse the bytes with zero additional HTTP. The CIK comes
from the resolved identity snapshot (``identifiers.cik``), never from caller
text; every termination is named and the shared budget meters the exchange.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Callable, Mapping, Sequence

import httpx

from company_wiki.source_catalog.bounded_http import (
    BudgetedHTTPTransport,
    ProviderBudgetStop,
)
from company_wiki.source_catalog.download_budget import AcquisitionBudget

from .contracts import SEC_PROVIDER_ID, SEC_PUBLISHER
from .normalize import NormalizeProtocolError
from .provider_contracts import (FetchedPage, StatementFetchResult,
    StatementProviderError)
from .sec_normalize import SEC_STATEMENT_SOURCE, normalize_companyfacts

SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/"
SEC_USER_AGENT = "company-wiki filing-fetch statements research probe (W19)"


class SecEdgarStatementsProvider:
    """Bounded single-document reader for one issuer's XBRL company facts."""

    def __init__(
        self,
        http_client_factory: Callable[[AcquisitionBudget], httpx.Client] | None = None,
    ):
        self._http_client_factory = http_client_factory
        self._documents: dict[str, tuple[bytes, str | None, str | None, str | None]] = {}

    def _client(self, budget: AcquisitionBudget) -> httpx.Client:
        if self._http_client_factory is not None:
            return self._http_client_factory(budget)
        return httpx.Client(
            transport=BudgetedHTTPTransport(httpx.HTTPTransport(), budget)
        )

    @staticmethod
    def _cik(identifiers: Mapping[str, str] | None) -> str:
        if not identifiers:
            raise StatementProviderError(
                "identity_missing_cik", "resolved identity carries no identifiers"
            )
        cik = identifiers.get("cik")
        if not isinstance(cik, str) or not cik.strip():
            raise StatementProviderError(
                "identity_missing_cik", "resolved identity carries no CIK identifier"
            )
        cik = cik.strip()
        if not cik.isdigit() or not 1 <= len(cik) <= 10:
            raise StatementProviderError(
                "invalid_cik", f"CIK {cik!r} is not a 1-10 digit identifier"
            )
        return cik.zfill(10)

    def _document(
        self, cik: str, budget: AcquisitionBudget
    ) -> tuple[bytes, str | None, str | None, str | None]:
        """(bytes, terminal_reason, error_code, detail) for the issuer document.

        Memoized per CIK on this provider instance: one request's three
        statement calls share one HTTP exchange. A non-200 document caches an
        empty bytes marker with its named terminal reason.
        """
        if cik in self._documents:
            return self._documents[cik]
        url = f"{SEC_COMPANYFACTS_URL}CIK{cik}.json"
        client = self._client(budget)
        try:
            try:
                response = client.get(
                    url,
                    headers={"user-agent": SEC_USER_AGENT, "accept": "application/json"},
                )
            except ProviderBudgetStop as exc:
                outcome: tuple[bytes, str | None, str | None, str | None] = (
                    b"", "budget_stopped", exc.error_code, str(exc),
                )
                self._documents[cik] = outcome
                return outcome
            except httpx.HTTPError as exc:
                outcome = (b"", "provider_error", "http_error", type(exc).__name__)
                self._documents[cik] = outcome
                return outcome
        finally:
            client.close()
        if response.status_code == 404:
            outcome = (b"", "no_data", None, None)
            self._documents[cik] = outcome
            return outcome
        if response.status_code == 403:
            outcome = (b"", "provider_error", "forbidden", None)
            self._documents[cik] = outcome
            return outcome
        if response.status_code == 429:
            outcome = (b"", "provider_error", "too_many_requests", None)
            self._documents[cik] = outcome
            return outcome
        if response.status_code != 200:
            outcome = (b"", "provider_error", "http_error", f"status={response.status_code}")
            self._documents[cik] = outcome
            return outcome
        raw = response.content
        try:
            json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            outcome = (b"", "provider_error", "protocol_error", str(exc))
            self._documents[cik] = outcome
            return outcome
        outcome = (raw, None, None, None)
        self._documents[cik] = outcome
        return outcome

    def fetch_statement(
        self,
        *,
        exchange: str,
        code: str,
        statement_type: str,
        report_types: Sequence[str] | None = None,
        max_pages: int = 64,
        page_size: int = 10,
        budget: AcquisitionBudget,
        stop_before_period: str | None = None,
        identifiers: Mapping[str, str] | None = None,
    ) -> StatementFetchResult:
        cik = self._cik(identifiers)
        if stop_before_period is not None and (
            not isinstance(stop_before_period, str) or len(stop_before_period) != 8
        ):
            raise ValueError("stop_before_period must be YYYYMMDD")
        raw, terminal, error_code, detail = self._document(cik, budget)
        if terminal is not None:
            return StatementFetchResult(
                statement_type=statement_type,
                provider=SEC_PROVIDER_ID,
                publisher=SEC_PUBLISHER,
                exchange=exchange.upper(),
                code=code,
                paper_code=cik,
                pages=(),
                observed_period_count=None,
                terminal_reason=terminal,
                error_code=error_code,
                http_exchanges=budget.http_exchanges_used,
                response_bytes=budget.response_bytes_used,
                cost_usd=str(budget.cost_usd_used.quantize(Decimal("0.01")))
                if budget.cost_usd_used
                else "0.00",
                detail=detail,
            )
        if not raw:
            return self._result(statement_type, exchange, code, cik, budget,
                                terminal="no_data", pages=())
        try:
            normalized = normalize_companyfacts(raw, statement_type=statement_type, page_number=1)
        except NormalizeProtocolError as exc:
            return StatementFetchResult(
                statement_type=statement_type,
                provider=SEC_PROVIDER_ID,
                publisher=SEC_PUBLISHER,
                exchange=exchange.upper(),
                code=code,
                paper_code=cik,
                pages=(),
                observed_period_count=None,
                terminal_reason="provider_error",
                error_code="protocol_error",
                http_exchanges=budget.http_exchanges_used,
                response_bytes=budget.response_bytes_used,
                cost_usd=str(budget.cost_usd_used.quantize(Decimal("0.01")))
                if budget.cost_usd_used
                else "0.00",
                detail=str(exc),
            )
        if not normalized.reports:
            return self._result(statement_type, exchange, code, cik, budget,
                                terminal="no_data", pages=())
        periods = tuple(sorted({r.period_end_compact for r in normalized.reports}, reverse=True))
        page = FetchedPage(
            page_number=1,
            url=f"{SEC_COMPANYFACTS_URL}CIK{cik}.json",
            raw_bytes=raw,
            sha256=hashlib.sha256(raw).hexdigest(),
            statement_source=SEC_STATEMENT_SOURCE,
            report_count=None,
            periods=periods,
            provider=SEC_PROVIDER_ID,
        )
        return self._result(statement_type, exchange, code, cik, budget,
                            terminal="end_of_data", pages=(page,))

    @staticmethod
    def _result(
        statement_type: str,
        exchange: str,
        code: str,
        cik: str,
        budget: AcquisitionBudget,
        *,
        terminal: str,
        pages: tuple[FetchedPage, ...],
    ) -> StatementFetchResult:
        return StatementFetchResult(
            statement_type=statement_type,
            provider=SEC_PROVIDER_ID,
            publisher=SEC_PUBLISHER,
            exchange=exchange.upper(),
            code=code,
            paper_code=cik,
            pages=pages,
            observed_period_count=None,
            terminal_reason=terminal,
            error_code=None,
            http_exchanges=budget.http_exchanges_used,
            response_bytes=budget.response_bytes_used,
            cost_usd=str(budget.cost_usd_used.quantize(Decimal("0.01")))
            if budget.cost_usd_used
            else "0.00",
            detail=None,
        )


__all__ = [
    "SEC_COMPANYFACTS_URL",
    "SEC_PROVIDER_ID",
    "SEC_USER_AGENT",
    "SecEdgarStatementsProvider",
]
