"""Append-only producer attempt journal rows (ZR-304).

The catalog keeps an append-only ``producer_attempts`` table next to the
artifact-trigger evidence so a failed producer leaves durable evidence even
when no artifact exists.  This module owns the SQL for that table; the
fail-closed input validation and the receipt shape stay with the caller.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


__all__ = [
    "insert_producer_attempt",
    "select_attempt_outcome_counts",
    "select_producer_attempts",
]


def insert_producer_attempt(
    connection: Any,
    *,
    attempt_id: str,
    document_id: str,
    artifact_role: str,
    producer_name: str,
    producer_version: str,
    outcome: str,
    request_id: str | None,
    created_at: str,
) -> None:
    """Append one attempt row; the caller owns the transaction."""
    connection.execute(
        "INSERT INTO producer_attempts(attempt_id, document_id, artifact_role, "
        "producer_name, producer_version, outcome, request_id, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            attempt_id, document_id, artifact_role, producer_name,
            producer_version, outcome, request_id, created_at,
        ),
    )


def select_producer_attempts(
    store: Any,
    document_id: str,
    *,
    request_id: str | None = None,
) -> Sequence[Any]:
    """Read attempt rows for one document, optionally one request."""
    if request_id is None:
        return store.fetchall(
            "SELECT * FROM producer_attempts WHERE document_id=? "
            "ORDER BY created_at, attempt_id",
            (document_id,),
        )
    return store.fetchall(
        "SELECT * FROM producer_attempts WHERE document_id=? "
        "AND request_id=? ORDER BY created_at, attempt_id",
        (document_id, request_id),
    )


def select_attempt_outcome_counts(
    store: Any,
    document_id: str,
    request_id: str,
) -> Sequence[Any]:
    """Count attempts of THIS request by outcome (history is never counted)."""
    return store.fetchall(
        "SELECT outcome, COUNT(*) AS n FROM producer_attempts "
        "WHERE document_id=? AND request_id=? GROUP BY outcome",
        (document_id, request_id),
    )
