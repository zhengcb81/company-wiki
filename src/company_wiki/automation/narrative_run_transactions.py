"""Run and reservation operations inside the caller's fenced AUTO transaction."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields
import json
import sqlite3
from typing import Any

from .models import Attempt, HandlerOutcome, HandlerResult, Job, canonical_json, canonical_json_hash
from .models import require_canonical_json, require_sha256, require_utc_timestamp
from .narrative_accounting_values import ReservationConflictError, ReservationRecord, RunBudgetSnapshot, RunRecord
from .narrative_accounting_values import VerifiedModelPublication, require_sqlite_integer
from .narrative_contracts import NarrativeSelectResult
from .narrative_run_binding import RunConflictError, RunScopeError
from .narrative_selection_generation import reading_material_sha256, validate_selection_generation


# ReservationRecord is the public accounting shape. Internal additive columns
# must not widen reads or become unexpected constructor keyword arguments.
RESERVATION_COLUMNS = ", ".join(field.name for field in fields(ReservationRecord))

_MODEL_PUBLICATION_SOURCE = """
    FROM jobs verification
    JOIN narrative_run_jobs verify_binding
      ON verify_binding.job_id=verification.job_id
     AND verify_binding.input_hash=verification.input_hash
     AND verify_binding.handler_version=verification.handler_version
    JOIN narrative_run_jobs summary_binding ON summary_binding.run_id=verify_binding.run_id
    JOIN jobs summary ON summary.job_id=summary_binding.job_id
     AND summary.input_hash=summary_binding.input_hash
     AND summary.handler_version=summary_binding.handler_version
     AND summary.subject_id=verification.subject_id
     AND summary.created_from_event_id=verification.created_from_event_id
    JOIN narrative_model_reservations reservation
      ON reservation.job_id=summary.job_id AND reservation.run_id=verify_binding.run_id
"""
_MODEL_PUBLICATION_WHERE = """
    verification.job_type='source.narrative_verify'
    AND summary.job_type='source.narrative_summarize' AND summary.status='succeeded'
    AND reservation.response_sha256 IS NOT NULL AND reservation.error_code IS NULL
    AND reservation.usage_settled_at IS NOT NULL
"""


def published_model_request(connection: sqlite3.Connection, job_id: str, response_sha256: str) -> str | None:
    rows = connection.execute(f"""
        SELECT reservation.request_sha256
        {_MODEL_PUBLICATION_SOURCE}
        WHERE {_MODEL_PUBLICATION_WHERE}
          AND verification.job_id=? AND reservation.response_sha256=?
        LIMIT 2
    """, (job_id, response_sha256)).fetchall()
    if len(rows) != 1:
        return None
    digest = rows[0]["request_sha256"]
    require_sha256(digest, field_name="request_sha256")
    return digest


def verified_model_publications(
    connection: sqlite3.Connection, item_key: str, *,
    run_id: str | None = None, request_sha256: str | None = None,
) -> tuple[VerifiedModelPublication, ...]:
    owner = "AND verify_binding.run_id=?" if run_id is not None else ""
    exact_wire = "AND reservation.request_sha256=?" if request_sha256 is not None else ""
    parameters = [item_key]
    if run_id is not None:
        parameters.append(run_id)
    if request_sha256 is not None:
        parameters.append(request_sha256)
    rows = connection.execute(f"""
        SELECT verify_binding.run_id, effect.effect_id, effect.actual_after_hash AS artifact_sha256,
               reservation.request_sha256, reservation.response_sha256
        {_MODEL_PUBLICATION_SOURCE}
        JOIN effects effect ON effect.job_id=verification.job_id
        WHERE {_MODEL_PUBLICATION_WHERE}
          AND verification.subject_id=? AND effect.status='verified'
          AND effect.actual_after_hash IS NOT NULL {owner}
        GROUP BY effect.effect_id, reservation.response_sha256
        HAVING count(*)=1 {exact_wire}
        ORDER BY effect.verified_at DESC, effect.effect_id
    """, parameters)
    return tuple(VerifiedModelPublication(**dict(row)) for row in rows)


def read_run(connection: sqlite3.Connection, run_id: str) -> RunRecord | None:
    row = connection.execute(
        "SELECT * FROM narrative_runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if row is None:
        return None
    jobs = connection.execute(
        "SELECT job_id FROM narrative_run_jobs WHERE run_id=? ORDER BY job_id",
        (run_id,),
    ).fetchall()
    return RunRecord(**dict(row), job_ids=tuple(job["job_id"] for job in jobs))


def has_metered_request(
    connection: sqlite3.Connection, *, run_id: str, item_key: str, request_sha256: str,
) -> bool:
    """Match a request only to the frozen source item's unique summarize job."""
    jobs = connection.execute("""
        SELECT job.job_id FROM jobs job
        JOIN narrative_run_jobs member ON member.job_id=job.job_id
         AND member.input_hash=job.input_hash AND member.handler_version=job.handler_version
        WHERE member.run_id=? AND job.subject_id=?
          AND job.job_type='source.narrative_summarize'
        LIMIT 2
    """, (run_id, item_key)).fetchall()
    if len(jobs) != 1:
        return False
    return connection.execute("""
        SELECT 1 FROM narrative_model_reservations
        WHERE run_id=? AND job_id=? AND request_sha256=? LIMIT 1
    """, (run_id, jobs[0]["job_id"], request_sha256)).fetchone() is not None

