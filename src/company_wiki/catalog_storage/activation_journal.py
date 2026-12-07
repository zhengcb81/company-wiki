"""Activation visibility and immutable journal rows for catalog assertions.

Cohort/epoch activation flips ``source_metadata_assertions.visibility_state``
and appends an immutable receipt to ``activation_journal``.  Both happen inside
the caller's one catalog transaction; this module owns only the SQL so the
activation contract, its validation and its rollback semantics stay with the
business layer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


__all__ = [
    "insert_activation_journal_receipt",
    "mark_assertions_active",
    "mark_assertions_shadow",
    "read_assertion_row",
    "retag_assertions_activation",
    "select_activation_journal",
    "select_activation_journal_apply",
    "select_activation_rollback_exists",
]


def read_assertion_row(store: Any, assertion_id: str) -> Any | None:
    """Return the full assertion row, or ``None`` when it does not exist."""
    return store.fetchone(
        "SELECT * FROM source_metadata_assertions WHERE assertion_id=?",
        (assertion_id,),
    )


def mark_assertions_active(
    connection: Any,
    assertion_ids: Sequence[str],
    *,
    epoch: str,
    cohort: str,
) -> None:
    """Flip each id to ``active`` with its epoch/cohort in the caller's order."""
    for assertion_id in assertion_ids:
        connection.execute(
            "UPDATE source_metadata_assertions "
            "SET visibility_state='active', activation_epoch=?, cohort=? "
            "WHERE assertion_id=?",
            (epoch, cohort, assertion_id),
        )


def retag_assertions_activation(
    connection: Any,
    assertion_ids: Sequence[str],
    *,
    epoch: str,
    cohort: str,
) -> None:
    """Re-tag already-active rows with a legal epoch/cohort pair."""
    for assertion_id in assertion_ids:
        connection.execute(
            "UPDATE source_metadata_assertions "
            "SET activation_epoch=?, cohort=? WHERE assertion_id=?",
            (epoch, cohort, assertion_id),
        )


def mark_assertions_shadow(connection: Any, assertion_ids: Sequence[str]) -> None:
    """Return each id to ``shadow`` without deleting any assertion row."""
    for assertion_id in assertion_ids:
        connection.execute(
            "UPDATE source_metadata_assertions "
            "SET visibility_state='shadow' WHERE assertion_id=?",
            (assertion_id,),
        )


def insert_activation_journal_receipt(
    connection: Any,
    *,
    receipt_id: str,
    schema_version: str,
    kind: str,
    epoch: str,
    cohort: str,
    assertion_ids_json: str,
    policy_hash: str,
    reviewer: str,
    reason: str,
    created_at: str,
    applies_receipt_id: str | None,
) -> None:
    """Append one immutable apply/rollback receipt."""
    connection.execute(
        "INSERT INTO activation_journal "
        "(receipt_id, schema_version, kind, epoch, cohort, "
        " assertion_ids_json, policy_hash, reviewer, reason, created_at, "
        " applies_receipt_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            receipt_id, schema_version, kind, epoch, cohort,
            assertion_ids_json, policy_hash, reviewer, reason, created_at,
            applies_receipt_id,
        ),
    )


def select_activation_journal_apply(store: Any, receipt_id: str) -> Any | None:
    """Return the original apply receipt for ``receipt_id``."""
    return store.fetchone(
        "SELECT * FROM activation_journal WHERE receipt_id=? AND kind='apply'",
        (receipt_id,),
    )


def select_activation_rollback_exists(store: Any, receipt_id: str) -> Any | None:
    """Return any rollback row that already consumed this apply receipt."""
    return store.fetchone(
        "SELECT 1 FROM activation_journal "
        "WHERE applies_receipt_id=? AND kind='rollback' LIMIT 1",
        (receipt_id,),
    )


def select_activation_journal(store: Any) -> Sequence[Any]:
    """Return the append-only journal ordered oldest first."""
    return store.fetchall(
        "SELECT * FROM activation_journal ORDER BY created_at ASC"
    )
