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
