"""Minimal canonical JSON and timestamp helpers for the automation layer."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
import re
from typing import Any

from company_wiki.wire_json import (
    canonical_json,
    canonical_json_hash,
    copy_json,
    require_canonical_json,
)

UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def require_utc_timestamp(value: str) -> str:
    if not isinstance(value, str) or not UTC_TIMESTAMP_RE.fullmatch(value):
        raise ValueError("timestamp must be UTC YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValueError("timestamp must be a valid UTC YYYY-MM-DDTHH:MM:SSZ") from exc
    return value


def require_sha256(value: str, *, field_name: str = "hash") -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ValueError(f"{field_name} must be a lowercase 64-character SHA-256")
    return value


def _to_plain(value: Any) -> Any:
    def transform(item: Any) -> Any:
        if isinstance(item, Enum):
            return item.value
        return item

    return copy_json(value, transform=transform)


__all__ = [
    "SHA256_RE",
    "UTC_TIMESTAMP_RE",
    "canonical_json",
    "canonical_json_hash",
    "require_canonical_json",
    "require_sha256",
    "require_utc_timestamp",
]
