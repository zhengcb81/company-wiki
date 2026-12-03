"""Own persisted jobs, dependency edges, and transactional status changes."""

from __future__ import annotations

import sqlite3

from .dag_persistence import DAGConflictError, DAGEventNotFoundError, DAGIntegrityError, DAGPutResult, write_materialized_dag
from .idempotency import PutResult, resolve_idempotency
from .models import Event, Job, JobStatus, MaterializedDAG, validate_job_transition
from .store_errors import ConcurrentUpdateError, IdempotencyConflictError, IntegrityViolationError, RecordNotFoundError
from .store_transactions import JOB_COLUMNS, job_from_row, job_row


def put_job(conn: sqlite3.Connection, value: Job) -> PutResult[Job]:
    try:
        conn.execute(
            "INSERT INTO jobs (job_id, job_key, job_type, subject_type, "
            "subject_id, input_hash, policy_version, handler_version, "
            "risk_class, status, priority, not_before, max_attempts, "
            "created_from_event_id, created_at, updated_at, "
            "last_error_code, last_error_detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                value.job_id, value.job_key, value.job_type,
                value.subject_type, value.subject_id, value.input_hash,
                value.policy_version, value.handler_version,
                value.risk_class.value, value.status.value,
                value.priority, value.not_before, value.max_attempts,
                value.created_from_event_id, value.created_at,
                value.updated_at, value.last_error_code,
                value.last_error_detail,
            ),
        )
        return PutResult(value=value, created=True)
    except sqlite3.IntegrityError as exc:
        return resolve_idempotency(
            conn, "jobs", "job_id", ("job_key",), "job_id",
            JOB_COLUMNS, job_from_row, value, exc,
        )


def get_job(conn: sqlite3.Connection, job_id: str) -> Job | None:
    row = conn.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()
    return job_from_row(row) if row else None


def get_job_by_key(conn: sqlite3.Connection, job_key: str) -> Job | None:
    row = conn.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_key = ?", (job_key,)
    ).fetchone()
    return job_from_row(row) if row else None


def list_jobs(
    conn: sqlite3.Connection, *, status: JobStatus | None = None,
    job_ids: tuple[str, ...] | None = None,
    event_ids: tuple[str, ...] | None = None,
) -> tuple[Job, ...]:
    """Select finite scopes in SQL; explicit empty scopes select nothing."""
    clauses: list[str] = []
    params: list[str] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(status.value)
    for column, scope in (("job_id", job_ids), ("created_from_event_id", event_ids)):
        if scope is not None:
            values = tuple(sorted(set(scope)))
            clauses.append(f"{column} IN ({','.join('?' for _ in values)})")
            params.extend(values)
    base = f"SELECT {JOB_COLUMNS} FROM jobs"
    if clauses:
        base += " WHERE " + " AND ".join(clauses)
    rows = conn.execute(
        base + " ORDER BY priority DESC, created_at ASC, job_id ASC", params,
    ).fetchall()
    return tuple(job_from_row(r) for r in rows)


def has_running_jobs_outside_scope(conn: sqlite3.Connection, job_ids: tuple[str, ...]) -> bool:
    """Detect a foreign active worker without loading its job payload."""
    params = [JobStatus.RUNNING.value]
    query = "SELECT 1 FROM jobs WHERE status = ?"
    values = tuple(sorted(set(job_ids)))
    if values:
        query += f" AND job_id NOT IN ({','.join('?' for _ in values)})"
        params.extend(values)
    return conn.execute(query + " LIMIT 1", params).fetchone() is not None


def add_job_dependency(
    conn: sqlite3.Connection, job_id: str, depends_on_job_id: str, required_status: JobStatus,
) -> bool:
    try:
        conn.execute(
            "INSERT INTO job_dependencies (job_id, depends_on_job_id, "
            "required_status) VALUES (?,?,?)",
            (job_id, depends_on_job_id, required_status.value),
        )
        return True
    except sqlite3.IntegrityError as original_error:
        row = conn.execute(
            "SELECT required_status FROM job_dependencies "
            "WHERE job_id = ? AND depends_on_job_id = ?",
            (job_id, depends_on_job_id),
        ).fetchone()
        if row is not None and row["required_status"] == required_status.value:
            return False
        raise IntegrityViolationError(
            f"dependency ({job_id}, {depends_on_job_id}) exists with "
            f"different required_status"
        ) from original_error


def list_job_dependencies(conn: sqlite3.Connection, job_id: str) -> tuple[tuple[str, str], ...]:
    rows = conn.execute(
        "SELECT job_id, depends_on_job_id FROM job_dependencies "
        "WHERE job_id = ? ORDER BY depends_on_job_id",
        (job_id,),
    ).fetchall()
    return tuple((r["job_id"], r["depends_on_job_id"]) for r in rows)


def materialize_dag(conn: sqlite3.Connection, event: Event, dag: MaterializedDAG) -> DAGPutResult:
    try:
        return write_materialized_dag(conn, event, dag)
    except DAGConflictError as exc:
        raise IdempotencyConflictError(str(exc)) from exc
    except DAGEventNotFoundError as exc:
        raise RecordNotFoundError(str(exc)) from exc
    except DAGIntegrityError as exc:
        raise IntegrityViolationError(str(exc)) from exc


