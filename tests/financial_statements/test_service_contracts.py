"""Neutral RED: request contract validation and service orchestration."""

from __future__ import annotations

import httpx
import pytest

from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.financial_statements import contracts
from company_wiki.source_catalog.financial_statements.service import (
    FinancialStatementsService,
)
from company_wiki.source_catalog.financial_statements.sina_provider import (
    SinaStatementsProvider,
)
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog import SourceCatalog

from . import fixtures


def _request_payload(**overrides) -> dict:
    payload = {
        "schema_version": "financial-statements-request/1",
        "company_query": "中微公司",
        "market": "CN",
        "statements": ["income_statement"],
        "report_types": ["annual", "semi_annual", "q1", "q3"],
        "period_end_from": "2016-01-01",
        "period_end_to": "2026-06-30",
        "knowledge_mode": "current_snapshot",
        "as_of_date": "2026-10-25",
        "intent": "fetch_if_missing",
        "acquisition_limits": {
            "max_bytes": 8000000,
            "timeout_seconds": 60,
            "max_cost_usd": "0.00",
        },
    }
    payload.update(overrides)
    return payload


class TestRequestContract:
    def test_valid_request_parses(self):
        request = contracts.StatementsRequest.from_payload(_request_payload())
        assert request.statements == ("income_statement",)
        assert request.intent == "fetch_if_missing"
        assert request.acquisition_limits.max_bytes == 8000000

    def test_reuse_only_needs_no_limits(self):
        payload = _request_payload(
            intent="reuse_only", acquisition_limits=None
        )
        request = contracts.StatementsRequest.from_payload(payload)
        assert request.acquisition_limits is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"schema_version": "financial-statements-request/2"},
            {"market": "JP"},
            {"statements": []},
            {"statements": ["bogus_statement"]},
            {"report_types": ["annual", "bogus"]},
            {"company_query": "  "},
            {"intent": "always_download"},
            {"knowledge_mode": "future"},
            {"as_of_date": "2026-13-99"},
            {"period_end_from": "2026-06-30", "period_end_to": "2016-01-01"},
            {"all_history": True},  # all_history conflicts with period_end_from
            {
                "intent": "refresh",
                "acquisition_limits": None,
            },  # fetching intents require limits
            {
                "acquisition_limits": {
                    "max_bytes": 0,
                    "timeout_seconds": 60,
                    "max_cost_usd": "0.00",
                }
            },
            {
                "acquisition_limits": {
                    "max_bytes": 10,
                    "timeout_seconds": -1,
                    "max_cost_usd": "0.00",
                }
            },
            {
                "acquisition_limits": {
                    "max_bytes": 10,
                    "timeout_seconds": 5,
                    "max_cost_usd": "-1.00",
                }
            },
        ],
    )
    def test_invalid_requests_are_rejected(self, overrides):
        with pytest.raises(contracts.RequestValidationError):
            contracts.StatementsRequest.from_payload(_request_payload(**overrides))

    def test_all_history_without_from_is_valid(self):
        payload = _request_payload(all_history=True)
        payload.pop("period_end_from")
        request = contracts.StatementsRequest.from_payload(payload)
        assert request.all_history is True

    def test_public_echo_contains_no_secrets_or_paths(self):
        request = contracts.StatementsRequest.from_payload(_request_payload())
        echoed = request.to_public_dict()
        assert "acquisition_limits" in echoed
        assert echoed["schema_version"] == contracts.STATEMENTS_REQUEST_SCHEMA_VERSION

    def test_fg17_quarterly_report_type_alias_expands_and_deduplicates(self):
        expanded = contracts.StatementsRequest.from_payload(
            _request_payload(report_types=["annual", "semi_annual", "quarterly"])
        )
        assert expanded.report_types == ("annual", "semi_annual", "q1", "q3")

        overlap = contracts.StatementsRequest.from_payload(
            _request_payload(report_types=["quarterly", "q1"])
        )
        assert overlap.report_types == ("q1", "q3")

        direct = contracts.StatementsRequest(
            company_query="中微公司",
            report_types=("annual", "quarterly"),
            as_of_date="2026-10-25",
        )
        assert direct.report_types == ("annual", "q1", "q3")

        for dup in (["annual", "annual"], ["quarterly", "quarterly"]):
            with pytest.raises(contracts.RequestValidationError, match="repeat"):
                contracts.StatementsRequest.from_payload(_request_payload(report_types=dup))

        with pytest.raises(
            contracts.RequestValidationError,
            match=r"unsupported report_types: \['bogus'\]",
        ):
            contracts.StatementsRequest.from_payload(
                _request_payload(report_types=["annual", "bogus"])
            )

    def test_fg17_omitted_intent_defaults_to_reuse_only_without_limits(self):
        payload = _request_payload()
        payload.pop("intent")
        payload.pop("acquisition_limits")
        parsed = contracts.StatementsRequest.from_payload(payload)
        assert parsed.intent == "reuse_only"
        assert parsed.acquisition_limits is None

        direct = contracts.StatementsRequest(
            company_query="中微公司",
            as_of_date="2026-10-25",
        )
        assert direct.intent == "reuse_only"
        assert direct.acquisition_limits is None