def generation_execution_finished(
    connection: sqlite3.Connection, run_id: str, *,
    has_paid_response: bool, unconfirmed_item_key: str | None,
) -> bool:
    """Inspect the whole execution in one read snapshot before releasing it."""
    run = read_run(connection, run_id)
    if run is None:
        return False
    rows = connection.execute("""SELECT j.status FROM jobs j JOIN narrative_run_jobs r
        ON r.job_id=j.job_id WHERE r.run_id=?""", (run_id,)).fetchall()
    if len(rows) != len(run.job_ids) or any(
        row[0] not in {"succeeded", "dead_letter", "blocked_human", "cancelled"}
        for row in rows
    ):
        return False
    unfinished = connection.execute("""SELECT 1 FROM attempts a JOIN narrative_run_jobs r
        ON r.job_id=a.job_id WHERE r.run_id=? AND a.finished_at IS NULL LIMIT 1""",
        (run_id,)).fetchone()
    if unfinished is not None:
        return False
    # v7 introduced durable paid-response pins. Older ledgers retain the
    # wire and response hashes but do not store that separate pin.
    pending_pin = ("OR (m.paid_response_json IS NOT NULL AND m.output_sha256 IS NULL)"
                   if has_paid_response else "")
    incomplete = connection.execute(f"""SELECT 1 FROM narrative_model_reservations m
        JOIN attempts a ON a.attempt_id=m.attempt_id
        JOIN jobs model_job ON model_job.job_id=m.job_id
        WHERE m.run_id=? AND (
            m.usage_status='reserved' OR m.usage_settled_at IS NULL
            OR m.output_settled_at IS NULL
            {pending_pin}
            OR (m.output_bytes=0 AND a.result_json IS NULL)
            OR (m.usage_status='unknown' AND m.output_sha256 IS NULL
                AND model_job.subject_id=?)) LIMIT 1""",
        (run_id, unconfirmed_item_key)).fetchone()
    if incomplete is not None:
        return False
    pending = connection.execute("""SELECT 1 FROM effects e JOIN narrative_run_jobs r
        ON r.job_id=e.job_id LEFT JOIN outbox o ON o.effect_id=e.effect_id
        WHERE r.run_id=? AND (
            e.status NOT IN ('verified','failed','cancelled')
            OR (e.status='verified' AND o.outbox_id IS NULL)
            OR (o.outbox_id IS NOT NULL AND (
                o.status!='delivered' OR o.lease_token IS NOT NULL OR o.lease_until IS NOT NULL))) LIMIT 1""",
        (run_id,)).fetchone()
    return pending is None

def require_run(connection: sqlite3.Connection, run_id: str) -> RunRecord:
    run = read_run(connection, run_id)
    if run is None:
        raise RunScopeError(f"run {run_id!r} does not exist")
    return run


def base_generation(run: RunRecord, item_key: str, *, absent_item_ok: bool = False) -> dict | None:
    """Read this item's immutable base settings; never consult current config."""
    if run.binding_json is None:
        return None
    try:
        binding = json.loads(run.binding_json)
        record = binding.get("generation_manifests", {}).get(item_key)
        if record is None:
            if not absent_item_ok and binding.get("execution_versions", {}).get("selector") == "0.9.0":
                raise ValueError("new selector has no bound base generation")
            return None
        if not isinstance(record, dict):
            raise ValueError("invalid generation record")
        if "settings_sha256" in record:
            common = binding["generation_settings"][record["settings_sha256"]]
            source = record["source_inputs"]
            if (not isinstance(common, dict) or not isinstance(source, dict)
                    or canonical_json_hash(common) != record["settings_sha256"]
                    or common.keys() & source.keys()):
                raise ValueError("invalid generation settings")
            manifest = {**common, **source}
            if canonical_json_hash(manifest) != record["generation_sha256"]:
                raise ValueError("invalid generation digest")
        else:
            manifest = record
        if (binding.get("execution_versions", {}).get("selector") == "0.9.0"
                and manifest.get("execution_versions", {}).get("selector") != "0.9.0"):
            raise ValueError("base selector differs from the owning run")
        return manifest
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RunConflictError("invalid immutable base generation") from exc


