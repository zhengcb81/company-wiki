"""Run and reservation operations inside the caller's fenced AUTO transaction."""

from __future__ import annotations

from dataclasses import fields
import json
import sqlite3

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
