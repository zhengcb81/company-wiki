"""AUTO-2 AutomationStore: explicit-path, transactional, idempotent persistence.

This module depends on the Python standard library and intra-AUTO persistence
contracts. Neutral final-artifact pins own source identity and effect targets.
It does not import the legacy
scheduler, read configuration/environment variables, spawn threads, or open a
default database path.
"""

from __future__ import annotations

import sqlite3
import json
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from company_wiki.id_scope import normalize_id_scope

from . import attempt_repo, effect_repo, event_repo, job_repo, narrative_run_repo
from .attempt_lifecycle import NarrativeAttemptLifecycle
from .dag_persistence import DAGPutResult
from .migrations import (
    BackupHook,
    SchemaReport,
    inspect_schema,
    migrate_database,
    validate_database,
)
from .effect_repo import EffectDelivery as EffectDelivery
from .execution_snapshot import ExecutionSnapshot, load_execution_snapshot
from .idempotency import PutResult as PutResult
from .models import (
    ClaimedWork,
    Effect,
    EffectStatus,
    Event,
    HandlerOutcome,
    HandlerResult,
    Job,
    JobStatus,
    MaterializedDAG,
    Attempt,
    OutboxLease,
    ReapedAttempt,
    RuntimeGate,
    RuntimeState,
    require_utc_timestamp,
    require_sha256,
    validate_job_transition,
)
from .store_errors import (
    AutomationStoreError as AutomationStoreError,
    InvalidStorePathError as InvalidStorePathError,
    StoreBusyError as StoreBusyError,
    IntegrityViolationError as IntegrityViolationError,
    TerminalResultCompactedError as TerminalResultCompactedError,
    IdempotencyConflictError as IdempotencyConflictError,
    RecordNotFoundError as RecordNotFoundError,
    ConcurrentUpdateError as ConcurrentUpdateError,
    CorruptRecordError as CorruptRecordError,
    RuntimeGateClosedError as RuntimeGateClosedError,
    RuntimeGenerationError as RuntimeGenerationError,
    LeaseLostError as LeaseLostError,
)
from .store_transactions import (
    set_runtime_gate as _set_runtime_gate_in_transaction,
    read_runtime_gate,
)
from .terminal_receipt_contracts import (
    FinalArtifactPin, TerminalCompactionResult,
    is_terminal_receipt, terminal_job_scope,
)

from .unit_of_work import UnitOfWork

T = TypeVar("T")