def freeze_select_generation_in_transaction(
    connection: sqlite3.Connection, job: Job, result: HandlerResult,
) -> None:
    """CAS the final content identity beside its select result in one transaction.

    The caller already fenced the owning attempt's lease and runtime generation.
    Legacy unbound handlers and historical selectors retain their old behavior.
    """
    if job.job_type != "source.narrative_select" or result.outcome is not HandlerOutcome.SUCCEEDED:
        return
    membership = connection.execute(
        "SELECT run_id,final_generation_json FROM narrative_run_jobs WHERE job_id=?",
        (job.job_id,),
    ).fetchone()
    if membership is None:
        return
    run = require_run(connection, membership["run_id"])
    base = base_generation(run, job.subject_id)
    if base is None or base.get("execution_versions", {}).get("selector") != "0.9.0":
        return
    selected = NarrativeSelectResult.from_dict(result.to_dict()["result"])
    if selected.selector.version != "0.9.0" or selected.reading_context is None:
        raise RunConflictError("new selector requires its actual reading context")
    subject_matches = (
        selected.subject.to_dict() == base.get("subject_binding")
        if selected.subject.kind == "official_json"
        else selected.source_ref.to_dict() == base.get("source_ref")
    )
    if (selected.item_key != job.subject_id or not subject_matches
            or selected.source_metadata.to_dict() != base.get("source_metadata")):
        raise RunConflictError("select result differs from its immutable base generation")
    selected_wire = selected.to_dict()
    final = {**base, "selection_generation": {
        "schema_version": "narrative-selection-generation/1",
        "select_result_sha256": canonical_json_hash(selected_wire),
        "reading_policy_version": selected_wire["reading_context"]["reading_policy_version"],
        "evidence_sha256": canonical_json_hash(selected_wire["evidence_spans"]),
        "material_sha256": reading_material_sha256(selected),
    }}
    dependencies = selected_wire.get("reading_dependencies")
    if dependencies is not None:
        final["reading_dependencies"] = dependencies
        if dependencies.get("status") == "complete":
            digest = dependencies.get("decision_digest")
            require_sha256(digest, field_name="reading_dependencies.decision_digest")
            final["selection_generation"]["decision_digest"] = digest
    encoded = canonical_json(final)
    current = membership["final_generation_json"]
    if current is not None:
        if current != encoded:
            raise RunConflictError("final generation differs from its frozen selection")
        return
    changed = connection.execute(
        "UPDATE narrative_run_jobs SET final_generation_json=? "
        "WHERE job_id=? AND run_id=? AND final_generation_json IS NULL",
        (encoded, job.job_id, membership["run_id"]),
    ).rowcount
    if changed != 1:
        raise RunConflictError("final generation CAS lost its owning row")


def final_generations(connection, *, run_id: str, item_key: str | None = None):
    run = require_run(connection, run_id)
    query = (
        "SELECT j.subject_id,j.status,r.final_generation_json FROM narrative_run_jobs r "
        "JOIN jobs j ON j.job_id=r.job_id WHERE r.run_id=? "
        "AND j.job_type='source.narrative_select' AND r.final_generation_json IS NOT NULL"
    )
    parameters: tuple = (run_id,)
    if item_key is not None:
        query += " AND j.subject_id=?"
        parameters += (item_key,)
    values = {}
    for row in connection.execute(query, parameters):
        if row["status"] != "succeeded":
            continue
        try:
            require_canonical_json(row["final_generation_json"])
            final = json.loads(row["final_generation_json"])
            validate_selection_generation(final)
            base = base_generation(run, row["subject_id"])
            extra = {"selection_generation"}
            dependencies = final.get("reading_dependencies")
            if dependencies is not None:
                extra.add("reading_dependencies")
            if (base is None
                    or {key: value for key, value in final.items() if key not in extra} != base):
                raise ValueError("final generation differs from its immutable base")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise RunConflictError("stored final generation is invalid") from exc
        if row["subject_id"] in values:
            raise RunConflictError("multiple frozen selections for one run item")
        values[row["subject_id"]] = final
    return values


def read_reservation(
    connection: sqlite3.Connection, run_id: str, attempt_id: str
) -> ReservationRecord | None:
    row = connection.execute(
        f"SELECT {RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? AND attempt_id=?",
        (run_id, attempt_id),
    ).fetchone()
    return ReservationRecord(**dict(row)) if row is not None else None


def require_reservation(
    connection: sqlite3.Connection, run_id: str, attempt_id: str
) -> ReservationRecord:
    record = read_reservation(connection, run_id, attempt_id)
    if record is None:
        raise RunScopeError("attempt has no reservation in this run")
    return record


