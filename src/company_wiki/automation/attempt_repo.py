"""Own attempt records, leases, completion and work failure publication."""

from __future__ import annotations

import sqlite3
from typing import Protocol

from company_wiki.runtime_feedback_values import freeze_worker_failure

from . import job_repo
from .effect_repo import insert_effect, insert_outbox
from .idempotency import PutResult, resolve_idempotency
from .models import Attempt, ClaimedWork, EffectStatus, HandlerOutcome, HandlerResult, Job, JobStatus, ReapedAttempt, canonical_json
from .store_errors import IntegrityViolationError, LeaseLostError, RuntimeGateClosedError
from .store_transactions import (
    ATTEMPT_COLUMNS, JOB_COLUMNS, attempt_from_row, attempt_row, enabled_gate, job_from_row, job_row,
    latest_attempt_no, require_active_attempt, runtime_gate_from_row,
)


_QUALIFIED_ATTEMPT_COLUMNS = ", ".join(f"a.{column.strip()}" for column in ATTEMPT_COLUMNS.split(","))


_WORKER_FEEDBACK_CHANNEL = "worker-feedback"
_WORKER_FEEDBACK_PREFIX = _WORKER_FEEDBACK_CHANNEL + ":"


class AttemptLifecycleListener(Protocol):
    """Persistence callbacks run inside the transaction that owns the result."""

    def before_finish(
        self, connection: sqlite3.Connection, *, attempt: Attempt, job: Job,
        result: HandlerResult, finished_at: str,
    ) -> None: ...

    def after_finish(
        self, connection: sqlite3.Connection, *, attempt: Attempt, job: Job,
        result: HandlerResult, finished_at: str,
    ) -> None: ...


def _finish_target(result: HandlerResult, *, has_effects: bool) -> JobStatus:
    if result.outcome is HandlerOutcome.SUCCEEDED:
        return JobStatus.VERIFYING if has_effects else JobStatus.SUCCEEDED
    if result.outcome is HandlerOutcome.RETRYABLE:
        return JobStatus.RETRY_WAIT
    return JobStatus.DEAD_LETTER


def _validate_result_effects(result: HandlerResult, job_id: str) -> None:
    if result.effects and result.outcome is not HandlerOutcome.SUCCEEDED:
        raise IntegrityViolationError(
            "non-succeeded handler result must not publish effects"
        )
    for effect in result.effects:
        if effect.job_id != job_id:
            raise IntegrityViolationError(
                f"effect {effect.effect_id} belongs to another job"
            )
        if effect.status not in {EffectStatus.PLANNED, EffectStatus.PENDING}:
            raise IntegrityViolationError(
                f"effect {effect.effect_id} is already {effect.status.value}"
            )


def _queue_worker_feedback(
    connection: sqlite3.Connection, attempt: Attempt, payload: str, *, finished_at: str,
) -> None:
    notification_id = _WORKER_FEEDBACK_PREFIX + attempt.attempt_id
    connection.execute(
        "INSERT INTO notifications (notification_id, notification_key, job_id, channel, "
        "severity, payload_json, status, created_at) VALUES (?, ?, ?, ?, 'warning', ?, 'pending', ?)",
        (notification_id, notification_id, attempt.job_id, _WORKER_FEEDBACK_CHANNEL, payload, finished_at),
    )


def _update_finished_attempt(
    connection: sqlite3.Connection,
    attempt: Attempt,
    *,
    finished_at: str,
    result: HandlerResult,
) -> None:
    error_code = result.error.code if result.error is not None else None
    error_detail = result.error.detail if result.error is not None else None
    changed = connection.execute(
        "UPDATE attempts SET finished_at = ?, outcome = ?, result_json = ?, "
        "error_code = ?, error_detail = ? WHERE attempt_id = ? "
        "AND lease_token = ? AND finished_at IS NULL",
        (
            finished_at,
            result.outcome.value,
            canonical_json(result.to_dict()),
            error_code,
            error_detail,
            attempt.attempt_id,
            attempt.lease_token,
        ),
    )
    if changed.rowcount != 1:
        raise LeaseLostError("attempt changed during completion")


