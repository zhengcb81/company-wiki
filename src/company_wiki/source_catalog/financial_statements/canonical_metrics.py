"""Canonical financial-statement metric dictionary and reporting-period rules.

The single source of truth for the cross-market (CN / HK / US) canonical
accounting slots, their units, the alias preference among provider fields that
publish the same slot, and the reporting-period kind / fiscal-year
determination. Statement consumers project these annotations onto their own
metric records instead of re-implementing per-market item tables and
fiscal-calendar glue.

The mapping is attached at the statement read face
(``service._report_payload``): stored originals, normalized rows and report
hashes never change — the same bytes re-normalize to the same versions, and
the dictionary can evolve without touching committed evidence. Rows whose
provider field is outside the dictionary carry ``canonical_metric_id = None``
and stay on the wire untouched (no line is dropped).

Objective accounting statement lines and units only — no valuation multiples,
ratings or investment conclusions live here or downstream of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping

MAPPING_VERSION = "cwp-canonical-statements/1"

#: Canonical slot units. ``currency`` rows are monetary in the report's
#: presentation currency; per-share rows carry the report currency once the
#: consumer resolves it against the report (the CNY marker preserves the
#: proven Sina EPS unit on the shared wire).
UNIT_CURRENCY = "currency"
UNIT_CNY_PER_SHARE = "CNY_per_share"
UNIT_PER_SHARE = "per_share"

# provider field -> (canonical_metric_id, canonical_unit), per statement face.
# CN: Sina CompanyFinanceService item fields (lrb/fzb/llb); BIZINCO keeps
# financial-industry issuers (insurers, brokers) mapped to revenue_total.
_CN_METRIC_MAP: dict[str, dict[str, tuple[str, str]]] = {
    "income_statement": {
        "BIZTOTINCO": ("revenue_total", UNIT_CURRENCY),
        "BIZINCO": ("revenue_total", UNIT_CURRENCY),
        "NETPROFIT": ("net_profit", UNIT_CURRENCY),
        "BASICEPS": ("eps_basic", UNIT_CNY_PER_SHARE),
    },
    "balance_sheet": {
        "CURFDS": ("cash_and_equivalents", UNIT_CURRENCY),
        "TOTASSET": ("total_assets", UNIT_CURRENCY),
        "TOTLIAB": ("total_liabilities", UNIT_CURRENCY),
    },
    "cash_flow": {
        "MANANETR": ("operating_cash_flow", UNIT_CURRENCY),
        "LABORGETCASH": ("cash_received_from_sales", UNIT_CURRENCY),
    },
}

# US GAAP / IFRS SEC XBRL concepts in explicit preference order per slot.
_US_IFRS_METRIC_MAP: dict[str, dict[str, tuple[str, str]]] = {
    "income_statement": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": ("revenue_total", UNIT_CURRENCY),
        "Revenues": ("revenue_total", UNIT_CURRENCY),
        "Revenue": ("revenue_total", UNIT_CURRENCY),
        "RevenueFromContractWithCustomerIncludingAssessedTax": ("revenue_total", UNIT_CURRENCY),
        "RevenueFromContractsWithCustomers": ("revenue_total", UNIT_CURRENCY),
        "NetIncomeLoss": ("net_profit", UNIT_CURRENCY),
        "ProfitLoss": ("net_profit", UNIT_CURRENCY),
        "ProfitLossAttributableToOwnersOfParent": ("net_profit", UNIT_CURRENCY),
        "EarningsPerShareBasic": ("eps_basic", UNIT_PER_SHARE),
        "BasicEarningsLossPerShare": ("eps_basic", UNIT_PER_SHARE),
        "BasicEarningsPerShare": ("eps_basic", UNIT_PER_SHARE),
        "BasicEarningsPerShareAttributableToOwnersOfParent": ("eps_basic", UNIT_PER_SHARE),
    },
    "balance_sheet": {
        "CashAndCashEquivalentsAtCarryingValue": ("cash_and_equivalents", UNIT_CURRENCY),
        "CashAndCashEquivalents": ("cash_and_equivalents", UNIT_CURRENCY),
        "Assets": ("total_assets", UNIT_CURRENCY),
        "Liabilities": ("total_liabilities", UNIT_CURRENCY),
    },
    "cash_flow": {
        "NetCashProvidedByUsedInOperatingActivities": ("operating_cash_flow", UNIT_CURRENCY),
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations": (
            "operating_cash_flow", UNIT_CURRENCY),
        "CashFlowsFromUsedInOperatingActivities": ("operating_cash_flow", UNIT_CURRENCY),
    },
}

# East Money HK statement item codes in explicit preference order per slot.
_HK_METRIC_MAP: dict[str, dict[str, tuple[str, str]]] = {
    "income_statement": {
        "004001999": ("revenue_total", UNIT_CURRENCY),
        "004025002": ("net_profit", UNIT_CURRENCY),
        "004012999": ("net_profit", UNIT_CURRENCY),
        "004027002": ("eps_basic", UNIT_PER_SHARE),
    },
    "balance_sheet": {
        "004002010": ("cash_and_equivalents", UNIT_CURRENCY),
        "004009999": ("total_assets", UNIT_CURRENCY),
        "004025999": ("total_liabilities", UNIT_CURRENCY),
    },
    "cash_flow": {
        "003999": ("operating_cash_flow", UNIT_CURRENCY),
        "002999": ("operating_cash_flow", UNIT_CURRENCY),
    },
}

#: The one read-face dictionary: provider fields never collide across the
#: three sources, so the merged enumeration order is the stable alias
#: preference (lower wins) a consumer applies when one report publishes
#: several concepts for one canonical slot.
CANONICAL_METRIC_MAP: dict[str, dict[str, tuple[str, str]]] = {
    statement_type: {
        **_CN_METRIC_MAP[statement_type],
        **_US_IFRS_METRIC_MAP[statement_type],
        **_HK_METRIC_MAP[statement_type],
    }
    for statement_type in ("income_statement", "balance_sheet", "cash_flow")
}

#: provider field -> alias preference within its statement face (0 = first).
CANONICAL_FIELD_PREFERENCE: dict[str, dict[str, int]] = {
    statement_type: {field: rank for rank, field in enumerate(mapping)}
    for statement_type, mapping in CANONICAL_METRIC_MAP.items()
}

#: provider-reported period kind -> canonical duration kind. ``q3`` stays
#: cumulative until the report's own duration proves a single quarter.
_RAW_KIND_BASE: dict[str, str] = {
    "annual": "FY",
    "semi_annual": "H1",
    "q1": "Q",
    "q2": "Q",
    "q3": "9M_cumulative",
    "q4": "Q",
}

CANONICAL_PERIOD_KINDS = ("FY", "Q", "H1", "9M_cumulative", "instant")


def valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def effective_period_kind(
    *,
    statement_type: str,
    period_kind: Any,
    period_start: Any,
    period_end: Any,
) -> str | None:
    """Canonical kind of one report, or None when it cannot be verified.

    Balance sheets are instants. Duration reports refine the provider's coarse
    kind with the report's own start/end span: an ``annual``-labelled report
    with a one-quarter span is a ``Q`` (non-calendar fiscal years, e.g. a
    June-ending issuer's Jul-Sep quarter), a ``q3`` label with a one-quarter
    span is a standalone ``Q`` while the full Jan-Sep span stays
    ``9M_cumulative``. An unverifiable period end or unknown provider kind
    yields None — consumers must not guess.
    """
    if not valid_iso_date(period_end):
        return None
    if not (isinstance(period_kind, str) and period_kind in _RAW_KIND_BASE):
        return None
    kind = "instant" if statement_type == "balance_sheet" else _RAW_KIND_BASE[period_kind]
    if kind == "instant":
        return kind
    start = period_start if valid_iso_date(period_start) else None
    if start is None:
        return kind
    span_days = (date.fromisoformat(str(period_end)) - date.fromisoformat(str(start))).days
    if kind == "FY":
        if 0 < span_days <= 115:
            return "Q"
        if 115 < span_days <= 215:
            return "H1"
        if 215 < span_days <= 300:
            return "9M_cumulative"
        return kind
    if kind == "9M_cumulative" and 0 < span_days <= 115:
        return "Q"
    return kind


def infer_fy_end_month(versions: Iterable[Mapping[str, Any]]) -> int | None:
    """The issuer's annual FY-end month when unambiguous across stored reports.

    Durations vote with the month of their FY-effective period end; instants
    vote only from annual-kind balance sheets (interim balance dates are not
    fiscal-year ends). A single month wins; anything ambiguous returns None.
    """
    flow_months: set[int] = set()
    instant_months: set[int] = set()
    for version in versions:
        period_end = version.get("period_end")
        if not valid_iso_date(period_end):
            continue
        raw_kind = version.get("period_kind")
        statement_type = version.get("statement_type")
        effective = effective_period_kind(
            statement_type=str(statement_type) if isinstance(statement_type, str) else "",
            period_kind=raw_kind,
            period_start=version.get("period_start"),
            period_end=period_end,
        )
        month = date.fromisoformat(str(period_end)).month
        if effective == "FY":
            flow_months.add(month)
        elif effective == "instant" and raw_kind == "annual":
            instant_months.add(month)
    months = flow_months or instant_months
    return next(iter(months)) if len(months) == 1 else None


def fiscal_year_for(
    *,
    raw_period_kind: Any,
    effective_kind: str | None,
    period_end: Any,
    fy_end_month: int | None,
) -> int | None:
    """Fiscal year of one report; interim periods roll past the FY-end month.

    A June-ending issuer's Jul-Sep quarter belongs to the following fiscal
    year; December-ending issuers (``fy_end_month >= 12``) and issuers whose
    FY end cannot be inferred stay on the period-end calendar year.
    """
    if not isinstance(period_end, str) or not period_end[:4].isdigit():
        return None
    year = int(period_end[:4])
    if fy_end_month is None or fy_end_month >= 12 or not valid_iso_date(period_end):
        return year
    is_interim = effective_kind in ("Q", "H1", "9M_cumulative") or (
        effective_kind == "instant"
        and raw_period_kind in ("q1", "q2", "q3", "q4", "semi_annual")
    )
    if is_interim and date.fromisoformat(period_end).month > fy_end_month:
        return year + 1
    return year


@dataclass(frozen=True)
class ReportPeriodAnnotations:
    period_kind: str | None
    fiscal_year: int | None


def report_period_annotations(
    *,
    statement_type: str,
    period_kind: Any,
    period_start: Any,
    period_end: Any,
    fy_end_month: int | None,
) -> ReportPeriodAnnotations:
    effective = effective_period_kind(
        statement_type=statement_type, period_kind=period_kind,
        period_start=period_start, period_end=period_end,
    )
    return ReportPeriodAnnotations(
        period_kind=effective,
        fiscal_year=fiscal_year_for(
            raw_period_kind=period_kind, effective_kind=effective,
            period_end=period_end, fy_end_month=fy_end_month,
        ),
    )


def canonical_row_fields(statement_type: str, provider_field: Any) -> tuple[str | None, str | None, int | None]:
    """(canonical_metric_id, canonical_unit, alias preference) for one row.

    Unmapped provider fields return ``(None, None, None)``: the row stays on
    the wire verbatim, only annotated as outside the dictionary.
    """
    mapping = CANONICAL_METRIC_MAP.get(statement_type)
    if not isinstance(provider_field, str) or mapping is None:
        return None, None, None
    entry = mapping.get(provider_field)
    if entry is None:
        return None, None, None
    return entry[0], entry[1], CANONICAL_FIELD_PREFERENCE[statement_type][provider_field]


__all__ = [
    "CANONICAL_FIELD_PREFERENCE",
    "CANONICAL_METRIC_MAP",
    "CANONICAL_PERIOD_KINDS",
    "MAPPING_VERSION",
    "ReportPeriodAnnotations",
    "canonical_row_fields",
    "effective_period_kind",
    "fiscal_year_for",
    "infer_fy_end_month",
    "report_period_annotations",
    "valid_iso_date",
]