def settle_output(
    connection: sqlite3.Connection, *, run_id: str, attempt_id: str,
    output_bytes: int, output_sha256: str | None, settled_at: str,
) -> ReservationRecord:
    """Use the caller's transaction and validated output arguments exactly once."""
    require_run(connection, run_id)
    record = require_reservation(connection, run_id, attempt_id)
    if record.output_bytes is not None:
        if (record.output_bytes, record.output_sha256) != (output_bytes, output_sha256):
            raise ReservationConflictError("final output differs from its durable receipt")
        return record
    connection.execute(
        "UPDATE narrative_model_reservations SET output_bytes=?,output_sha256=?,output_settled_at=? WHERE run_id=? AND attempt_id=?",
        (output_bytes, output_sha256, settled_at, run_id, attempt_id),
    )
    if output_bytes > record.output_bytes_bound:
        block_run(connection, run_id, "FINAL_OUTPUT_EXCEEDS_RESERVATION", settled_at)
    return require_reservation(connection, run_id, attempt_id)


def settle_failed_summary_output_in_transaction(
    connection: sqlite3.Connection, attempt: Attempt, job: Job, result: HandlerResult,
    *, finished_at: str,
) -> None:
    """An owned failed result proves no final artifact, never a free provider call.

    Store already fenced this attempt and writes its result/status in the same
    transaction. Lost/unreported attempts do not pass through this lifecycle rule.
    """
    if (job.job_type != "source.narrative_summarize"
            or result.outcome is HandlerOutcome.SUCCEEDED or result.artifacts or result.effects):
        return
    row = connection.execute(
        "SELECT run_id,job_id FROM narrative_model_reservations WHERE attempt_id=?",
        (attempt.attempt_id,),
    ).fetchone()
    if row is None:
        return  # Unmetered historical handlers have no output slot to settle.
    if row["job_id"] != job.job_id or attempt.job_id != job.job_id:
        raise RunScopeError("failed output reservation and owning attempt differ")
    require_utc_timestamp(finished_at)
    settle_output(connection, run_id=row["run_id"], attempt_id=attempt.attempt_id,
        output_bytes=0, output_sha256=None, settled_at=finished_at)


def read_budget(
    connection: sqlite3.Connection, run_id: str, *,
    output_reservation: tuple[str, int] | None = None,
) -> RunBudgetSnapshot:
    rows = connection.execute(
        f"SELECT {RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=?",
        (run_id,),
    ).fetchall()
    records = [ReservationRecord(**dict(row)) for row in rows]
    # Each summarize job publishes one final artifact. A retry consumes another
    # provider call, but it replaces the same final-output slot. Keep every
    # attempt's uncertain bytes/usage intact; physical scratch/object growth is
    # measured separately by the batch storage guard.
    output_slots: dict[str, int] = {}
    for record in records:
        output_slots[record.job_id] = max(
            output_slots.get(record.job_id, 0), record.charged_output_bytes,
        )
    if output_reservation is not None:
        job_id, output_bound = output_reservation
        output_slots[job_id] = max(output_slots.get(job_id, 0), output_bound)
    # Validate this run's ledger before arithmetic; SQLite would silently coerce
    # malformed text in an addition. Python also preserves exact large totals.
    # Admission still holds the same BEGIN IMMEDIATE transaction.
    return RunBudgetSnapshot(
        run_id=run_id,
        charged_tokens=sum(record.charged_tokens for record in records),
        charged_micro_usd=sum(record.charged_micro_usd for record in records),
        charged_output_bytes=sum(output_slots.values()),
        unknown_reservations=sum(record.usage_status == "unknown" for record in records),
        unsettled_reservations=sum(record.usage_status == "reserved" for record in records),
    )


def price_usage(run: RunRecord, input_tokens: int, output_tokens: int) -> int:
    numerator = (
        input_tokens * run.input_micro_usd_per_million_tokens
        + output_tokens * run.output_micro_usd_per_million_tokens
    )
    price = (numerator + 999_999) // 1_000_000
    require_sqlite_integer(price, "estimated_micro_usd")
    return price


def block_run(connection: sqlite3.Connection, run_id: str, reason: str, now: str) -> None:
    connection.execute(
        "UPDATE narrative_runs SET state='blocked',block_reason=?,updated_at=? WHERE run_id=? AND state='open'",
        (reason, now, run_id),
    )


# --------------------------------------------------------------------------- #
# Owned row statements for the immutable run, its storage budget and its
# conservative attempt accounting.  The store keeps the admission, fencing and
# failure taxonomy; every literal statement lives here.
# --------------------------------------------------------------------------- #
def read_storage_bytes(connection: sqlite3.Connection, run_id: str) -> int:
    """Sum the owned immutable bytes of a run (unfinished puts keep their bound)."""
    return int(connection.execute(
        "SELECT COALESCE(SUM(COALESCE(created_bytes,byte_size)),0) "
        "FROM narrative_storage_allocations WHERE run_id=?", (run_id,)
    ).fetchone()[0])


