"""Lean automation layer: 2-table summary ledger, inline pipeline, and narrative transport."""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "DAILY_HARD_CAP_MICRO_USD": ("company_wiki.automation.summary_store", "DAILY_HARD_CAP_MICRO_USD"),
    "ModelTierSpec": ("company_wiki.automation.summary_pipeline", "ModelTierSpec"),
    "NarrativeHTTPModel": ("company_wiki.automation.narrative_http_model", "NarrativeHTTPModel"),
    "NarrativeTransportReader": ("company_wiki.automation.narrative_transport", "NarrativeTransportReader"),
    "SummaryBudgetExceededError": ("company_wiki.automation.summary_store", "SummaryBudgetExceededError"),
    "SummaryItemOutcome": ("company_wiki.automation.summary_pipeline", "SummaryItemOutcome"),
    "SummaryLedger": ("company_wiki.automation.summary_store", "SummaryLedger"),
    "run_summary_batch": ("company_wiki.automation.summary_pipeline", "run_summary_batch"),
    "summarize_item": ("company_wiki.automation.summary_pipeline", "summarize_item"),
}

__all__ = [
    "DAILY_HARD_CAP_MICRO_USD",
    "ModelTierSpec",
    "NarrativeHTTPModel",
    "NarrativeTransportReader",
    "SummaryBudgetExceededError",
    "SummaryItemOutcome",
    "SummaryLedger",
    "run_summary_batch",
    "summarize_item",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value