def transition_loaded_job(
    connection: sqlite3.Connection,
    job: Job,
    *,
    target: JobStatus,
    updated_at: str,
    not_before: str | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
) -> Job:
    validate_job_transition(job.status, target)
    if updated_at < job.updated_at:
        raise IntegrityViolationError("job updated_at must not move backwards")
    due = job.not_before if not_before is None else not_before
    changed = connection.execute(
        "UPDATE jobs SET status = ?, updated_at = ?, not_before = ?, "
        "last_error_code = ?, last_error_detail = ? "
        "WHERE job_id = ? AND status = ?",
        (
            target.value,
            updated_at,
            due,
            error_code,
            error_detail,
            job.job_id,
            job.status.value,
        ),
    )
    if changed.rowcount != 1:
        raise ConcurrentUpdateError(f"job {job.job_id} changed during transaction")
    return job_from_row(job_row(connection, job.job_id))


def compare_and_set_status(
    conn: sqlite3.Connection, job_id: str, *, expected: JobStatus, target: JobStatus,
    updated_at: str, error_code: str | None, error_detail: str | None,
) -> Job:
    row = conn.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()
    if row is None:
        raise RecordNotFoundError(f"job {job_id} not found")
    current = job_from_row(row)
    if current.status is not expected:
        raise ConcurrentUpdateError(
            f"expected status {expected.value} but actual is {current.status.value}"
        )
    if updated_at < current.updated_at:
        raise IntegrityViolationError(
            f"updated_at {updated_at} is before current {current.updated_at}"
        )
    result = conn.execute(
        "UPDATE jobs SET status = ?, updated_at = ?, last_error_code = ?, "
        "last_error_detail = ? WHERE job_id = ? AND status = ?",
        (target.value, updated_at, error_code, error_detail,
         job_id, expected.value),
    )
    if result.rowcount != 1:
        raise ConcurrentUpdateError(
            f"CAS update failed: expected 1 row, got {result.rowcount}"
        )
    return job_from_row(
        conn.execute(
            f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
    )


def _terminal_dependencies(
    connection: sqlite3.Connection, allowed_job_ids: tuple[str, ...] | None,
) -> sqlite3.Cursor:
    scope_sql = ""
    parameters: tuple[object, ...] = (
        JobStatus.PLANNED.value, JobStatus.DEAD_LETTER.value,
        JobStatus.CANCELLED.value, JobStatus.BLOCKED_HUMAN.value,
    )
    if allowed_job_ids is not None:
        scope_sql = "AND child.job_id IN (" + ",".join("?" for _ in allowed_job_ids) + ") "
        parameters += allowed_job_ids
    return connection.execute(
        "SELECT child.job_id AS child_id, parent.job_id AS parent_id, "
        "parent.status AS parent_status FROM jobs child "
        "JOIN job_dependencies d ON d.job_id = child.job_id "
        "JOIN jobs parent ON parent.job_id = d.depends_on_job_id "
        "WHERE child.status = ? AND parent.status IN (?, ?, ?) "
        f"{scope_sql}"
        "ORDER BY child.job_id, parent.job_id",
        parameters,
    )


def fail_terminal_dependencies(
    connection: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None = None,
) -> None:
    failures: dict[str, list[str]] = {}
    for row in _terminal_dependencies(connection, allowed_job_ids):
        failures.setdefault(row["child_id"], []).append(
            f"{row['parent_id']}={row['parent_status']}"
        )
    for child_id, details in failures.items():
        child = job_from_row(job_row(connection, child_id))
        transition_loaded_job(
            connection,
            child,
            target=JobStatus.DEAD_LETTER,
            updated_at=now,
            error_code="DEPENDENCY_TERMINAL",
            error_detail="terminal dependencies: " + ", ".join(details),
        )


def _promotable_jobs(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> sqlite3.Cursor:
    scope_sql = ""
    parameters: tuple[object, ...] = (JobStatus.PLANNED.value, JobStatus.RETRY_WAIT.value, now)
    if allowed_job_ids is not None:
        scope_sql = "AND j.job_id IN (" + ",".join("?" for _ in allowed_job_ids) + ") "
        parameters += allowed_job_ids
    return conn.execute(
        f"SELECT {JOB_COLUMNS.replace('job_id', 'j.job_id', 1)} FROM jobs j "
        "WHERE j.status IN (?, ?) AND j.not_before <= ? "
        f"{scope_sql}"
        "AND NOT EXISTS (SELECT 1 FROM job_dependencies d JOIN jobs parent "
        "ON parent.job_id = d.depends_on_job_id "
        "WHERE d.job_id = j.job_id AND (parent.status != d.required_status "
        "OR NOT EXISTS (SELECT 1 FROM attempts a WHERE a.job_id = parent.job_id "
        "AND a.outcome = 'succeeded' AND a.result_json IS NOT NULL))) "
        "ORDER BY j.priority DESC, j.created_at, j.job_id",
        parameters,
    )


def has_pending_transitions(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> bool:
    return (_terminal_dependencies(conn, allowed_job_ids).fetchone() is not None
            or _promotable_jobs(conn, now=now, allowed_job_ids=allowed_job_ids).fetchone() is not None)


def promote_ready_jobs(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> tuple[str, ...]:
    fail_terminal_dependencies(conn, now=now, allowed_job_ids=allowed_job_ids)
    rows = _promotable_jobs(conn, now=now, allowed_job_ids=allowed_job_ids).fetchall()
    promoted: list[str] = []
    for row in rows:
        job = job_from_row(row)
        transition_loaded_job(
            conn, job, target=JobStatus.READY, updated_at=now
        )
        promoted.append(job.job_id)
    return tuple(promoted)