def read_legacy_storage_floor(connection: sqlite3.Connection, run_id: str) -> int | None:
    """Read the frozen legacy shared-baseline observation, if one was adopted."""
    row = connection.execute(
        "SELECT byte_size FROM narrative_storage_allocations "
        "WHERE run_id=? AND store_id='legacy-baseline' AND object_key='shared-history'",
        (run_id,),
    ).fetchone()
    return None if row is None else int(row[0])


def insert_legacy_storage_floor(
    connection: sqlite3.Connection, *, run_id: str, byte_size: int,
) -> None:
    """Freeze the legacy shared-baseline observation once."""
    connection.execute(
        "INSERT OR IGNORE INTO narrative_storage_allocations "
        "(run_id,store_id,object_key,byte_size,created_bytes) "
        "VALUES (?,'legacy-baseline','shared-history',?,?)",
        (run_id, byte_size, byte_size),
    )


def read_storage_allocation(
    connection: sqlite3.Connection, *, run_id: str, store_id: str, object_key: str,
) -> Any | None:
    """Read one allocation's declared size and already-created bytes."""
    return connection.execute(
        "SELECT byte_size,created_bytes FROM narrative_storage_allocations "
        "WHERE run_id=? AND store_id=? AND object_key=?",
        (run_id, store_id, object_key),
    ).fetchone()


def admit_storage_allocation(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    store_id: str,
    object_key: str,
    byte_size: int,
) -> None:
    """Reserve the bounded put before any filesystem write."""
    connection.execute(
        "INSERT INTO narrative_storage_allocations "
        "(run_id,store_id,object_key,byte_size,created_bytes) VALUES (?,?,?,?,NULL) "
        "ON CONFLICT(run_id,store_id,object_key) DO UPDATE SET created_bytes=NULL",
        (run_id, store_id, object_key, byte_size),
    )


def settle_storage_allocation(
    connection: sqlite3.Connection,
    *,
    settled_bytes: int,
    run_id: str,
    store_id: str,
    object_key: str,
) -> None:
    """Record the durable created-byte settlement of one allocation."""
    connection.execute(
        "UPDATE narrative_storage_allocations SET created_bytes=? "
        "WHERE run_id=? AND store_id=? AND object_key=?",
        (settled_bytes, run_id, store_id, object_key),
    )


def update_run_runtime_generation(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    runtime_generation: int,
    updated_at: str,
) -> None:
    """Bind the enabled runtime generation to its owning run."""
    connection.execute(
        "UPDATE narrative_runs SET last_runtime_generation=?,updated_at=? WHERE run_id=?",
        (runtime_generation, updated_at, run_id),
    )


def read_job_bindings(
    connection: sqlite3.Connection, run_id: str,
) -> dict[str, tuple[str, str]]:
    """Read the immutable job membership captured when the run was created."""
    return {row["job_id"]: (row["input_hash"], row["handler_version"])
            for row in connection.execute(
                "SELECT job_id,input_hash,handler_version FROM narrative_run_jobs WHERE run_id=?",
                (run_id,),
            )}


