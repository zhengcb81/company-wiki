"""Offline HK lane: East Money HK F10 provider, wrapper normalization, service.

Covers the three new behaviors without any network: the provider's summary +
paginated statement fetches over a mock transport, the self-describing page
wrapper normalization (provider REPORT_TYPE kinds, currency mapping, per-share
units, resolvable pointers), and the market-dispatched service publishing
``eastmoney_hk`` versions whose stored period kinds survive fiscal-year ends
that a month-day table would mislabel (03-31 annuals).
"""

from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.service import SourceCatalog
from company_wiki.source_catalog.financial_statements import contracts, normalize
from company_wiki.source_catalog.financial_statements.hk_normalize import (
    normalize_hk_page,
)
from company_wiki.source_catalog.financial_statements.hk_provider import (
    EASTMONEY_PROVIDER_ID,
    EastMoneyHKStatementsProvider,
)
from company_wiki.source_catalog.financial_statements.provider_contracts import (
    StatementProviderError,
)
from company_wiki.source_catalog.financial_statements.repository import (
    FinancialStatementRepository,
    StatementSecurity,
)
from company_wiki.source_catalog.financial_statements.service import (
    FinancialStatementsService,
)
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter

SECU = "09999.HK"
CODE = "09999"

REQUEST = {
    "schema_version": "financial-statements-request/1",
    "company_query": "09999",
    "market": "HK",
    "statements": ["income_statement", "balance_sheet", "cash_flow"],
    "report_types": ["annual"],
    "knowledge_mode": "current_snapshot",
    "as_of_date": "2026-11-27",
    "intent": "fetch_if_missing",
    "acquisition_limits": {
        "max_bytes": 8000000, "timeout_seconds": 120, "max_cost_usd": "0.00",
    },
}


def _summary_payload() -> dict:
    return {
        "version": "test",
        "result": {"pages": 1, "data": [{"SECUCODE": SECU, "REPORT_LIST": [
            {
                "SECUCODE": SECU, "START_DATE": "2024-04-01 00:00:00",
                "REPORT_DATE": "2025-03-31 00:00:00", "FISCAL_YEAR": "3-31",
                "CURRENCY": "人民币", "ACCOUNT_STANDARD": "国际会计准则",
                "REPORT_TYPE": "年报",
            },
            {
                "SECUCODE": SECU, "START_DATE": "2023-04-01 00:00:00",
                "REPORT_DATE": "2024-03-31 00:00:00", "FISCAL_YEAR": "3-31",
                "CURRENCY": "人民币", "ACCOUNT_STANDARD": "国际会计准则",
                "REPORT_TYPE": "年报",
            },
        ]}]},
        "success": True, "message": "ok", "code": 0,
    }


def _statement_rows(periods: list[str], *, start: bool) -> list[dict]:
    rows = []
    for period in periods:
        base = [
            {"STD_ITEM_CODE": "004001001", "STD_ITEM_NAME": "营业额",
             "AMOUNT": 1234567000000, "REPORT_DATE": f"{period} 00:00:00",
             "DATE_TYPE_CODE": "001"},
            {"STD_ITEM_CODE": "004001999", "STD_ITEM_NAME": "营运收入",
             "AMOUNT": 1234567000000, "REPORT_DATE": f"{period} 00:00:00",
             "DATE_TYPE_CODE": "001"},
            {"STD_ITEM_CODE": "004027002", "STD_ITEM_NAME": "每股基本盈利",
             "AMOUNT": 9.87, "REPORT_DATE": f"{period} 00:00:00",
             "DATE_TYPE_CODE": "001"},
        ]
        if start:
            for row in base:
                row["START_DATE"] = "2024-04-01 00:00:00" if period == "2025-03-31" else "2023-04-01 00:00:00"
        rows.extend(base)
    return rows


def _statement_payload(rows: list[dict], *, count: int | None = None) -> dict:
    return {
        "version": "test",
        "result": {"pages": 1, "data": rows,
                   "count": count if count is not None else len(rows)},
        "success": True, "message": "ok", "code": 0,
    }


