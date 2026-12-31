"""FG-33 & FG-34 regression tests:
- FG-33: East Money HK RPT_HKF10_FN_*_PC always converts AMOUNT into CNY
  regardless of the issuer's original reporting currency (USD/HKD/etc.).
  hk_normalize must ALWAYS stamp currency='CNY' and flag
  'provider_converted_to_cny_from:<ORIG>' instead of mislabeling CNY values as
  USD/HKD. Also covers '港元' alias and bank/insurer/exchange EPS fields.
- FG-34: SEC XBRL normalizer must capture IFRS bank top-line
  'ifrs-full:RevenueAndOperatingIncome' (HSBC) and US-GAAP bank
  'us-gaap:RevenuesNetOfInterestExpense'.
"""

from __future__ import annotations

import json

from company_wiki.source_catalog.financial_statements.hk_normalize import (
    NORMALIZER_VERSION as HK_NORMALIZER_VERSION,
    normalize_hk_page,
)
from company_wiki.source_catalog.financial_statements.sec_normalize import (
    NORMALIZER_VERSION as SEC_NORMALIZER_VERSION,
    normalize_companyfacts,
)


def _hk_wrapper(orig_currency_cn: str, eps_code: str, amount: int) -> bytes:
    return json.dumps(
        {
            "schema_version": "financial-statements-eastmoney-hk-page/1",
            "provider_response": {
                "success": True,
                "code": 0,
                "result": {
                    "data": [
                        {
                            "REPORT_DATE": "2025-12-31 00:00:00",
                            "STD_ITEM_CODE": "001001999",
                            "STD_ITEM_NAME": "净利息收入",
                            "AMOUNT": amount,
                        },
                        {
                            "REPORT_DATE": "2025-12-31 00:00:00",
                            "STD_ITEM_CODE": eps_code,
                            "STD_ITEM_NAME": "每股基本盈利",
                            "AMOUNT": 8.504848,
                        },
                    ]
                },
            },
            "provider_response_sha256": "0" * 64,
            "report_meta": {
                "20251231": {
                    "report_type": "年报",
                    "currency": orig_currency_cn,
                    "account_standard": "国际会计准则",
                    "fiscal_year": "12-31",
                    "start_date": "2025-01-01",
                }
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")


def test_fg33_eastmoney_hk_usd_issuer_stamped_cny_with_conversion_flag():
    page = normalize_hk_page(
        _hk_wrapper("美元", "001027002", 244560067200),
        statement_type="income_statement",
        page_number=1,
    )
    report = page.reports[0]
    assert report.currency == "CNY"
    assert report.normalizer_version == HK_NORMALIZER_VERSION
    assert "provider_converted_to_cny_from:USD" in report.quality_flags
    eps = report.row_by_field("001027002")
    assert eps.unit == "CNY/share"


def test_fg33_eastmoney_hk_hkd_gangyuan_alias_stamped_cny_with_conversion_flag():
    page = normalize_hk_page(
        _hk_wrapper("港元", "003027002", 21446958900),
        statement_type="income_statement",
        page_number=1,
    )
    report = page.reports[0]
    assert report.currency == "CNY"
    assert "provider_converted_to_cny_from:HKD" in report.quality_flags
    assert not any(f.startswith("unmapped_provider_currency") for f in report.quality_flags)
    eps = report.row_by_field("003027002")
    assert eps.unit == "CNY/share"


def test_fg34_sec_normalizer_recognizes_ifrs_and_us_gaap_bank_revenue():
    ifrs_payload = json.dumps(
        {
            "cik": 1089113,
            "entityName": "HSBC HOLDINGS PLC",
            "facts": {
                "ifrs-full": {
                    "RevenueAndOperatingIncome": {
                        "units": {
                            "USD": [
                                {
                                    "start": "2025-01-01",
                                    "end": "2025-12-31",
                                    "val": 68274000000,
                                    "accn": "0001089113-26-000010",
                                    "fy": 2025,
                                    "fp": "FY",
                                    "form": "20-F",
                                    "filed": "2026-02-26",
                                }
                            ]
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    page = normalize_companyfacts(ifrs_payload, statement_type="income_statement", page_number=1)
    assert len(page.reports) == 1
    rep = page.reports[0]
    assert rep.normalizer_version == SEC_NORMALIZER_VERSION
    rev = rep.row_by_field("RevenueAndOperatingIncome")
    assert rev.label == "revenue"
    assert rev.value_decimal == "68274000000"
    assert "slot_not_tagged:revenue" not in rep.quality_flags

    gaap_payload = json.dumps(
        {
            "cik": 19617,
            "entityName": "JPMORGAN CHASE & CO",
            "facts": {
                "us-gaap": {
                    "RevenuesNetOfInterestExpense": {
                        "units": {
                            "USD": [
                                {
                                    "start": "2025-01-01",
                                    "end": "2025-12-31",
                                    "val": 177556000000,
                                    "accn": "0000019617-26-000100",
                                    "fy": 2025,
                                    "fp": "FY",
                                    "form": "10-K",
                                    "filed": "2026-02-20",
                                }
                            ]
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    page2 = normalize_companyfacts(gaap_payload, statement_type="income_statement", page_number=1)
    rev2 = page2.reports[0].row_by_field("RevenuesNetOfInterestExpense")
    assert rev2.label == "revenue"
    assert rev2.value_decimal == "177556000000"


def test_hk_cad_currency_mapped_without_unmapped_flag():
    page = normalize_hk_page(
        _hk_wrapper("加拿大元", "002027002", 37017000000),
        statement_type="income_statement",
        page_number=1,
    )
    report = page.reports[0]
    assert report.currency == "CNY"
    assert "provider_converted_to_cny_from:CAD" in report.quality_flags
    assert not any(f.startswith("unmapped_provider_currency") for f in report.quality_flags)


def test_sec_40f_annual_fact_normalized():
    payload = json.dumps(
        {
            "cik": 1086888,
            "entityName": "MANULIFE FINANCIAL CORP",
            "facts": {
                "ifrs-full": {
                    "Revenue": {
                        "units": {
                            "CAD": [
                                {
                                    "start": "2025-01-01",
                                    "end": "2025-12-31",
                                    "val": 37017000000,
                                    "accn": "0001086888-26-000010",
                                    "fy": 2025,
                                    "fp": "FY",
                                    "form": "40-F",
                                    "filed": "2026-02-20",
                                }
                            ]
                        }
                    }
                }
            },
        }
    ).encode("utf-8")
    page = normalize_companyfacts(payload, statement_type="income_statement", page_number=1)
    assert len(page.reports) == 1
    assert page.reports[0].currency == "CAD"
    assert page.reports[0].row_by_field("Revenue").value_decimal == "37017000000"


def test_hk_provider_synthesizes_meta_for_bank_q3_rows_absent_from_cashflow_summary():
    import httpx
    from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
    from company_wiki.source_catalog.download_budget import AcquisitionBudget
    from company_wiki.source_catalog.financial_statements.hk_provider import (
        EastMoneyHKStatementsProvider,
    )

    summary_body = json.dumps({
        "success": True,
        "code": 0,
        "result": {
            "data": [{
                "REPORT_LIST": [{
                    "REPORT_DATE": "2026-06-30 00:00:00",
                    "REPORT_TYPE": "中报",
                    "CURRENCY": "美元",
                    "ACCOUNT_STANDARD": "国际会计准则",
                    "FISCAL_YEAR": "12-31",
                    "START_DATE": "2026-01-01 00:00:00",
                }]
            }]
        },
    }, ensure_ascii=False).encode("utf-8")
    income_body = json.dumps({
        "success": True,
        "code": 0,
        "result": {
            "count": 1,
            "data": [{
                "SECUCODE": "02888.HK",
                "REPORT_DATE": "2026-09-30 00:00:00",
                "DATE_TYPE_CODE": "004",
                "FISCAL_YEAR": "12-31",
                "START_DATE": "2026-01-01 00:00:00",
                "STD_ITEM_CODE": "001001001",
                "STD_ITEM_NAME": "利息收入",
                "AMOUNT": 118928395800,
            }],
        },
    }, ensure_ascii=False).encode("utf-8")

    def factory(budget):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.params.get("reportName") == "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY":
                return httpx.Response(200, content=summary_body)
            return httpx.Response(200, content=income_body)

        return httpx.Client(transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget))

    provider = EastMoneyHKStatementsProvider(http_client_factory=factory)
    res = provider.fetch_statement(
        exchange="HKEX",
        code="02888",
        statement_type="income_statement",
        report_types=("q3",),
        budget=AcquisitionBudget.from_limits(
            max_response_bytes=5_000_000, max_seconds=30, max_cost_usd="0.00",
        ),
    )
    assert res.terminal_reason == "end_of_data"
    assert res.error_code is None
    assert len(res.pages) == 1
    assert res.pages[0].periods == ("20260930",)
    rpt = res.pages[0].prevalidated_reports[0]
    assert rpt.period_kind == "q3"
    assert "provider_converted_to_cny_from:USD" in rpt.quality_flags


def test_hk_title_year_handles_cjk_latin_o_and_circle_zeros():
    from company_wiki.source_catalog.dayu_fiscal_metadata import hk_title_year

    assert hk_title_year("二O二五年年報", 2026, filing_date="2026-03-26")["year"] == 2025
    assert hk_title_year("二○二四年年報", 2025, filing_date="2025-03-31")["year"] == 2024
    assert hk_title_year("二O二六年半年報告", 2026, filing_date="2026-08-18")["year"] == 2026

