"""Canonical statement metric dictionary and reporting-period rules (Card 3B).

The read face must annotate every statement row with the canonical slot
(CN/US/HK dictionaries, including the financial-industry ``BIZINCO`` alias),
its unit, the alias preference, and the period kind / fiscal year rules that
consumers previously re-implemented — non-calendar fiscal year-ends (MSFT
Jun), standalone Q3 vs 9M cumulative, and HK interim periods that roll into
the following fiscal year. Unmapped provider fields stay on the wire with
``canonical_metric_id = None`` and never drop rows.
"""

from __future__ import annotations

from company_wiki.source_catalog.financial_statements.canonical_metrics import (
    MAPPING_VERSION,
    canonical_row_fields,
    effective_period_kind,
    fiscal_year_for,
    infer_fy_end_month,
    report_period_annotations,
)
from company_wiki.source_catalog.financial_statements.contracts import (
    STATEMENTS_MAPPING_VERSION,
    StatementsRequest,
)
from company_wiki.source_catalog.financial_statements.service import _report_payload


# --- the dictionary: CN, HK and US slots, including financial-industry alias --

def test_cn_fields_map_to_canonical_slots_with_units():
    assert canonical_row_fields("income_statement", "BIZTOTINCO") == ("revenue_total", "currency", 0)
    # Insurers and brokers publish revenue as 营业收入 (BIZINCO), not 营业总收入.
    assert canonical_row_fields("income_statement", "BIZINCO") == ("revenue_total", "currency", 1)
    assert canonical_row_fields("income_statement", "NETPROFIT") == ("net_profit", "currency", 2)
    assert canonical_row_fields("income_statement", "BASICEPS") == ("eps_basic", "CNY_per_share", 3)
    assert canonical_row_fields("balance_sheet", "TOTASSET") == ("total_assets", "currency", 1)
    assert canonical_row_fields("cash_flow", "MANANETR") == ("operating_cash_flow", "currency", 0)


def test_hk_item_codes_map_with_alias_preference():
    assert canonical_row_fields("income_statement", "004001999") == ("revenue_total", "currency", 16)
    # Two publisher codes for net profit: 004025002 (attributable) is preferred.
    assert canonical_row_fields("income_statement", "004025002") == ("net_profit", "currency", 17)
    assert canonical_row_fields("income_statement", "004012999") == ("net_profit", "currency", 18)
    assert canonical_row_fields("income_statement", "004027002") == ("eps_basic", "per_share", 19)
    assert canonical_row_fields("balance_sheet", "004009999") == ("total_assets", "currency", 8)
    # 003999 (经营活动现金流量净额) is preferred over 002999.
    assert canonical_row_fields("cash_flow", "003999") == ("operating_cash_flow", "currency", 5)
    assert canonical_row_fields("cash_flow", "002999") == ("operating_cash_flow", "currency", 6)


def test_us_xbrl_concepts_map_with_alias_preference():
    assert canonical_row_fields(
        "income_statement", "RevenueFromContractWithCustomerExcludingAssessedTax"
    ) == ("revenue_total", "currency", 4)
    assert canonical_row_fields("income_statement", "Revenues") == ("revenue_total", "currency", 5)
    # NetIncomeLoss (attributable to parent) is preferred over ProfitLoss.
    assert canonical_row_fields("income_statement", "NetIncomeLoss") == ("net_profit", "currency", 9)
    assert canonical_row_fields("income_statement", "ProfitLoss") == ("net_profit", "currency", 10)
    assert canonical_row_fields(
        "income_statement", "BasicEarningsLossPerShare"
    ) == ("eps_basic", "per_share", 13)
    assert canonical_row_fields("balance_sheet", "Assets") == ("total_assets", "currency", 5)
    assert canonical_row_fields(
        "cash_flow", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"
    ) == ("operating_cash_flow", "currency", 3)


def test_fields_outside_the_dictionary_stay_unmapped_and_versioned():
    for statement_type, field in (
        ("income_statement", "004999999"),
        ("income_statement", "NotAnSinaField"),
        ("balance_sheet", "TotalEquityConcept"),
        ("cash_flow", "SUBTOTAL"),
    ):
        assert canonical_row_fields(statement_type, field) == (None, None, None)
    assert STATEMENTS_MAPPING_VERSION == MAPPING_VERSION == "cwp-canonical-statements/1"


