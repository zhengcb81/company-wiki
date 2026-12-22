"""Public, pathless, read-only browse over the local source catalog.

G-CWP-01 (Dashboard unified harness): the resolver picks ONE source for a
request, ``source_query_cli`` needs an explicit document_kind/as_of_date, and
neither can act as the paginated cabinet of EVERY logical document an entity
has (annual/interim reports, prospectuses, IR material, call transcripts…).
This module is that cabinet, on the same zero-write read model as the rest
of the v2 read slice:

- browse by canonical entity key (``document_entities.entity_id`` or the
  declared ``canonical_entity_id`` capture field), with optional
  market/document-kind/fiscal-year/language/status filters;
- every returned row is ONE frozen byte version of ONE logical document,
  carrying its complete SourceRef v2 (document_id + source_id +
  content_sha256 + byte_size + mime_type).  Multiple sources under one
  document_id are returned as separate items with separate
  ``document_version_id`` values; callers never guess a latest version from
  document_id alone;
- ``document_version_id`` is a deterministic, opaque, path-free token
  (``cwpdv1-<43 base64url chars>`` of the version triple) that reopens to
  exactly that SourceRef via
  :meth:`PublicDocumentBrowser.reopen_document_version`;
- pagination is pinned to a content-addressed catalog revision: the cursor
  and ``snapshot_id`` encode the entity, filters and revision digest, and a
  page is only served while the catalog still hashes to the pinned revision;
  otherwise the response state is ``stale`` and never silently mixes
  revisions;
- facets count the filtered snapshot only; ``total`` is exact;
- responses distinguish ``available`` / ``empty`` / ``partial`` / ``stale``
  (transport failures surface as ``unavailable`` from the CLI envelope);
- read-only: no download, OCR, parsing or summary is triggered, and no
  physical path, root path or catalog layout detail is ever emitted.
  ``storage_state`` reports whether an active original location has a
  configured root and a valid relative locator. On open, the source reader
  checks the current filesystem location, eligibility and original bytes.

"""

from __future__ import annotations

import base64
from collections.abc import Sequence
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from ..wire_json import parse_json
from .document_browse_projection import (
    DOCUMENT_VERSION_ID_PREFIX,
    document_version_id,
    version_item,
    version_revision_member,
    version_sort_key,
)
from .models import CatalogBrowseVersion
from .service import SourceCatalog
from .source_reader import SourceVersionReader

__all__ = [
    "BROWSE_REQUEST_SCHEMA",
    "BROWSE_RESPONSE_SCHEMA",
    "BY_SOURCE_REF_REQUEST_SCHEMA",
    "REOPEN_REQUEST_SCHEMA",
    "REOPEN_RESPONSE_SCHEMA",
    "PublicBrowseError",
    "PublicDocumentBrowser",
    "find_version_by_source_ref",
]


BROWSE_REQUEST_SCHEMA = "company-wiki-public-document-browse-request/1"
BY_SOURCE_REF_REQUEST_SCHEMA = "company-wiki-public-document-version-source-ref-request/1"
REOPEN_REQUEST_SCHEMA = "company-wiki-public-document-version-request/1"
BROWSE_RESPONSE_SCHEMA = "company-wiki-public-document-browse/1"
REOPEN_RESPONSE_SCHEMA = "company-wiki-public-document-version/1"

_VERSION_ID_RE = re.compile(rf"{DOCUMENT_VERSION_ID_PREFIX}[A-Za-z0-9_-]{{43}}\Z")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\Z")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

_MAX_LIMIT = 500
_DEFAULT_LIMIT = 50