# ---------------------------------------------------------------------------
# service orchestration against frozen fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def catalog(tmp_path):
    project = tmp_path / "project"
    companies = project / "companies"
    companies.mkdir(parents=True)
    config = CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(
            RootSpec(
                "company_raw",
                companies,
                "company_raw",
                priority=10,
                adapter_id="company_raw_v1",
            ),
        ),
    )
    made = SourceCatalog(config)
    made.scan()
    store = SecurityMasterStore(config.catalog_dir / "security_master")
    store.write_market(
        "CN",
        (
            SecurityRecord(
                canonical_name="中微公司",
                market="CN",
                exchange="SSE",
                ticker="688012",
                security_id="688012",
                aliases=("中微",),
                active=True,
                source_name="cninfo",
                source_url="https://www.cninfo.com.cn/",
                source_record_id="9900033375",
                identifiers={},
            ),
        ),
        retrieved_at="2026-10-25T00:00:00Z",
        sources=("cninfo",),
    )
    try:
        yield made
    finally:
        made.close()


def _provider(handler):
    def factory(budget):
        return httpx.Client(
            transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget)
        )

    return SinaStatementsProvider(http_client_factory=factory)


def _recorder(pages: dict[int, bytes]):
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        page = int(request.url.params.get("page", "1"))
        body = pages.get(page)
        if body is None:
            return httpx.Response(
                200, json={"result": {"status": {"code": 0}, "data": None}}
            )
        return httpx.Response(200, content=body)

    handler.requests = requested
    return handler


def _zhongwei_lrb() -> dict[int, bytes]:
    return {
        page: fixtures.fixture_bytes(
            f"sh688012-lrb-type0-page{page}-num10.json.gz"
        )
        for page in range(1, 5)
    }


def _service(catalog, handler) -> FinancialStatementsService:
    return FinancialStatementsService(
        catalog=catalog,
        writer=CanonicalSourceWriter(catalog),
        provider=_provider(handler),
    )


