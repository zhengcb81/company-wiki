"""SEC companyfacts normalization: slot face, latest-filed rule, units, pointers."""

from __future__ import annotations

import json

import pytest

from company_wiki.source_catalog.financial_statements.normalize import (
    NormalizeProtocolError,
)
from company_wiki.source_catalog.financial_statements.sec_normalize import (
    NORMALIZER_VERSION,
    normalize_companyfacts,
)


def _companyfacts(taxonomy: str, concepts: dict, entity_name: str = "TEST CORP") -> bytes:
    return json.dumps({
        "cik": 1,
        "entityName": entity_name,
        "facts": {taxonomy: concepts},
    }, ensure_ascii=False).encode("utf-8")


def _fact(end, val, *, accn="0000000000-26-000001", fy=2026, fp="FY",
          form="10-K", filed="2026-07-29", start=None):
    fact = {"end": end, "val": val, "accn": accn, "fy": fy, "fp": fp,
            "form": form, "filed": filed}
    if start is not None:
        fact["start"] = start
    return fact


def _income_concepts_us_gaap():
    return {
        "Revenues": {
            "label": "Revenues",
            "units": {
                "USD": [
                    _fact("2025-06-30", 1000000000, start="2024-07-01",
                          accn="0000000000-25-000001", filed="2025-07-30"),
                    # comparative column from the newer filing wins (latest filed)
                    _fact("2025-06-30", 1100000000, start="2024-07-01",
                          accn="0000000000-26-000001", filed="2026-07-29"),
                    _fact("2026-06-30", 2000000000, start="2025-07-01"),
                ]
            },
        },
        "EarningsPerShareBasic": {
            "label": "Earnings Per Share Basic",
            "units": {
                "USD/shares": [
                    _fact("2026-06-30", 2.5, start="2025-07-01"),
                ]
            },
        },
    }


def test_us_gaap_income_face_rows_and_pointers():
    raw = _companyfacts("us-gaap", _income_concepts_us_gaap())
    page = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    assert page.page_had_data is True
    assert [r.period_end for r in page.reports] == ["2026-06-30", "2025-06-30"]
    assert all(r.period_kind == "annual" for r in page.reports)
    assert all(r.period_start == "2025-07-01" or r.period_start == "2024-07-01"
               for r in page.reports)
    latest = page.reports[0]
    fields = [row.provider_field for row in latest.rows]
    assert fields == ["Revenues", "EarningsPerShareBasic"]
    revenue = latest.rows[0]
    assert revenue.value_decimal == "2000000000"
    assert revenue.value_kind == "numeric"
    assert revenue.unit is None and revenue.scale is None
    assert revenue.json_pointer == "/facts/us-gaap/Revenues/units/USD/2"
    eps = latest.rows[1]
    assert eps.value_decimal == "2.5"
    assert eps.unit == "USD/share" and eps.scale == 1
    assert eps.json_pointer == "/facts/us-gaap/EarningsPerShareBasic/units/USD~1shares/0"
    assert latest.currency == "USD"
    assert latest.provider_publish_date == "2026-07-29"
    assert latest.provider_rType == "10-K"
    assert latest.consolidation == "consolidated"
    assert latest.normalizer_version == NORMALIZER_VERSION


def test_latest_filed_comparative_wins_for_older_period():
    raw = _companyfacts("us-gaap", _income_concepts_us_gaap())
    page = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    older = page.reports[1]
    revenue = older.row_by_field("Revenues")
    assert revenue.value_decimal == "1100000000"
    assert revenue.json_pointer == "/facts/us-gaap/Revenues/units/USD/1"


def test_untagged_slots_are_omitted_and_named():
    raw = _companyfacts("us-gaap", _income_concepts_us_gaap())
    page = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    latest = page.reports[0]
    # 12 income slots exist; only 2 concepts are tagged here
    flags = latest.quality_flags
    missing = [flag for flag in flags if flag.startswith("slot_not_tagged:")]
    assert "slot_not_tagged:gross_profit" in missing
    assert len(missing) == 10


