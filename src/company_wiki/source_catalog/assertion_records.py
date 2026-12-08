"""SQLite persistence for append-only source assertions and their projection.

The SQL, the projected-column whitelist and the write transaction live in the
storage owner (``company_wiki.catalog_storage.assertion_records``); this module
keeps the resolution rules over the visible assertion set and re-exports the
storage names for existing callers.
"""

from __future__ import annotations

from typing import Any, Protocol

from company_wiki.catalog_storage import (
    AssertionRecords,
    FactWriteTransaction,
    current_fact_record,
)


class AssertionReadAccess(Protocol):
    """Read-only surface for the query and active transaction views."""

    @property
    def assertions(self) -> AssertionRecords: ...


def _get_active_verified_assertions(
    store: AssertionReadAccess,
    identity: str,
    *,
    by_document: bool = False,
    reader: str = "v1",
    current_epoch: str | None = None,
    active_cohorts: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return the active (non-superseded) verified assertions for a source,
    filtered by the pinned RuntimePolicySnapshot visibility contract
    (FC-202)."""
    rows = store.assertions.visible_verified(
        identity, by_document=by_document, reader=reader,
        current_epoch=current_epoch, active_cohorts=active_cohorts,
    )
    superseded_ids = {
        r["supersedes_assertion_id"]
        for r in rows
        if r["supersedes_assertion_id"] is not None
    }
    return [r for r in rows if r["assertion_id"] not in superseded_ids]


def _resolve_active_verified(
    active: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve active verified assertions to the authoritative one.

    A single active row is authoritative.  Multiple active rows that all share
    the same evidence key (source_id, document_id, content_sha256) resolve to
    the latest (rows arrive in created_at DESC order) — Phase 18.2: verifying a
    corrected candidate supersedes the prior one, and pre-fix rows that were
    never linked still resolve to the newest correction.  Rows with genuinely
    different evidence keys remain an unresolved conflict (None, fail closed).
    """
    if len(active) == 1:
        return active[0]
    if len(active) > 1:
        keys = {
            (a["source_id"], a["document_id"], a["content_sha256"]) for a in active
        }
        if len(keys) == 1:
            return active[0]
    return None


def get_verified_assertion(
    store: AssertionReadAccess,
    source_id: str,
    content_sha256: str,
    *,
    reader: str = "v1",
    current_epoch: str | None = None,
    active_cohorts: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    """Return the active verified assertion for a source, or None.

    Must match both source_id and current content_sha256.  Multiple verified
    assertions sharing the same evidence resolve to the latest (Phase 18.2
    correction chain); different evidence remains a conflict (None, fail
    closed).  FC-202: visibility/epoch/cohort filtered by the pinned
    RuntimePolicySnapshot.
    """
    active = _get_active_verified_assertions(
        store, source_id, reader=reader, current_epoch=current_epoch,
        active_cohorts=active_cohorts,
    )
    matching = [a for a in active if a["content_sha256"] == content_sha256]
    return _resolve_active_verified(matching)


def get_verified_assertion_by_document(
    store: AssertionReadAccess,
    document_id: str,
    content_sha256: str | None = None,
    *,
    reader: str = "v1",
    current_epoch: str | None = None,
    active_cohorts: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    """Return the active verified assertion for a document, or None (Phase
    15.5).

    Documents without a primary source (placeholders) surface ``source_id``
    as NULL to the resolver, so source_id-based lookups can never match them;
    assertions carry ``document_id`` and are resolved by it here.  When
    ``content_sha256`` is given it must match.  Multiple active verified
    assertions sharing the same evidence resolve to the latest (Phase 18.2
    correction chain); different evidence is a conflict and returns None
    (fail closed).  FC-202: visibility/epoch/cohort filtered by the pinned
    RuntimePolicySnapshot.
    """
    active = _get_active_verified_assertions(
        store, document_id, by_document=True, reader=reader,
        current_epoch=current_epoch, active_cohorts=active_cohorts,
    )
    if content_sha256 is not None:
        active = [a for a in active if a["content_sha256"] == content_sha256]
    return _resolve_active_verified(active)


__all__ = [
    "AssertionReadAccess",
    "AssertionRecords",
    "FactWriteTransaction",
    "current_fact_record",
    "get_verified_assertion",
    "get_verified_assertion_by_document",
]
