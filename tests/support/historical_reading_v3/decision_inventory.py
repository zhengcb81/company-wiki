"""Compatibility from the previously shipped reader tree, only installed by its fixture."""

from company_wiki.source_catalog.narrative_decision_inventory import (
    build_decision_trace as build_decision_trace,
    current_decision_trace as current_decision_trace,
    decision_versions as decision_versions,
)

__all__ = ["build_decision_trace", "current_decision_trace", "decision_versions"]
