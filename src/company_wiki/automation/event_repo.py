"""Persistence for immutable events in an existing AUTO transaction."""

from __future__ import annotations

import sqlite3

from .idempotency import PutResult, resolve_idempotency
from .models import Event


_EVENT_COLS = (
    "event_id, event_type, subject_type, subject_id, input_hash, "
    "payload_json, policy_version, occurred_at, observed_at"
)


def _event_from_row(row: sqlite3.Row) -> Event:
    return Event.from_dict(dict(row))


def put_event(connection: sqlite3.Connection, value: Event) -> PutResult[Event]:
    try:
        connection.execute(
            "INSERT INTO events (event_id, event_type, subject_type, "
            "subject_id, input_hash, payload_json, policy_version, "
            "occurred_at, observed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                value.event_id, value.event_type, value.subject_type,
                value.subject_id, value.input_hash, value.payload_json,
                value.policy_version, value.occurred_at, value.observed_at,
            ),
        )
        return PutResult(value=value, created=True)
    except sqlite3.IntegrityError as exc:
        return resolve_idempotency(
            connection, "events", "event_id",
            ("event_type", "subject_type", "subject_id", "input_hash", "policy_version"),
            "event_id", _EVENT_COLS, _event_from_row, value, exc,
        )


def get_event(connection: sqlite3.Connection, event_id: str) -> Event | None:
    row = connection.execute(
        f"SELECT {_EVENT_COLS} FROM events WHERE event_id = ?", (event_id,),
    ).fetchone()
    return _event_from_row(row) if row is not None else None


def list_events(
    connection: sqlite3.Connection, *, event_type: str | None = None,
) -> tuple[Event, ...]:
    sql = f"SELECT {_EVENT_COLS} FROM events"
    parameters: tuple[str, ...] = ()
    if event_type is not None:
        sql += " WHERE event_type = ?"
        parameters = (event_type,)
    rows = connection.execute(sql + " ORDER BY occurred_at, event_id", parameters)
    return tuple(_event_from_row(row) for row in rows)


def get_event_by_identity(
    connection: sqlite3.Connection, event_type: str, subject_type: str, subject_id: str,
    input_hash: str, policy_version: str,
) -> Event | None:
    row = connection.execute(
        f"SELECT {_EVENT_COLS} FROM events WHERE event_type=? AND "
        "subject_type=? AND subject_id=? AND input_hash=? AND policy_version=?",
        (event_type, subject_type, subject_id, input_hash, policy_version),
    ).fetchone()
    return _event_from_row(row) if row is not None else None
