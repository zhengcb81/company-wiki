"""SEC provider: one memoized document per issuer, named terminals, budget."""

from __future__ import annotations

import json

import httpx
import pytest

from company_wiki.source_catalog.download_budget import AcquisitionBudget
from company_wiki.source_catalog.financial_statements.contracts import (
    SEC_PROVIDER_ID,
    SEC_PUBLISHER,
)
from company_wiki.source_catalog.financial_statements.sec_provider import (
    SEC_COMPANYFACTS_URL,
    SecEdgarStatementsProvider,
)
from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
from company_wiki.source_catalog.financial_statements.provider_contracts import (
    StatementProviderError,
)


def _budget(limit: int = 8 * 1024 * 1024, seconds: float = 30.0) -> AcquisitionBudget:
    return AcquisitionBudget.from_limits(
        max_response_bytes=limit, max_seconds=seconds, max_cost_usd="0.00"
    )


def _companyfacts_bytes() -> bytes:
    return json.dumps({
        "cik": 789019,
        "entityName": "TEST CORP",
        "facts": {"us-gaap": {
            "Assets": {"label": "Assets", "units": {"USD": [{
                "end": "2026-06-30", "val": 1000, "accn": "a", "fy": 2026,
                "fp": "FY", "form": "10-K", "filed": "2026-07-29",
            }]}},
            "Revenues": {"label": "Revenues", "units": {"USD": [{
                "start": "2025-07-01", "end": "2026-06-30", "val": 2000,
                "accn": "a", "fy": 2026, "fp": "FY", "form": "10-K",
                "filed": "2026-07-29",
            }]}},
        }},
    }).encode("utf-8")


class _Recorder:
    def __init__(self, response_factory):
        self.response_factory = response_factory
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        return self.response_factory(request)


def _provider_with(recorder: _Recorder) -> SecEdgarStatementsProvider:
    def factory(budget):
        return httpx.Client(
            transport=BudgetedHTTPTransport(httpx.MockTransport(recorder), budget)
        )
    return SecEdgarStatementsProvider(http_client_factory=factory)


def _fetch(provider, identifiers={"cik": "789019"}, statement_type="balance_sheet"):
    return provider.fetch_statement(
        exchange="NASDAQ", code="TEST", statement_type=statement_type,
        budget=_budget(), identifiers=identifiers,
    )


def test_one_http_exchange_serves_all_statements():
    recorder = _Recorder(lambda request: httpx.Response(
        200, content=_companyfacts_bytes(),
        headers={"content-type": "application/json"},
    ))
    provider = _provider_with(recorder)
    budget = _budget()

    def fetch(statement_type):
        return provider.fetch_statement(
            exchange="NASDAQ", code="TEST", statement_type=statement_type,
            budget=budget, identifiers={"cik": "789019"},
        )

    first = fetch("balance_sheet")
    assert first.terminal_reason == "end_of_data"
    assert first.provider == SEC_PROVIDER_ID
    assert first.publisher == SEC_PUBLISHER
    assert len(first.pages) == 1
    assert first.http_exchanges == 1
    second = fetch("income_statement")
    assert second.terminal_reason == "end_of_data"
    assert second.http_exchanges == 1  # memoized, no second exchange
    third = fetch("cash_flow")
    assert third.terminal_reason == "no_data"  # honest: no cash-flow slots tagged
    assert third.http_exchanges == 1
    assert len(recorder.requests) == 1
    assert recorder.requests[0].startswith(SEC_COMPANYFACTS_URL)
    assert recorder.requests[0].endswith("CIK0000789019.json")


def test_document_bytes_are_the_committed_page():
    recorder = _Recorder(lambda request: httpx.Response(200, content=_companyfacts_bytes()))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    page = result.pages[0]
    assert page.raw_bytes == _companyfacts_bytes()
    assert page.statement_source == "companyfacts"
    assert page.page_number == 1
    assert page.provider == SEC_PROVIDER_ID
    normalized = page.normalized("balance_sheet")
    assert [r.period_end for r in normalized.reports] == ["2026-06-30"]


def test_missing_identifiers_is_named_refusal():
    provider = SecEdgarStatementsProvider()
    with pytest.raises(StatementProviderError) as excinfo:
        _fetch(provider, identifiers=None)
    assert excinfo.value.code == "identity_missing_cik"
    with pytest.raises(StatementProviderError) as excinfo:
        _fetch(provider, identifiers={})
    assert excinfo.value.code == "identity_missing_cik"