def _responses() -> dict[tuple[str, int], dict]:
    return {
        ("RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY", 1): _summary_payload(),
        ("RPT_HKF10_FN_INCOME_PC", 1): _statement_payload(
            _statement_rows(["2025-03-31", "2024-03-31"], start=True)),
        ("RPT_HKF10_FN_BALANCE_PC", 1): _statement_payload(
            _statement_rows(["2025-03-31", "2024-03-31"], start=False)),
        ("RPT_HKF10_FN_CASHFLOW_PC", 1): _statement_payload(
            _statement_rows(["2025-03-31", "2024-03-31"], start=True)),
    }


def _hk_provider(responses: dict) -> EastMoneyHKStatementsProvider:
    def factory(budget):
        def handler(request: httpx.Request) -> httpx.Response:
            params = dict(request.url.params)
            key = (params.get("reportName", ""), int(params.get("pageNumber", "1")))
            if key not in responses:
                return httpx.Response(200, content=b"{}")
            payload = json.dumps(responses[key], ensure_ascii=False).encode("utf-8")
            return httpx.Response(200, content=payload)

        from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport

        return httpx.Client(
            transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget)
        )

    return EastMoneyHKStatementsProvider(http_client_factory=factory)


class TestSecucode:
    def test_rejects_non_hk_exchange(self):
        from company_wiki.source_catalog.financial_statements.hk_provider import (
            eastmoney_secucode,
        )

        with pytest.raises(StatementProviderError):
            eastmoney_secucode("SSE", "600000")

    def test_builds_secucode(self):
        from company_wiki.source_catalog.financial_statements.hk_provider import (
            eastmoney_secucode,
        )
        assert eastmoney_secucode("HKEX", "00700") == "00700.HK"
        assert eastmoney_secucode("SEHK", "09988") == "09988.HK"


class TestNormalize:
    def test_wrapper_normalizes_kinds_currency_and_pointer(self):
        responses = _responses()
        provider = _hk_provider(responses)
        from company_wiki.source_catalog.download_budget import AcquisitionBudget

        result = provider.fetch_statement(
            exchange="HKEX", code=CODE, statement_type="income_statement",
            report_types=("annual",),
            budget=AcquisitionBudget.from_limits(
                max_response_bytes=10_000_000, max_seconds=60, max_cost_usd="0.00"),
        )
        assert result.terminal_reason == "end_of_data"
        page_bytes = result.pages[0].raw_bytes
        page = normalize_hk_page(page_bytes, statement_type="income_statement", page_number=1)
        assert result.pages[0].normalized("income_statement") == page
        assert [report.period_end for report in page.reports] == ["2025-03-31", "2024-03-31"]
        report = page.reports[0]
        # Fiscal-year kind comes from the provider's REPORT_TYPE, not month-day.
        assert report.period_kind == "annual"
        assert report.period_start == "2024-04-01"
        assert report.currency == "CNY"
        assert report.consolidation == "consolidated"
        assert report.provider_rType == "年报"
        assert report.provider_data_source == "国际会计准则"
        assert report.provider_date_description == "3-31"
        revenue = report.row_by_field("004001001")
        assert revenue.value_decimal == "1234567000000"
        assert revenue.unit is None and revenue.scale is None
        eps = report.row_by_field("004027002")
        assert eps.unit == "CNY/share" and eps.scale == 1
        # The pointer resolves inside the committed wrapper bytes.
        document = json.loads(page_bytes.decode("utf-8"))
        pointer_parts = revenue.json_pointer.strip("/").split("/")
        value = document
        for part in pointer_parts:
            value = value[int(part)] if part.isdigit() else value[part]
        assert value == 1234567000000

    def test_rejects_page_without_meta(self):
        payload = _statement_payload(_statement_rows(["2025-03-31"], start=True))
        wrapper = {
            "schema_version": "financial-statements-eastmoney-hk-page/1",
            "provider_response": payload,
            "provider_response_sha256": "0" * 64,
            "report_meta": {},  # the summary lost its periods
        }
        with pytest.raises(normalize.NormalizeProtocolError):
            normalize_hk_page(
                json.dumps(wrapper, ensure_ascii=False).encode("utf-8"),
                statement_type="income_statement", page_number=1,
            )

    @pytest.mark.parametrize("raw_body", [b"[]", b"null"])
    def test_provider_non_object_json_returns_protocol_error(self, raw_body: bytes):
        from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
        from company_wiki.source_catalog.download_budget import AcquisitionBudget

        def factory(budget):
            def handler(request: httpx.Request) -> httpx.Response:
                params = dict(request.url.params)
                if params.get("reportName") == "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY":
                    return httpx.Response(
                        200,
                        content=json.dumps(_summary_payload(), ensure_ascii=False).encode("utf-8"),
                    )
                return httpx.Response(200, content=raw_body)

            return httpx.Client(
                transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget)
            )

        provider = EastMoneyHKStatementsProvider(http_client_factory=factory)
        result = provider.fetch_statement(
            exchange="HKEX", code=CODE, statement_type="income_statement",
            report_types=("annual",),
            budget=AcquisitionBudget.from_limits(
                max_response_bytes=10_000_000, max_seconds=60, max_cost_usd="0.00"
            ),
        )
        assert result.terminal_reason == "provider_error"
        assert result.error_code == "protocol_error"
        assert result.pages == ()