# --- period kind: duration refinement and instants ---------------------------

def _kind(statement_type, period_kind, period_start, period_end):
    return effective_period_kind(
        statement_type=statement_type, period_kind=period_kind,
        period_start=period_start, period_end=period_end,
    )


def test_non_calendar_fiscal_year_quarters_refine_from_the_span():
    # MSFT FY2020 Q1: Jul-Sep 2019, provider-labelled annual (10-K facts only).
    assert _kind("income_statement", "annual", "2019-07-01", "2019-09-30") == "Q"
    assert _kind("income_statement", "annual", "2019-07-01", "2020-06-30") == "FY"
    assert _kind("income_statement", "annual", "2020-01-01", "2020-03-31") == "Q"


def test_q3_cumulative_and_standalone_quarter_are_distinct():
    assert _kind("income_statement", "q3", "2025-01-01", "2025-09-30") == "9M_cumulative"
    assert _kind("income_statement", "q3", "2025-07-01", "2025-09-30") == "Q"
    assert _kind("income_statement", "q1", "2025-01-01", "2025-03-31") == "Q"
    assert _kind("income_statement", "semi_annual", "2025-01-01", "2025-06-30") == "H1"


def test_balance_sheets_are_instants_and_unverifiable_periods_are_none():
    assert _kind("balance_sheet", "annual", None, "2025-12-31") == "instant"
    assert _kind("balance_sheet", "semi_annual", None, "2024-09-30") == "instant"
    assert _kind("income_statement", "mystery_kind", None, "2025-12-31") is None
    assert _kind("income_statement", "annual", None, "2025-13-40") is None
    assert _kind("income_statement", "annual", None, None) is None


# --- fiscal year: non-calendar FY ends roll interim periods forward ----------

_MSFT_VERSIONS = [
    {"statement_type": "income_statement", "period_kind": "annual",
     "period_start": "2019-07-01", "period_end": "2020-06-30"},
    {"statement_type": "income_statement", "period_kind": "annual",
     "period_start": "2019-07-01", "period_end": "2019-09-30"},
    {"statement_type": "income_statement", "period_kind": "annual",
     "period_start": "2020-01-01", "period_end": "2020-03-31"},
]


def test_fy_end_month_infers_from_flow_periods_then_annual_instants():
    assert infer_fy_end_month(_MSFT_VERSIONS) == 6
    balance = [{"statement_type": "balance_sheet", "period_kind": "annual",
                "period_start": None, "period_end": "2025-06-30"}]
    assert infer_fy_end_month(balance) == 6
    # Interim balance dates are not fiscal-year ends.
    interim = [{"statement_type": "balance_sheet", "period_kind": "semi_annual",
                "period_start": None, "period_end": "2024-12-31"}]
    assert infer_fy_end_month(interim) is None
    assert infer_fy_end_month([]) is None


def test_msft_quarters_belong_to_the_following_fiscal_year():
    for version in _MSFT_VERSIONS:
        annotations = report_period_annotations(
            statement_type=version["statement_type"], period_kind=version["period_kind"],
            period_start=version["period_start"], period_end=version["period_end"],
            fy_end_month=6,
        )
        assert annotations.fiscal_year == 2020, version
    assert fiscal_year_for(raw_period_kind="annual", effective_kind="FY",
                           period_end="2020-06-30", fy_end_month=6) == 2020


def test_december_end_issuers_stay_on_the_calendar_year():
    catl = {"statement_type": "income_statement", "period_kind": "annual",
            "period_start": "2025-01-01", "period_end": "2025-12-31"}
    annotations = report_period_annotations(
        statement_type=catl["statement_type"], period_kind=catl["period_kind"],
        period_start=catl["period_start"], period_end=catl["period_end"],
        fy_end_month=12,
    )
    assert annotations.period_kind == "FY" and annotations.fiscal_year == 2025