def test_404_is_no_data():
    recorder = _Recorder(lambda request: httpx.Response(404, text="no companyfacts"))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    assert result.terminal_reason == "no_data"
    assert result.pages == ()


def test_403_is_forbidden_provider_error():
    recorder = _Recorder(lambda request: httpx.Response(403, text="forbidden"))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    assert result.terminal_reason == "provider_error"
    assert result.error_code == "forbidden"


def test_429_is_too_many_requests():
    recorder = _Recorder(lambda request: httpx.Response(429, text="slow down"))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    assert result.terminal_reason == "provider_error"
    assert result.error_code == "too_many_requests"


def test_non_json_200_is_protocol_error():
    recorder = _Recorder(lambda request: httpx.Response(200, content=b"<html>oops</html>"))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    assert result.terminal_reason == "provider_error"
    assert result.error_code == "protocol_error"


def test_document_without_annual_facts_is_no_data():
    payload = json.dumps({"cik": 789019, "entityName": "X", "facts": {"us-gaap": {
        "Assets": {"label": "Assets", "units": {"USD": [{
            "end": "2026-09-30", "val": 1, "accn": "x", "fy": 2026,
            "fp": "Q3", "form": "10-Q", "filed": "2026-10-30",
        }]}},
    }}}).encode("utf-8")
    recorder = _Recorder(lambda request: httpx.Response(200, content=payload))
    provider = _provider_with(recorder)
    result = _fetch(provider)
    assert result.terminal_reason == "no_data"


def test_cik_is_zero_padded_to_ten_digits():
    recorder = _Recorder(lambda request: httpx.Response(200, content=_companyfacts_bytes()))
    provider = _provider_with(recorder)
    _fetch(provider, identifiers={"cik": "353278"})
    assert recorder.requests[0].endswith("CIK0000353278.json")


def test_budget_exhaustion_is_named():
    def factory(budget):
        # a transport that rejects the request as over-budget immediately
        return httpx.Client(
            transport=BudgetedHTTPTransport(
                httpx.MockTransport(_Recorder(lambda request: httpx.Response(200, content=b"{}"))),
                budget,
            )
        )

    tiny = AcquisitionBudget.from_limits(
        max_response_bytes=1, max_seconds=30.0, max_cost_usd="0.00"
    )
    provider = SecEdgarStatementsProvider(http_client_factory=factory)
    result = provider.fetch_statement(
        exchange="NASDAQ", code="TEST", statement_type="balance_sheet",
        budget=tiny, identifiers={"cik": "789019"},
    )
    assert result.terminal_reason in {"budget_stopped", "provider_error"}


@pytest.mark.parametrize(
    ("status_code", "expected_terminal", "expected_error_code"),
    [
        (429, "provider_error", "too_many_requests"),
        (403, "provider_error", "forbidden"),
        (500, "provider_error", "http_error"),
    ],
)
def test_multi_statement_propagates_cached_http_error_without_refetch(
    status_code: int, expected_terminal: str, expected_error_code: str
):
    recorder = _Recorder(lambda request: httpx.Response(status_code, text="error"))
    provider = _provider_with(recorder)
    budget = _budget()
    results = [
        provider.fetch_statement(
            exchange="NASDAQ", code="TEST", statement_type=statement_type,
            budget=budget, identifiers={"cik": "789019"},
        )
        for statement_type in ("income_statement", "balance_sheet", "cash_flow")
    ]
    assert len(recorder.requests) == 1
    for res in results:
        assert res.terminal_reason == expected_terminal
        assert res.error_code == expected_error_code
        assert res.pages == ()


def test_multi_statement_propagates_cached_budget_stop_without_refetch():
    recorder = _Recorder(lambda request: httpx.Response(200, content=b"{}"))
    provider = _provider_with(recorder)
    tiny = AcquisitionBudget.from_limits(
        max_response_bytes=1, max_seconds=30.0, max_cost_usd="0.00"
    )
    results = [
        provider.fetch_statement(
            exchange="NASDAQ", code="TEST", statement_type=statement_type,
            budget=tiny, identifiers={"cik": "789019"},
        )
        for statement_type in ("income_statement", "balance_sheet", "cash_flow")
    ]
    assert len(recorder.requests) == 1
    assert all(res.terminal_reason == "budget_stopped" for res in results)
    assert len({res.error_code for res in results}) == 1
    assert results[0].error_code is not None
    assert all(res.pages == () for res in results)