class TestService:
    def _wiki_root(self, tmp_path: Path) -> Path:
        project = tmp_path / "wiki"
        companies = project / "companies"
        companies.mkdir(parents=True)
        config = CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", companies, "company_raw", priority=10),),
        )
        with closing(SourceCatalog(config)) as catalog:
            catalog.scan()
        SecurityMasterStore(config.catalog_dir / "security_master").write_market(
            "HK",
            (
                SecurityRecord(
                    canonical_name="测试控股", market="HK", exchange="HKEX",
                    ticker=CODE, security_id=CODE, aliases=("测试",),
                    active=True, source_name="hkex",
                    source_url="https://www1.hkexnews.hk/",
                    source_record_id="99999", identifiers={},
                ),
            ),
            retrieved_at="2026-11-01T00:00:00Z",
            sources=("hkex",),
        )
        return project

    def _service(self, project: Path, responses: dict) -> FinancialStatementsService:
        catalog = SourceCatalog(CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", project / "companies", "company_raw",
                            priority=10),),
        ))
        provider = _hk_provider(responses)
        return FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog),
            provider=None, providers={"HK": provider},
        )

    def test_fetch_publishes_hk_versions_with_stored_kinds(self, tmp_path):
        project = self._wiki_root(tmp_path)
        service = self._service(project, _responses())
        try:
            request = contracts.StatementsRequest.from_payload(REQUEST)
            response = service.handle_request(request)
        finally:
            service.catalog.close()
        assert response["status"] == "complete"
        assert response["company_identity"]["market"] == "HK"
        assert response["company_identity"]["security_id"] == CODE
        for statement in response["statements"]:
            assert statement["status"] == "complete"
            assert statement["provider"] == EASTMONEY_PROVIDER_ID
            assert statement["point_in_time_quality"] == "current_snapshot"
        income = response["statements"][0]
        assert [report["period_end"] for report in income["reports"]] == [
            "2025-03-31", "2024-03-31",
        ]
        annual = income["reports"][0]
        # 03-31 stays annual through the whole response chain.
        assert annual["period_kind"] == "annual"
        assert annual["period_start"] == "2024-04-01"
        assert annual["currency"] == "CNY"
        assert annual["consolidation"] == "consolidated"
        assert annual["source_ref"]["document_id"]

        import sqlite3

        db = project / ".source_catalog" / "catalog.sqlite3"
        with closing(sqlite3.connect(db)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT market, provider, period_kind, period_start FROM financial_statement_versions"
            ).fetchall()
        assert rows and all(
            row["market"] == "HK" and row["provider"] == EASTMONEY_PROVIDER_ID
            and row["period_kind"] == "annual"
            for row in rows
        )
        assert any(row["period_start"] == "2024-04-01" for row in rows)

    def test_reuse_only_zero_http_and_fiscal_kind_selection(self, tmp_path):
        project = self._wiki_root(tmp_path)
        service = self._service(project, _responses())
        try:
            fetch_request = contracts.StatementsRequest.from_payload(REQUEST)
            service.handle_request(fetch_request)
            reuse_request = contracts.StatementsRequest.from_payload({
                **REQUEST, "intent": "reuse_only", "report_types": ["annual"],
            })
            reuse = service.handle_request(reuse_request)
        finally:
            service.catalog.close()
        assert reuse["status"] == "complete"
        assert reuse["usage"]["http_requests"] == 0
        assert reuse["usage"]["cost_usd"] == "0.00"
        income = reuse["statements"][0]
        # A month-day kind table would file 03-31 under q1 and drop the report.
        assert [report["period_end"] for report in income["reports"]] == [
            "2025-03-31", "2024-03-31",
        ]

    def test_point_in_time_capture_semantics(self, tmp_path):
        from datetime import datetime, timedelta, timezone

        today = datetime.now(timezone.utc).date().isoformat()
        yesterday = (
            datetime.now(timezone.utc).date() - timedelta(days=1)
        ).isoformat()
        project = self._wiki_root(tmp_path)
        service = self._service(project, _responses())
        try:
            service.handle_request(contracts.StatementsRequest.from_payload({
                **REQUEST, "as_of_date": today,
            }))
            before = contracts.StatementsRequest.from_payload({
                **REQUEST, "intent": "reuse_only", "knowledge_mode": "point_in_time",
                "as_of_date": yesterday,
            })
            response = service.handle_request(before)
            assert response["status"] == "not_found"
            assert response["statements"][0]["point_in_time_quality"] == (
                "historical_asof_unverifiable"
            )
            on_day = contracts.StatementsRequest.from_payload({
                **REQUEST, "intent": "reuse_only", "knowledge_mode": "point_in_time",
                "as_of_date": today,
            })
            response = service.handle_request(on_day)
            assert response["status"] == "complete"
            assert response["statements"][0]["point_in_time_quality"] == "pit_verified"
        finally:
            service.catalog.close()

    def test_missing_hk_provider_does_not_fall_back_to_cn_provider(self, tmp_path):
        project = self._wiki_root(tmp_path)
        calls: list[dict] = []

        class _UnexpectedCNProvider:
            def fetch_statement(self, **kwargs):
                calls.append(kwargs)
                raise AssertionError("CN provider must not be called for HK market")

        cn_provider = _UnexpectedCNProvider()
        with closing(SourceCatalog(CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", project / "companies", "company_raw",
                            priority=10),),
        ))) as catalog:
            service = FinancialStatementsService(
                catalog=catalog,
                writer=CanonicalSourceWriter(catalog),
                provider=cn_provider,
                providers={"CN": cn_provider},
            )
            response = service.handle_request(
                contracts.StatementsRequest.from_payload(REQUEST)
            )
        assert calls == []
        assert response["status"] == "unavailable"
        assert all(
            stmt["status"] == "unavailable" and stmt["error_code"] == "provider_unavailable"
            for stmt in response["statements"]
        )


