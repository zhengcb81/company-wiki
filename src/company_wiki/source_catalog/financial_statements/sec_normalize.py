"""Pure normalization of SEC EDGAR XBRL ``companyfacts`` JSON into typed rows.

The provider document is one JSON per issuer containing every tagged fact.
This module owns the statement read face: an ordered slot table per statement
type, each slot resolved against the issuer's own taxonomy (us-gaap or
ifrs-full) with a fixed preference list of concepts. Only annual-report facts
(``form`` in {10-K, 20-F} and ``fp == "FY"``) that match the statement's
period semantics are considered: duration statements (``income_statement``,
``cash_flow``) require a valid ISO ``start``/``end`` span of one full fiscal
year (300–410 days, excluding 3-month/6-month/9-month 10-K footnote tables
and multi-year cumulative spans), while instant statements (``balance_sheet``)
require a valid ISO ``end`` with no ``start``. Per period the latest-filed
entry wins, so the SourceRef names the formal report that actually carries the
published value.

Every value carries a JSON Pointer back into the original document
(``/facts/<taxonomy>/<concept>/units/<unit>/<index>``), exact decimal strings
are preserved, and the business report hash excludes provider freshness
fields — the same bytes re-normalize to the same versions, idempotently.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from typing import Any

from .contracts import SEC_PUBLISHER
from .normalize import (
    NormalizeProtocolError,
    NormalizedPage,
    NormalizedReport,
    NormalizedRow,
)

NORMALIZER_VERSION = "financial-statements-normalizer-sec/1.2.0"

SEC_STATEMENT_SOURCE = "companyfacts"

#: annual forms whose facts form the formal-report read face. Amendments
#: (10-K/A, 20-F/A, 40-F/A) are out of scope this round and stay named by their form.
ANNUAL_FORMS = frozenset({"10-K", "20-F", "40-F"})

#: Statements whose XBRL facts carry a ``start``/``end`` duration span vs.
#: instant balance-sheet facts (no ``start``).
_DURATION_STATEMENTS = frozenset({"income_statement", "cash_flow"})
_INSTANT_STATEMENTS = frozenset({"balance_sheet"})

#: Inclusive day-span bounds for a full annual reporting period. Covers
#: 52/53-week retail calendars and minor fiscal-year transitions while
#: excluding 3M/6M/9M footnote disclosures and multi-year cumulative spans.
MIN_ANNUAL_SPAN_DAYS = 300
MAX_ANNUAL_SPAN_DAYS = 410

#: unit keys whose base is the reporting currency; per-share rows carry the
#: only proven units (same owner convention as the Sina read face).
_PER_SHARE_UNIT_SUFFIX = "/shares"


@dataclass(frozen=True)
class _Slot:
    name: str
    us_gaap: tuple[str, ...]
    ifrs_full: tuple[str, ...]

    def concepts_for(self, taxonomy: str) -> tuple[str, ...]:
        return self.us_gaap if taxonomy == "us-gaap" else self.ifrs_full


#: The statement read face. Slot order is the published row order; within a
#: slot the first concept present in the issuer's taxonomy wins. A slot with
#: no annual fact for a period is omitted from that period's report and its
#: slot name is listed in the report's quality flags — no fabricated blanks.
SLOTS: dict[str, tuple[_Slot, ...]] = {
    "income_statement": (
        _Slot("revenue",
              ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
               "RevenueFromContractWithCustomerIncludingAssessedTax",
               "RevenuesNetOfInterestExpense"),
              ("Revenue", "RevenueFromContractsWithCustomers",
               "RevenueAndOperatingIncome")),
        _Slot("cost_of_revenue",
              ("CostOfRevenue", "CostOfGoodsAndServicesSold"),
              ("CostOfSales",)),
        _Slot("gross_profit",
              ("GrossProfit",),
              ("GrossProfit",)),
        _Slot("research_development",
              ("ResearchAndDevelopmentExpense",),
              ("ResearchAndDevelopmentExpense",)),
        _Slot("sg_and_a",
              ("SellingGeneralAndAdministrativeExpense", "SellingAndMarketingExpense",
               "GeneralAndAdministrativeExpense"),
              ("SellingGeneralAndAdministrativeExpense", "DistributionCosts",
               "AdministrativeExpense", "AdministrativeExpenses")),
        _Slot("operating_income",
              ("OperatingIncomeLoss",),
              ("ProfitLossFromOperatingActivities",)),
        _Slot("pretax_income",
              ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
              ("ProfitLossBeforeTax",
               "ProfitLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments")),
        _Slot("income_tax",
              ("IncomeTaxExpenseBenefit",),
              ("IncomeTaxExpenseContinuingOperations", "IncomeTaxExpense",
               "CurrentTaxExpenseBenefit")),
        _Slot("net_profit",
              ("ProfitLoss",),
              ("ProfitLoss",)),
        _Slot("net_profit_attributable_to_parent",
              ("NetIncomeLoss",),
              ("ProfitLossAttributableToOwnersOfParent",)),
        _Slot("eps_basic",
              ("EarningsPerShareBasic",),
              ("BasicEarningsPerShare", "BasicEarningsLossPerShare",
               "BasicEarningsPerShareAttributableToOwnersOfParent")),
        _Slot("eps_diluted",
              ("EarningsPerShareDiluted",),
              ("DilutedEarningsPerShare", "DilutedEarningsLossPerShare")),
    ),
    "balance_sheet": (
        _Slot("cash_and_equivalents",
              ("CashAndCashEquivalentsAtCarryingValue",),
              ("CashAndCashEquivalents",)),
        _Slot("assets_current",
              ("AssetsCurrent",),
              ("CurrentAssets", "AssetsCurrent")),
        _Slot("assets",
              ("Assets",),
              ("Assets",)),
        _Slot("liabilities_current",
              ("LiabilitiesCurrent",),
              ("CurrentLiabilities", "LiabilitiesCurrent")),
        _Slot("liabilities",
              ("Liabilities",),
              ("Liabilities",)),
        _Slot("equity",
              ("StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
              ("Equity",)),
    ),
    "cash_flow": (
        _Slot("operating_cash_flow",
              ("NetCashProvidedByUsedInOperatingActivities",
               "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
              ("CashFlowsFromUsedInOperatingActivities",)),
        _Slot("investing_cash_flow",
              ("NetCashProvidedByUsedInInvestingActivities",),
              ("CashFlowsFromUsedInInvestingActivities",)),
        _Slot("financing_cash_flow",
              ("NetCashProvidedByUsedInFinancingActivities",),
              ("CashFlowsFromUsedInFinancingActivities",)),
    ),
}


def _json_pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _currency_of_unit(unit_key: str) -> str | None:
    base = unit_key.split("/", 1)[0]
    if len(base) == 3 and base.isalpha() and base.isupper():
        return base
    return None


def _decimal_text(value: Any) -> str | None:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    return format(parsed, "f")


def _parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _is_annual_fact(fact: dict[str, Any], *, statement_type: str) -> bool:
    """Whether one SEC XBRL fact belongs to a full-year annual statement period."""
    if fact.get("form") not in ANNUAL_FORMS or fact.get("fp") != "FY":
        return False
    end_date = _parse_iso_date(fact.get("end"))
    if end_date is None:
        return False
    start_raw = fact.get("start")
    if statement_type in _DURATION_STATEMENTS:
        start_date = _parse_iso_date(start_raw)
        if start_date is None:
            return False
        span_days = (end_date - start_date).days
        return MIN_ANNUAL_SPAN_DAYS <= span_days <= MAX_ANNUAL_SPAN_DAYS
    if statement_type in _INSTANT_STATEMENTS:
        return start_raw is None
    if start_raw is not None:
        start_date = _parse_iso_date(start_raw)
        if start_date is None:
            return False
        span_days = (end_date - start_date).days
        return MIN_ANNUAL_SPAN_DAYS <= span_days <= MAX_ANNUAL_SPAN_DAYS
    return True


def _annual_facts(
    entry: dict[str, Any], *, statement_type: str,
) -> list[tuple[str, int, dict[str, Any]]]:
    """(unit_key, index-in-units-array, fact) for every annual-report fact."""
    units = entry.get("units")
    if not isinstance(units, dict):
        return []
    facts: list[tuple[str, int, dict[str, Any]]] = []
    for unit_key, unit_facts in units.items():
        if not isinstance(unit_facts, list):
            continue
        for index, fact in enumerate(unit_facts):
            if not isinstance(fact, dict):
                continue
            if _is_annual_fact(fact, statement_type=statement_type):
                facts.append((unit_key, index, fact))
    return facts


@dataclass(frozen=True)
class _SlotValue:
    slot: str
    taxonomy: str
    concept: str
    unit_key: str
    index: int
    fact: dict[str, Any]
    preference: int = 0


def _select_concept_value(
    entry: dict[str, Any], taxonomy: str, concept: str, period_end: str,
    *, slot: _Slot, preference: int, statement_type: str,
) -> tuple[_SlotValue | None, str | None]:
    """(latest-filed annual fact of one concept at ``period_end``, conflict flag).

    A later filing reports the same period as a comparative column, so the
    latest-filed entry is the provider's current authoritative value; its
    accession number names the formal report carrying it. One concept can
    legitimately carry same-day entries with different values (original
    report beside an amendment); selection stays deterministic — latest
    filed, then latest accession, then the later array position — and a
    differing same-day value is reported as a quality flag, never dropped.
    """
    candidates: list[_SlotValue] = []
    for unit_key, index, fact in _annual_facts(entry, statement_type=statement_type):
        if fact.get("end") == period_end:
            candidates.append(_SlotValue(
                slot.name, taxonomy, concept, unit_key, index, fact, preference,
            ))
    if not candidates:
        return None, None
    # Stable two-stage sort: latest filed, then latest accession, then the
    # later array position.
    candidates.sort(key=lambda c: -c.index)
    candidates.sort(key=lambda c: (c.fact.get("filed", ""), c.fact.get("accn", "")), reverse=True)
    chosen = candidates[0]
    latest_filed = chosen.fact.get("filed", "")
    same_day = [c for c in candidates if c.fact.get("filed", "") == latest_filed]
    values = {json.dumps(c.fact.get("val"), sort_keys=True) for c in same_day}
    conflict = (
        f"same_day_value_conflict:{period_end}:{concept}"
        if len(same_day) > 1 and len(values) > 1
        else None
    )
    return chosen, conflict


def normalize_companyfacts(
    raw: bytes | str, *, statement_type: str, page_number: int
) -> NormalizedPage:
    if isinstance(raw, bytes):
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NormalizeProtocolError(f"response is not valid JSON: {exc}") from exc
    elif isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise NormalizeProtocolError(f"response is not valid JSON: {exc}") from exc
    else:
        raise NormalizeProtocolError("response must be bytes or text")
    if not isinstance(payload, dict):
        raise NormalizeProtocolError("response must be a JSON object")
    facts = payload.get("facts")
    if not isinstance(facts, dict):
        raise NormalizeProtocolError("companyfacts payload lacks facts object")
    taxonomy = "us-gaap" if "us-gaap" in facts else "ifrs-full"
    if taxonomy not in facts:
        raise NormalizeProtocolError("companyfacts payload carries no us-gaap or ifrs-full facts")
    taxonomy_facts = facts[taxonomy]
    if not isinstance(taxonomy_facts, dict):
        raise NormalizeProtocolError(f"facts.{taxonomy} must be an object")

    slots = SLOTS.get(statement_type)
    if slots is None:
        raise NormalizeProtocolError(f"statement type {statement_type!r} unknown")

    periods: set[str] = set()
    # period -> ordered [(slot, _SlotValue)] in face order; every concept a
    # slot resolves to becomes its own row (filers tag sibling concepts as
    # separate statement lines — the face carries each of them natively).
    concept_values: dict[str, list[tuple[_Slot, _SlotValue]]] = {}
    conflicts: dict[str, list[str]] = {}
    for slot in slots:
        for preference, concept in enumerate(slot.concepts_for(taxonomy)):
            entry = taxonomy_facts.get(concept)
            if not isinstance(entry, dict):
                continue
            concept_periods: set[str] = set()
            for _unit_key, _index, fact in _annual_facts(entry, statement_type=statement_type):
                period_end = fact.get("end")
                if isinstance(period_end, str) and len(period_end) == 10:
                    concept_periods.add(period_end)
            periods |= concept_periods
            for period_end in concept_periods:
                value, conflict = _select_concept_value(
                    entry, taxonomy, concept, period_end,
                    slot=slot, preference=preference,
                    statement_type=statement_type,
                )
                if value is not None:
                    concept_values.setdefault(period_end, []).append((slot, value))
                if conflict is not None:
                    conflicts.setdefault(period_end, []).append(conflict)

    # The statement currency is the base of the unit key shared by the
    # period's monetary slots; per-share units split off with "/shares".
    reports: list[NormalizedReport] = []
    for period_end in sorted(periods, reverse=True):
        period_entries = concept_values.get(period_end, [])
        currencies: set[str] = set()
        for _slot, value in period_entries:
            unit_currency = _currency_of_unit(value.unit_key)
            if unit_currency is not None:
                currencies.add(unit_currency)
        if len(currencies) > 1:
            raise NormalizeProtocolError(
                f"multiple currencies in one {statement_type} period {period_end}: {sorted(currencies)}"
            )
        currency = next(iter(currencies)) if currencies else None
        rows: list[NormalizedRow] = []
        report_flags: list[str] = list(conflicts.get(period_end, ()))
        starts: set[str] = set()
        forms: set[str] = set()
        present_slots = {slot.name for slot, _value in period_entries}
        for slot in slots:
            if slot.name not in present_slots:
                report_flags.append(f"slot_not_tagged:{slot.name}")
        for slot, value in period_entries:
            if value.fact.get("start"):
                starts.add(str(value.fact["start"]))
            forms.add(str(value.fact.get("form")))
            raw_value = value.fact.get("val")
            decimal_text = _decimal_text(raw_value)
            flags: tuple[str, ...]
            if decimal_text is None:
                kind, flags = "non_numeric", ("invalid_numeric_value",)
            else:
                kind, flags = "numeric", ()
            unit: str | None = None
            scale: int | None = None
            if value.unit_key.endswith(_PER_SHARE_UNIT_SUFFIX) and currency is not None:
                unit, scale = f"{currency}/share", 1
            pointer = (
                f"/facts/{value.taxonomy}/{value.concept}/units/"
                f"{_json_pointer_escape(value.unit_key)}/{value.index}"
            )
            rows.append(NormalizedRow(
                row_ordinal=len(rows) + 1,
                provider_field=value.concept,
                label=slot.name,
                raw_value=str(raw_value),
                value_decimal=decimal_text,
                value_kind=kind,
                unit=unit,
                scale=scale,
                provider_precision=None,
                json_pointer=pointer,
                item_group_no=None,
                item_display_type=None,
                quality_flags=flags,
            ))
        if not rows:
            report_flags.append("no_rows")
        period_start = min(starts) if starts else None
        filed_dates = sorted({
            value.fact.get("filed", "")
            for _slot, value in period_entries
        })
        report = NormalizedReport(
            statement_type=statement_type,
            period_end=period_end,
            period_end_compact=period_end.replace("-", ""),
            period_kind="annual",
            period_start=period_start,
            consolidation="consolidated",
            currency=currency,
            provider_rType="/".join(sorted(forms)) if forms else None,
            provider_publish_date=max(filed_dates) if filed_dates else None,
            provider_update_time=max(filed_dates) if filed_dates else None,
            provider_is_audit=None,
            provider_data_source=f"xbrl:{taxonomy}",
            provider_date_description=None,
            provider_report_date_type=None,
            rows=tuple(rows),
            report_hash="",
            normalizer_version=NORMALIZER_VERSION,
            quality_flags=tuple(report_flags),
        )
        reports.append(report)
    return NormalizedPage(
        page_number=page_number,
        page_had_data=bool(reports),
        report_count=None,
        reports=tuple(reports),
        statement_type=statement_type,
    )


def has_annual_facts(raw: bytes | str, statement_type: str) -> bool:
    """Whether the document carries any annual fact for the statement face."""
    try:
        page = normalize_companyfacts(raw, statement_type=statement_type, page_number=1)
    except NormalizeProtocolError:
        return False
    return bool(page.reports)


__all__ = [
    "ANNUAL_FORMS",
    "MAX_ANNUAL_SPAN_DAYS",
    "MIN_ANNUAL_SPAN_DAYS",
    "NORMALIZER_VERSION",
    "NormalizeProtocolError",
    "SEC_PUBLISHER",
    "SEC_STATEMENT_SOURCE",
    "SLOTS",
    "has_annual_facts",
    "normalize_companyfacts",
]
