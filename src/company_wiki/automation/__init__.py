"""Lean automation layer: 2-table summary ledger, inline pipeline, and narrative transport."""

from .narrative_http_model import NarrativeHTTPModel
from .narrative_transport import NarrativeTransportReader
from .summary_pipeline import ModelTierSpec, SummaryItemOutcome, run_summary_batch, summarize_item
from .summary_store import DAILY_HARD_CAP_MICRO_USD, SummaryBudgetExceededError, SummaryLedger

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
