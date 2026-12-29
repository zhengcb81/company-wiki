"""Frozen request/response contracts for A-share historical financial statements.

The wire formats are ``financial-statements-request/1`` and
``financial-statements-response/1`` shared by the CWP CLI/service and the
filing-fetch thin client. Validation here is the single owner: both sides
consume this wire format; CWP owns its domain validation and defaults. The
thin client may check envelope shape but does not import this implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from company_wiki.source_contract import STATEMENT_TYPES as STATEMENT_TYPES

from .canonical_metrics import MAPPING_VERSION as STATEMENTS_MAPPING_VERSION

STATEMENTS_REQUEST_SCHEMA_VERSION = "financial-statements-request/1"
STATEMENTS_RESPONSE_SCHEMA_VERSION = "financial-statements-response/1"

SINA_PROVIDER_ID = "sina_finance"
SINA_PUBLISHER = "新浪财经"
SEC_PROVIDER_ID = "sec_edgar_xbrl"
SEC_PUBLISHER = "SEC EDGAR"
HK_PROVIDER_ID = "eastmoney_hk"
HK_PUBLISHER = "东方财富"

#: markets the statements service can read; each maps to one provider.
SUPPORTED_MARKETS = ("CN", "US", "HK")
MARKET_PROVIDER_IDS = {
    "CN": SINA_PROVIDER_ID,
    "US": SEC_PROVIDER_ID,
    "HK": HK_PROVIDER_ID,
}

REPORT_TYPES = ("annual", "semi_annual", "q1", "q3")
REPORT_TYPE_ALIASES: dict[str, tuple[str, ...]] = {
    "quarterly": ("q1", "q3"),
}
INTENTS = ("reuse_only", "fetch_if_missing", "refresh")
KNOWLEDGE_MODES = ("current_snapshot", "point_in_time")

RESPONSE_STATUSES = ("complete", "partial", "not_found", "unavailable")

#: provider keys on the Sina wire (lrb/fzb/llb) per statement type
STATEMENT_PROVIDER_SOURCES = {
    "income_statement": "lrb",
    "balance_sheet": "fzb",
    "cash_flow": "llb",
}


class RequestValidationError(ValueError):
    """Invalid statements request; ``code`` names the caller-facing bucket."""

    def __init__(self, message: str, *, code: str = "request_error"):
        super().__init__(message)
        self.code = code


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RequestValidationError(f"{name} must be non-empty text")
    if value != value.strip():
        raise RequestValidationError(f"{name} must be trimmed text")
    return value


def _date(value: Any, name: str) -> date:
    if not isinstance(value, str):
        raise RequestValidationError(f"{name} must be YYYY-MM-DD text")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise RequestValidationError(f"{name} must be a valid YYYY-MM-DD date") from exc


@dataclass(frozen=True)
class AcquisitionLimits:
    max_bytes: int
    timeout_seconds: float
    max_cost_usd: str

    @classmethod
    def from_payload(cls, payload: Any) -> "AcquisitionLimits":
        if not isinstance(payload, dict):
            raise RequestValidationError("acquisition_limits must be an object")
        allowed = {"max_bytes", "timeout_seconds", "max_cost_usd"}
        if set(payload) != allowed:
            raise RequestValidationError(
                "acquisition_limits must contain exactly max_bytes/timeout_seconds/max_cost_usd"
            )
        max_bytes = payload["max_bytes"]
        if (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int)
            or max_bytes <= 0
        ):
            raise RequestValidationError("max_bytes must be a positive integer")
        timeout = payload["timeout_seconds"]
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise RequestValidationError("timeout_seconds must be a number")
        if timeout != timeout or timeout in (float("inf"), float("-inf")) or timeout <= 0:
            raise RequestValidationError("timeout_seconds must be finite and positive")
        cost = payload["max_cost_usd"]
        if isinstance(cost, bool) or not isinstance(cost, (str, int, Decimal)):
            raise RequestValidationError("max_cost_usd must be a decimal string")
        try:
            amount = Decimal(str(cost))
        except InvalidOperation as exc:
            raise RequestValidationError("max_cost_usd must be a decimal") from exc
        if not amount.is_finite() or amount < 0:
            raise RequestValidationError("max_cost_usd must be finite and non-negative")
        return cls(max_bytes=max_bytes, timeout_seconds=float(timeout), max_cost_usd=str(cost))


def _normalize_report_types(values: Any) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple)):
        raise RequestValidationError("report_types must be a non-empty list")
    raw = tuple(values)
    if not raw:
        raise RequestValidationError("report_types must not be empty")
    known = set(REPORT_TYPES) | set(REPORT_TYPE_ALIASES)
    unknown = [value for value in raw if value not in known]
    if unknown:
        raise RequestValidationError(f"unsupported report_types: {unknown}")
    if len(set(raw)) != len(raw):
        raise RequestValidationError("report_types must not repeat values")
    expanded: list[str] = []
    for value in raw:
        for canonical in REPORT_TYPE_ALIASES.get(value, (value,)):
            if canonical not in expanded:
                expanded.append(canonical)
    return tuple(expanded)


@dataclass(frozen=True)
class StatementsRequest:
    company_query: str
    market: str = "CN"
    statements: tuple[str, ...] = STATEMENT_TYPES
    report_types: tuple[str, ...] = REPORT_TYPES
    period_end_from: str | None = None
    period_end_to: str | None = None
    all_history: bool = False
    knowledge_mode: str = "current_snapshot"
    as_of_date: str | None = None
    intent: str = "reuse_only"
    acquisition_limits: AcquisitionLimits | None = None
    fields: tuple[str, ...] | None = None
    continuation: str | None = None
    schema_version: str = STATEMENTS_REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.market not in SUPPORTED_MARKETS:
            raise RequestValidationError(
                f"market must be one of {list(SUPPORTED_MARKETS)}: {self.market!r}"
            )
        if not self.statements:
            raise RequestValidationError("statements must not be empty")
        unknown_statements = [value for value in self.statements if value not in STATEMENT_TYPES]
        if unknown_statements:
            raise RequestValidationError(f"unsupported statements: {unknown_statements}")
        if len(set(self.statements)) != len(self.statements):
            raise RequestValidationError("statements must not repeat values")
        normalized_report_types = _normalize_report_types(self.report_types)
        object.__setattr__(self, "report_types", normalized_report_types)
        if self.all_history and self.period_end_from:
            raise RequestValidationError(
                "all_history and period_end_from are mutually exclusive"
            )
        if self.knowledge_mode not in KNOWLEDGE_MODES:
            raise RequestValidationError("unsupported knowledge_mode")
        if self.intent not in INTENTS:
            raise RequestValidationError("unsupported intent")
        if self.intent != "reuse_only" and self.acquisition_limits is None:
            raise RequestValidationError(
                "acquisition_limits are required for fetching intents"
            )
        if self.as_of_date is None:
            raise RequestValidationError("as_of_date is required")
        _date(self.as_of_date, "as_of_date")

    @property
    def effective_period_from(self) -> str | None:
        return None if self.all_history else self.period_end_from

    @classmethod
    def from_payload(cls, payload: Any) -> "StatementsRequest":
        if not isinstance(payload, dict):
            raise RequestValidationError("request must be a JSON object")
        allowed = {
            "schema_version", "company_query", "market", "statements",
            "report_types", "period_end_from", "period_end_to", "all_history",
            "knowledge_mode", "as_of_date", "intent", "acquisition_limits",
            "fields", "continuation",
        }
        unknown = set(payload) - allowed
        if unknown:
            raise RequestValidationError(f"unknown request fields: {sorted(unknown)}")
        if payload.get("schema_version") != STATEMENTS_REQUEST_SCHEMA_VERSION:
            raise RequestValidationError(
                f"schema_version must be {STATEMENTS_REQUEST_SCHEMA_VERSION}"
            )
        company_query = _text(payload.get("company_query"), "company_query")
        market = payload.get("market", "CN")
        if market not in SUPPORTED_MARKETS:
            raise RequestValidationError(
                f"market must be one of {list(SUPPORTED_MARKETS)}: {market!r}"
            )
        statements = tuple(payload.get("statements", STATEMENT_TYPES))
        report_types = _normalize_report_types(payload.get("report_types", REPORT_TYPES))
        period_from = payload.get("period_end_from")
        if period_from is not None:
            _date(period_from, "period_end_from")
        period_to = payload.get("period_end_to")
        if period_to is not None:
            _date(period_to, "period_end_to")
        if period_from and period_to and period_from > period_to:
            raise RequestValidationError("period_end_from must not exceed period_end_to")
        all_history = payload.get("all_history", False)
        if not isinstance(all_history, bool):
            raise RequestValidationError("all_history must be a boolean")
        as_of = payload.get("as_of_date")
        _date(as_of, "as_of_date")
        intent = payload.get("intent", "reuse_only")
        knowledge_mode = payload.get("knowledge_mode", "current_snapshot")
        limits_payload = payload.get("acquisition_limits")
        limits = (
            AcquisitionLimits.from_payload(limits_payload)
            if limits_payload is not None
            else None
        )
        fields_payload = payload.get("fields")
        fields: tuple[str, ...] | None = None
        if fields_payload is not None:
            if not isinstance(fields_payload, list) or not fields_payload:
                raise RequestValidationError("fields must be a non-empty list")
            if not all(isinstance(item, str) and item.strip() for item in fields_payload):
                raise RequestValidationError("fields items must be non-empty text")
            fields = tuple(fields_payload)
        continuation_payload = payload.get("continuation")
        continuation: str | None = None
        if continuation_payload is not None:
            continuation = _text(continuation_payload, "continuation")
        return cls(
            company_query=company_query,
            market=market,
            statements=statements,
            report_types=report_types,
            period_end_from=period_from,
            period_end_to=period_to,
            all_history=all_history,
            knowledge_mode=knowledge_mode,
            as_of_date=as_of,
            intent=intent,
            acquisition_limits=limits,
            fields=fields,
            continuation=continuation,
        )

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "company_query": self.company_query,
            "market": self.market,
            "statements": list(self.statements),
            "report_types": list(self.report_types),
            "period_end_from": self.period_end_from,
            "period_end_to": self.period_end_to,
            "all_history": self.all_history,
            "knowledge_mode": self.knowledge_mode,
            "as_of_date": self.as_of_date,
            "intent": self.intent,
            "acquisition_limits": (
                {
                    "max_bytes": self.acquisition_limits.max_bytes,
                    "timeout_seconds": self.acquisition_limits.timeout_seconds,
                    "max_cost_usd": self.acquisition_limits.max_cost_usd,
                }
                if self.acquisition_limits
                else None
            ),
            "fields": list(self.fields) if self.fields is not None else None,
            "continuation": self.continuation,
        }


__all__ = [
    "AcquisitionLimits",
    "HK_PROVIDER_ID",
    "HK_PUBLISHER",
    "INTENTS",
    "KNOWLEDGE_MODES",
    "MARKET_PROVIDER_IDS",
    "REPORT_TYPE_ALIASES",
    "REPORT_TYPES",
    "RequestValidationError",
    "RESPONSE_STATUSES",
    "SEC_PROVIDER_ID",
    "SEC_PUBLISHER",
    "SINA_PROVIDER_ID",
    "SINA_PUBLISHER",
    "STATEMENT_PROVIDER_SOURCES",
    "STATEMENT_TYPES",
    "STATEMENTS_MAPPING_VERSION",
    "STATEMENTS_REQUEST_SCHEMA_VERSION",
    "STATEMENTS_RESPONSE_SCHEMA_VERSION",
    "SUPPORTED_MARKETS",
    "StatementsRequest",
]