def _transition_finished_job(
    connection: sqlite3.Connection,
    job: Job,
    *,
    target: JobStatus,
    finished_at: str,
    retry_not_before: str | None,
    result: HandlerResult,
) -> None:
    if target is JobStatus.RETRY_WAIT and retry_not_before is None:
        raise IntegrityViolationError("retryable result requires retry_not_before")
    error_code = result.error.code if result.error is not None else None
    error_detail = result.error.detail if result.error is not None else None
    if target is JobStatus.SUCCEEDED:
        verifying = job_repo.transition_loaded_job(
            connection, job, target=JobStatus.VERIFYING, updated_at=finished_at
        )
        job_repo.transition_loaded_job(
            connection,
            verifying,
            target=JobStatus.SUCCEEDED,
            updated_at=finished_at,
        )
        return
    job_repo.transition_loaded_job(
        connection,
        job,
        target=target,
        updated_at=finished_at,
        not_before=retry_not_before if target is JobStatus.RETRY_WAIT else None,
        error_code=error_code,
        error_detail=error_detail,
    )


def put_attempt(conn: sqlite3.Connection, value: Attempt) -> PutResult[Attempt]:
    try:
        conn.execute(
            "INSERT INTO attempts (attempt_id, job_id, attempt_no, "
            "worker_id, lease_token, lease_until, started_at, "
            "heartbeat_at, finished_at, outcome, result_json, "
            "error_code, error_detail, runtime_generation) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                value.attempt_id, value.job_id, value.attempt_no,
                value.worker_id, value.lease_token, value.lease_until,
                value.started_at, value.heartbeat_at, value.finished_at,
                value.outcome.value if value.outcome is not None else None,
                value.result_json, value.error_code, value.error_detail,
                value.runtime_generation,
            ),
        )
        return PutResult(value=value, created=True)
    except sqlite3.IntegrityError as exc:
        return resolve_idempotency(
            conn, "attempts", "attempt_id",
            ("job_id", "attempt_no"), "attempt_id",
            ATTEMPT_COLUMNS, attempt_from_row, value, exc,
        )


def get_attempt(conn: sqlite3.Connection, attempt_id: str) -> Attempt | None:
    row = conn.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE attempt_id = ?",
        (attempt_id,),
    ).fetchone()
    return attempt_from_row(row) if row else None


def list_attempts(conn: sqlite3.Connection, job_id: str) -> tuple[Attempt, ...]:
    rows = conn.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE job_id = ? "
        "ORDER BY attempt_no, attempt_id",
        (job_id,),
    ).fetchall()
    return tuple(attempt_from_row(r) for r in rows)


def next_claimable_job(
    conn: sqlite3.Connection, *, now: str, expected_generation: int,
    allowed_job_types: tuple[str, ...] | None, allowed_job_ids: tuple[str, ...] | None,
) -> tuple[int, sqlite3.Row] | None:
    gate = enabled_gate(conn, expected_generation)
    type_sql = ""
    params: list[object] = [JobStatus.READY.value, now]
    if allowed_job_types is not None:
        placeholders = ",".join("?" for _ in allowed_job_types)
        type_sql = f" AND j.job_type IN ({placeholders})"
        params.extend(allowed_job_types)
    if allowed_job_ids is not None:
        placeholders = ",".join("?" for _ in allowed_job_ids)
        type_sql += f" AND j.job_id IN ({placeholders})"
        params.extend(allowed_job_ids)
    row = conn.execute(
        f"SELECT {JOB_COLUMNS.replace('job_id', 'j.job_id', 1)} FROM jobs j "
        "WHERE j.status = ? AND j.not_before <= ?"
        f"{type_sql} "
        "AND NOT EXISTS ("
        "SELECT 1 FROM job_dependencies d JOIN jobs parent "
        "ON parent.job_id = d.depends_on_job_id "
        "WHERE d.job_id = j.job_id AND (parent.status != d.required_status "
        "OR NOT EXISTS (SELECT 1 FROM attempts a "
        "WHERE a.job_id = parent.job_id AND a.outcome = 'succeeded' "
        "AND a.result_json IS NOT NULL))) "
        "ORDER BY j.priority DESC, j.created_at, j.job_id LIMIT 1",
        tuple(params),
    ).fetchone()
    return (gate.control_generation, row) if row is not None else None


