"""Shared pathless wire projection for an indexed document version."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Sequence
import hashlib
import json
import re
from typing import Any

from ..source_contract.source_version import SOURCE_REF_SCHEMA_VERSION
from ..wire_json import parse_json
from .models import CatalogBrowseVersion

__all__ = [
    "BROWSE_TOKEN_RE",
    "DOCUMENT_VERSION_ID_PREFIX",
    "decode_browse_token",
    "document_version_id",
    "encode_browse_token",
    "filters_conflict",
    "optional_browse_int_list",
    "optional_browse_text",
    "optional_browse_text_list",
    "required_browse_text",
    "version_item",
    "version_revision_member",
    "version_sort_key",
]

DOCUMENT_VERSION_ID_PREFIX = "cwpdv1-"
BROWSE_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\Z")


def encode_browse_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_browse_token(
    token: Any, field: str, *, version: int, error_cls: type[Exception],
    max_length: int | None = None,
) -> dict[str, Any]:
    if (
        not isinstance(token, str)
        or not BROWSE_TOKEN_RE.fullmatch(token)
        or (max_length is not None and len(token) > max_length)
    ):
        raise error_cls(f"invalid_{field}")
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = parse_json(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise error_cls(f"invalid_{field}") from exc
    if not isinstance(payload, dict) or payload.get("v") != version:
        raise error_cls(f"unsupported_{field}")
    return payload


def required_browse_text(
    value: Any, field: str, *, error_cls: type[Exception], max_length: int = 300,
) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise error_cls(f"invalid_{field}")
    return value.strip()


def optional_browse_text(
    value: Any, field: str, *, error_cls: type[Exception], max_length: int = 200,
) -> str | None:
    if value is None:
        return None
    return required_browse_text(value, field, error_cls=error_cls, max_length=max_length)


def optional_browse_text_list(
    value: Any, field: str, *, error_cls: type[Exception], max_items: int | None = None,
) -> tuple[str, ...] | None:
    if value is None or value == []:
        return None
    if (
        not isinstance(value, list)
        or not value
        or (max_items is not None and len(value) > max_items)
        or any(not isinstance(item, str) or not BROWSE_TOKEN_RE.fullmatch(item) for item in value)
    ):
        raise error_cls(f"invalid_{field}")
    return tuple(sorted(dict.fromkeys(value)))


def optional_browse_int_list(
    value: Any, field: str, *, error_cls: type[Exception], max_items: int | None = None,
) -> tuple[int, ...] | None:
    if value is None or value == []:
        return None
    if (
        not isinstance(value, list)
        or not value
        or (max_items is not None and len(value) > max_items)
        or any(
            isinstance(item, bool) or not isinstance(item, int) or not 1900 <= item <= 2200
            for item in value
        )
    ):
        raise error_cls(f"invalid_{field}")
    return tuple(sorted(dict.fromkeys(value)))


def filters_conflict(
    request_filters: dict[str, Any], pinned_filters: dict[str, Any], keys: Sequence[str],
) -> bool:
    """An explicitly re-sent filter on a replayed page may only repeat the pinned value."""
    for key in keys:
        requested = request_filters.get(key)
        if requested is None or requested == []:
            continue
        pinned = pinned_filters.get(key)
        if pinned is None or pinned == [] or list(requested) != list(pinned):
            return True
    return False


def document_version_id(document_id: str, source_id: str, content_sha256: str) -> str:
    """Generate the opaque token for one exact document/source/hash triple."""
    digest = hashlib.sha256(
        b"company-wiki:document-version:1\0"
        + document_id.encode("utf-8") + b"\0"
        + source_id.encode("utf-8") + b"\0"
        + content_sha256.encode("utf-8")
    ).digest()
    return DOCUMENT_VERSION_ID_PREFIX + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def version_sort_key(version: CatalogBrowseVersion) -> tuple[Any, ...]:
    published = version.published_date or ""
    return (
        version.document_kind or "",
        -(version.fiscal_year or 0),
        0 if published else 1,
        tuple(-ord(ch) for ch in published),
        version.title or "",
        version.document_id,
        0 if version.primary else 1,
        -version.ordinal,
        version.source_id,
    )


def version_revision_member(version: CatalogBrowseVersion) -> list[Any]:
    """Keep all visible version facts in the established revision field order."""
    return [
        version.document_id, version.source_id, version.content_sha256,
        version.byte_size, version.mime_type, version.primary, version.ordinal,
        version.title, version.document_kind, version.published_date,
        version.source_status, version.fiscal_year, version.period_start,
        version.period_end, version.language, version.market,
        version.canonical_entity_id, version.display_name, version.first_seen_at,
        sorted(version.roles), version.resolvable,
    ]


def version_item(version: CatalogBrowseVersion) -> dict[str, Any]:
    return {
        "document_version_id": document_version_id(
            version.document_id, version.source_id, version.content_sha256,
        ),
        "document_id": version.document_id,
        "title": version.title,
        "document_kind": version.document_kind,
        "published_at": version.published_date,
        "period_start": version.period_start,
        "period_end": version.period_end,
        "fiscal_year": version.fiscal_year,
        "language": version.language,
        "market": version.market,
        "version_label": str(version.ordinal),
        "is_current_version": version.primary,
        "processing_state": version.source_status,
        "location_roles": sorted(version.roles),
        "first_seen_at": version.first_seen_at,
        "storage_state": "resolvable" if version.resolvable else "not_resolvable",
        "source_ref": {
            "document_id": version.document_id,
            "source_id": version.source_id,
            "content_sha256": version.content_sha256,
            "byte_size": version.byte_size,
            "mime_type": version.mime_type,
            "schema_version": SOURCE_REF_SCHEMA_VERSION,
        },
    }
