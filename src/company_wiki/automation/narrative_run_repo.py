"""Replay and compaction of durable narrative results owned by AUTO."""

from __future__ import annotations

import hashlib
import json
import sqlite3

from . import event_repo
from .effect_repo import EFFECT_COLUMNS, OUTBOX_COLUMNS, effect_from_row
from .models import EffectStatus, HandlerOutcome, HandlerResult, JobStatus, canonical_json
from .narrative_contracts import SourceRevisionEventPayload
from .narrative_paid_response import PaidResponsePin
from .narrative_run_binding import NarrativeRunError, model_prompt_version
from .store_errors import IntegrityViolationError
from .store_transactions import ATTEMPT_COLUMNS, enabled_gate, job_from_row, job_row
from .terminal_receipt_contracts import (
    FinalArtifactPin,
    PROJECTED_TERMINAL_RECEIPT_SCHEMA,
    TERMINAL_RECEIPT_SCHEMA,
    TerminalCompactionResult,
    is_terminal_receipt,
)


def requeue_paid_summary(
    connection: sqlite3.Connection, *, run_id: str, job_id: str,
    request_sha256: str, now: str, expected_generation: int,
) -> tuple[str, ...]:
    """Reopen the pinned result's operation, retaining all attempts and costs."""
    enabled_gate(connection, expected_generation)
    job = job_from_row(job_row(connection, job_id))
    member = connection.execute("SELECT input_hash,handler_version FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
                                (run_id, job_id)).fetchone()
    rows = connection.execute("SELECT paid_response_json,request_sha256,output_bytes,output_sha256 FROM narrative_model_reservations WHERE run_id=? AND job_id=? AND paid_response_json IS NOT NULL",
                              (run_id, job_id)).fetchall()
    if (member is None or len(rows) != 1 or job.job_type != "source.narrative_summarize"
            or (member["input_hash"], member["handler_version"]) != (job.input_hash, job.handler_version)
            or job.status not in {JobStatus.DEAD_LETTER, JobStatus.RETRY_WAIT}
            or connection.execute("SELECT 1 FROM effects WHERE job_id=? LIMIT 1", (job_id,)).fetchone()
            or connection.execute("SELECT 1 FROM attempts WHERE job_id=? AND outcome='succeeded' LIMIT 1", (job_id,)).fetchone()):
        raise IntegrityViolationError("paid recovery requires an exact unsuccessful narrative operation")
    pin = PaidResponsePin.from_json(rows[0]["paid_response_json"])
    if rows[0]["request_sha256"] != request_sha256 or pin.request_sha256 != request_sha256:
        raise IntegrityViolationError("paid recovery request differs")
    if rows[0]["output_bytes"] not in {None, 0} or rows[0]["output_sha256"] is not None:
        raise IntegrityViolationError("paid recovery cannot replace positive output")
    # Do not reopen a running attempt or manufacture another provider
    # allowance. Failed historical attempts/results remain unchanged.
    if connection.execute("SELECT 1 FROM attempts WHERE job_id=? AND finished_at IS NULL LIMIT 1", (job_id,)).fetchone():
        raise IntegrityViolationError("paid recovery has an unfinished attempt")
    connection.execute("UPDATE jobs SET status='ready',not_before=?,updated_at=?,last_error_code=NULL,last_error_detail=NULL WHERE job_id=?",
                       (now, now, job_id))
    changed = [job_id]
    children = connection.execute("SELECT j.job_id,j.job_type,j.status,j.last_error_code,j.created_from_event_id FROM jobs j JOIN job_dependencies d ON j.job_id=d.job_id WHERE d.depends_on_job_id=?",
                                  (job_id,)).fetchall()
    for row in children:
        if (row["job_type"] == "source.narrative_verify" and row["status"] == "dead_letter"
                and row["last_error_code"] == "DEPENDENCY_TERMINAL"
                and row["created_from_event_id"] == job.created_from_event_id
                and connection.execute("SELECT 1 FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
                                       (run_id, row["job_id"])).fetchone()
                and not connection.execute("SELECT 1 FROM attempts WHERE job_id=? LIMIT 1", (row["job_id"],)).fetchone()):
            connection.execute("UPDATE jobs SET status='planned',not_before=?,updated_at=?,last_error_code=NULL,last_error_detail=NULL WHERE job_id=?",
                               (now, now, row["job_id"]))
            changed.append(row["job_id"])
    return tuple(changed)