def test_ifrs_full_face_dkk_and_eps_fallback():
    concepts = {
        "Revenue": {"label": "Revenue", "units": {"DKK": [
            _fact("2025-12-31", 309064000000, start="2025-01-01", form="20-F",
                  accn="0000353278-26-000012", filed="2026-02-04"),
        ]}},
        "ProfitLoss": {"label": "Profit or loss", "units": {"DKK": [
            _fact("2025-12-31", 102434000000, start="2025-01-01", form="20-F",
                  accn="0000353278-26-000012", filed="2026-02-04"),
        ]}},
        "BasicEarningsLossPerShare": {"label": "Basic earnings per share", "units": {
            "DKK/shares": [
                _fact("2025-12-31", 2.32, start="2025-01-01", form="20-F",
                      accn="0000353278-26-000012", filed="2026-02-04"),
            ]
        }},
    }
    raw = _companyfacts("ifrs-full", concepts)
    page = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    report = page.reports[0]
    assert report.currency == "DKK"
    assert report.provider_rType == "20-F"
    fields = [row.provider_field for row in report.rows]
    assert fields == ["Revenue", "ProfitLoss", "BasicEarningsLossPerShare"]
    eps = report.rows[2]
    assert eps.unit == "DKK/share" and eps.scale == 1
    assert eps.json_pointer == "/facts/ifrs-full/BasicEarningsLossPerShare/units/DKK~1shares/0"


def test_balance_sheet_face_with_january_year_end():
    concepts = {
        "Assets": {"label": "Assets", "units": {"USD": [
            _fact("2026-01-31", 3758848000),
        ]}},
        "Liabilities": {"label": "Liabilities", "units": {"USD": [
            _fact("2026-01-31", 806490000),
        ]}},
        "StockholdersEquity": {"label": "Stockholders equity", "units": {"USD": [
            _fact("2026-01-31", 2952358000),
        ]}},
    }
    raw = _companyfacts("us-gaap", concepts)
    page = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    report = page.reports[0]
    assert report.period_end == "2026-01-31"
    assert report.period_kind == "annual"
    assert report.period_start is None
    assert [row.provider_field for row in report.rows] == [
        "Assets", "Liabilities", "StockholdersEquity",
    ]
    assert all(row.provider_field != "" for row in report.rows)


def test_no_annual_facts_yields_empty_page():
    concepts = {
        "Assets": {"label": "Assets", "units": {"USD": [
            {"end": "2026-09-30", "val": 1, "accn": "x", "fy": 2026,
             "fp": "Q3", "form": "10-Q", "filed": "2026-10-30"},
        ]}},
    }
    raw = _companyfacts("us-gaap", concepts)
    page = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    assert page.page_had_data is False
    assert page.reports == ()


def test_conflicting_same_day_values_are_resolved_and_flagged():
    # Real companyfacts carry same-period entries from an original report and
    # an amendment filed the same day; selection is deterministic (latest
    # accession wins) and the conflict is named, never dropped or raised.
    concepts = {
        "Assets": {"label": "Assets", "units": {"USD": [
            _fact("2026-01-31", 1, accn="0000000000-26-000001", filed="2026-03-11"),
            _fact("2026-01-31", 2, accn="0000000000-26-000002", filed="2026-03-11"),
        ]}},
    }
    raw = _companyfacts("us-gaap", concepts)
    page = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    report = page.reports[0]
    assets = report.rows[0]
    assert assets.value_decimal == "2"
    assert assets.json_pointer == "/facts/us-gaap/Assets/units/USD/1"
    assert "same_day_value_conflict:2026-01-31:Assets" in report.quality_flags