_BROWSE_REQUIRED_FIELDS = frozenset({
    "schema_version", "canonical_entity_id",
})
_BROWSE_OPTIONAL_FIELDS = frozenset({
    "market", "document_kinds", "fiscal_years", "language", "source_statuses",
    "limit", "cursor", "snapshot_id", "security_hints", "display_name",
})
_BROWSE_ALLOWED_FIELDS = _BROWSE_REQUIRED_FIELDS | _BROWSE_OPTIONAL_FIELDS
_SECURITY_HINT_FIELDS = frozenset({"market", "ticker"})
_MAX_SECURITY_HINTS = 16
_MAX_SECURITY_HINT_TEXT = 32
_REOPEN_REQUEST_FIELDS = frozenset({
    "schema_version", "document_version_id",
})
_FILTER_KEYS = (
    "market", "document_kinds", "fiscal_years", "language", "source_statuses",
)
_SNAPSHOT_VERSION = 1

_UNKNOWN_FACET_KEY = "unknown"

class PublicBrowseError(RuntimeError):
    """A named, in-band refusal (invalid request or unusable token)."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class _Snapshot:
    """The pinned query identity: entity, filters and catalog revision."""

    entity: str
    filters: dict[str, Any]
    revision: str

    def encode(self) -> str:
        return _encode_token({
            "v": _SNAPSHOT_VERSION, "entity": self.entity,
            "filters": self.filters, "revision": self.revision,
        })


def _encode_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_token(token: Any, field: str) -> dict[str, Any]:
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        raise PublicBrowseError(f"invalid_{field}")
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = parse_json(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except ValueError as original_error:
        raise PublicBrowseError(f"invalid_{field}") from original_error
    if not isinstance(payload, dict) or payload.get("v") != _SNAPSHOT_VERSION:
        raise PublicBrowseError(f"unsupported_{field}")
    return payload


def _required_text(value: Any, field: str, *, max_length: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() \
            or len(value) > max_length:
        raise PublicBrowseError(f"invalid_{field}")
    return value.strip()


def _optional_text(value: Any, field: str, *, max_length: int = 200) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() \
            or len(value) > max_length:
        raise PublicBrowseError(f"invalid_{field}")
    return value.strip()


def _optional_text_list(value: Any, field: str) -> tuple[str, ...] | None:
    if value is None or value == []:
        # An explicitly empty list means "no filter", like an absent field.
        return None
    if not isinstance(value, list) or not value \
            or len(value) > 32 \
            or any(not isinstance(item, str) or not _TOKEN_RE.fullmatch(item)
                   for item in value):
        raise PublicBrowseError(f"invalid_{field}")
    # Sorted at the seam: filter identity is a set, so a replayed page may
    # re-send the same values in any order.
    return tuple(sorted(dict.fromkeys(value)))


def _optional_int_list(value: Any, field: str) -> tuple[int, ...] | None:
    if value is None or value == []:
        return None
    if not isinstance(value, list) or not value \
            or len(value) > 200 \
            or any(isinstance(item, bool) or not isinstance(item, int)
                   or not 1900 <= item <= 2200 for item in value):
        raise PublicBrowseError(f"invalid_{field}")
    return tuple(sorted(dict.fromkeys(value)))


def _optional_security_hints(value: Any) -> tuple[dict[str, str | None], ...]:
    if value is None or value == []:
        return ()
    if not isinstance(value, list) or len(value) > _MAX_SECURITY_HINTS:
        raise PublicBrowseError("invalid_security_hints")
    normalized: list[dict[str, str | None]] = []
    seen: set[tuple[str | None, str]] = set()
    for item in value:
        if (
            not isinstance(item, dict)
            or not set(item) <= _SECURITY_HINT_FIELDS
            or "ticker" not in item
        ):
            raise PublicBrowseError("invalid_security_hints")
        raw_ticker = item["ticker"]
        if (
            not isinstance(raw_ticker, str)
            or not raw_ticker.strip()
            or len(raw_ticker) > _MAX_SECURITY_HINT_TEXT
        ):
            raise PublicBrowseError("invalid_security_hints")
        ticker = raw_ticker.strip()
        raw_market = item.get("market")
        if raw_market is None:
            market: str | None = None
        elif (
            not isinstance(raw_market, str)
            or not raw_market.strip()
            or len(raw_market) > _MAX_SECURITY_HINT_TEXT
        ):
            raise PublicBrowseError("invalid_security_hints")
        else:
            market = raw_market.strip().upper()
        key = (market, ticker)
        if key not in seen:
            seen.add(key)
            normalized.append({"market": market, "ticker": ticker})
    return tuple(normalized)


def _normalize_filters(market: str | None,
                       document_kinds: tuple[str, ...] | None,
                       fiscal_years: tuple[int, ...] | None,
                       language: tuple[str, ...] | None,
                       source_statuses: tuple[str, ...] | None,
                       ) -> dict[str, Any]:
    return {
        "market": market,
        "document_kinds": list(document_kinds) if document_kinds else None,
        "fiscal_years": list(fiscal_years) if fiscal_years else None,
        "language": list(language) if language else None,
        "source_statuses": list(source_statuses) if source_statuses else None,
    }


def _filters_conflict(request_filters: dict[str, Any],
                      pinned_filters: dict[str, Any]) -> bool:
    """A replayed page takes its filters from the pinned snapshot; an
    explicitly re-sent filter may only repeat the pinned value."""
    for key in _FILTER_KEYS:
        requested = request_filters[key]
        if requested is None or requested == []:
            continue
        pinned = pinned_filters.get(key)
        if pinned is None or pinned == []:
            return True
        if list(requested) != list(pinned):
            return True
    return False


def _language_matches(actual: str | None, requested: Sequence[str]) -> bool:
    """Match BCP-47 language tags by case-insensitive subtag prefix.

    A requested tag matches when ``actual`` equals it or starts with
    ``<tag>-`` (e.g. ``"zh"`` matches ``"zh"``, ``"zh-CN"``, ``"zh-Hans"``,
    ``"zh-HK"``, ``"zh-TW"``; ``"zh-CN"`` matches ``"zh-CN"`` and
    ``"zh-CN-..."`` but not ``"zh-TW"``).
    """
    if actual is None:
        return False
    actual_lower = actual.strip().lower()
    if not actual_lower:
        return False
    for tag in requested:
        req_lower = tag.strip().lower()
        if not req_lower:
            continue
        if actual_lower == req_lower or actual_lower.startswith(req_lower + "-"):
            return True
    return False


class PublicDocumentBrowser:
    """Zero-write entity document browse and exact version reopen."""

    def __init__(self, catalog: SourceCatalog):
        if not isinstance(catalog, SourceCatalog):
            raise TypeError("catalog must be SourceCatalog")
        self.__catalog = catalog

    # -- public entry points --------------------------------------------------

    def browse(self, request: dict[str, Any]) -> dict[str, Any]:
        """Serve one page of an entity's frozen document-version snapshot."""
        if (
            not isinstance(request, dict)
            or not (_BROWSE_REQUIRED_FIELDS <= set(request) <= _BROWSE_ALLOWED_FIELDS)
        ):
            raise PublicBrowseError("request_fields_not_exact")
        if request["schema_version"] != BROWSE_REQUEST_SCHEMA:
            raise PublicBrowseError("unsupported_request_version")
        entity = _required_text(request["canonical_entity_id"],
                                "canonical_entity_id")
        security_hints = _optional_security_hints(request.get("security_hints"))
        display_name = _optional_text(
            request.get("display_name"), "display_name", max_length=200,
        )
        limit = request.get("limit")
        if limit is None:
            limit = _DEFAULT_LIMIT
        elif isinstance(limit, bool) or not isinstance(limit, int) \
                or not 1 <= limit <= _MAX_LIMIT:
            raise PublicBrowseError("invalid_limit")
        filters = _normalize_filters(
            _optional_text(request.get("market"), "market"),
            _optional_text_list(request.get("document_kinds"), "document_kinds"),
            _optional_int_list(request.get("fiscal_years"), "fiscal_years"),
            _optional_text_list(request.get("language"), "language"),
            _optional_text_list(request.get("source_statuses"),
                                "source_statuses"),
        )
        cursor_token = _optional_text(request.get("cursor"), "cursor",
                                      max_length=8192)
        snapshot_token = _optional_text(request.get("snapshot_id"), "snapshot_id",
                                        max_length=8192)

        pinned = self._pinned_snapshot(entity, filters, cursor_token,
                                       snapshot_token)
        versions = self._entity_versions(
            entity,
            security_hints=security_hints,
            display_name=display_name,
        )
        revision = self._revision(versions)

        if pinned is not None and pinned.revision != revision:
            fresh = _Snapshot(entity, pinned.filters, revision)
            return _envelope(
                state="stale",
                reason_codes=["snapshot_stale", "catalog_revision_changed"],
                entity=entity, items=(), snapshot=fresh, facets=None,
                entity_facts=_entity_facts(versions, requested_entity=entity),
                next_cursor=None, total=0,
            )

        snapshot = pinned or _Snapshot(entity, filters, revision)
        offset: int | None = 0
        if cursor_token is not None:
            cursor_payload = _decode_token(cursor_token, "cursor")
            if cursor_payload.get("snapshot") != snapshot.encode():
                raise PublicBrowseError("cursor_snapshot_mismatch")
            offset = cursor_payload.get("offset")
            if isinstance(offset, bool) or not isinstance(offset, int) \
                    or offset < 0:
                raise PublicBrowseError("invalid_cursor")
        assert offset is not None

        return self._serve(entity, versions, snapshot, offset, limit)

    def reopen_document_version(
        self, request_or_id: dict[str, Any] | str,
    ) -> dict[str, Any]:
        """Bind one opaque version token back to its complete SourceRef.

        The catalog has no id→triple registry and browse never writes one,
        so the binding is recomputed from the indexed (document, source)
        pairs in one bounded pass; the found triple is then re-projected
        through the same browse path so the reopened item is identical to
        the browsed item.
        """
        if isinstance(request_or_id, dict):
            if set(request_or_id) != _REOPEN_REQUEST_FIELDS:
                raise PublicBrowseError("request_fields_not_exact")
            if request_or_id["schema_version"] != REOPEN_REQUEST_SCHEMA:
                raise PublicBrowseError("unsupported_request_version")
            wanted = request_or_id["document_version_id"]
        else:
            wanted = request_or_id
        if not isinstance(wanted, str) or not _VERSION_ID_RE.fullmatch(wanted):
            raise PublicBrowseError("invalid_document_version_id")

        resolver_fn = getattr(self.__catalog, "resolve_original_version_identity", None)
        if callable(resolver_fn):
            identity = resolver_fn(wanted)
        else:
            identity = next((
                candidate for candidate in self.__catalog.iter_original_version_identities()
                if document_version_id(
                    candidate.document_id, candidate.source_id,
                    candidate.content_sha256,
                ) == wanted
            ), None)
        if identity is None:
            return {
                "schema_version": REOPEN_RESPONSE_SCHEMA,
                "state": "not_found",
                "reason_codes": ["document_version_not_indexed"],
                "document_version_id": wanted,
                "document": None,
            }
        versions = [
            record for record in self.__catalog.browse_document_records(identity.document_id)
            if record.source_id == identity.source_id
        ]
        if not versions:
            return {
                "schema_version": REOPEN_RESPONSE_SCHEMA,
                "state": "not_found",
                "reason_codes": ["document_version_not_indexed"],
                "document_version_id": wanted,
                "document": None,
            }
        item = version_item(versions[0])
        assert item["document_version_id"] == wanted
        return {
            "schema_version": REOPEN_RESPONSE_SCHEMA,
            "state": "available",
            "reason_codes": [],
            "document_version_id": wanted,
            "document": item,
        }

    # -- internals ------------------------------------------------------------

    def _pinned_snapshot(self, entity: str, filters: dict[str, Any],
                         cursor_token: str | None,
                         snapshot_token: str | None) -> _Snapshot | None:
        pinned_payload: dict[str, Any] | None = None
        if snapshot_token is not None:
            pinned_payload = _decode_token(snapshot_token, "snapshot_id")
        if cursor_token is not None:
            cursor_payload = _decode_token(cursor_token, "cursor")
            embedded = cursor_payload.get("snapshot")
            if not isinstance(embedded, str):
                raise PublicBrowseError("invalid_cursor")
            cursor_snapshot = _decode_token(embedded, "cursor")
            if pinned_payload is None:
                pinned_payload = cursor_snapshot
            elif _encode_token(pinned_payload) != embedded:
                raise PublicBrowseError("cursor_snapshot_mismatch")
        if pinned_payload is None:
            return None
        if pinned_payload.get("entity") != entity:
            raise PublicBrowseError("snapshot_entity_mismatch")
        pinned_filters = pinned_payload.get("filters")
        if not isinstance(pinned_filters, dict) \
                or set(pinned_filters) != set(_FILTER_KEYS):
            raise PublicBrowseError("invalid_snapshot_id")
        if _filters_conflict(filters, pinned_filters):
            raise PublicBrowseError("snapshot_filter_conflict")
        revision = pinned_payload.get("revision")
        if not isinstance(revision, str) or not _TOKEN_RE.fullmatch(revision):
            raise PublicBrowseError("invalid_snapshot_id")
        return _Snapshot(entity, pinned_filters, revision)

    def _entity_versions(
        self,
        entity: str,
        *,
        security_hints: tuple[dict[str, str | None], ...] = (),
        display_name: str | None = None,
    ) -> list[CatalogBrowseVersion]:
        direct = self.__catalog.browse_entity_records(entity)
        if not security_hints and display_name is None:
            return sorted(direct, key=version_sort_key)
        hinted = self.__catalog.browse_entity_records_by_hints(
            security_hints=security_hints,
            display_name=display_name,
        )
        merged: dict[tuple[str, str, str], CatalogBrowseVersion] = {}
        for record in direct:
            merged.setdefault(
                (record.document_id, record.source_id, record.content_sha256),
                record,
            )
        for record in hinted:
            merged.setdefault(
                (record.document_id, record.source_id, record.content_sha256),
                record,
            )
        return sorted(merged.values(), key=version_sort_key)

    @staticmethod
    def _revision(versions: list[CatalogBrowseVersion]) -> str:
        payload = json.dumps(
            [version_revision_member(version) for version in versions],
            ensure_ascii=True, sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _serve(self, entity: str, versions: list[CatalogBrowseVersion],
               snapshot: _Snapshot, offset: int, limit: int) -> dict[str, Any]:
        filtered = [
            version for version in versions
            if self._matches(snapshot.filters, version)
        ]
        total = len(filtered)
        page_items = filtered[offset:offset + limit]
        next_cursor = None
        if offset + limit < total:
            next_cursor = _encode_token({
                "v": _SNAPSHOT_VERSION, "snapshot": snapshot.encode(),
                "offset": offset + limit,
            })
        state = "available" if total else "empty"
        reason_codes: list[str] = []
        if not versions:
            reason_codes.append("entity_not_indexed")
        elif not total:
            reason_codes.append("no_documents_match_filters")
        elif offset >= total:
            # A cursor past the end of the pinned snapshot (e.g. forged or
            # replayed after the snapshot shrank behind a stale check) is
            # reported honestly as an empty page, never as zero available
            # items.
            state = "empty"
            reason_codes.append("page_offset_beyond_total")
        if any(not version.resolvable for version in page_items):
            state = "partial"
            reason_codes.append("some_versions_not_resolvable")
        return _envelope(
            state=state, reason_codes=reason_codes, entity=entity,
            items=page_items, snapshot=snapshot,
            facets=self._facets(filtered),
            entity_facts=_entity_facts(versions, requested_entity=entity),
            next_cursor=next_cursor, total=total,
        )

    @staticmethod
    def _matches(filters: dict[str, Any], version: CatalogBrowseVersion) -> bool:
        if filters["market"] is not None \
                and version.market != filters["market"]:
            return False
        if filters["document_kinds"] is not None \
                and version.document_kind not in filters["document_kinds"]:
            return False
        if filters["fiscal_years"] is not None \
                and version.fiscal_year not in filters["fiscal_years"]:
            return False
        if filters["language"] is not None \
                and not _language_matches(version.language, filters["language"]):
            return False
        if filters["source_statuses"] is not None \
                and version.source_status not in filters["source_statuses"]:
            return False
        return True

    @staticmethod
    def _facets(versions: list[CatalogBrowseVersion]) -> dict[str, dict[str, int]]:
        def counts(attribute: str, *, as_text: bool = False) -> dict[str, int]:
            result: dict[str, int] = {}
            for version in versions:
                value = getattr(version, attribute)
                key = (
                    str(value) if as_text and value is not None
                    else value if isinstance(value, str) and value
                    else _UNKNOWN_FACET_KEY)
                result[key] = result.get(key, 0) + 1
            return dict(sorted(result.items()))

        return {
            "document_kind": counts("document_kind"),
            "language": counts("language"),
            "source_status": counts("source_status"),
            "market": counts("market"),
            "fiscal_year": counts("fiscal_year", as_text=True),
        }


def _entity_facts(
    versions: list[CatalogBrowseVersion],
    *,
    requested_entity: str | None = None,
) -> dict[str, Any] | None:
    if not versions:
        return None
    facts: dict[str, Any] = {}
    if requested_entity is not None:
        facts["canonical_entity_id"] = next(
            (version.canonical_entity_id for version in versions
             if version.canonical_entity_id == requested_entity),
            None,
        )
    else:
        facts["canonical_entity_id"] = next(
            (version.canonical_entity_id for version in versions
             if version.canonical_entity_id),
            None,
        )
    for attribute in ("display_name", "market"):
        facts[attribute] = next(
            (getattr(version, attribute) for version in versions
             if getattr(version, attribute)),
            None,
        )
    return facts


def _envelope(state: str, reason_codes: list[str], entity: str,
              items: tuple[CatalogBrowseVersion, ...] | list[CatalogBrowseVersion],
              snapshot: _Snapshot,
              facets: dict[str, dict[str, int]] | None,
              entity_facts: dict[str, Any] | None,
              next_cursor: str | None, total: int) -> dict[str, Any]:
    return {
        "schema_version": BROWSE_RESPONSE_SCHEMA,
        "state": state,
        "reason_codes": reason_codes,
        "canonical_entity": {
            "requested_key": entity,
            **(entity_facts or {}),
        },
        "items": [version_item(version) for version in items],
        "page": {
            "next_cursor": next_cursor,
            "snapshot_id": snapshot.encode(),
            "total": total,
            "total_status": "exact",
        },
        "facets": facets,
        "catalog_revision": snapshot.revision,
    }


def find_version_by_source_ref(
    catalog: SourceCatalog,
    document_id: str,
    source_id: str,
    content_sha256: str,
) -> dict[str, Any]:
    """O(1) catalog lookup of one exact (document, source, sha) version."""
    reader = SourceVersionReader(catalog)
    ref = reader.query_exact_pair_ref(document_id, source_id, content_sha256)
    records = catalog.browse_document_records(ref.document_id)
    match = next(
        (
            record for record in records
            if record.source_id == ref.source_id
            and record.content_sha256 == ref.content_sha256
        ),
        None,
    )
    if match is None:
        raise LookupError("source_version_not_projected")
    return version_item(match)