def compact_terminal_narrative(
    connection: sqlite3.Connection,
    scope: tuple[str, ...],
    pin: FinalArtifactPin,
    compacted_at: str,
    *,
    write: bool,
) -> TerminalCompactionResult | None:
    """Derive and validate all AUTO facts in the caller's transaction."""
    receipt_schema = PROJECTED_TERMINAL_RECEIPT_SCHEMA if pin.subject_binding is not None else TERMINAL_RECEIPT_SCHEMA
    placeholders = ",".join("?" for _ in scope)
    if not write and connection.execute(
        f"SELECT 1 FROM attempts WHERE job_id IN ({placeholders}) "
        "AND instr(result_json,?) > 0 LIMIT 1",
        scope + (f'"schema_version":"{receipt_schema}"',),
    ).fetchone() is None:
        # The normal path avoids decoding large bodies in its no-op preflight.
        return None
    attempt_rows = connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE job_id IN ({placeholders}) "
        "ORDER BY job_id,attempt_no,attempt_id", scope,
    ).fetchall()
    parsed = []
    for row in attempt_rows:
        result = None
        if row["result_json"] is not None:
            try:
                result = HandlerResult.from_dict(json.loads(row["result_json"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise IntegrityViolationError("terminal attempt result is invalid") from exc
        parsed.append((row, result))
    markers = [result for _, result in parsed if result is not None and is_terminal_receipt(result.result)]
    if not write and not markers:
        return None

    jobs = [job_from_row(job_row(connection, job_id)) for job_id in scope]
    jobs_by_id = {job.job_id: job for job in jobs}
    kinds = {job.job_type: job for job in jobs}
    if set(kinds) != {"source.narrative_select", "source.narrative_summarize", "source.narrative_verify"}:
        raise IntegrityViolationError("scope is not one canonical narrative DAG")
    if any(job.status is not JobStatus.SUCCEEDED for job in jobs):
        raise IntegrityViolationError("narrative DAG is not fully succeeded")
    event_ids = {job.created_from_event_id for job in jobs}
    if len(event_ids) != 1:
        raise IntegrityViolationError("narrative jobs belong to different events")
    event_id = jobs[0].created_from_event_id
    event = event_repo.get_event(connection, event_id)
    if event is None:
        raise IntegrityViolationError("terminal narrative event is missing")
    expected_subject_type = "narrative_subject" if pin.subject_binding is not None else "source_revision"
    if (event.event_type, event.subject_type) != ("source.revision_registered", expected_subject_type) or any(
        (job.input_hash, job.policy_version, job.subject_type, job.subject_id) !=
        (event.input_hash, event.policy_version, event.subject_type, event.subject_id) for job in jobs
    ):
        raise IntegrityViolationError("terminal narrative event/input pins differ")
    payload = json.loads(event.payload_json)
    if pin.subject_binding is not None:
        try:
            parsed_event = SourceRevisionEventPayload.from_dict(payload)
        except (TypeError, ValueError) as exc:
            raise IntegrityViolationError("terminal projection event is invalid") from exc
        if (parsed_event.subject.to_dict() != pin.subject_binding.to_dict()
                or parsed_event.input_hash != event.input_hash
                or event.subject_id != pin.subject_binding.item_key):
            raise IntegrityViolationError("terminal event subject differs from final artifact")
    else:
        source = payload.get("source_ref", {}) if isinstance(payload, dict) else {}
        if not isinstance(source, dict):
            raise IntegrityViolationError("terminal event source is invalid")
        if (source.get("document_id"), source.get("source_id"), source.get("content_sha256")) != (
            pin.document_id, pin.source_id, pin.source_sha256
        ):
            raise IntegrityViolationError("terminal event source differs from final artifact")
    members = connection.execute(
        "SELECT run_id,job_id,input_hash,handler_version FROM narrative_run_jobs "
        f"WHERE job_id IN ({placeholders})", scope,
    ).fetchall()
    if len(members) != 3 or len({row["run_id"] for row in members}) != 1:
        raise IntegrityViolationError("terminal narrative scope must belong to one immutable run")
    run_id = members[0]["run_id"]
    run = connection.execute("SELECT binding_json,prompt_version,model_id FROM narrative_runs WHERE run_id=?", (run_id,)).fetchone()
    if run is None or any((row["input_hash"], row["handler_version"]) !=
                          (jobs_by_id[row["job_id"]].input_hash,
                           jobs_by_id[row["job_id"]].handler_version)
                          for row in members):
        raise IntegrityViolationError("immutable run job pins differ")

    select = kinds["source.narrative_select"].job_id
    summary = kinds["source.narrative_summarize"].job_id
    verify = kinds["source.narrative_verify"].job_id
    # Admission and terminal accounting share the same frozen model-job prompt.
    # The binding reader does not open the ledger or reread source data.
    try:
        expected_prompt = model_prompt_version(
            run["binding_json"], job_id=summary, default_prompt=run["prompt_version"]
        )
    except NarrativeRunError as exc:
        raise IntegrityViolationError("terminal model prompt binding is invalid") from exc
    edges = connection.execute(
        f"SELECT job_id,depends_on_job_id,required_status FROM job_dependencies WHERE job_id IN ({placeholders})", scope,
    ).fetchall()
    if {tuple(row) for row in edges} != {(summary, select, "succeeded"), (verify, select, "succeeded"), (verify, summary, "succeeded")}:
        raise IntegrityViolationError("terminal narrative dependency set differs")
    if connection.execute(
        "SELECT 1 FROM job_dependencies d JOIN jobs j ON j.job_id=d.job_id "
        f"WHERE d.depends_on_job_id IN ({placeholders}) AND d.job_id NOT IN ({placeholders}) "
        "AND j.status NOT IN ('succeeded','dead_letter','cancelled') LIMIT 1", scope + scope,
    ).fetchone():
        raise IntegrityViolationError("a nonterminal outside job still needs an intermediate result")
    if any(row["finished_at"] is None or row["outcome"] is None or row["finished_at"] > compacted_at for row in attempt_rows):
        raise IntegrityViolationError("terminal DAG has an unfinished or later attempt")
    latest = {row["job_id"]: (row, result) for row, result in parsed}
    if set(latest) != set(scope) or any(row["outcome"] != "succeeded" or result is None or result.outcome is not HandlerOutcome.SUCCEEDED
                                      for row, result in latest.values()):
        raise IntegrityViolationError("terminal DAG has no latest successful result")
    effects = connection.execute(f"SELECT {EFFECT_COLUMNS} FROM effects WHERE job_id IN ({placeholders})", scope).fetchall()
    if len(effects) != 1:
        raise IntegrityViolationError("terminal narrative DAG does not have one final effect")
    effect = effect_from_row(effects[0])
    expected_target = pin.effect_target
    if (effect.effect_id, effect.job_id, effect.effect_type, effect.target, effect.status,
        effect.intended_after_hash, effect.actual_after_hash) != (
        pin.effect_id, verify, "narrative_bundle.publish",
        expected_target,
        EffectStatus.VERIFIED, pin.artifact_sha256, pin.artifact_sha256
    ) or effect.verified_at is None:
        raise IntegrityViolationError("final effect is not acknowledged with the pinned hash")
    outbox = connection.execute(f"SELECT {OUTBOX_COLUMNS} FROM outbox WHERE effect_id=?", (pin.effect_id,)).fetchall()
    if len(outbox) != 1 or outbox[0]["status"] != "delivered" or outbox[0]["lease_token"] is not None or outbox[0]["lease_until"] is not None:
        raise IntegrityViolationError("final outbox is not delivered")

    before = sum(len(row["result_json"].encode("utf-8")) for row, result in parsed if result is not None)
    changes = []
    for row, result in parsed:
        if result is None:
            continue
        from .narrative_model_extractive import EXTRACTIVE_PROMPT_VERSION
        summary_not_needed = False
        if row['job_id'] == summary and row['outcome'] == 'succeeded':
            if is_terminal_receipt(result.result):
                summary_not_needed = result.result.get('summary_not_needed') is True
            elif result.result.get('status') == 'summary_not_needed':
                from .narrative_contracts import NarrativeSummaryResult
                summary_not_needed = NarrativeSummaryResult.from_dict(result.result).status == 'summary_not_needed'
            if summary_not_needed and connection.execute(
                    'SELECT 1 FROM narrative_model_reservations WHERE job_id=? LIMIT 1', (summary,)).fetchone():
                raise IntegrityViolationError('skipped summary contradicts model execution')
        requires_execution = (row['job_id'] == summary and row['outcome'] == 'succeeded'
                              and expected_prompt == EXTRACTIVE_PROMPT_VERSION and not summary_not_needed)
        if is_terminal_receipt(result.result):
            receipt = result.to_dict()["result"]
            if requires_execution and 'execution' not in receipt:
                raise IntegrityViolationError('compacted v5 summary execution is missing')
            if (dict(receipt.get("final_artifact", {})), receipt.get("run_id"), receipt.get("event_id"),
                receipt.get("input_hash"), receipt.get("job_id"), receipt.get("attempt_id")) != (
                pin.to_dict(), run_id, event_id, event.input_hash, row["job_id"], row["attempt_id"]
            ):
                raise IntegrityViolationError("compacted result is bound to a different final artifact or DAG")
            if 'execution' in receipt:
                from .narrative_summary_execution import extract_summary_execution
                try:
                    if row['job_id'] != summary:
                        raise ValueError('execution belongs to summary attempts only')
                    extract_summary_execution(receipt)
                except (TypeError, ValueError) as exc:
                    raise IntegrityViolationError('compacted summary execution is invalid') from exc
            continue
        if row["job_id"] == verify and row["outcome"] == "succeeded":
            if len(result.effects) != 1 or result.effects[0].effect_id != pin.effect_id:
                raise IntegrityViolationError("verify attempt did not emit the final effect")
            data = canonical_json(result.to_dict()["result"]).encode("utf-8")
            if len(data) != pin.byte_size or hashlib.sha256(data).hexdigest() != pin.artifact_sha256:
                raise IntegrityViolationError("verify result bytes differ from the final artifact")
            versions = result.result.get("versions", {})
            if versions.get("prompt") not in (None, expected_prompt) or versions.get("model") not in (None, run["model_id"]):
                raise IntegrityViolationError("final model/prompt differs from the immutable run")
        original = row["result_json"].encode("utf-8")
        receipt = {"schema_version": receipt_schema, "final_artifact": pin.to_dict(),
                   "run_id": run_id, "event_id": event_id, "input_hash": event.input_hash,
                   "job_id": row["job_id"], "attempt_id": row["attempt_id"],
                   "original_result_sha256": hashlib.sha256(original).hexdigest(),
                   "original_result_bytes": len(original), "compacted_at": compacted_at}
        if summary_not_needed and expected_prompt == EXTRACTIVE_PROMPT_VERSION:
            # A source-only skip has no model tasks/report. Retain this bounded
            # original outcome rather than inventing completed model work.
            receipt['summary_not_needed'] = True
        if row['job_id'] == summary:
            from .narrative_summary_execution import extract_summary_execution
            try:
                execution = extract_summary_execution(result.result)
            except (TypeError, ValueError) as exc:
                raise IntegrityViolationError('summary execution is invalid') from exc
            if requires_execution and execution is None:
                raise IntegrityViolationError('v5 summary execution is missing')
            if execution is not None:
                # Keep only the bounded reference audit, never another summary
                # body. The final canonical bundle remains its sole authority.
                receipt['execution'] = execution
        # The outer envelope retains metrics, outcome, error and logical effect IDs.
        value = result.to_dict()
        value["result"] = receipt
        changes.append((row["attempt_id"], canonical_json(value)))
    if markers and changes:
        raise IntegrityViolationError("terminal compaction markers are incomplete")
    if not changes:
        return TerminalCompactionResult(scope, 0, before, before, True)
    if not write:
        return None
    for attempt_id, payload in changes:
        connection.execute("UPDATE attempts SET result_json=? WHERE attempt_id=?", (payload, attempt_id))
    after = sum(len(payload.encode("utf-8")) for _, payload in changes)
    return TerminalCompactionResult(scope, len(changes), before, after)