def test_hk_interim_periods_roll_into_the_following_fiscal_year():
    # Alibaba closes FY on 03-31; the 中报 ending 2024-09-30 belongs to FY2025.
    interim = {"statement_type": "income_statement", "period_kind": "semi_annual",
               "period_start": "2024-04-01", "period_end": "2024-09-30"}
    annual = {"statement_type": "income_statement", "period_kind": "annual",
              "period_start": "2024-04-01", "period_end": "2025-03-31"}
    assert infer_fy_end_month([interim, annual]) == 3
    annotations = report_period_annotations(
        statement_type=interim["statement_type"], period_kind=interim["period_kind"],
        period_start=interim["period_start"], period_end=interim["period_end"],
        fy_end_month=3,
    )
    assert annotations.period_kind == "H1" and annotations.fiscal_year == 2025


# --- the read face annotates rows without dropping or rewriting them ---------

def _version(rows):
    return {
        "statement_version_id": "fsv-x",
        "statement_type": "income_statement",
        "period_end": "2025-12-31",
        "period_kind": "annual",
        "period_start": "2025-01-01",
        "consolidation": "consolidated",
        "currency": "CNY",
        "provider_rType": "合并报表",
        "provider_publish_date": "2026-04-18",
        "provider_update_time": None,
        "provider_is_audit": None,
        "provider_data_source": None,
        "provider_date_description": None,
        "report_hash": "h",
        "normalizer_version": "financial-statements-normalizer/1.0.0",
        "quality_flags": [],
        "captured_at": "2026-12-01T00:00:00Z",
        "rows": rows,
    }


def _request():
    return StatementsRequest(
        company_query="601318", market="CN",
        statements=("income_statement",), as_of_date="2026-12-20", intent="reuse_only",
    )


def test_report_rows_carry_canonical_annotations_and_keep_their_content():
    version = _version([
        {"row_ordinal": 1, "provider_field": "BIZINCO", "label": "营业收入",
         "raw_value": "1050506000000", "value_decimal": "1050506000000",
         "value_kind": "numeric", "unit": None, "scale": None,
         "provider_precision": "f2", "json_pointer": "/result/x/1",
         "item_group_no": None, "item_display_type": None, "quality_flags": []},
        {"row_ordinal": 2, "provider_field": "NOT_IN_DICTIONARY", "label": "其他",
         "raw_value": "7", "value_decimal": "7", "value_kind": "numeric",
         "unit": None, "scale": None, "provider_precision": None,
         "json_pointer": "/result/x/2", "item_group_no": None,
         "item_display_type": None, "quality_flags": []},
    ])
    payload = _report_payload(version, _request(), fy_end_month=12)
    assert len(payload["rows"]) == 2, "unmapped rows are never dropped"
    first = payload["rows"][0]
    assert first["provider_field"] == "BIZINCO"
    assert first["value_decimal"] == "1050506000000"
    assert first["json_pointer"] == "/result/x/1"
    assert first["canonical_metric_id"] == "revenue_total"
    assert first["canonical_unit"] == "currency"
    assert first["canonical_preference"] == 1
    assert first["canonical_period_kind"] == "FY"
    assert first["canonical_fiscal_year"] == 2025
    assert first["mapping_version"] == "cwp-canonical-statements/1"
    unmapped = payload["rows"][1]
    assert unmapped["canonical_metric_id"] is None
    assert unmapped["canonical_unit"] is None
    assert unmapped["canonical_preference"] is None
    assert unmapped["mapping_version"] == "cwp-canonical-statements/1"
    assert unmapped["canonical_period_kind"] == "FY"


def test_period_kind_inference_only_runs_from_the_requested_versions():
    # The service derives fy_end_month from the queried versions; the payload
    # builder applies whatever the caller proved. Unknown FY end -> calendar year.
    version = _version([
        {"row_ordinal": 1, "provider_field": "BIZTOTINCO", "label": "营业收入",
         "raw_value": "1", "value_decimal": "1", "value_kind": "numeric",
         "unit": None, "scale": None, "provider_precision": None,
         "json_pointer": "/result/x/1", "item_group_no": None,
         "item_display_type": None, "quality_flags": []},
    ])
    payload = _report_payload(version, _request())
    assert payload["rows"][0]["canonical_fiscal_year"] == 2025