class TestRepositoryScope:
    def test_provider_filter_keeps_markets_apart(self, tmp_path):
        from company_wiki.source_catalog.canonical_writer import (
            CanonicalSourceWriter, ThirdPartyDatasetOriginal,
        )
        from company_wiki.source_catalog.download_budget import AcquisitionBudget
        from company_wiki.source_catalog.financial_statements.repository import (
            StatementSource,
        )

        project = tmp_path / "wiki"
        (project / "companies").mkdir(parents=True)
        with closing(SourceCatalog(CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", project / "companies", "company_raw",
                            priority=10),),
        ))) as catalog:
            repository = FinancialStatementRepository(catalog.store)
            security = StatementSecurity(
                entity="测试控股", market="HK", security_id=CODE, exchange="HKEX",
                code=CODE,
            )
            provider = _hk_provider(_responses())
            result = provider.fetch_statement(
                exchange="HKEX", code=CODE, statement_type="income_statement",
                report_types=("annual",),
                budget=AcquisitionBudget.from_limits(
                    max_response_bytes=10_000_000, max_seconds=60, max_cost_usd="0.00"),
            )
            page = result.pages[0]
            original = ThirdPartyDatasetOriginal(
                entity=security.entity, market=security.market,
                security_id=security.security_id, title="EastMoney HK test page",
                source_url=page.url, document_kind="financial_statement_dataset",
                publisher="东方财富", provider=EASTMONEY_PROVIDER_ID,
                provider_document_id=f"eastmoney_hk:{SECU}:test:page1",
            )
            committed = CanonicalSourceWriter(catalog).import_third_party_dataset_bytes(
                request_id=f"{CODE}-income-1", original=original, data=page.raw_bytes,
                content_sha256=page.sha256, mime_type="application/json",
                retrieved_at="2026-11-27T00:00:00Z", capture_receipt={},
            )
            normalized = normalize_hk_page(
                page.raw_bytes, statement_type="income_statement", page_number=1)
            repository.publish_reports(
                security=security,
                source=StatementSource(
                    source_id=committed.source_id,
                    document_id=committed.source_ref.document_id,
                    content_sha256=committed.content_sha256, page_number=1,
                    url=page.url, provider=EASTMONEY_PROVIDER_ID),
                reports=normalized.reports, retrieved_at="2026-11-27T00:00:00Z",
            )
            hk_rows = repository.query_statement_rows(
                security_id=CODE, statement_type="income_statement",
                provider=EASTMONEY_PROVIDER_ID)
            assert len(hk_rows["versions"]) == 2
            cn_rows = repository.query_statement_rows(
                security_id=CODE, statement_type="income_statement",
                provider="sina_finance")
            assert cn_rows["versions"] == []
            coverage = repository.local_coverage(
                security_id=CODE, statement_type="income_statement",
                provider=EASTMONEY_PROVIDER_ID)
            assert coverage["period_kinds"]["2025-03-31"] == "annual"


