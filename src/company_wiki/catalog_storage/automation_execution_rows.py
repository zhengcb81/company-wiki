"""AUTO materialized-DAG writes and claimed-execution snapshot reads.

Both operations run inside a transaction the caller already owns.  This module
owns the row SQL and the column lists; the DAG consistency rules, the claimed
identity checks and the record value objects stay with the business layer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import sqlite3
from typing import Any


__all__ = [
    "ATTEMPT_COLUMNS",
    "EVENT_COLUMNS",
    "JOB_COLUMNS",
    "insert_job_dependency",
    "insert_materialized_job",
    "select_attempts_before",
    "select_claimed_attempt_row",
    "select_claimed_gate",
    "select_claimed_job_row",
    "select_dependency_job_rows",
    "select_dependency_required_status",
    "select_job_by_id_or_key",
    "select_latest_attempt_row",
    "select_materialized_dependencies",
    "select_materialized_event",
    "select_max_attempt_no",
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

EVENT_COLUMNS = (
    "event_id, event_type, subject_type, subject_id, input_hash, "
    "payload_json, policy_version, occurred_at, observed_at"
)

_PARENT_JOB_COLUMNS = JOB_COLUMNS.replace("job_id", "parent.job_id", 1)

_INSERT_JOB_COLUMNS = (
    "job_id",
    "job_key",
    "job_type",
    "subject_type",
    "subject_id",
    "input_hash",
    "policy_version",
    "handler_version",
    "risk_class",
    "status",
    "priority",
    "not_before",
    "max_attempts",
    "created_from_event_id",
    "created_at",
    "updated_at",
    "last_error_code",
    "last_error_detail",
)


def select_materialized_event(
    connection: sqlite3.Connection, event_id: str,
) -> Any | None:
    """Return the event row a DAG is materialized from, or ``None``."""
    return connection.execute(
        f"SELECT {EVENT_COLUMNS} FROM events WHERE event_id = ?",
        (event_id,),
    ).fetchone()


def insert_materialized_job(
    connection: sqlite3.Connection, values: Mapping[str, Any],
) -> None:
    """Insert one materialized job row; a duplicate raises the driver error."""
    marks = ",".join("?" for _ in _INSERT_JOB_COLUMNS)
    connection.execute(
        "INSERT INTO jobs (job_id, job_key, job_type, subject_type, "
        "subject_id, input_hash, policy_version, handler_version, "
        "risk_class, status, priority, not_before, max_attempts, "
        "created_from_event_id, created_at, updated_at, "
        f"last_error_code, last_error_detail) VALUES ({marks})",
        tuple(values[column] for column in _INSERT_JOB_COLUMNS),
    )


def select_job_by_id_or_key(
    connection: sqlite3.Connection, *, job_id: str, job_key: str,
) -> Any | None:
    """Return the row already holding this job id or job key."""
    return connection.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ? OR job_key = ?",
        (job_id, job_key),
    ).fetchone()


def insert_job_dependency(
    connection: sqlite3.Connection,
    *,
    job_id: str,
    depends_on_job_id: str,
    required_status: str,
) -> None:
    """Insert one explicit dependency edge; a duplicate raises the driver error."""
    connection.execute(
        "INSERT INTO job_dependencies (job_id, depends_on_job_id, required_status) "
        "VALUES (?,?,?)",
        (job_id, depends_on_job_id, required_status),
    )


def select_dependency_required_status(
    connection: sqlite3.Connection, *, job_id: str, depends_on_job_id: str,
) -> Any | None:
    """Return the stored required status of one dependency edge."""
    return connection.execute(
        "SELECT required_status FROM job_dependencies "
        "WHERE job_id = ? AND depends_on_job_id = ?",
        (job_id, depends_on_job_id),
    ).fetchone()


def select_materialized_dependencies(
    connection: sqlite3.Connection, job_ids: Sequence[str],
) -> Sequence[Any]:
    """Return every stored edge whose dependent job is in ``job_ids``."""
    placeholders = ",".join("?" for _ in job_ids)
    return connection.execute(
        "SELECT job_id, depends_on_job_id FROM job_dependencies "
        f"WHERE job_id IN ({placeholders})",
        tuple(job_ids),
    ).fetchall()


def select_max_attempt_no(connection: sqlite3.Connection, job_id: str) -> int:
    """Return ``MAX(attempt_no)`` for the job (NULL when it has no attempt)."""
    return connection.execute(
        "SELECT MAX(attempt_no) FROM attempts WHERE job_id=?", (job_id,)
    ).fetchone()[0]


def select_claimed_gate(connection: sqlite3.Connection) -> Any | None:
    """Return the gate row that fences one claimed execution view."""
    return connection.execute(
        "SELECT desired_state, control_generation, updated_at "
        "FROM runtime_gate WHERE singleton_id=1"
    ).fetchone()


def select_claimed_attempt_row(
    connection: sqlite3.Connection, attempt_id: str,
) -> Any | None:
    """Return the full attempt row of a claimed execution view."""
    return connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE attempt_id=?",
        (attempt_id,),
    ).fetchone()


def select_claimed_job_row(
    connection: sqlite3.Connection, job_id: str,
) -> Any | None:
    """Return the full job row of a claimed execution view."""
    return connection.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone()


def select_dependency_job_rows(
    connection: sqlite3.Connection, job_id: str,
) -> Sequence[Any]:
    """Return the parent jobs this job explicitly depends on."""
    return connection.execute(
        f"SELECT {_PARENT_JOB_COLUMNS} "
        "FROM job_dependencies dependency JOIN jobs parent "
        "ON parent.job_id=dependency.depends_on_job_id "
        "WHERE dependency.job_id=? ORDER BY parent.job_type, parent.job_id",
        (job_id,),
    ).fetchall()


def select_latest_attempt_row(
    connection: sqlite3.Connection, job_id: str,
) -> Any | None:
    """Return the job's highest attempt number row."""
    return connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE job_id=? "
        "ORDER BY attempt_no DESC, attempt_id DESC LIMIT 1",
        (job_id,),
    ).fetchone()


def select_attempts_before(
    connection: sqlite3.Connection, *, job_id: str, attempt_no: int,
) -> Sequence[Any]:
    """Return earlier attempts of the job, newest first."""
    return connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE job_id=? AND attempt_no<? "
        "ORDER BY attempt_no DESC, attempt_id DESC",
        (job_id, attempt_no),
    ).fetchall()