def test_sibling_concepts_each_get_a_row_in_slot_order():
    # Filers tag sibling concepts (parent-only equity beside total equity) as
    # separate statement lines; the face carries each natively, ordered by
    # slot then preference, with no invented conflict between them.
    concepts = {
        "StockholdersEquity": {"label": "Equity", "units": {"USD": [
            _fact("2026-01-31", 100, accn="0000000000-26-000009", filed="2026-03-11"),
        ]}},
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": {
            "label": "Equity incl NCI", "units": {"USD": [
                _fact("2026-01-31", 120, accn="0000000000-26-000009", filed="2026-03-11"),
            ]},
        },
    }
    raw = _companyfacts("us-gaap", concepts)
    page = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    fields = [row.provider_field for row in page.reports[0].rows]
    assert fields == [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ]
    values = [row.value_decimal for row in page.reports[0].rows]
    assert values == ["100", "120"]
    assert not [f for f in page.reports[0].quality_flags if "conflict" in f]


def test_mixed_currencies_in_one_period_raise():
    concepts = {
        "Assets": {"label": "Assets", "units": {"USD": [
            _fact("2026-01-31", 1),
        ]}},
        "Liabilities": {"label": "Liabilities", "units": {"EUR": [
            _fact("2026-01-31", 1),
        ]}},
    }
    raw = _companyfacts("us-gaap", concepts)
    with pytest.raises(NormalizeProtocolError):
        normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)


def test_missing_facts_object_is_protocol_error():
    raw = json.dumps({"cik": 1, "entityName": "X"}).encode("utf-8")
    with pytest.raises(NormalizeProtocolError):
        normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)


def test_invalid_json_is_protocol_error():
    with pytest.raises(NormalizeProtocolError):
        normalize_companyfacts(b"not json", statement_type="balance_sheet", page_number=1)


def test_amendment_form_facts_are_excluded():
    concepts = {
        "Assets": {"label": "Assets", "units": {"USD": [
            _fact("2026-01-31", 5, form="10-K/A", filed="2026-04-01"),
        ]}},
    }
    raw = _companyfacts("us-gaap", concepts)
    page = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    assert page.reports == ()