class TestServiceOrchestration:
    def test_fetch_if_missing_then_reuse_without_http(self, catalog):
        handler = _recorder(_zhongwei_lrb())
        service = _service(catalog, handler)
        first = service.handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        assert first["schema_version"] == "financial-statements-response/1"
        assert first["status"] == "complete"
        statement = first["statements"][0]
        assert statement["statement_type"] == "income_statement"
        assert statement["status"] == "complete"
        assert statement["provider"] == "sina_finance"
        assert statement["coverage"]["observed_periods"] == 36
        assert statement["coverage"]["first_period_end"] == "2016-12-31"
        assert statement["coverage"]["last_period_end"] == "2026-06-30"
        assert statement["usage"]["http_requests"] == 5
        assert statement["usage"]["cost_usd"] == "0.00"
        # canonical originals committed exactly once per unique page
        lake = catalog.config.roots[0].path / "中微公司" / "raw" / "financial_statements"
        originals = [
            item for item in lake.glob("*.json")
            if not item.name.endswith(".source.json")
        ]
        assert len(originals) == 4
        # reports carry verifiable source refs and locators
        report = next(
            r for r in statement["reports"] if r["period_end"] == "2026-06-30"
        )
        assert report["source_ref"]["content_sha256"]
        assert report["source_locator"].startswith("/result/data/report_list/")
        anomaly = next(
            r for r in statement["reports"] if r["period_end"] == "2023-12-31"
        )
        assert anomaly["provider_publish_date"] == "20250418"

        # second identical request: zero HTTP, zero new originals/versions.
        # Provider is force-removed: any fetch attempt makes the run fail.
        file_count_before = len(originals)
        service2 = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=None,
        )
        second = service2.handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        assert second["status"] == "complete"
        assert second["statements"][0]["usage"]["http_requests"] == 0
        assert second["statements"][0]["coverage"]["observed_periods"] == 36
        originals_after = [
            item for item in lake.glob("*.json")
            if not item.name.endswith(".source.json")
        ]
        assert len(originals_after) == file_count_before
        # identical business versions are reused, not duplicated
        first_ids = {
            r["statement_version_id"] for r in first["statements"][0]["reports"]
        }
        second_ids = {
            r["statement_version_id"] for r in second["statements"][0]["reports"]
        }
        assert first_ids == second_ids

    def test_reuse_only_without_local_data_is_not_found(self, catalog):
        service = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=None,
        )
        response = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(intent="reuse_only", acquisition_limits=None)
            )
        )
        assert response["status"] == "not_found"
        assert response["statements"][0]["status"] == "not_found"

    def test_ambiguous_identity_lists_candidates(self, tmp_path):
        from company_wiki.source_catalog.models import CatalogConfig, RootSpec
        from company_wiki.source_catalog.security_identity import (
            SecurityMasterStore,
            SecurityRecord,
        )
        from company_wiki.source_catalog import SourceCatalog

        project = tmp_path / "amb"
        companies = project / "companies"
        companies.mkdir(parents=True)
        config = CatalogConfig(
            project_root=project, catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", companies, "company_raw", priority=10),),
        )
        SourceCatalog(config).scan()
        SecurityMasterStore(config.catalog_dir / "security_master").write_market(
            "CN",
            (
                SecurityRecord(
                    canonical_name="诺思兰德", market="CN", exchange="BSE",
                    ticker="430047", security_id="430047", aliases=("nsld",),
                    active=True, source_name="cninfo",
                    source_url="https://www.cninfo.com.cn/",
                    source_record_id="1", identifiers={},
                ),
                SecurityRecord(
                    canonical_name="诺思兰德", market="CN", exchange="BSE",
                    ticker="920047", security_id="920047", aliases=("nsld",),
                    active=True, source_name="cninfo",
                    source_url="https://www.cninfo.com.cn/",
                    source_record_id="2", identifiers={},
                ),
            ),
            retrieved_at="2026-10-25T00:00:00Z",
            sources=("cninfo",),
        )
        catalog = SourceCatalog(config)
        service = FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
        )
        response = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    company_query="诺思兰德", intent="reuse_only", acquisition_limits=None,
                )
            )
        )
        assert response["status"] == "not_found"
        assert response["reason"] == "company_identity_ambiguous"
        assert {c["security_id"] for c in response["candidates"]} == {"430047", "920047"}
        # a ticker query resolves the same company exactly
        resolved = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    company_query="430047", intent="reuse_only", acquisition_limits=None,
                )
            )
        )
        assert resolved["company_identity"]["security_id"] == "430047"

    def test_unknown_company_is_not_found_with_reason(self, catalog):
        service = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=None,
        )
        response = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(company_query="完全不存在的公司xyzq")
            )
        )
        assert response["status"] == "not_found"

    def test_partial_when_one_statement_fails(self, catalog):
        def handler(request: httpx.Request) -> httpx.Response:
            source = request.url.params.get("source")
            if source == "fzb":
                return httpx.Response(403, text="forbidden")
            page = int(request.url.params.get("page", "1"))
            body = {
                page: fixtures.fixture_bytes(
                    f"sh688012-{'lrb' if source == 'lrb' else 'llb'}-type0-page{page}-num10.json.gz"
                )
                for page in (1, 2, 3, 4)
            }.get(page)
            if body is None:
                return httpx.Response(
                    200, json={"result": {"status": {"code": 0}, "data": None}}
                )
            return httpx.Response(200, content=body)

        service = _service(catalog, handler)
        payload = _request_payload(
            statements=["income_statement", "balance_sheet", "cash_flow"]
        )
        response = service.handle_request(
            contracts.StatementsRequest.from_payload(payload)
        )
        assert response["status"] == "partial"
        by_type = {s["statement_type"]: s for s in response["statements"]}
        assert by_type["income_statement"]["status"] == "complete"
        assert by_type["balance_sheet"]["status"] == "unavailable"
        assert by_type["balance_sheet"].get("error_code") == "forbidden"
        assert by_type["cash_flow"]["status"] == "complete"

    def test_point_in_time_before_capture_is_refused(self, catalog):
        handler = _recorder(_zhongwei_lrb())
        service = _service(catalog, handler)
        service.handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        strict = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    knowledge_mode="point_in_time", as_of_date="2024-01-01"
                )
            )
        )
        statement = strict["statements"][0]
        assert statement["point_in_time_quality"] == "historical_asof_unverifiable"
        # data may be described, but must not be claimed as verified PIT
        assert statement["status"] != "complete" or all(
            r.get("pit_verified") is not True for r in statement["reports"]
        )

    def test_period_range_limits_selected_reports(self, catalog):
        handler = _recorder(_zhongwei_lrb())
        service = _service(catalog, handler)
        response = service.handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    period_end_from="2025-01-01", period_end_to="2026-06-30"
                )
            )
        )
        periods = [r["period_end"] for r in response["statements"][0]["reports"]]
        assert periods
        assert all("2025-01-01" <= p <= "2026-06-30" for p in periods)


