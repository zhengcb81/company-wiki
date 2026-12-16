"""Durable effect and outbox records inside the AUTO persistence layer."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3

from . import job_repo
from .idempotency import PutResult, resolve_idempotency
from .models import Effect, EffectStatus, Job, JobStatus, OutboxLease, canonical_json
from .store_errors import ConcurrentUpdateError, IdempotencyConflictError, IntegrityViolationError, LeaseLostError, RecordNotFoundError
from .store_transactions import enabled_gate, job_from_row, job_row


EFFECT_COLUMNS = (
    "effect_id, effect_key, job_id, effect_type, target, before_hash, "
    "intended_after_hash, actual_after_hash, status, created_at, verified_at"
)
OUTBOX_COLUMNS = (
    "outbox_id, effect_id, payload_json, status, attempt_count, "
    "not_before, lease_token, lease_until, last_error"
)


def effect_from_row(row: sqlite3.Row) -> Effect:
    return Effect.from_dict(dict(row))


def insert_effect(connection: sqlite3.Connection, effect: Effect) -> None:
    try:
        connection.execute(
            "INSERT INTO effects (effect_id, effect_key, job_id, effect_type, "
            "target, before_hash, intended_after_hash, actual_after_hash, "
            "status, created_at, verified_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                effect.effect_id,
                effect.effect_key,
                effect.job_id,
                effect.effect_type,
                effect.target,
                effect.before_hash,
                effect.intended_after_hash,
                effect.actual_after_hash,
                effect.status.value,
                effect.created_at,
                effect.verified_at,
            ),
        )
    except sqlite3.IntegrityError as exc:
        by_id = connection.execute(
            f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_id = ?",
            (effect.effect_id,),
        ).fetchone()
        by_key = connection.execute(
            f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_key = ?",
            (effect.effect_key,),
        ).fetchone()
        existing_row = by_id or by_key
        if existing_row is not None and effect_from_row(existing_row) == effect:
            return
        raise IdempotencyConflictError(
            f"effect identity conflict for {effect.effect_id}"
        ) from exc


def insert_outbox(
    connection: sqlite3.Connection,
    effect: Effect,
    *,
    not_before: str,
) -> None:
    outbox_id = f"outbox-{effect.effect_id}"
    payload = canonical_json(effect.to_dict())
    try:
        connection.execute(
            "INSERT INTO outbox (outbox_id, effect_id, payload_json, status, "
            "attempt_count, not_before) VALUES (?,?,?,?,0,?)",
            (outbox_id, effect.effect_id, payload, "pending", not_before),
        )
    except sqlite3.IntegrityError as exc:
        row = connection.execute(
            "SELECT outbox_id, effect_id, payload_json, status, attempt_count, "
            "not_before, lease_token, lease_until, last_error "
            "FROM outbox WHERE outbox_id = ? OR effect_id = ?",
            (outbox_id, effect.effect_id),
        ).fetchone()
        if row is not None and dict(row) == {
            "outbox_id": outbox_id,
            "effect_id": effect.effect_id,
            "payload_json": payload,
            "status": "pending",
            "attempt_count": 0,
            "not_before": not_before,
            "lease_token": None,
            "lease_until": None,
            "last_error": None,
        }:
            return
        raise IdempotencyConflictError(
            f"outbox identity conflict for {outbox_id}"
        ) from exc


def outbox_row(connection: sqlite3.Connection, outbox_id: str) -> sqlite3.Row:
    row = connection.execute(
        f"SELECT {OUTBOX_COLUMNS} FROM outbox WHERE outbox_id = ?", (outbox_id,)
    ).fetchone()
    if row is None:
        raise RecordNotFoundError(f"outbox {outbox_id} not found")
    return row


def require_outbox_lease(
    connection: sqlite3.Connection,
    *,
    outbox_id: str,
    lease_token: str,
    runtime_generation: int,
    now: str,
) -> sqlite3.Row:
    enabled_gate(connection, runtime_generation)
    row = outbox_row(connection, outbox_id)
    if row["status"] != "leased" or row["lease_token"] != lease_token:
        raise LeaseLostError("outbox lease token or state does not match")
    if row["lease_until"] is None or row["lease_until"] < now:
        raise LeaseLostError("outbox lease has expired")
    return row


@dataclass(frozen=True)
class EffectDelivery:
    effect_id: str
    job_id: str
    effect_type: str
    effect_status: str
    outbox_status: str | None


QUALIFIED_OUTBOX_COLUMNS = ", ".join(
    f"o.{column.strip()}" for column in OUTBOX_COLUMNS.split(",")
)


def put_effect(conn: sqlite3.Connection, value: Effect) -> PutResult[Effect]:
    try:
        conn.execute(
            "INSERT INTO effects (effect_id, effect_key, job_id, "
            "effect_type, target, before_hash, intended_after_hash, "
            "actual_after_hash, status, created_at, verified_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                value.effect_id, value.effect_key, value.job_id,
                value.effect_type, value.target, value.before_hash,
                value.intended_after_hash, value.actual_after_hash,
                value.status.value, value.created_at, value.verified_at,
            ),
        )
        return PutResult(value=value, created=True)
    except sqlite3.IntegrityError as exc:
        return resolve_idempotency(
            conn, "effects", "effect_id", ("effect_key",), "effect_id",
            EFFECT_COLUMNS, effect_from_row, value, exc,
        )


def get_effect(conn: sqlite3.Connection, effect_id: str) -> Effect | None:
    row = conn.execute(
        f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_id = ?",
        (effect_id,),
    ).fetchone()
    return effect_from_row(row) if row else None


def get_effect_by_key(conn: sqlite3.Connection, effect_key: str) -> Effect | None:
    row = conn.execute(
        f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_key = ?",
        (effect_key,),
    ).fetchone()
    return effect_from_row(row) if row else None


def list_effects(conn: sqlite3.Connection, job_id: str) -> tuple[Effect, ...]:
    rows = conn.execute(
        f"SELECT {EFFECT_COLUMNS} FROM effects WHERE job_id = ? "
        "ORDER BY created_at, effect_id",
        (job_id,),
    ).fetchall()
    return tuple(effect_from_row(r) for r in rows)


def effect_ids_for_jobs(
    conn: sqlite3.Connection, scope: tuple[str, ...], *, effect_type: str,
) -> tuple[str, ...]:
    placeholders = ",".join("?" for _ in scope)
    rows = conn.execute(
        "SELECT effect_id FROM effects WHERE effect_type=? "
        f"AND job_id IN ({placeholders}) ORDER BY created_at, effect_id",
        (effect_type,) + scope,
    ).fetchall()
    return tuple(row["effect_id"] for row in rows)


def effect_deliveries_for_jobs(conn: sqlite3.Connection, job_ids: tuple[str, ...]) -> tuple[EffectDelivery, ...]:
    rows = conn.execute(
        "SELECT e.effect_id, e.job_id, e.effect_type, e.status, o.status "
        "FROM effects e LEFT JOIN outbox o ON o.effect_id=e.effect_id "
        "WHERE e.job_id IN (SELECT value FROM json_each(?))",
        (json.dumps(job_ids),),
    ).fetchall()
    return tuple(EffectDelivery(*row) for row in rows)


def put_outbox_entry(
    conn: sqlite3.Connection, outbox_id: str, effect_id: str, payload_json: str,
    status: str, not_before: str,
) -> None:
    conn.execute(
        "INSERT INTO outbox (outbox_id, effect_id, payload_json, "
        "status, attempt_count, not_before) VALUES (?,?,?,?,0,?)",
        (outbox_id, effect_id, payload_json, status, not_before),
    )


def get_outbox_entry(conn: sqlite3.Connection, outbox_id: str) -> dict | None:
    row = conn.execute(
        f"SELECT {OUTBOX_COLUMNS} FROM outbox WHERE outbox_id = ?",
        (outbox_id,),
    ).fetchone()
    return dict(row) if row else None


def list_outbox_entries(
    conn: sqlite3.Connection, *, status: str | None, limit: int, scope: tuple[str, ...] | None,
) -> tuple[dict, ...]:
    if scope is not None:
        clause = f"e.job_id IN ({','.join('?' for _ in scope)})"
        params: tuple[object, ...] = scope
        if status is not None:
            clause += " AND o.status = ?"
            params += (status,)
        rows = conn.execute(
            f"SELECT {QUALIFIED_OUTBOX_COLUMNS} FROM outbox o "
            "JOIN effects e ON e.effect_id = o.effect_id "
            f"WHERE {clause} ORDER BY o.not_before LIMIT ?",
            params + (limit,),
        ).fetchall()
    elif status is not None:
        rows = conn.execute(
            f"SELECT {OUTBOX_COLUMNS} FROM outbox WHERE status = ? "
            "ORDER BY not_before LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            f"SELECT {OUTBOX_COLUMNS} FROM outbox "
            "ORDER BY not_before LIMIT ?",
            (limit,),
        ).fetchall()
    return tuple(dict(r) for r in rows)


def _claimable_outbox_query(
    *,
    now: str,
    allowed_effect_types: tuple[str, ...] | None,
    allowed_job_ids: tuple[str, ...] | None,
    select_clause: str,
    order_clause: str,
) -> tuple[str, tuple[object, ...]]:
    statement = (
        f"SELECT {select_clause} FROM outbox o "
        "JOIN effects e ON e.effect_id = o.effect_id "
        "JOIN jobs j ON j.job_id = e.job_id "
        "WHERE ((o.status = 'pending' AND o.not_before <= ?) "
        "OR (o.status = 'leased' AND o.lease_until <= ?)) "
        "AND e.status IN ('planned', 'pending') AND j.status = 'verifying' "
    )
    parameters: tuple[object, ...] = (now, now)
    if allowed_effect_types is not None:
        placeholders = ",".join("?" for _ in allowed_effect_types)
        statement += f"AND e.effect_type IN ({placeholders}) "
        parameters += allowed_effect_types
    if allowed_job_ids is not None:
        placeholders = ",".join("?" for _ in allowed_job_ids)
        statement += f"AND j.job_id IN ({placeholders}) "
        parameters += allowed_job_ids
    statement += order_clause
    return statement, parameters


def has_claimable_outbox(
    conn: sqlite3.Connection,
    *,
    now: str,
    expected_generation: int,
    allowed_effect_types: tuple[str, ...] | None,
    allowed_job_ids: tuple[str, ...] | None,
) -> bool:
    enabled_gate(conn, expected_generation)
    statement, parameters = _claimable_outbox_query(
        now=now,
        allowed_effect_types=allowed_effect_types,
        allowed_job_ids=allowed_job_ids,
        select_clause="1",
        order_clause="LIMIT 1",
    )
    return conn.execute(statement, parameters).fetchone() is not None


def claim_next_outbox(
    conn: sqlite3.Connection, *, worker_id: str, lease_token: str, now: str, lease_until: str,
    expected_generation: int, allowed_effect_types: tuple[str, ...] | None,
    allowed_job_ids: tuple[str, ...] | None,
) -> OutboxLease | None:
    gate = enabled_gate(conn, expected_generation)
    statement, parameters = _claimable_outbox_query(
        now=now,
        allowed_effect_types=allowed_effect_types,
        allowed_job_ids=allowed_job_ids,
        select_clause=QUALIFIED_OUTBOX_COLUMNS,
        order_clause=(
            "ORDER BY CASE WHEN o.status = 'leased' THEN o.lease_until "
            "ELSE o.not_before END, o.outbox_id LIMIT 1"
        ),
    )
    row = conn.execute(statement, parameters).fetchone()
    if row is None:
        return None
    changed = conn.execute(
        "UPDATE outbox SET status = 'leased', lease_token = ?, "
        "lease_until = ? WHERE outbox_id = ? AND "
        "(status = 'pending' OR "
        "(status = 'leased' AND lease_until <= ?))",
        (lease_token, lease_until, row["outbox_id"], now),
    )
    if changed.rowcount != 1:
        raise ConcurrentUpdateError("outbox entry changed during claim")
    return OutboxLease(
        outbox_id=row["outbox_id"],
        effect_id=row["effect_id"],
        payload_json=row["payload_json"],
        attempt_count=row["attempt_count"],
        lease_token=lease_token,
        lease_until=lease_until,
        runtime_generation=gate.control_generation,
    )


def ack_outbox(
    conn: sqlite3.Connection, *, outbox_id: str, lease_token: str, runtime_generation: int,
    verified_at: str, actual_after_hash: str,
) -> Job:
    row = require_outbox_lease(
        conn,
        outbox_id=outbox_id,
        lease_token=lease_token,
        runtime_generation=runtime_generation,
        now=verified_at,
    )
    effect_row = conn.execute(
        f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_id = ?",
        (row["effect_id"],),
    ).fetchone()
    if effect_row is None:
        raise IntegrityViolationError("outbox effect is missing")
    effect = effect_from_row(effect_row)
    if effect.status not in {EffectStatus.PLANNED, EffectStatus.PENDING}:
        raise LeaseLostError(f"effect is already {effect.status.value}")
    if (
        effect.intended_after_hash is not None
        and effect.intended_after_hash != actual_after_hash
    ):
        raise IntegrityViolationError(
            "actual_after_hash does not match intended_after_hash"
        )
    job = job_from_row(job_row(conn, effect.job_id))
    if job.status is not JobStatus.VERIFYING:
        raise LeaseLostError(f"job is {job.status.value}, not verifying")
    conn.execute(
        "UPDATE effects SET actual_after_hash = ?, status = ?, "
        "verified_at = ? WHERE effect_id = ?",
        (
            actual_after_hash,
            EffectStatus.VERIFIED.value,
            verified_at,
            effect.effect_id,
        ),
    )
    conn.execute(
        "UPDATE outbox SET status = 'delivered', lease_token = NULL, "
        "lease_until = NULL, last_error = NULL WHERE outbox_id = ?",
        (outbox_id,),
    )
    remaining = conn.execute(
        "SELECT COUNT(*) FROM outbox o JOIN effects e "
        "ON e.effect_id = o.effect_id WHERE e.job_id = ? "
        "AND o.status != 'delivered'",
        (job.job_id,),
    ).fetchone()[0]
    if remaining:
        return job_from_row(job_row(conn, job.job_id))
    return job_repo.transition_loaded_job(
        conn,
        job,
        target=JobStatus.SUCCEEDED,
        updated_at=verified_at,
    )


def retry_outbox(
    conn: sqlite3.Connection, *, outbox_id: str, lease_token: str, runtime_generation: int,
    now: str, not_before: str, error: str, max_attempts: int,
) -> dict:
    row = require_outbox_lease(
        conn,
        outbox_id=outbox_id,
        lease_token=lease_token,
        runtime_generation=runtime_generation,
        now=now,
    )
    count = row["attempt_count"] + 1
    exhausted = count >= max_attempts
    status = "failed" if exhausted else "pending"
    conn.execute(
        "UPDATE outbox SET status = ?, attempt_count = ?, not_before = ?, "
        "lease_token = NULL, lease_until = NULL, last_error = ? "
        "WHERE outbox_id = ?",
        (status, count, not_before, error, outbox_id),
    )
    if exhausted:
        effect_row = conn.execute(
            f"SELECT {EFFECT_COLUMNS} FROM effects WHERE effect_id = ?",
            (row["effect_id"],),
        ).fetchone()
        if effect_row is None:
            raise IntegrityViolationError("outbox effect is missing")
        effect = effect_from_row(effect_row)
        conn.execute(
            "UPDATE effects SET status = ? WHERE effect_id = ?",
            (EffectStatus.FAILED.value, effect.effect_id),
        )
        job = job_from_row(job_row(conn, effect.job_id))
        job_repo.transition_loaded_job(
            conn,
            job,
            target=JobStatus.DEAD_LETTER,
            updated_at=now,
            error_code="OUTBOX_FAILED",
            error_detail=error,
        )
    return dict(outbox_row(conn, outbox_id))
