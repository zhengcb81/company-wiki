"""Pure normalization of East Money HK F10 statement pages into typed rows.

The provider commits one self-describing page document (``financial-statements-
eastmoney-hk-page/1``): the verbatim provider response embedded beside the
report metadata (report type, currency, accounting standard, fiscal year) that
the statement rows alone do not carry. Every value keeps a JSON Pointer back
into that committed document, so source-reader verification replays offline.

Consolidation is ``consolidated``: this endpoint family serves the group
statements, verified by exact value match against the issuers' published
consolidated annual reports (Tencent FY2024 revenue 660,257,000,000 CNY;
Alibaba FY2025 revenue 996,347,000,000 CNY).

Period kinds come from the provider's own REPORT_TYPE (年报/中报/一季报/三季报),
not from the period end's month-day: HK issuers may close a fiscal year on any
month-end (e.g. 09988 closes 03-31), and a month-day table would mislabel those
annual reports as q1.
"""

from __future__ import annotations

import json
from typing import Any

from .normalize import (
    NormalizeProtocolError,
    NormalizedPage,
    NormalizedReport,
    NormalizedRow,
    classify_value,
    iso_period,
)

NORMALIZER_VERSION = "financial-statements-normalizer-hk/1.1.0"
PAGE_SCHEMA_VERSION = "financial-statements-eastmoney-hk-page/1"

#: provider REPORT_TYPE -> statement period kind
REPORT_TYPE_KINDS = {
    "年报": "annual",
    "中报": "semi_annual",
    "一季报": "q1",
    "三季报": "q3",
}

#: provider CURRENCY text -> ISO 4217 code for the issuer's original filing currency.
#: FG-33: East Money HK ``RPT_HKF10_FN_*_PC`` always converts ``AMOUNT`` (including
#: per-share EPS) into CNY using period-end FX rates, while ``report_meta.currency``
#: carries the issuer's original presentation currency (e.g. 美元 / 港元 / 人民币).
CURRENCY_CODES = {
    "人民币": "CNY",
    "港币": "HKD",
    "港元": "HKD",
    "美元": "USD",
    "加拿大元": "CAD",
    "加元": "CAD",
    "欧元": "EUR",
    "英镑": "GBP",
    "日元": "JPY",
    "新加坡元": "SGD",
    "澳门元": "MOP",
    "澳大利亚元": "AUD",
    "澳元": "AUD",
    "瑞士法郎": "CHF",
    "韩元": "KRW",
    "新台币": "TWD",
    "台币": "TWD",
    "马来西亚林吉特": "MYR",
    "泰铢": "THB",
}