def claim_next_ready(
    conn: sqlite3.Connection, *, worker_id: str, attempt_id: str, lease_token: str,
    now: str, lease_until: str, expected_generation: int,
    allowed_job_types: tuple[str, ...] | None, allowed_job_ids: tuple[str, ...] | None,
) -> ClaimedWork | None:
    candidate = next_claimable_job(
        conn, now=now, expected_generation=expected_generation,
        allowed_job_types=allowed_job_types, allowed_job_ids=allowed_job_ids,
    )
    if candidate is None:
        return None
    generation, row = candidate
    job = job_from_row(row)
    next_attempt = latest_attempt_no(conn, job.job_id) + 1
    attempt = Attempt(
        attempt_id=attempt_id,
        job_id=job.job_id,
        attempt_no=next_attempt,
        worker_id=worker_id,
        lease_token=lease_token,
        lease_until=lease_until,
        started_at=now,
        heartbeat_at=now,
        finished_at=None,
        outcome=None,
        result_json=None,
        error_code=None,
        error_detail=None,
        runtime_generation=generation,
    )
    leased = job_repo.transition_loaded_job(
        conn, job, target=JobStatus.LEASED, updated_at=now
    )
    try:
        conn.execute(
            "INSERT INTO attempts (attempt_id, job_id, attempt_no, "
            "worker_id, lease_token, lease_until, started_at, heartbeat_at, "
            "finished_at, outcome, result_json, error_code, error_detail, "
            "runtime_generation) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                attempt.attempt_id,
                attempt.job_id,
                attempt.attempt_no,
                attempt.worker_id,
                attempt.lease_token,
                attempt.lease_until,
                attempt.started_at,
                attempt.heartbeat_at,
                None,
                None,
                None,
                None,
                None,
                attempt.runtime_generation,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise IntegrityViolationError(f"attempt claim conflict: {exc}") from exc
    running = job_repo.transition_loaded_job(
        conn, leased, target=JobStatus.RUNNING, updated_at=now
    )
    return ClaimedWork(job=running, attempt=attempt)


def heartbeat_attempt(
    conn: sqlite3.Connection, *, attempt_id: str, lease_token: str,
    runtime_generation: int, now: str, lease_until: str,
) -> Attempt:
    attempt, _job = require_active_attempt(
        conn,
        attempt_id=attempt_id,
        lease_token=lease_token,
        runtime_generation=runtime_generation,
        now=now,
    )
    if lease_until < now or lease_until < attempt.lease_until:
        raise IntegrityViolationError("heartbeat must extend the active lease")
    changed = conn.execute(
        "UPDATE attempts SET heartbeat_at = ?, lease_until = ? "
        "WHERE attempt_id = ? AND lease_token = ? AND finished_at IS NULL",
        (now, lease_until, attempt_id, lease_token),
    )
    if changed.rowcount != 1:
        raise LeaseLostError("attempt changed during heartbeat")
    return attempt_from_row(attempt_row(conn, attempt_id))


def finish_attempt(
    conn: sqlite3.Connection, *, listener: AttemptLifecycleListener, attempt_id: str,
    lease_token: str, runtime_generation: int, finished_at: str, result: HandlerResult,
    retry_not_before: str | None, outbox_not_before: str | None,
    failure_observation: str | None,
) -> Attempt:
    attempt, job = require_active_attempt(
        conn,
        attempt_id=attempt_id,
        lease_token=lease_token,
        runtime_generation=runtime_generation,
        now=finished_at,
    )
    _validate_result_effects(result, job.job_id)
    listener.before_finish(
        conn, attempt=attempt, job=job, result=result, finished_at=finished_at,
    )
    target = _finish_target(result, has_effects=bool(result.effects))
    _update_finished_attempt(
        conn, attempt, finished_at=finished_at, result=result
    )
    _transition_finished_job(
        conn,
        job,
        target=target,
        finished_at=finished_at,
        retry_not_before=retry_not_before,
        result=result,
    )
    if failure_observation is not None and target in {JobStatus.RETRY_WAIT, JobStatus.DEAD_LETTER}:
        _queue_worker_feedback(conn, attempt, failure_observation, finished_at=finished_at)
    listener.after_finish(
        conn, attempt=attempt, job=job, result=result, finished_at=finished_at,
    )
    publication_due = outbox_not_before or finished_at
    for effect in result.effects:
        insert_effect(conn, effect)
        insert_outbox(conn, effect, not_before=publication_due)
    return attempt_from_row(attempt_row(conn, attempt_id))


def _expired_attempts(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> tuple[int, sqlite3.Cursor]:
    gate_row = conn.execute(
        "SELECT desired_state,control_generation,updated_at FROM runtime_gate WHERE singleton_id=1"
    ).fetchone()
    if gate_row is None:
        raise RuntimeGateClosedError("runtime gate row is missing")
    generation = runtime_gate_from_row(gate_row).control_generation
    scope_sql = ""
    parameters: tuple[object, ...] = (now, generation, JobStatus.RUNNING.value)
    if allowed_job_ids is not None:
        scope_sql = "AND j.job_id IN (" + ",".join("?" for _ in allowed_job_ids) + ") "
        parameters += allowed_job_ids
    rows = conn.execute(
        f"SELECT {_QUALIFIED_ATTEMPT_COLUMNS} "
        "FROM attempts a JOIN jobs j ON j.job_id = a.job_id "
        "WHERE a.finished_at IS NULL AND (a.lease_until < ? OR a.runtime_generation != ?) "
        "AND j.status = ? AND a.attempt_no = (SELECT MAX(a2.attempt_no) "
        "FROM attempts a2 WHERE a2.job_id = a.job_id) "
        f"{scope_sql}"
        "ORDER BY a.job_id",
        parameters,
    )
    return generation, rows


def has_expired_attempts(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> bool:
    _, rows = _expired_attempts(conn, now=now, allowed_job_ids=allowed_job_ids)
    return rows.fetchone() is not None


def reap_expired_attempt_outcomes(
    conn: sqlite3.Connection, *, now: str, allowed_job_ids: tuple[str, ...] | None,
) -> tuple[ReapedAttempt, ...]:
    generation, rows = _expired_attempts(conn, now=now, allowed_job_ids=allowed_job_ids)
    reaped: list[ReapedAttempt] = []
    for row in rows.fetchall():
        attempt = attempt_from_row(row)
        job = job_from_row(job_row(conn, attempt.job_id))
        if now < attempt.started_at:
            raise IntegrityViolationError("attempt reaping time precedes its start")
        obsolete = attempt.runtime_generation != generation
        error_code = "RUNTIME_GENERATION_CHANGED" if obsolete else "LEASE_EXPIRED"
        error_detail = "worker runtime generation changed" if obsolete else "worker lease expired"
        exhausted = attempt.attempt_no >= job.max_attempts
        outcome = (
            HandlerOutcome.TERMINAL_FAILURE
            if exhausted
            else HandlerOutcome.RETRYABLE
        )
        conn.execute(
            "UPDATE attempts SET finished_at = ?, outcome = ?, "
            "error_code = ?, error_detail = ? "
            "WHERE attempt_id = ? AND finished_at IS NULL",
            (now, outcome.value, error_code, error_detail, attempt.attempt_id),
        )
        target = JobStatus.DEAD_LETTER if exhausted else JobStatus.RETRY_WAIT
        job_repo.transition_loaded_job(
            conn,
            job,
            target=target,
            updated_at=now,
            not_before=None if exhausted else now,
            error_code=error_code,
            error_detail=error_detail,
        )
        payload = freeze_worker_failure(attempt.job_id, attempt.attempt_id, target.value, error_code)
        _queue_worker_feedback(conn, attempt, payload, finished_at=now)
        reaped.append(ReapedAttempt(attempt.job_id, attempt.attempt_id, target, error_code))
    return tuple(reaped)


def pending_worker_feedback(
    conn: sqlite3.Connection, *, allowed_job_ids: tuple[str, ...] | None = None,
) -> tuple[tuple[str, str, str], ...]:
    """Return original job/attempt/payload values without opening business work."""
    parameters: tuple[object, ...] = (
        len(_WORKER_FEEDBACK_PREFIX) + 1, _WORKER_FEEDBACK_CHANNEL, _WORKER_FEEDBACK_PREFIX,
    )
    scope = ""
    if allowed_job_ids is not None:
        scope = " AND f.job_id IN (" + ",".join("?" for _ in allowed_job_ids) + ")"
        parameters += allowed_job_ids
    rows = conn.execute(
        "SELECT f.job_id, a.attempt_id, f.payload_json FROM notifications f "
        "JOIN attempts a ON a.attempt_id = substr(f.notification_id, ?) AND a.job_id = f.job_id "
        "WHERE f.channel = ? AND f.status = 'pending' AND f.notification_id = (? || a.attempt_id) " + scope
        + " ORDER BY a.finished_at, a.job_id, a.attempt_id",
        parameters,
    ).fetchall()
    return tuple((row[0], row[1], row[2]) for row in rows)


def ack_worker_feedback(conn: sqlite3.Connection, job_id: str, attempt_id: str, payload: str) -> bool:
    return conn.execute(
        "DELETE FROM notifications WHERE notification_id = ? AND job_id = ? AND channel = ? "
        "AND status = 'pending' AND payload_json = ?",
        (_WORKER_FEEDBACK_PREFIX + attempt_id, job_id, _WORKER_FEEDBACK_CHANNEL, payload),
    ).rowcount == 1