def test_fg18_eastmoney_in_filter_uses_double_quotes_for_multi_report_types(tmp_path):
    """FG-18: East Money ANTLR v4 rejects single-quoted in (...); double quotes succeed."""
    from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
    from company_wiki.source_catalog.download_budget import AcquisitionBudget

    observed_filters: list[str] = []

    def strict_factory(budget):
        def handler(request: httpx.Request) -> httpx.Response:
            params = dict(request.url.params)
            flt = params.get("filter", "")
            observed_filters.append(flt)
            if " in (" in flt and "'" in flt:
                refusal = {
                    "version": "test",
                    "result": None,
                    "success": False,
                    "message": "InputMismatchException: single quotes rejected in DATE_TYPE_CODE in (...)",
                    "code": 9501,
                }
                return httpx.Response(
                    200, content=json.dumps(refusal, ensure_ascii=False).encode("utf-8"),
                )
            key = (params.get("reportName", ""), int(params.get("pageNumber", "1")))
            payload = _responses().get(key, {})
            return httpx.Response(
                200, content=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            )

        return httpx.Client(
            transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget)
        )

    provider = EastMoneyHKStatementsProvider(http_client_factory=strict_factory)
    two_kind = provider.fetch_statement(
        exchange="HKEX",
        code=CODE,
        statement_type="income_statement",
        report_types=("annual", "semi_annual"),
        budget=AcquisitionBudget.from_limits(
            max_response_bytes=10_000_000, max_seconds=60, max_cost_usd="0.00",
        ),
    )
    assert two_kind.terminal_reason == "end_of_data"
    assert two_kind.error_code is None
    assert any('(DATE_TYPE_CODE in ("001","002"))' in flt for flt in observed_filters)

    three_kind = provider.fetch_statement(
        exchange="HKEX",
        code=CODE,
        statement_type="income_statement",
        report_types=("annual", "q1", "q3"),
        budget=AcquisitionBudget.from_limits(
            max_response_bytes=10_000_000, max_seconds=60, max_cost_usd="0.00",
        ),
    )
    assert three_kind.terminal_reason == "end_of_data"
    assert three_kind.error_code is None
    assert any('(DATE_TYPE_CODE in ("001","003","004"))' in flt for flt in observed_filters)

    # Full service flow with ["annual", "semi_annual"] and ["annual", "semi_annual", "quarterly"].
    suite = TestService()
    project = suite._wiki_root(tmp_path)
    with closing(SourceCatalog(CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(RootSpec("company_raw", project / "companies", "company_raw", priority=10),),
    ))) as catalog:
        service = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=None,
            providers={"HK": EastMoneyHKStatementsProvider(http_client_factory=strict_factory)},
        )
        for report_types in (["annual", "semi_annual"], ["annual", "semi_annual", "quarterly"]):
            req = contracts.StatementsRequest.from_payload({
                **REQUEST,
                "statements": ["income_statement"],
                "report_types": report_types,
                "intent": "refresh",
            })
            resp = service.handle_request(req)
            assert resp["status"] == "complete", (report_types, resp)
            assert resp["statements"][0]["reports"]
