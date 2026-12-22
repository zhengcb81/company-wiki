"""Artifact role dependency constants for resolver-to-bundle joins."""

from __future__ import annotations

ROLE_DEPENDENCIES: dict[str, list[str]] = {
    "normalized": [],
    "markdown": ["normalized"],   # historical compatibility only
    "summary": ["normalized"],    # direct from normalized, not markdown
    "sections": ["normalized"],
    "consumer_analysis": ["summary"],
}

PRODUCER_KEYS = (
    "producer_name",
    "producer_version",
    "schema_version",
    "prompt_hash",
    "model_hash",
    "config_hash",
)