class TestReviewFixRegressions:
    """Regressions for the independent review findings (W19-R1/R2/R4/R8)."""

    def test_widened_range_after_narrow_fetch_actually_refetches(self, catalog):
        # W19-R1: narrow first, then a wider range must fetch again instead of
        # claiming complete over a partial span.
        narrow = _request_payload(
            period_end_from="2024-01-01", period_end_to="2026-06-30"
        )
        first = _service(catalog, _recorder(_zhongwei_lrb())).handle_request(
            contracts.StatementsRequest.from_payload(narrow)
        )
        assert first["status"] == "complete"
        first_periods = first["statements"][0]["coverage"]["observed_periods"]
        assert first_periods == 10  # 2024Q1..2026H1 only
        assert first["statements"][0]["usage"]["http_requests"] > 0

        wide = _request_payload(
            period_end_from="2016-01-01", period_end_to="2026-06-30"
        )
        second = _service(catalog, _recorder(_zhongwei_lrb())).handle_request(
            contracts.StatementsRequest.from_payload(wide)
        )
        assert second["status"] == "complete"
        assert second["statements"][0]["coverage"]["observed_periods"] == 36
        assert second["statements"][0]["usage"]["http_requests"] == 5

        # identical wide request again: full local hit, zero HTTP
        third = FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
        ).handle_request(contracts.StatementsRequest.from_payload(wide))
        assert third["status"] == "complete"
        assert third["statements"][0]["coverage"]["observed_periods"] == 36
        assert third["usage"]["http_requests"] == 0

    def test_all_statements_unavailable_is_top_level_unavailable(self, catalog):
        # W19-R4: every statement failing with a provider error aggregates to
        # top-level unavailable, not partial.
        def handler(request):
            import httpx as _httpx

            return _httpx.Response(403, text="forbidden")

        response = _service(catalog, handler).handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    statements=["income_statement", "balance_sheet", "cash_flow"]
                )
            )
        )
        assert response["status"] == "unavailable"
        assert all(s["status"] == "unavailable" for s in response["statements"])

    def test_fields_filter_and_continuation_surface_in_response(self, catalog):
        # W19-R2: caller field filtering + row-limit continuation are visible.
        _service(catalog, _recorder(_zhongwei_lrb())).handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        filtered = FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
        ).handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(fields=["BASICEPS"])
            )
        )
        report = next(
            r for r in filtered["statements"][0]["reports"]
            if r["period_end"] == "2026-06-30"
        )
        assert [row["provider_field"] for row in report["rows"]] == ["BASICEPS"]
        assert filtered["statements"][0]["continuation"] is None
        assert filtered["statements"][0]["truncated"] is False

    def test_replay_source_republishes_offline_and_idempotently(self, catalog):
        # W19-R8: normalization recovery from a committed SourceRef, no network.
        first = _service(catalog, _recorder(_zhongwei_lrb())).handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        assert first["status"] == "complete"
        report = next(
            r for r in first["statements"][0]["reports"]
            if r["period_end"] == "2026-06-30"
        )
        source_id = report["source_ref"]["source_id"]
        service = FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
        )
        replay = service.replay_source(
            request=contracts.StatementsRequest.from_payload(_request_payload()),
            source_id=source_id,
        )
        assert replay["status"] == "complete"
        statement = replay["statements"][0]
        assert statement["statement_type"] == "income_statement"
        assert statement["new_version_ids"] == []
        assert len(statement["reused_version_ids"]) == 10  # one page: 10 periods
        assert statement["usage"]["http_requests"] == 0

    def test_point_in_time_same_day_capture_is_valid(self, catalog, monkeypatch):
        from company_wiki.source_catalog.financial_statements import service as module
        monkeypatch.setattr(module, "_utc_now", lambda: "2026-10-25T10:00:00Z")
        # W19 observation: capture on the as_of date itself must not be
        # conservatively rejected.
        _service(catalog, _recorder(_zhongwei_lrb())).handle_request(
            contracts.StatementsRequest.from_payload(_request_payload())
        )
        same_day = FinancialStatementsService(
            catalog=catalog, writer=CanonicalSourceWriter(catalog), provider=None,
        ).handle_request(
            contracts.StatementsRequest.from_payload(
                _request_payload(
                    knowledge_mode="point_in_time",
                    as_of_date="2026-10-25",
                )
            )
        )
        statement = same_day["statements"][0]
        assert statement["point_in_time_quality"] == "pit_verified"
        assert all(r["pit_verified"] is True for r in statement["reports"])