# --------------------------------------------------------------------------- #
# Store read results.
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Explicit column lists (AUTO-2.20).
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Row-to-model mappers (private, one per type).
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# AutomationStore.
# --------------------------------------------------------------------------- #
class AutomationStore:
    def __init__(
        self,
        db_path: Path,
        *,
        timeout_seconds: float = 30.0,
        backup_hook: BackupHook | None = None,
        migrate: bool = True,
    ) -> None:
        if not isinstance(db_path, Path):
            raise TypeError("db_path must be a pathlib.Path instance")
        if db_path.name == ":memory:" or str(db_path) == ":memory:":
            raise InvalidStorePathError(":memory: databases are not supported")
        if db_path.name == "":
            raise InvalidStorePathError("db_path must include a database file name")
        if not db_path.parent.is_dir():
            raise InvalidStorePathError(
                f"parent directory does not exist; refusing to mkdir: {db_path.parent}"
            )
        if not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive number")
        self._db_path = db_path
        self._timeout = float(timeout_seconds)
        self._unit_of_work = UnitOfWork(db_path, timeout_seconds=self._timeout)
        self._attempt_listener = NarrativeAttemptLifecycle()
        if migrate:
            migrate_database(db_path, backup_hook=backup_hook)
        else:
            inspect_schema(db_path)

    @property
    def db_path(self) -> Path:
        return self._db_path

    def schema_report(self) -> SchemaReport:
        return validate_database(self._db_path)

    # -- Runtime gate ----------------------------------------------------- #

    def read_runtime_gate(self) -> RuntimeGate:
        conn = self._read_connection()
        try:
            try:
                return read_runtime_gate(conn)
            except (RuntimeGateClosedError, TypeError, ValueError):
                return RuntimeGate(
                    RuntimeState.PAUSED, 1, "1970-01-01T00:00:00Z"
                )
        finally:
            conn.close()

    def set_runtime_gate(
        self, desired_state: RuntimeState, *, updated_at: str,
        expected_generation: int | None = None,
    ) -> RuntimeGate:
        if not isinstance(desired_state, RuntimeState):
            raise TypeError("desired_state must be RuntimeState")
        RuntimeGate(desired_state, 1, updated_at)
        if expected_generation is not None and (type(expected_generation) is not int or expected_generation < 1):
            raise ValueError("expected_generation must be a positive integer")

        return self._write_transaction(lambda conn: _set_runtime_gate_in_transaction(
            conn, desired_state, updated_at=updated_at, expected_generation=expected_generation,
        ))

    # -- connection helpers ------------------------------------------------ #

    def _read_connection(self, *, snapshot: bool = False) -> sqlite3.Connection:
        if snapshot:
            return self._unit_of_work.open_snapshot_reader()
        return self._unit_of_work.open_reader()

    def _write_transaction(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        return self._unit_of_work.write(
            operation, busy_message=f"database locked after {self._timeout}s timeout",
        )

    def read_execution_snapshot(
        self, claimed: ClaimedWork, *, now: str
    ) -> ExecutionSnapshot:
        """Read event, claim and direct dependency results from one DB view."""
        conn = self._read_connection(snapshot=True)
        try:
            return load_execution_snapshot(conn, claimed, now=now)
        except sqlite3.OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise StoreBusyError(
                    f"database locked after {self._timeout}s timeout"
                ) from exc
            raise
        finally:
            conn.close()

    # -- Event CRUD -------------------------------------------------------- #

    def put_event(self, value: Event) -> PutResult[Event]:
        return self._write_transaction(lambda connection: event_repo.put_event(connection, value))

    def get_event(self, event_id: str) -> Event | None:
        return self._unit_of_work.read(lambda connection: event_repo.get_event(connection, event_id))

    def list_events(self, *, event_type: str | None = None) -> tuple[Event, ...]:
        """Read events in occurrence order, breaking ties by event ID."""
        return self._unit_of_work.read(lambda connection: event_repo.list_events(connection, event_type=event_type))

    def get_event_by_identity(
        self, event_type: str, subject_type: str, subject_id: str,
        input_hash: str, policy_version: str,
    ) -> Event | None:
        return self._unit_of_work.read(lambda connection: event_repo.get_event_by_identity(
            connection, event_type, subject_type, subject_id, input_hash, policy_version,
        ))

    # -- Job CRUD ---------------------------------------------------------- #

    def put_job(self, value: Job) -> PutResult[Job]:
        return self._write_transaction(lambda connection: job_repo.put_job(connection, value))

    def get_job(self, job_id: str) -> Job | None:
        return self._unit_of_work.read(lambda connection: job_repo.get_job(connection, job_id))

    def get_job_by_key(self, job_key: str) -> Job | None:
        return self._unit_of_work.read(lambda connection: job_repo.get_job_by_key(connection, job_key))

    def list_jobs(
        self, *, status: JobStatus | None = None,
        job_ids: tuple[str, ...] | None = None,
        event_ids: tuple[str, ...] | None = None,
    ) -> tuple[Job, ...]:
        """Select finite scopes in SQL; explicit empty scopes select nothing."""
        if job_ids == () or event_ids == ():
            return ()
        return self._unit_of_work.read(lambda connection: job_repo.list_jobs(
            connection, status=status, job_ids=job_ids, event_ids=event_ids,
        ))

    def has_running_jobs_outside_scope(self, job_ids: tuple[str, ...]) -> bool:
        return self._unit_of_work.read(lambda connection: job_repo.has_running_jobs_outside_scope(
            connection, job_ids,
        ))

    # -- Job dependency ---------------------------------------------------- #

    def add_job_dependency(
        self, job_id: str, depends_on_job_id: str,
        required_status: JobStatus = JobStatus.SUCCEEDED,
    ) -> bool:
        if required_status is not JobStatus.SUCCEEDED:
            raise IntegrityViolationError(
                f"required_status must be SUCCEEDED, got {required_status.value}"
            )
        if job_id == depends_on_job_id:
            raise IntegrityViolationError("self-dependency is not allowed")
        return self._write_transaction(lambda connection: job_repo.add_job_dependency(
            connection, job_id, depends_on_job_id, required_status,
        ))

    def list_job_dependencies(self, job_id: str) -> tuple[tuple[str, str], ...]:
        return self._unit_of_work.read(lambda connection: job_repo.list_job_dependencies(connection, job_id))

    def materialize_dag(self, event: Event, dag: MaterializedDAG) -> DAGPutResult:
        """Persist one deterministic DAG and all dependency edges atomically."""
        if not isinstance(event, Event) or not isinstance(dag, MaterializedDAG):
            raise TypeError("event and dag must use automation model types")
        return self._write_transaction(lambda connection: job_repo.materialize_dag(connection, event, dag))

    # -- Attempt CRUD ------------------------------------------------------ #

    def put_attempt(self, value: Attempt) -> PutResult[Attempt]:
        return self._write_transaction(lambda connection: attempt_repo.put_attempt(connection, value))

    def get_attempt(self, attempt_id: str) -> Attempt | None:
        return self._unit_of_work.read(lambda connection: attempt_repo.get_attempt(connection, attempt_id))

    def list_attempts(self, job_id: str) -> tuple[Attempt, ...]:
        return self._unit_of_work.read(lambda connection: attempt_repo.list_attempts(connection, job_id))

    # -- Atomic worker operations ---------------------------------------- #

    def claim_next_ready(
        self, *, worker_id: str, attempt_id: str, lease_token: str, now: str,
        lease_until: str, expected_generation: int,
        allowed_job_types: tuple[str, ...] | None = None,
        allowed_job_ids: tuple[str, ...] | None = None,
    ) -> ClaimedWork | None:
        allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if allowed_job_ids == () or (allowed_job_types is not None and not allowed_job_types):
            return None
        # A no-work poll is a WAL read. Repeat the selection under the writer
        # before claiming because another worker can win after this snapshot.
        available = self._unit_of_work.read(lambda connection: attempt_repo.next_claimable_job(
            connection, now=now, expected_generation=expected_generation,
            allowed_job_types=allowed_job_types, allowed_job_ids=allowed_job_ids,
        ) is not None)
        if not available:
            return None
        return self._write_transaction(lambda connection: attempt_repo.claim_next_ready(
            connection, worker_id=worker_id, attempt_id=attempt_id, lease_token=lease_token,
            now=now, lease_until=lease_until, expected_generation=expected_generation,
            allowed_job_types=allowed_job_types, allowed_job_ids=allowed_job_ids,
        ))

    def heartbeat_attempt(
        self, *, attempt_id: str, lease_token: str, runtime_generation: int, now: str, lease_until: str,
    ) -> Attempt:
        return self._write_transaction(lambda connection: attempt_repo.heartbeat_attempt(
            connection, attempt_id=attempt_id, lease_token=lease_token,
            runtime_generation=runtime_generation, now=now, lease_until=lease_until,
        ))

    def retry_paid_narrative_summary(
        self, *, run_id: str, job_id: str, request_sha256: str, now: str,
        expected_generation: int,
    ) -> tuple[str, ...]:
        """Requeue an exact paid operation without altering its attempts or fees."""
        require_utc_timestamp(now)
        require_sha256(request_sha256, field_name="request_sha256")
        return self._write_transaction(lambda connection: narrative_run_repo.requeue_paid_summary(
            connection, run_id=run_id, job_id=job_id, request_sha256=request_sha256,
            now=now, expected_generation=expected_generation,
        ))

    def finish_attempt(
        self,
        *,
        attempt_id: str,
        lease_token: str,
        runtime_generation: int,
        finished_at: str,
        result: HandlerResult,
        retry_not_before: str | None = None,
        outbox_not_before: str | None = None,
        failure_observation: str | None = None,
    ) -> Attempt:
        if not isinstance(result, HandlerResult):
            raise TypeError("result must be HandlerResult")
        if result.outcome is HandlerOutcome.BLOCKED_HUMAN:
            # Legacy callers remain decodable, but cannot create a new manual
            # gate. Preserve the complete result/error/metrics in this attempt.
            result = HandlerResult(
                outcome=HandlerOutcome.TERMINAL_FAILURE, result=dict(result.result),
                artifacts=result.artifacts, effects=result.effects,
                metrics=result.metrics, error=result.error,
            )

        return self._write_transaction(lambda connection: attempt_repo.finish_attempt(
            connection, listener=self._attempt_listener, attempt_id=attempt_id, lease_token=lease_token,
            runtime_generation=runtime_generation, finished_at=finished_at, result=result,
            retry_not_before=retry_not_before, outbox_not_before=outbox_not_before,
            failure_observation=failure_observation,
        ))

    def promote_ready_jobs(
        self, *, now: str, allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[str, ...]:
        allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if allowed_job_ids == ():
            return ()
        if not self._unit_of_work.read(lambda connection: job_repo.has_pending_transitions(
            connection, now=now, allowed_job_ids=allowed_job_ids,
        )):
            return ()
        return self._write_transaction(lambda connection: job_repo.promote_ready_jobs(
            connection,
            now=now, allowed_job_ids=allowed_job_ids,
        ))

    def reap_expired_attempts(
        self, *, now: str, allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[str, ...]:
        return tuple(attempt.attempt_id for attempt in self.reap_expired_attempt_outcomes(
            now=now, allowed_job_ids=allowed_job_ids,
        ))

    def reap_expired_attempt_outcomes(
        self, *, now: str, allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[ReapedAttempt, ...]:
        """Return the original attempts and their dispositions after the recovery commits."""
        allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if allowed_job_ids == ():
            return ()
        require_utc_timestamp(now)
        if not self._unit_of_work.read(lambda connection: attempt_repo.has_expired_attempts(
            connection, now=now, allowed_job_ids=allowed_job_ids,
        )):
            return ()
        return self._write_transaction(lambda connection: attempt_repo.reap_expired_attempt_outcomes(
            connection, now=now, allowed_job_ids=allowed_job_ids,
        ))

    def pending_worker_feedback(
        self, *, allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[tuple[str, str, str], ...]:
        """Return original job/attempt/payload values without opening business work."""
        allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if allowed_job_ids == ():
            return ()
        return self._unit_of_work.read(lambda connection: attempt_repo.pending_worker_feedback(
            connection, allowed_job_ids=allowed_job_ids,
        ))

    def ack_worker_feedback(self, job_id: str, attempt_id: str, payload: str) -> bool:
        return self._write_transaction(lambda connection: attempt_repo.ack_worker_feedback(
            connection, job_id, attempt_id, payload,
        ))

    # -- Effect CRUD ------------------------------------------------------- #

    def put_effect(self, value: Effect) -> PutResult[Effect]:
        return self._write_transaction(lambda connection: effect_repo.put_effect(connection, value))

    def get_effect(self, effect_id: str) -> Effect | None:
        return self._unit_of_work.read(lambda connection: effect_repo.get_effect(connection, effect_id))

    def result_for_effect(self, effect_id: str) -> HandlerResult:
        """Return the single successful attempt result that emitted an effect."""
        effect = self.get_effect(effect_id)
        if effect is None:
            raise RecordNotFoundError(f"effect {effect_id!r} not found")

        matches: list[HandlerResult] = []
        for attempt in self.list_attempts(effect.job_id):
            if attempt.result_json is None:
                continue
            try:
                result = HandlerResult.from_dict(json.loads(attempt.result_json))
            except (KeyError, TypeError, ValueError) as exc:
                raise IntegrityViolationError(
                    f"attempt result for effect {effect_id!r} is invalid"
                ) from exc
            emitted = [item for item in result.effects if item.effect_id == effect_id]
            if not emitted:
                continue
            if is_terminal_receipt(result.result):
                raise TerminalResultCompactedError(
                    f"effect {effect_id!r} has a terminal receipt; read its exact final artifact"
                )
            if result.outcome is not HandlerOutcome.SUCCEEDED or len(emitted) != 1:
                raise IntegrityViolationError(
                    f"attempt result for effect {effect_id!r} is inconsistent"
                )
            original_effect = emitted[0]
            immutable_fields = (
                "effect_id",
                "effect_key",
                "job_id",
                "effect_type",
                "target",
                "before_hash",
                "intended_after_hash",
                "created_at",
            )
            if any(
                getattr(original_effect, name) != getattr(effect, name)
                for name in immutable_fields
            ) or (
                original_effect.status
                not in {EffectStatus.PLANNED, EffectStatus.PENDING}
                or original_effect.actual_after_hash is not None
                or original_effect.verified_at is not None
            ):
                raise IntegrityViolationError(
                    f"attempt result does not match stored effect {effect_id!r}"
                )
            if (
                effect.status is EffectStatus.VERIFIED
                and (
                    effect.actual_after_hash != effect.intended_after_hash
                    or effect.verified_at is None
                )
            ):
                raise IntegrityViolationError(
                    f"verified effect {effect_id!r} has an invalid result hash"
                )
            matches.append(result)

        if len(matches) != 1:
            raise IntegrityViolationError(
                f"expected one attempt result for effect {effect_id!r}; found {len(matches)}"
            )
        return matches[0]

    def compact_terminal_narrative_jobs(
        self, *, job_ids: tuple[str, ...], final_artifact: FinalArtifactPin, compacted_at: str,
    ) -> TerminalCompactionResult:
        """Replace terminal intermediate bodies, after the application proves visibility.

        This AUTO-only transaction cannot independently inspect Catalog bytes.
        ``terminal_receipts`` owns that proof and its short catalog lock.
        """
        scope = terminal_job_scope(job_ids)
        if not scope:
            return TerminalCompactionResult((), 0, 0, 0)
        if not isinstance(final_artifact, FinalArtifactPin):
            raise TypeError("final_artifact must be FinalArtifactPin")
        require_utc_timestamp(compacted_at)
        repeat = self._unit_of_work.read(
            lambda connection: narrative_run_repo.compact_terminal_narrative(
                connection, scope, final_artifact, compacted_at, write=False,
            ),
            snapshot=True,
        )
        if repeat is not None:
            return repeat
        result = self._write_transaction(lambda connection: narrative_run_repo.compact_terminal_narrative(
            connection, scope, final_artifact, compacted_at, write=True,
        ))
        assert result is not None
        return result

    def get_effect_by_key(self, effect_key: str) -> Effect | None:
        return self._unit_of_work.read(lambda connection: effect_repo.get_effect_by_key(connection, effect_key))

    def list_effects(self, job_id: str) -> tuple[Effect, ...]:
        return self._unit_of_work.read(lambda connection: effect_repo.list_effects(connection, job_id))

    def effect_ids_for_jobs(
        self, allowed_job_ids: tuple[str, ...], *, effect_type: str,
    ) -> tuple[str, ...]:
        """Map a batch to effect IDs in one read, without catalog/AUTO coupling."""
        scope = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if scope is None:
            raise TypeError("allowed_job_ids must be a tuple")
        if not isinstance(effect_type, str) or not effect_type or effect_type.strip() != effect_type:
            raise ValueError("effect_type must be a non-empty name")
        if not scope:
            return ()
        return self._unit_of_work.read(lambda connection: effect_repo.effect_ids_for_jobs(
            connection, scope, effect_type=effect_type,
        ))

    def effect_deliveries_for_jobs(self, job_ids: tuple[str, ...]) -> tuple[EffectDelivery, ...]:
        """Observe the given jobs' effect and outbox states in one read-only snapshot."""
        if not job_ids:
            return ()
        return self._unit_of_work.read(lambda connection: effect_repo.effect_deliveries_for_jobs(connection, job_ids))

    # -- Job CAS transition (batch 3 skeleton) ----------------------------- #

    def transition_job(
        self, job_id: str, *, expected: JobStatus, target: JobStatus, updated_at: str,
        error_code: str | None = None, error_detail: str | None = None,
    ) -> Job:
        validate_job_transition(expected, target)
        return self._write_transaction(lambda connection: job_repo.compare_and_set_status(
            connection, job_id, expected=expected, target=target, updated_at=updated_at,
            error_code=error_code, error_detail=error_detail,
        ))

    # -- Outbox CRUD (written in same txn as job transition) --------------- #

    def put_outbox_entry(
        self,
        outbox_id: str,
        effect_id: str,
        payload_json: str,
        status: str,
        not_before: str,
    ) -> None:
        """Insert an outbox entry (called within a write transaction)."""
        self._write_transaction(lambda connection: effect_repo.put_outbox_entry(
            connection, outbox_id, effect_id, payload_json, status, not_before,
        ))

    def get_outbox_entry(self, outbox_id: str) -> dict | None:
        return self._unit_of_work.read(lambda connection: effect_repo.get_outbox_entry(connection, outbox_id))

    def list_outbox_entries(
        self, *, status: str | None = None, limit: int = 100,
        allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[dict, ...]:
        """Read optional job scope through effect foreign keys before LIMIT."""
        scope = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if scope == ():
            return ()
        return self._unit_of_work.read(lambda connection: effect_repo.list_outbox_entries(
            connection, status=status, limit=limit, scope=scope,
        ))

    def claim_next_outbox(
        self,
        *,
        worker_id: str,
        lease_token: str,
        now: str,
        lease_until: str,
        expected_generation: int,
        allowed_effect_types: tuple[str, ...] | None = None,
        allowed_job_ids: tuple[str, ...] | None = None,
    ) -> OutboxLease | None:
        allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        if allowed_job_ids == ():
            return None
        if not worker_id or not lease_token:
            raise ValueError("worker_id and lease_token must not be empty")
        if lease_until < now:
            raise ValueError("outbox lease_until must not be before now")
        if allowed_effect_types is not None:
            allowed_effect_types = tuple(dict.fromkeys(allowed_effect_types))
            if not allowed_effect_types or any(
                not isinstance(value, str) or not value or value.strip() != value
                for value in allowed_effect_types
            ):
                raise ValueError("allowed_effect_types must contain non-empty names")

        # A no-work poll is a WAL read. Repeat the selection under the writer
        # before claiming because another worker can win after this snapshot.
        if not self._unit_of_work.read(
            lambda connection: effect_repo.has_claimable_outbox(
                connection,
                now=now,
                expected_generation=expected_generation,
                allowed_effect_types=allowed_effect_types,
                allowed_job_ids=allowed_job_ids,
            )
        ):
            return None

        return self._write_transaction(lambda connection: effect_repo.claim_next_outbox(
            connection,
            worker_id=worker_id, lease_token=lease_token, now=now,
            lease_until=lease_until, expected_generation=expected_generation, allowed_effect_types=allowed_effect_types,
            allowed_job_ids=allowed_job_ids,
        ))

    def ack_outbox(
        self,
        *,
        outbox_id: str,
        lease_token: str,
        runtime_generation: int,
        verified_at: str,
        actual_after_hash: str,
    ) -> Job:
        require_sha256(actual_after_hash, field_name="actual_after_hash")

        return self._write_transaction(lambda connection: effect_repo.ack_outbox(
            connection,
            outbox_id=outbox_id, lease_token=lease_token, runtime_generation=runtime_generation,
            verified_at=verified_at, actual_after_hash=actual_after_hash,
        ))

    def retry_outbox(
        self,
        *,
        outbox_id: str,
        lease_token: str,
        runtime_generation: int,
        now: str,
        not_before: str,
        error: str,
        max_attempts: int,
    ) -> dict:
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")

        return self._write_transaction(lambda connection: effect_repo.retry_outbox(
            connection,
            outbox_id=outbox_id, lease_token=lease_token, runtime_generation=runtime_generation,
            now=now, not_before=not_before, error=error,
            max_attempts=max_attempts,
        ))


__all__ = [
    "AutomationStore",
    "EffectDelivery",
    "PutResult",
    "DAGPutResult",
    "AutomationStoreError",
    "InvalidStorePathError",
    "StoreBusyError",
    "IntegrityViolationError",
    "TerminalResultCompactedError",
    "IdempotencyConflictError",
    "RecordNotFoundError",
    "ConcurrentUpdateError",
    "CorruptRecordError",
    "RuntimeGateClosedError",
    "RuntimeGenerationError",
    "LeaseLostError",
]
