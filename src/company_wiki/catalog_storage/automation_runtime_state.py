"""AUTO runtime gate, job row, attempt row and attempt-number primitives.

These statements back the runtime-state and lease operations that run inside
an already-open AUTO write transaction.  The gate fencing rules, the error
taxonomy and the record value objects stay with the business layer; only the
SQL and the column lists live here.
"""

from __future__ import annotations

import sqlite3
from typing import Any


__all__ = [
    "ATTEMPT_COLUMNS",
    "JOB_COLUMNS",
    "select_attempt_row",
    "select_job_row",
    "select_latest_attempt_no",
    "select_runtime_gate",
    "update_runtime_gate",
]


JOB_COLUMNS = (
    "job_id, job_key, job_type, subject_type, subject_id, input_hash, "
    "policy_version, handler_version, risk_class, status, priority, "
    "not_before, max_attempts, created_from_event_id, created_at, "
    "updated_at, last_error_code, last_error_detail"
)

ATTEMPT_COLUMNS = (
    "attempt_id, job_id, attempt_no, worker_id, lease_token, lease_until, "
    "started_at, heartbeat_at, finished_at, outcome, result_json, "
    "error_code, error_detail, runtime_generation"
)


def select_runtime_gate(connection: sqlite3.Connection) -> Any | None:
    """Return the singleton runtime gate row, or ``None`` when absent."""
    return connection.execute(
        "SELECT desired_state, control_generation, updated_at "
        "FROM runtime_gate WHERE singleton_id = 1"
    ).fetchone()


def update_runtime_gate(
    connection: sqlite3.Connection,
    *,
    desired_state: str,
    control_generation: int,
    updated_at: str,
    expected_generation: int,
) -> int:
    """Fence the gate to ``control_generation``; the row count proves it won."""
    cursor = connection.execute(
        "UPDATE runtime_gate SET desired_state = ?, "
        "control_generation = ?, updated_at = ? WHERE singleton_id = 1 "
        "AND control_generation = ?",
        (desired_state, control_generation, updated_at, expected_generation),
    )
    return cursor.rowcount


def select_job_row(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Return the full job row, or ``None``."""
    return connection.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()


def select_attempt_row(connection: sqlite3.Connection, attempt_id: str) -> Any | None:
    """Return the full attempt row, or ``None``."""
    return connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE attempt_id = ?", (attempt_id,)
    ).fetchone()


def select_latest_attempt_no(connection: sqlite3.Connection, job_id: str) -> int:
    """Return the highest attempt number for the job (0 when it has none)."""
    return connection.execute(
        "SELECT COALESCE(MAX(attempt_no), 0) FROM attempts WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]