#: per-share fields across general (004), bank (001), insurer (002), financial/exchange (003)
PER_SHARE_FIELDS = frozenset({
    "001027002", "001027003",
    "002027002", "002027003",
    "003027002", "003027003",
    "004027002", "004027003",
})


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def normalize_hk_page(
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
    if payload.get("schema_version") != PAGE_SCHEMA_VERSION:
        raise NormalizeProtocolError(
            f"page schema_version must be {PAGE_SCHEMA_VERSION}"
        )
    response = payload.get("provider_response")
    if not isinstance(response, dict):
        raise NormalizeProtocolError("page lacks provider_response object")
    result = response.get("result")
    if not isinstance(result, dict):
        raise NormalizeProtocolError("provider_response lacks result object")
    if response.get("success") is not True or response.get("code") != 0:
        raise NormalizeProtocolError(
            f"provider response is not success: {response.get('message')!r}"
        )
    data = result.get("data")
    if data is None:
        return NormalizedPage(
            page_number=page_number,
            page_had_data=False,
            report_count=None,
            reports=(),
            statement_type=statement_type,
        )
    if not isinstance(data, list):
        raise NormalizeProtocolError("result.data must be a list of statement rows")
    meta = payload.get("report_meta")
    if not isinstance(meta, dict):
        raise NormalizeProtocolError("page lacks report_meta object")

    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for index, row in enumerate(data):
        if not isinstance(row, dict):
            raise NormalizeProtocolError(f"statement row {index} must be an object")
        report_date = row.get("REPORT_DATE")
        if not isinstance(report_date, str) or len(report_date) < 10:
            raise NormalizeProtocolError(
                f"statement row {index} lacks REPORT_DATE"
            )
        period_compact = report_date[:10].replace("-", "")
        if period_compact not in meta:
            raise NormalizeProtocolError(
                f"report period {period_compact} has no fetched report metadata"
            )
        grouped.setdefault(period_compact, []).append((index, row))

    reports: list[NormalizedReport] = []
    page_flags: list[str] = []
    for period_compact in sorted(grouped, reverse=True):
        period_meta = meta[period_compact]
        kind = REPORT_TYPE_KINDS.get(period_meta.get("report_type"))
        if kind is None:
            raise NormalizeProtocolError(
                f"unsupported provider report type {period_meta.get('report_type')!r}"
            )
        currency_text = period_meta.get("currency")
        original_currency = (
            CURRENCY_CODES.get(currency_text) if isinstance(currency_text, str) else None
        )
        # FG-33: East Money ``RPT_HKF10_FN_*_PC`` ALWAYS delivers AMOUNT values
        # converted into CNY (verified against 00005.HK USD, 09987.HK USD,
        # 00002.HK HKD, and 00388.HK HKD at exact PBOC period-end FX rates).
        # Never mislabel CNY amounts as USD/HKD; always stamp currency="CNY"
        # and flag the issuer's original reporting currency when converted.
        currency = "CNY"
        flags: list[str] = []
        if original_currency is not None and original_currency != "CNY":
            flags.append(f"provider_converted_to_cny_from:{original_currency}")
        elif currency_text and original_currency is None:
            flags.append(f"unmapped_provider_currency:{currency_text}")
        rows: list[NormalizedRow] = []
        for ordinal, (index, row) in enumerate(grouped[period_compact], start=1):
            provider_field = row.get("STD_ITEM_CODE")
            if not isinstance(provider_field, str) or not provider_field.strip():
                raise NormalizeProtocolError(
                    f"statement row {index} lacks STD_ITEM_CODE"
                )
            label = row.get("STD_ITEM_NAME")
            amount = row.get("AMOUNT")
            kind_, decimal_text, value_flags, _, _ = classify_value(amount, provider_field)
            unit = f"{currency}/share" if provider_field in PER_SHARE_FIELDS and currency else None
            pointer = f"/provider_response/result/data/{index}/AMOUNT"
            rows.append(NormalizedRow(
                row_ordinal=ordinal,
                provider_field=provider_field,
                label=label if isinstance(label, str) else "",
                raw_value=None if amount is None else str(amount),
                value_decimal=decimal_text,
                value_kind=kind_,
                unit=unit,
                scale=1 if unit else None,
                provider_precision=None,
                json_pointer=pointer,
                quality_flags=value_flags,
            ))
        if not rows:
            flags.append("no_rows")
        period_start = None
        if statement_type in ("income_statement", "cash_flow"):
            start = _text(period_meta.get("start_date"))
            period_start = iso_period(start[:10].replace("-", "")) if start else None
        reports.append(NormalizedReport(
            statement_type=statement_type,
            period_end=iso_period(period_compact),
            period_end_compact=period_compact,
            period_kind=kind,
            period_start=period_start,
            consolidation="consolidated",
            currency=currency,
            provider_rType=period_meta.get("report_type"),
            provider_publish_date=None,
            provider_update_time=None,
            provider_is_audit=None,
            provider_data_source=_text(period_meta.get("account_standard")),
            provider_date_description=_text(period_meta.get("fiscal_year")),
            provider_report_date_type=None,
            rows=tuple(rows),
            report_hash="",
            quality_flags=tuple(flags),
            normalizer_version=NORMALIZER_VERSION,
        ))
        for flag in flags:
            if flag.startswith("unmapped_provider_currency"):
                page_flags.append(f"{flag}:{period_compact}")
    return NormalizedPage(
        page_number=page_number,
        page_had_data=True,
        report_count=None,
        reports=tuple(reports),
        statement_type=statement_type,
        quality_flags=tuple(page_flags),
    )


__all__ = [
    "CURRENCY_CODES",
    "PAGE_SCHEMA_VERSION",
    "PER_SHARE_FIELDS",
    "REPORT_TYPE_KINDS",
    "NORMALIZER_VERSION",
    "normalize_hk_page",
]