def test_10k_quarterly_footnote_rows_do_not_leak_or_corrupt_annual_periods():
    """FG-02: 10-K filings tag 3-month quarterly tables with form='10-K', fp='FY'.

    Quarterly Q1/Q2/Q3 rows must not surface as phantom annual periods, and a Q4
    row sharing the exact FY end/filed/accn with a later array index must never
    overwrite the full-year value or trigger a false same_day_value_conflict.
    """
    concepts = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {
            "label": "Revenue",
            "units": {"USD": [
                # Q1, Q2, Q3 2020 footnote rows inside FY2020 10-K
                _fact("2020-03-31", 1786000000, start="2020-01-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                _fact("2020-06-30", 1943000000, start="2020-04-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                _fact("2020-09-30", 1846000000, start="2020-07-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                # Full-year FY2020 row followed by Q4 2020 row at higher index
                _fact("2020-12-31", 7442000000, start="2020-01-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                _fact("2020-12-31", 1867000000, start="2020-10-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                # Full-year FY2021 row
                _fact("2021-12-31", 8297000000, start="2021-01-01",
                      fy=2021, fp="FY", form="10-K",
                      accn="0000064040-22-000012", filed="2022-02-08"),
            ]},
        },
        "NetCashProvidedByUsedInOperatingActivities": {
            "label": "Operating cash flow",
            "units": {"USD": [
                # 6-month, 9-month, and 2-year cumulative rows must be excluded
                _fact("2020-06-30", 1500000000, start="2020-01-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                _fact("2020-09-30", 2400000000, start="2020-01-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
                _fact("2021-12-31", 6800000000, start="2020-01-01",
                      fy=2021, fp="FY", form="10-K",
                      accn="0000064040-22-000012", filed="2022-02-08"),
                _fact("2020-12-31", 3588000000, start="2020-01-01",
                      fy=2020, fp="FY", form="10-K",
                      accn="0000064040-21-000010", filed="2021-02-09"),
            ]},
        },
    }
    raw = _companyfacts("us-gaap", concepts, entity_name="S&P Global Inc.")

    income = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    assert [r.period_end for r in income.reports] == ["2021-12-31", "2020-12-31"]
    fy2020 = income.report_by_period("2020-12-31")
    assert fy2020 is not None
    assert fy2020.period_start == "2020-01-01"
    rev = fy2020.row_by_field("RevenueFromContractWithCustomerExcludingAssessedTax")
    assert rev is not None and rev.value_decimal == "7442000000"
    assert not [flag for flag in fy2020.quality_flags if "conflict" in flag]

    cash_flow = normalize_companyfacts(raw, statement_type="cash_flow", page_number=1)
    assert [r.period_end for r in cash_flow.reports] == ["2020-12-31"]
    ocf = cash_flow.reports[0].row_by_field("NetCashProvidedByUsedInOperatingActivities")
    assert ocf is not None and ocf.value_decimal == "3588000000"


def test_52_and_53_week_fiscal_years_are_accepted_while_invalid_semantics_are_excluded():
    concepts = {
        "Revenues": {
            "label": "Revenues",
            "units": {"USD": [
                # 52-week fiscal year (363 days)
                _fact("2024-09-28", 1000, start="2023-10-01", fy=2024),
                # 53-week fiscal year (370 days)
                _fact("2025-10-04", 1200, start="2024-09-29", fy=2025),
                # Instant fact without start on a duration statement -> excluded
                _fact("2026-09-30", 999, start=None, fy=2026),
                # Malformed start date -> excluded
                _fact("2023-09-30", 888, start="2022-99-99", fy=2023),
            ]},
        },
        "Assets": {
            "label": "Assets",
            "units": {"USD": [
                # Normal instant balance-sheet fact -> accepted
                _fact("2025-10-04", 5000, start=None, fy=2025),
                # Duration fact accidentally placed on balance sheet -> excluded
                _fact("2024-09-28", 4000, start="2023-10-01", fy=2024),
            ]},
        },
    }
    raw = _companyfacts("us-gaap", concepts)

    income = normalize_companyfacts(raw, statement_type="income_statement", page_number=1)
    assert [r.period_end for r in income.reports] == ["2025-10-04", "2024-09-28"]

    balance = normalize_companyfacts(raw, statement_type="balance_sheet", page_number=1)
    assert [r.period_end for r in balance.reports] == ["2025-10-04"]


def test_service_excludes_legacy_misclassified_quarterly_sec_rows_on_reuse(tmp_path):
    """Even if an older catalog already persisted 90-day rows as period_kind='annual',
    the service read path excludes them when report_types asks for 'annual'.
    """
    from contextlib import closing
    import hashlib
    from company_wiki.source_catalog.canonical_writer import (
        CanonicalSourceWriter,
        ThirdPartyDatasetOriginal,
    )
    from company_wiki.source_catalog.financial_statements import contracts
    from company_wiki.source_catalog.financial_statements.normalize import (
        NormalizedReport,
        NormalizedRow,
    )
    from company_wiki.source_catalog.financial_statements.repository import (
        FinancialStatementRepository,
        StatementSecurity,
        StatementSource,
    )
    from company_wiki.source_catalog.financial_statements.service import (
        handle_reuse_only_request,
    )
    from company_wiki.source_catalog.models import CatalogConfig, RootSpec
    from company_wiki.source_catalog.security_identity import (
        SecurityMasterStore,
        SecurityRecord,
    )
    from company_wiki.source_catalog.service import SourceCatalog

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
            "US",
            (
                SecurityRecord(
                    canonical_name="S&P Global Inc.",
                    market="US",
                    exchange="NYSE",
                    ticker="SPGI",
                    security_id="SPGI",
                    aliases=(),
                    active=True,
                    source_name="sec_nasdaq",
                    source_url="https://www.sec.gov/files/company_tickers.json",
                    source_record_id="0000064040",
                    identifiers={"cik": "0000064040"},
                ),
            ),
            retrieved_at="2026-12-01T00:00:00Z",
            sources=("sec_nasdaq",),
        )
        raw = b'{"cik":64040,"entityName":"S&P Global Inc.","facts":{"us-gaap":{}}}'
        committed = CanonicalSourceWriter(catalog).import_third_party_dataset_bytes(
            request_id="spgi-legacy",
            original=ThirdPartyDatasetOriginal(
                entity="S&P Global Inc.",
                market="US",
                security_id="SPGI",
                title="SEC EDGAR companyfacts 0000064040 page 1",
                source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000064040.json",
                document_kind="financial_statement_dataset",
                publisher="SEC EDGAR",
                provider=contracts.SEC_PROVIDER_ID,
                provider_document_id="sec_edgar_xbrl:0000064040:companyfacts:page1",
            ),
            data=raw,
            content_sha256=hashlib.sha256(raw).hexdigest(),
            mime_type="application/json",
            retrieved_at="2026-12-28T00:00:00Z",
            capture_receipt={},
        )
        repo = FinancialStatementRepository(catalog.store)
        row = NormalizedRow(
            row_ordinal=1,
            provider_field="RevenueFromContractWithCustomerExcludingAssessedTax",
            label="revenue",
            raw_value="7442000000",
            value_decimal="7442000000",
            value_kind="numeric",
            unit=None,
            scale=None,
            provider_precision=None,
            json_pointer="/facts/us-gaap/Revenue/units/USD/0",
        )
        legacy_reports = (
            NormalizedReport(
                statement_type="income_statement",
                period_end="2020-12-31",
                period_end_compact="20201231",
                period_kind="annual",
                period_start="2020-01-01",
                consolidation="consolidated",
                currency="USD",
                provider_rType="10-K",
                provider_publish_date="2021-02-09",
                provider_update_time="2021-02-09",
                provider_is_audit=None,
                provider_data_source="xbrl:us-gaap",
                provider_date_description=None,
                provider_report_date_type=None,
                rows=(row,),
                normalizer_version="financial-statements-normalizer-sec/1.0.0",
            ),
            NormalizedReport(
                statement_type="income_statement",
                period_end="2020-09-30",
                period_end_compact="20200930",
                period_kind="annual",
                period_start="2020-07-01",
                consolidation="consolidated",
                currency="USD",
                provider_rType="10-K",
                provider_publish_date="2021-02-09",
                provider_update_time="2021-02-09",
                provider_is_audit=None,
                provider_data_source="xbrl:us-gaap",
                provider_date_description=None,
                provider_report_date_type=None,
                rows=(row,),
                normalizer_version="financial-statements-normalizer-sec/1.0.0",
            ),
        )
        repo.publish_reports(
            security=StatementSecurity(
                entity="S&P Global Inc.",
                market="US",
                security_id="SPGI",
                exchange="NYSE",
                code="SPGI",
                identifiers={"cik": "0000064040"},
            ),
            source=StatementSource(
                source_id=committed.source_id,
                document_id=committed.source_ref.document_id,
                content_sha256=committed.content_sha256,
                page_number=1,
                url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000064040.json",
                provider=contracts.SEC_PROVIDER_ID,
            ),
            reports=legacy_reports,
            retrieved_at="2026-12-28T00:00:00Z",
        )
        repo.record_coverage_observation(
            security_id="SPGI",
            provider=contracts.SEC_PROVIDER_ID,
            statement_type="income_statement",
            advertised_report_count=None,
            observed_periods=2,
            first_period_end="2020-09-30",
            last_period_end="2020-12-31",
            terminal_reason="end_of_data",
            fetched_from=None,
            fetched_to=None,
            http_requests=1,
            response_bytes=len(raw),
            observed_at="2026-12-28T00:00:00Z",
        )

    req = contracts.StatementsRequest.from_payload({
        "schema_version": "financial-statements-request/1",
        "company_query": "SPGI",
        "market": "US",
        "statements": ["income_statement"],
        "report_types": ["annual"],
        "as_of_date": "2026-12-28",
        "intent": "reuse_only",
    })
    response = handle_reuse_only_request(req, config)
    assert response["status"] == "complete"
    stmt = response["statements"][0]
    assert [r["period_end"] for r in stmt["reports"]] == ["2020-12-31"]
    assert stmt["coverage"]["observed_periods"] == 1
    assert stmt["coverage"]["first_period_end"] == "2020-12-31"