def read_run_item_for_job(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Resolve a job to its run and source item."""
    return connection.execute(
        "SELECT r.run_id,j.subject_id FROM narrative_run_jobs r "
        "JOIN jobs j ON j.job_id=r.job_id WHERE r.job_id=?", (job_id,),
    ).fetchone()


def read_run_id_for_job(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Read the run a job belongs to."""
    return connection.execute(
        "SELECT run_id FROM narrative_run_jobs WHERE job_id=?", (job_id,)
    ).fetchone()


def read_run_job_binding(
    connection: sqlite3.Connection, *, run_id: str, job_id: str,
) -> Any | None:
    """Read one frozen run/job input and handler binding."""
    return connection.execute(
        "SELECT input_hash,handler_version FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
        (run_id, job_id),
    ).fetchone()


def read_job_binding(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Read one job's current input hash and handler version."""
    return connection.execute(
        "SELECT input_hash,handler_version FROM jobs WHERE job_id=?", (job_id,)
    ).fetchone()


def read_run_job_reservations(
    connection: sqlite3.Connection, *, run_id: str, job_id: str,
) -> list[Any]:
    """Read one operation's paid history inside a run."""
    return connection.execute(
        f"SELECT {RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? AND job_id=? ORDER BY reserved_at,attempt_id",
        (run_id, job_id)).fetchall()


def read_run_reservations(
    connection: sqlite3.Connection, *, run_id: str,
) -> list[Any]:
    """Read every reservation of a run ordered by attempt id."""
    return connection.execute(
        f"SELECT {RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? ORDER BY attempt_id",
        (run_id,),
    ).fetchall()


def read_run_job_reservation_rows(
    connection: sqlite3.Connection, *, run_id: str, job_id: str,
) -> list[Any]:
    """Read every reservation of one run job without an ordering claim."""
    return connection.execute(
        f"SELECT {RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? AND job_id=?",
        (run_id, job_id)).fetchall()


def read_attempt_row(connection: sqlite3.Connection, attempt_id: str) -> Any | None:
    """Read the complete attempt row that owns a paid response pin."""
    return connection.execute(
        "SELECT * FROM attempts WHERE attempt_id=?", (attempt_id,)
    ).fetchone()


def update_paid_response_json(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    attempt_id: str,
    paid_response_json: str,
) -> None:
    """Attach the original paid response bytes to their reservation."""
    connection.execute(
        "UPDATE narrative_model_reservations SET paid_response_json=? WHERE run_id=? AND attempt_id=?",
        (paid_response_json, run_id, attempt_id),
    )


def read_effect_for_job(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Return any effect row of the job (a successful output exists)."""
    return connection.execute(
        "SELECT 1 FROM effects WHERE job_id=? LIMIT 1", (job_id,)
    ).fetchone()


def read_succeeded_attempt_for_job(
    connection: sqlite3.Connection, job_id: str,
) -> Any | None:
    """Return any succeeded attempt of the job."""
    return connection.execute(
        "SELECT 1 FROM attempts WHERE job_id=? AND outcome='succeeded' LIMIT 1",
        (job_id,),
    ).fetchone()


def clear_reservation_output(
    connection: sqlite3.Connection, *, run_id: str, attempt_id: str,
) -> None:
    """Reopen the failed output slot of a reservation after paid-byte recovery."""
    connection.execute(
        "UPDATE narrative_model_reservations SET output_bytes=NULL,output_sha256=NULL,output_settled_at=NULL WHERE run_id=? AND attempt_id=?",
        (run_id, attempt_id),
    )


def read_reserved_finished_attempts(
    connection: sqlite3.Connection, run_id: str,
) -> list[Any]:
    """Return reservations still marked reserved whose attempt already finished."""
    return connection.execute(
        """SELECT r.attempt_id FROM narrative_model_reservations r
           JOIN attempts a ON a.attempt_id=r.attempt_id
           WHERE r.run_id=? AND r.usage_status='reserved'
             AND a.finished_at IS NOT NULL ORDER BY r.attempt_id""",
        (run_id,),
    ).fetchall()


def mark_reservation_worker_lost(
    connection: sqlite3.Connection,
    *,
    settled_at: str,
    run_id: str,
    attempt_id: str,
) -> int:
    """Settle one finished-attempt reservation as unknown; the row count proves it."""
    cursor = connection.execute(
        """UPDATE narrative_model_reservations
           SET usage_status='unknown',error_code='MODEL_WORKER_LOST',usage_settled_at=?
           WHERE run_id=? AND attempt_id=? AND usage_status='reserved'
             AND EXISTS (SELECT 1 FROM attempts a
                         WHERE a.attempt_id=? AND a.finished_at IS NOT NULL)""",
        (settled_at, run_id, attempt_id, attempt_id),
    )
    return cursor.rowcount


def read_scoped_jobs(
    connection: sqlite3.Connection, job_ids: tuple[str, ...],
) -> list[Any]:
    """Read the identity columns of every job in the new run scope."""
    placeholders = ",".join("?" for _ in job_ids)
    return connection.execute(
        f"SELECT job_id,input_hash,handler_version,job_type FROM jobs WHERE job_id IN ({placeholders})",
        job_ids,
    ).fetchall()


def read_job_in_another_run(
    connection: sqlite3.Connection, job_ids: tuple[str, ...],
) -> Any | None:
    """Return a row when any scoped job already belongs to another run."""
    placeholders = ",".join("?" for _ in job_ids)
    return connection.execute(
        f"SELECT 1 FROM narrative_run_jobs WHERE job_id IN ({placeholders}) LIMIT 1",
        job_ids,
    ).fetchone()


def insert_narrative_run(
    connection: sqlite3.Connection,
    values: Mapping[str, Any],
    *,
    created_at: str,
) -> None:
    """Insert the immutable run row from its declared identity and limits."""
    columns = tuple(values)
    connection.execute(
        f"INSERT INTO narrative_runs ({','.join(columns)},state,created_at,updated_at) VALUES ({','.join('?' for _ in columns)},'open',?,?)",
        tuple(values.values()) + (created_at, created_at),
    )


def insert_narrative_run_job(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    job_id: str,
    input_hash: str,
    handler_version: str,
) -> None:
    """Record one job's frozen membership in the run."""
    connection.execute(
        "INSERT INTO narrative_run_jobs (run_id,job_id,input_hash,handler_version) VALUES (?,?,?,?)",
        (run_id, job_id, input_hash, handler_version),
    )


def read_attempt_lease_identity(
    connection: sqlite3.Connection, attempt_id: str,
) -> Any | None:
    """Read the job, lease token and generation of a reserving attempt."""
    return connection.execute(
        "SELECT job_id,lease_token,runtime_generation FROM attempts WHERE attempt_id=?",
        (attempt_id,),
    ).fetchone()


def insert_model_reservation(
    connection: sqlite3.Connection,
    *,
    attempt_id: str,
    run_id: str,
    job_id: str,
    request_sha256: str,
    input_tokens_bound: int,
    max_output_tokens: int,
    output_bytes_bound: int,
    reserved_micro_usd: int,
    reserved_at: str,
) -> None:
    """Reserve one model request against the run budget."""
    connection.execute(
        """INSERT INTO narrative_model_reservations
        (attempt_id,run_id,job_id,request_sha256,input_tokens_bound,max_output_tokens,output_bytes_bound,reserved_micro_usd,usage_status,reserved_at)
        VALUES (?,?,?,?,?,?,?,?,'reserved',?)""",
        (
            attempt_id,
            run_id,
            job_id,
            request_sha256,
            input_tokens_bound,
            max_output_tokens,
            output_bytes_bound,
            reserved_micro_usd,
            reserved_at,
        ),
    )


def update_reservation_usage(
    connection: sqlite3.Connection,
    *,
    run_id: str,
    attempt_id: str,
    usage_status: str,
    input_tokens: int | None,
    output_tokens: int | None,
    estimated_micro_usd: int | None,
    response_sha256: str | None,
    error_code: str | None,
    settled_at: str,
) -> None:
    """Settle one reservation's provider usage receipt."""
    connection.execute(
        "UPDATE narrative_model_reservations SET usage_status=?,input_tokens=?,output_tokens=?,estimated_micro_usd=?,response_sha256=?,error_code=?,usage_settled_at=? WHERE run_id=? AND attempt_id=?",
        (
            usage_status,
            input_tokens,
            output_tokens,
            estimated_micro_usd,
            response_sha256,
            error_code,
            settled_at,
            run_id,
            attempt_id,
        ),
    )


def read_published_job_row(
    connection: sqlite3.Connection, *, run_id: str, job_id: str,
) -> Any | None:
    """Read one published job's frozen run binding and current state."""
    return connection.execute(
        "SELECT j.job_id,j.job_type,j.status,j.created_from_event_id,j.input_hash,"
        "j.handler_version,r.input_hash AS frozen_input,r.handler_version AS frozen_handler "
        "FROM jobs j JOIN narrative_run_jobs r ON r.job_id=j.job_id "
        "WHERE r.run_id=? AND j.job_id=?", (run_id, job_id),
    ).fetchone()


def read_succeeded_dependency(
    connection: sqlite3.Connection, *, job_id: str, depends_on_job_id: str,
) -> Any | None:
    """Return the satisfied edge proving one job depended on another."""
    return connection.execute(
        "SELECT 1 FROM job_dependencies WHERE job_id=? AND depends_on_job_id=? "
        "AND required_status='succeeded'", (job_id, depends_on_job_id)).fetchone()


def read_effect_row(connection: sqlite3.Connection, effect_id: str) -> Any | None:
    """Read the effect a final artifact pin claims."""
    return connection.execute(
        "SELECT job_id,effect_type,target,status,intended_after_hash,actual_after_hash,verified_at "
        "FROM effects WHERE effect_id=?", (effect_id,),
    ).fetchone()


def read_delivered_outbox(
    connection: sqlite3.Connection, effect_id: str,
) -> Any | None:
    """Return the acknowledgement proving the effect's outbox row was delivered."""
    return connection.execute(
        "SELECT 1 FROM outbox WHERE effect_id=? AND status='delivered' "
        "AND lease_token IS NULL AND lease_until IS NULL", (effect_id,)).fetchone()


def read_final_attempt_row(
    connection: sqlite3.Connection, job_id: str,
) -> Any | None:
    """Read the latest attempt of a published job."""
    return connection.execute(
        "SELECT attempt_id,outcome,finished_at,result_json FROM attempts WHERE job_id=? "
        "ORDER BY attempt_no DESC,attempt_id DESC LIMIT 1", (job_id,),
    ).fetchone()


def read_daily_charged_micro_usd(
    connection: sqlite3.Connection,
    *,
    utc_day_start: str,
    utc_day_end: str,
) -> int:
    """Sum conservative charged micro-USD across all runs in a UTC day window."""
    require_utc_timestamp(utc_day_start)
    require_utc_timestamp(utc_day_end)
    row = connection.execute(
        """
        SELECT COALESCE(SUM(
          CASE
            WHEN usage_status = 'known' AND estimated_micro_usd IS NOT NULL THEN estimated_micro_usd
            ELSE reserved_micro_usd
          END
        ), 0) AS total_micro_usd
        FROM narrative_model_reservations
        WHERE reserved_at >= ? AND reserved_at < ?
        """,
        (utc_day_start, utc_day_end),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def read_fallback_run_ids(
    connection: sqlite3.Connection, run_id: str,
) -> tuple[str, ...]:
    """Return fallback sub-run ids matching ``<run_id>-fb...`` (case-sensitive)."""
    prefix = f"{run_id}-fb"
    rows = connection.execute(
        "SELECT run_id FROM narrative_runs WHERE substr(run_id, 1, ?) = ? ORDER BY run_id",
        (len(prefix), prefix),
    ).fetchall()
    return tuple(str(row[0]) for row in rows)


def read_failed_narrative_jobs(
    connection: sqlite3.Connection,
) -> list[dict[str, Any]]:
    """Read terminal failed narrative jobs with their owning run id."""
    rows = connection.execute(
        """
        SELECT j.subject_id, j.status, j.updated_at, j.last_error_code, r.run_id
        FROM jobs j
        LEFT JOIN narrative_run_jobs r ON r.job_id = j.job_id
        WHERE j.job_type IN (
            'source.narrative_select',
            'source.narrative_summarize',
            'source.narrative_verify'
        )
          AND j.status IN ('dead_letter', 'blocked_human')
        ORDER BY j.updated_at DESC, j.job_id ASC
        """
    ).fetchall()
    return [
        {
            "subject_id": row[0],
            "status": row[1],
            "updated_at": row[2],
            "last_error_code": row[3],
            "run_id": row[4],
        }
        for row in rows
    ]


def read_unfinished_runs(
    connection: sqlite3.Connection,
    *,
    run_id_prefix: str = "bg-sum-",
) -> list[dict[str, Any]]:
    """Read unfinished narrative runs matching ``run_id_prefix`` with their subject ids.

    An ``open`` run is unfinished while any job is non-terminal.  A ``blocked``
    run is unfinished only when execution or delivery is not quiescent (mirroring
    ``_blocked_history_is_idle``): active jobs, unfinished attempts, unfinalized
    effects, or pending/leased/failed outbox entries.
    """
    if not isinstance(run_id_prefix, str):
        raise ValueError("run_id_prefix must be a string")
    rows = connection.execute(
        """
        SELECT r.run_id, r.state, r.created_at, r.updated_at
        FROM narrative_runs r
        WHERE substr(r.run_id, 1, ?) = ?
          AND (
            (
              r.state = 'open'
              AND EXISTS (
                SELECT 1
                FROM narrative_run_jobs rj
                JOIN jobs j ON j.job_id = rj.job_id
                WHERE rj.run_id = r.run_id
                  AND j.status NOT IN ('succeeded', 'dead_letter', 'blocked_human', 'cancelled')
              )
            )
            OR (
              r.state = 'blocked'
              AND (
                EXISTS (
                  SELECT 1
                  FROM narrative_run_jobs rj
                  JOIN jobs j ON j.job_id = rj.job_id
                  WHERE rj.run_id = r.run_id
                    AND j.status IN ('leased', 'running', 'verifying')
                )
                OR EXISTS (
                  SELECT 1
                  FROM narrative_run_jobs rj
                  JOIN attempts a ON a.job_id = rj.job_id
                  WHERE rj.run_id = r.run_id
                    AND a.finished_at IS NULL
                )
                OR EXISTS (
                  SELECT 1
                  FROM narrative_run_jobs rj
                  JOIN effects e ON e.job_id = rj.job_id
                  WHERE rj.run_id = r.run_id
                    AND e.status NOT IN ('verified', 'failed', 'cancelled')
                )
                OR EXISTS (
                  SELECT 1
                  FROM narrative_run_jobs rj
                  JOIN effects e ON e.job_id = rj.job_id
                  JOIN outbox o ON o.effect_id = e.effect_id
                  WHERE rj.run_id = r.run_id
                    AND o.status IN ('pending', 'leased', 'failed')
                )
              )
            )
          )
        ORDER BY r.created_at ASC, r.run_id ASC
        """,
        (len(run_id_prefix), run_id_prefix),
    ).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        run_id = str(row[0])
        subject_rows = connection.execute(
            """
            SELECT DISTINCT j.subject_id
            FROM narrative_run_jobs rj
            JOIN jobs j ON j.job_id = rj.job_id
            WHERE rj.run_id = ?
            ORDER BY j.subject_id ASC
            """,
            (run_id,),
        ).fetchall()
        results.append(
            {
                "run_id": run_id,
                "state": str(row[1]),
                "created_at": str(row[2]),
                "updated_at": str(row[3]),
                "subject_ids": tuple(
                    str(subject_row[0])
                    for subject_row in subject_rows
                    if subject_row[0] is not None
                ),
            }
        )
    return results
