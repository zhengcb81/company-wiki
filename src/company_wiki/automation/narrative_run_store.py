"""Immutable narrative runs and conservative attempt accounting in the AUTO DB.

No provider call, automatic reservation expiry, CSV meter or body is stored here.
Admission and accounting use the existing database transaction/lease boundaries.
"""

from __future__ import annotations

from pathlib import Path
import json
import sqlite3
from typing import Callable, TypeVar, TYPE_CHECKING

from company_wiki.id_scope import normalize_id_scope
from company_wiki.file_mutex import os_file_mutex

from . import migrations
from .models import (HandlerOutcome, HandlerResult, RuntimeGate, RuntimeState, canonical_json, canonical_json_hash,
                     require_canonical_json, require_sha256, require_utc_timestamp)
from .narrative_run_binding import (
    NarrativeRunError, RunConflictError, RunScopeError,
    job_prompt_versions as _job_prompt_versions, model_prompt_version,
    require_run_name as _name,
)
from .narrative_accounting_values import (
    FinalOutputOwnerUnresolved as FinalOutputOwnerUnresolved,
    ModelUsage as ModelUsage,
    ReservationAdmission as ReservationAdmission,
    ReservationConflictError as ReservationConflictError,
    ReservationRecord as ReservationRecord,
    RunBudgetExceededError as RunBudgetExceededError,
    RunBudgetSnapshot as RunBudgetSnapshot,
    RunOwnershipError as RunOwnershipError,
    RunRecord as RunRecord,
    StorageBudgetExceeded as StorageBudgetExceeded,
    require_sqlite_integer as _integer,
)
from .narrative_run_transactions import (
    RESERVATION_COLUMNS as _RESERVATION_COLUMNS,
    base_generation as _base_generation,
    block_run as _block,
    final_generations as _final_generation_rows,
    freeze_select_generation_in_transaction as freeze_select_generation_in_transaction,
    price_usage as _price,
    read_budget as _budget,
    read_reservation as _reservation,
    read_run as _run,
    require_reservation as _required_reservation,
    require_run as _required_run,
    settle_failed_summary_output_in_transaction as settle_failed_summary_output_in_transaction,
    settle_output as _settle_output_in_transaction,
)
from .store_errors import ConcurrentUpdateError, LeaseLostError
from .store_transactions import read_runtime_gate, require_active_attempt, set_runtime_gate
from .unit_of_work import UnitOfWork


if TYPE_CHECKING:
    from .terminal_receipt_contracts import FinalArtifactPin


T = TypeVar("T")


class NarrativeRunStore:
    """Read an initialized current AUTO database; never initialize or migrate it."""

    def __init__(self, db_path: Path) -> None:
        report = migrations.inspect_schema(db_path)
        if report.user_version != migrations.SCHEMA_VERSION:
            raise NarrativeRunError(
                "run store requires an explicitly migrated current AUTO database"
            )
        self.db_path = db_path
        self._unit_of_work = UnitOfWork(db_path)

    @classmethod
    def read_existing_run(cls, db_path: Path, run_id: str) -> RunRecord | None:
        """Inspect the prior run before the coordinator's additive upgrade.

        The v5 run/binding/accounting schema is unchanged by v6's nullable
        selection column. Pure preparation therefore reads that history
        without migrating or re-signing it. AutomationStore remains the sole
        migration owner before any job or accounting mutation.
        """
        report = migrations.inspect_schema(db_path)
        if report.user_version not in {5, 6, 7, migrations.SCHEMA_VERSION}:
            raise NarrativeRunError("run history requires an explicitly migrated AUTO database")
        connection = migrations.open_readonly_connection(db_path)
        try:
            return _run(connection, run_id)
        finally:
            connection.close()

    def _read(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        return self._unit_of_work.read(operation)

    def _write(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        return self._unit_of_work.write(operation, busy_message="AUTO run accounting database is busy")

    def get_run(self, run_id: str) -> RunRecord | None:
        return self._read(lambda connection: _run(connection, run_id))

    def storage_bytes(self, run_id: str) -> int:
        """Owned immutable bytes; unfinished puts retain their conservative bound."""
        return self._read(lambda connection: int(connection.execute(
            "SELECT COALESCE(SUM(COALESCE(created_bytes,byte_size)),0) "
            "FROM narrative_storage_allocations WHERE run_id=?", (run_id,)
        ).fetchone()[0]))

    def legacy_storage_floor(self, run_id: str) -> int | None:
        def operation(connection):
            row = connection.execute(
                "SELECT byte_size FROM narrative_storage_allocations "
                "WHERE run_id=? AND store_id='legacy-baseline' AND object_key='shared-history'",
                (run_id,),
            ).fetchone()
            return None if row is None else int(row[0])
        return self._read(operation)

    def adopt_legacy_storage_floor(self, run_id: str, byte_size: int) -> None:
        """Freeze an old shared-baseline observation once; never reinterpret it."""
        _integer(byte_size, "byte_size")
        self._write(lambda connection: connection.execute(
            "INSERT OR IGNORE INTO narrative_storage_allocations "
            "(run_id,store_id,object_key,byte_size,created_bytes) "
            "VALUES (?,'legacy-baseline','shared-history',?,?)",
            (run_id, byte_size, byte_size),
        ))

    def account_storage_write(self, *, run_id: str, store_id: str, max_bytes: int,
                              write: Callable[[Callable[[str, int], None]], tuple[str, int]]) -> str:
        """Own admission, a bounded physical write, and settlement as one scope.

        Only the short object/locator commit holds this existing OS primitive;
        HTTP and parsing happen before this call. Process death releases the
        mutex while the durable allocation remains conservatively charged.
        """
        with os_file_mutex(self.db_path.with_name(self.db_path.name + ".storage-writer.lock")):
            allocation: tuple[str, int, bool] | None = None
            def admit(key: str, size: int) -> None:
                nonlocal allocation
                if allocation is not None:
                    raise RunConflictError("one storage writer must commit one object")
                fresh = self._admit_storage_object(run_id=run_id, store_id=store_id,
                    object_key=key, byte_size=size, max_bytes=max_bytes)
                allocation = key, size, fresh
            key, created = write(admit)
            if allocation is not None:
                allocated_key, size, fresh = allocation
                if key != allocated_key or not 0 <= created <= size:
                    raise RunConflictError("storage writer differs from its allocation")
                self._settle_storage_object(run_id=run_id, store_id=store_id,
                    object_key=key, created_bytes=created, new_allocation=fresh)
            elif created != 0:
                raise RunConflictError("storage writer omitted creation admission")
            return key

    def _admit_storage_object(self, *, run_id: str, store_id: str, object_key: str,
                             byte_size: int, max_bytes: int) -> bool:
        """Persist the bounded put before filesystem I/O, atomically per run.

        Returns whether this is a new allocation. This is space accounting,
        separate from model token/fee reservations and their unknown usage.
        """
        _integer(byte_size, "byte_size")
        _integer(max_bytes, "max_bytes")
        def operation(connection):
            existing = connection.execute(
                "SELECT byte_size,created_bytes FROM narrative_storage_allocations "
                "WHERE run_id=? AND store_id=? AND object_key=?",
                (run_id, store_id, object_key),
            ).fetchone()
            if existing is not None:
                if existing[0] != byte_size:
                    raise RunConflictError("storage object changed size")
                if existing[1] is None or existing[1] > 0:
                    return False
            total = int(connection.execute(
                "SELECT COALESCE(SUM(COALESCE(created_bytes,byte_size)),0) "
                "FROM narrative_storage_allocations WHERE run_id=?", (run_id,)
            ).fetchone()[0])
            if total + byte_size > max_bytes:
                raise StorageBudgetExceeded("PERSISTENT_BYTES_EXCEEDED")
            connection.execute(
                "INSERT INTO narrative_storage_allocations "
                "(run_id,store_id,object_key,byte_size,created_bytes) VALUES (?,?,?,?,NULL) "
                "ON CONFLICT(run_id,store_id,object_key) DO UPDATE SET created_bytes=NULL",
                (run_id, store_id, object_key, byte_size),
            )
            return True
        return self._write(operation)

    def _settle_storage_object(self, *, run_id: str, store_id: str, object_key: str,
                              created_bytes: int, new_allocation: bool) -> None:
        _integer(created_bytes, "created_bytes")
        def operation(connection):
            row = connection.execute(
                "SELECT byte_size,created_bytes FROM narrative_storage_allocations "
                "WHERE run_id=? AND store_id=? AND object_key=?",
                (run_id, store_id, object_key),
            ).fetchone()
            if row is None or created_bytes > row[0]:
                raise RunConflictError("storage allocation is missing or invalid")
            # A previous writer may have created this object then crashed before
            # settlement. Finding it now cannot prove that run spent zero bytes.
            prior = (0 if new_allocation else row[0]) if row[1] is None else row[1]
            settled = max(prior, created_bytes)
            connection.execute(
                "UPDATE narrative_storage_allocations SET created_bytes=? "
                "WHERE run_id=? AND store_id=? AND object_key=?",
                (settled, run_id, store_id, object_key),
            )
        self._write(operation)

    def generation_execution_finished(
        self, run_id: str, *, unconfirmed_item_key: str | None = None
    ) -> bool:
        """Read one snapshot before releasing a generation's execution owner.

        Unfinished work and recoverable results retain the owner. For an
        implicit run, the item key also protects that item's unknown charge
        when the provider response never became verified output.
        """
        def read(connection):
            run = _run(connection, run_id)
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
            incomplete = connection.execute("""SELECT 1 FROM narrative_model_reservations m
                JOIN attempts a ON a.attempt_id=m.attempt_id
                JOIN jobs model_job ON model_job.job_id=m.job_id
                WHERE m.run_id=? AND (
                    m.usage_status='reserved' OR m.usage_settled_at IS NULL
                    OR m.output_settled_at IS NULL
                    OR (m.paid_response_json IS NOT NULL AND m.output_sha256 IS NULL)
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
        return self._read(read)

    def job_bindings(self, run_id: str) -> dict[str, tuple[str, str]]:
        """Read the immutable execution membership captured on first creation."""
        def read(connection):
            return {row["job_id"]: (row["input_hash"], row["handler_version"])
                    for row in connection.execute(
                        "SELECT job_id,input_hash,handler_version FROM narrative_run_jobs WHERE run_id=?",
                        (run_id,),
                    )}
        return self._read(read)

    def final_generations(self, run_id: str) -> dict[str, dict]:
        """Return completed select identities from the existing run membership."""
        def read(connection):
            _required_run(connection, run_id)
            return _final_generation_rows(connection, run_id=run_id)
        return self._read(read)

    def final_generation_for_job(self, job_id: str) -> dict | None:
        """Resolve select/summarize/verify through the same run and source item."""
        def read(connection):
            row = connection.execute(
                "SELECT r.run_id,j.subject_id FROM narrative_run_jobs r "
                "JOIN jobs j ON j.job_id=r.job_id WHERE r.job_id=?", (job_id,),
            ).fetchone()
            if row is None:
                return None
            return _final_generation_rows(connection, run_id=row["run_id"],
                                          item_key=row["subject_id"]).get(row["subject_id"])
        return self._read(read)

    def verified_publication_job(
        self, *, run_id: str, item_key: str, effect_id: str, artifact_sha256: str,
    ) -> str | None:
        """Bind a visible object's bytes to its original verified effect."""
        def read(connection):
            row = connection.execute("""
                SELECT job.job_id FROM effects effect
                JOIN jobs job ON job.job_id=effect.job_id
                JOIN narrative_run_jobs member ON member.job_id=job.job_id
                 AND member.input_hash=job.input_hash AND member.handler_version=job.handler_version
                WHERE effect.effect_id=? AND effect.status='verified' AND effect.actual_after_hash=?
                  AND member.run_id=? AND job.subject_id=? AND job.job_type='source.narrative_verify'
            """, (effect_id, artifact_sha256, run_id, item_key)).fetchone()
            return row["job_id"] if row else None

        return self._read(read)

    def published_model_request_sha256(
        self, verify_job_id: str, response_sha256: str,
    ) -> str | None:
        """Read the metered response bound to a verified bundle's own run item.

        The owner settles output storage only after activation. Here the
        succeeded summary and publisher's independently verified effect
        identify the final response, even during recovery before that ACK.
        """
        require_sha256(response_sha256, field_name="response_sha256")

        def read(connection):
            rows = connection.execute("""
                SELECT reservation.request_sha256
                FROM jobs verification
                JOIN narrative_run_jobs verify_binding
                  ON verify_binding.job_id=verification.job_id
                 AND verify_binding.input_hash=verification.input_hash
                 AND verify_binding.handler_version=verification.handler_version
                JOIN narrative_run_jobs summary_binding
                  ON summary_binding.run_id=verify_binding.run_id
                JOIN jobs summary ON summary.job_id=summary_binding.job_id
                 AND summary.input_hash=summary_binding.input_hash
                 AND summary.handler_version=summary_binding.handler_version
                 AND summary.subject_id=verification.subject_id
                 AND summary.created_from_event_id=verification.created_from_event_id
                JOIN narrative_model_reservations reservation
                  ON reservation.job_id=summary.job_id
                 AND reservation.run_id=verify_binding.run_id
                WHERE verification.job_id=? AND verification.job_type='source.narrative_verify'
                  AND summary.job_type='source.narrative_summarize' AND summary.status='succeeded'
                  AND reservation.response_sha256=? AND reservation.error_code IS NULL
                  AND reservation.usage_settled_at IS NOT NULL
                LIMIT 2
            """, (verify_job_id, response_sha256)).fetchall()
            if len(rows) != 1:
                return None
            digest = rows[0]["request_sha256"]
            require_sha256(digest, field_name="request_sha256")
            return digest

        return self._read(read)

    def activate_run(
        self, run_id: str, *, expected_generation: int, updated_at: str,
    ) -> RuntimeGate:
        """Bind and fence this run atomically; the coordinator holds its OS mutex.

        Creation is not ownership. An enabled generation can only be recovered
        by its recorded run, including a parent failure before the first claim.
        A recovery advances the generation so old attempts cannot finish.
        """
        _name(run_id, "run_id")
        require_utc_timestamp(updated_at)
        if type(expected_generation) is not int or expected_generation < 1:
            raise ValueError("expected_generation must be a positive integer")

        def write(connection):
            current = read_runtime_gate(connection)
            if current.control_generation != expected_generation:
                raise ConcurrentUpdateError("runtime gate generation changed")
            run = _required_run(connection, run_id)
            if (current.desired_state is RuntimeState.ENABLED
                    and run.last_runtime_generation != current.control_generation):
                raise RunOwnershipError("enabled runtime generation belongs to another or unknown run")
            gate = set_runtime_gate(
                connection, RuntimeState.ENABLED, updated_at=updated_at,
                expected_generation=expected_generation, advance_generation=True,
            )
            connection.execute(
                "UPDATE narrative_runs SET last_runtime_generation=?,updated_at=? WHERE run_id=?",
                (gate.control_generation, updated_at, run_id),
            )
            return gate

        return self._write(write)

    def run_for_job(self, job_id: str) -> RunRecord | None:
        def read(connection):
            row = connection.execute(
                "SELECT run_id FROM narrative_run_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            return _run(connection, row["run_id"]) if row else None

        return self._read(read)

    @staticmethod
    def bound_item_generation(run: RunRecord, item_key: str) -> dict | None:
        """Read causal source identity from a previously opened immutable run."""
        return _base_generation(run, item_key, absent_item_ok=True)

    def model_attempts_for_item(self, *, run_id: str, item_key: str) -> tuple[ReservationRecord, ...]:
        """Read one frozen source item's original summarize reservations."""
        def read(connection):
            run = _required_run(connection, run_id)
            if _base_generation(run, item_key) is None:
                return ()
            jobs = connection.execute("""
                SELECT job.job_id FROM jobs job
                JOIN narrative_run_jobs member ON member.job_id=job.job_id
                 AND member.input_hash=job.input_hash AND member.handler_version=job.handler_version
                WHERE member.run_id=? AND job.subject_id=?
                  AND job.job_type='source.narrative_summarize'
                LIMIT 2
            """, (run_id, item_key)).fetchall()
            if len(jobs) != 1:
                return ()
            rows = connection.execute(
                f"SELECT {_RESERVATION_COLUMNS} FROM narrative_model_reservations "
                "WHERE run_id=? AND job_id=? ORDER BY reserved_at,attempt_id",
                (run_id, jobs[0]["job_id"]),
            ).fetchall()
            return tuple(ReservationRecord(**dict(row)) for row in rows)

        return self._read(read)

    def get_reservation(self, run_id: str, attempt_id: str) -> ReservationRecord | None:
        return self._read(
            lambda connection: _reservation(connection, run_id, attempt_id)
        )

    def model_attempts_for_job(self, *, run_id: str, job_id: str) -> tuple[ReservationRecord, ...]:
        """Read one immutable operation's paid history, never a cross-run cache."""
        def read(connection):
            _required_run(connection, run_id)
            member = connection.execute("SELECT input_hash,handler_version FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
                                        (run_id, job_id)).fetchone()
            if member is None:
                raise RunScopeError("job is outside this narrative run")
            job = connection.execute("SELECT input_hash,handler_version FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if job is None or tuple(member) != tuple(job):
                raise RunConflictError("paid recovery frozen job identity differs")
            return tuple(ReservationRecord(**dict(row)) for row in connection.execute(
                f"SELECT {_RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? AND job_id=? ORDER BY reserved_at,attempt_id",
                (run_id, job_id)).fetchall())
        return self._read(read)

    def attach_paid_response(self, *, run_id: str, attempt_id: str, lease_token: str,
                             runtime_generation: int, request_sha256: str,
                             paid_response_json: str, recorded_at: str) -> ReservationRecord:
        """Attach original paid evidence, even when its worker can no longer publish.

        Token/generation identify the original reservation. This method does not
        finish a job or create an effect and never grants a current lease.
        """
        from .narrative_paid_response import PaidResponsePin
        require_utc_timestamp(recorded_at)
        pin = PaidResponsePin.from_json(paid_response_json)
        def write(connection):
            run = _required_run(connection, run_id)
            record = _required_reservation(connection, run_id, attempt_id)
            attempt = connection.execute("SELECT * FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
            if (attempt is None or attempt["job_id"] != record.job_id
                    or attempt["lease_token"] != lease_token or attempt["runtime_generation"] != runtime_generation):
                raise RunScopeError("paid response original attempt identity differs")
            prompt = model_prompt_version(run.binding_json, job_id=record.job_id, default_prompt=run.prompt_version)
            if (pin.request_sha256 != request_sha256 or record.request_sha256 != request_sha256
                    or pin.model_id != run.model_id or pin.prompt_version != prompt):
                raise ReservationConflictError("paid response request identity differs")
            if record.paid_response_json is not None:
                if record.paid_response_json != paid_response_json:
                    raise ReservationConflictError("paid response cannot replace original bytes")
                return record
            connection.execute("UPDATE narrative_model_reservations SET paid_response_json=? WHERE run_id=? AND attempt_id=?",
                               (paid_response_json, run_id, attempt_id))
            return _required_reservation(connection, run_id, attempt_id)
        return self._write(write)

    def reopen_paid_output(self, *, run_id: str, paid_attempt_id: str, current_attempt_id: str,
                           lease_token: str, runtime_generation: int, request_sha256: str,
                           verified_response_sha256: str, now: str) -> ReservationRecord:
        """Re-reserve the same failed output slot after verified paid-byte recovery."""
        from .narrative_paid_response import PaidResponsePin
        require_utc_timestamp(now)
        def write(connection):
            run = _required_run(connection, run_id)
            record = _required_reservation(connection, run_id, paid_attempt_id)
            _, job = require_active_attempt(connection, attempt_id=current_attempt_id,
                lease_token=lease_token, runtime_generation=runtime_generation, now=now)
            member = connection.execute("SELECT input_hash,handler_version FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
                                        (run_id, job.job_id)).fetchone()
            if (member is None or record.job_id != job.job_id or job.job_type != "source.narrative_summarize"
                    or (member["input_hash"], member["handler_version"]) != (job.input_hash, job.handler_version)):
                raise RunScopeError("paid recovery job binding differs")
            paid_json = record.paid_response_json
            if not isinstance(paid_json, str):
                raise ReservationConflictError("paid response has no pinned bytes")
            pin = PaidResponsePin.from_json(paid_json)
            if (record.request_sha256 != request_sha256 or pin.request_sha256 != request_sha256
                    or pin.body_sha256 != verified_response_sha256):
                raise ReservationConflictError("paid recovery verified byte binding differs")
            if (record.output_bytes != 0 or record.output_sha256 is not None
                    or connection.execute("SELECT 1 FROM effects WHERE job_id=? LIMIT 1", (job.job_id,)).fetchone()
                    or connection.execute("SELECT 1 FROM attempts WHERE job_id=? AND outcome='succeeded' LIMIT 1", (job.job_id,)).fetchone()):
                raise ReservationConflictError("paid recovery cannot reopen an active or successful output")
            budget = _budget(connection, run_id, output_reservation=(job.job_id, record.output_bytes_bound))
            if run.blocked or budget.charged_output_bytes > run.max_output_bytes:
                raise RunBudgetExceededError("paid recovery output exceeds run bound")
            connection.execute("UPDATE narrative_model_reservations SET output_bytes=NULL,output_sha256=NULL,output_settled_at=NULL WHERE run_id=? AND attempt_id=?",
                               (run_id, paid_attempt_id))
            return _required_reservation(connection, run_id, paid_attempt_id)
        return self._write(write)

    def reservations_for_run(self, run_id: str) -> tuple[ReservationRecord, ...]:
        def read(connection):
            _required_run(connection, run_id)
            rows = connection.execute(
                f"SELECT {_RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? ORDER BY attempt_id",
                (run_id,),
            ).fetchall()
            return tuple(ReservationRecord(**dict(row)) for row in rows)

        return self._read(read)

    def settle_finished_attempt_reservations(
        self, *, run_id: str, settled_at: str,
    ) -> tuple[str, ...]:
        """Mark finished attempts without a receipt unknown, keeping their charge.

        A reserved model request may have reached the provider before a worker
        died. Reconciliation therefore records uncertainty and never refunds
        the original token or cost bounds. One transaction makes retry safe if
        the coordinator loses the commit acknowledgement.
        """
        _name(run_id, "run_id")
        require_utc_timestamp(settled_at)

        def write(connection):
            _required_run(connection, run_id)
            rows = connection.execute(
                """SELECT r.attempt_id FROM narrative_model_reservations r
                   JOIN attempts a ON a.attempt_id=r.attempt_id
                   WHERE r.run_id=? AND r.usage_status='reserved'
                     AND a.finished_at IS NOT NULL ORDER BY r.attempt_id""",
                (run_id,),
            ).fetchall()
            settled = []
            for row in rows:
                changed = connection.execute(
                    """UPDATE narrative_model_reservations
                       SET usage_status='unknown',error_code='MODEL_WORKER_LOST',usage_settled_at=?
                       WHERE run_id=? AND attempt_id=? AND usage_status='reserved'
                         AND EXISTS (SELECT 1 FROM attempts a
                                     WHERE a.attempt_id=? AND a.finished_at IS NOT NULL)""",
                    (settled_at, run_id, row["attempt_id"], row["attempt_id"]),
                )
                if changed.rowcount == 1:
                    settled.append(row["attempt_id"])
            return tuple(settled)

        return self._write(write)

    def budget_snapshot(self, run_id: str) -> RunBudgetSnapshot:
        def read(connection):
            _required_run(connection, run_id)
            return _budget(connection, run_id)

        return self._read(read)

    def create_run(
        self,
        *,
        run_id: str,
        input_hash: str,
        job_ids: tuple[str, ...],
        model_id: str,
        prompt_version: str,
        pricing_version: str,
        input_micro_usd_per_million_tokens: int,
        output_micro_usd_per_million_tokens: int,
        max_tokens: int,
        max_micro_usd: int,
        max_output_bytes: int,
        created_at: str,
        binding_json: str | None = None,
    ) -> RunRecord:
        for name, value in (
            ("run_id", run_id),
            ("model_id", model_id),
            ("prompt_version", prompt_version),
            ("pricing_version", pricing_version),
        ):
            _name(value, name)
        require_sha256(input_hash, field_name="input_hash")
        require_utc_timestamp(created_at)
        if binding_json is not None:
            require_canonical_json(binding_json)
        scope = normalize_id_scope(job_ids, name="job_ids")
        if scope is None:
            raise TypeError("job_ids must be a tuple")
        scope = tuple(sorted(scope))
        job_prompt_versions = _job_prompt_versions(binding_json)
        values = dict(
            run_id=run_id,
            input_hash=input_hash,
            scope_sha256=canonical_json_hash(list(scope)),
            model_id=model_id,
            prompt_version=prompt_version,
            pricing_version=pricing_version,
            input_micro_usd_per_million_tokens=input_micro_usd_per_million_tokens,
            output_micro_usd_per_million_tokens=output_micro_usd_per_million_tokens,
            max_tokens=max_tokens,
            max_micro_usd=max_micro_usd,
            max_output_bytes=max_output_bytes,
            binding_json=binding_json,
        )
        for name, cap_value in (
            ("input_micro_usd_per_million_tokens", input_micro_usd_per_million_tokens),
            (
                "output_micro_usd_per_million_tokens",
                output_micro_usd_per_million_tokens,
            ),
            ("max_tokens", max_tokens),
            ("max_micro_usd", max_micro_usd),
            ("max_output_bytes", max_output_bytes),
        ):
            _integer(cap_value, name)

        def write(connection):
            existing = _run(connection, run_id)
            if existing is not None:
                if existing.job_ids != scope or any(
                    getattr(existing, name) != value for name, value in values.items()
                ):
                    raise RunConflictError(
                        "run identity, scope, pricing or limits differ"
                    )
                return existing
            jobs = []
            if scope:
                placeholders = ",".join("?" for _ in scope)
                jobs = connection.execute(
                    f"SELECT job_id,input_hash,handler_version,job_type FROM jobs WHERE job_id IN ({placeholders})",
                    scope,
                ).fetchall()
                if len(jobs) != len(scope):
                    raise RunScopeError("run scope contains a missing job")
                if connection.execute(
                    f"SELECT 1 FROM narrative_run_jobs WHERE job_id IN ({placeholders}) LIMIT 1",
                    scope,
                ).fetchone():
                    raise RunConflictError(
                        "a job already belongs to another budget run"
                    )
            if job_prompt_versions is not None:
                model_job_ids = {
                    job["job_id"] for job in jobs
                    if job["job_type"] == "source.narrative_summarize"
                }
                if set(job_prompt_versions) != model_job_ids:
                    raise RunScopeError(
                        "job prompt binding must exactly cover scoped model jobs"
                    )
            columns = tuple(values)
            connection.execute(
                f"INSERT INTO narrative_runs ({','.join(columns)},state,created_at,updated_at) VALUES ({','.join('?' for _ in columns)},'open',?,?)",
                tuple(values.values()) + (created_at, created_at),
            )
            for job in jobs:
                connection.execute(
                    "INSERT INTO narrative_run_jobs (run_id,job_id,input_hash,handler_version) VALUES (?,?,?,?)",
                    (run_id, job["job_id"], job["input_hash"], job["handler_version"]),
                )
            return _required_run(connection, run_id)

        return self._write(write)

    def reserve_model_attempt(
        self,
        *,
        run_id: str,
        job_id: str,
        attempt_id: str,
        lease_token: str,
        runtime_generation: int,
        request_sha256: str,
        model_id: str,
        prompt_version: str,
        pricing_version: str,
        input_tokens_bound: int,
        max_output_tokens: int,
        output_bytes_bound: int,
        now: str,
    ) -> ReservationAdmission:
        require_sha256(request_sha256, field_name="request_sha256")
        require_utc_timestamp(now)
        for name, value in (
            ("input_tokens_bound", input_tokens_bound),
            ("max_output_tokens", max_output_tokens),
            ("output_bytes_bound", output_bytes_bound),
        ):
            _integer(value, name)
        _integer(input_tokens_bound + max_output_tokens, "reserved_tokens")

        def write(connection):
            run = _required_run(connection, run_id)
            expected_prompt = model_prompt_version(
                run.binding_json, job_id=job_id, default_prompt=run.prompt_version,
            )
            if (model_id, prompt_version, pricing_version) != (
                run.model_id,
                expected_prompt,
                run.pricing_version,
            ):
                raise RunConflictError(
                    "model, prompt or pricing differs from the immutable run"
                )
            membership = connection.execute(
                "SELECT input_hash,handler_version FROM narrative_run_jobs WHERE run_id=? AND job_id=?",
                (run_id, job_id),
            ).fetchone()
            if membership is None:
                raise RunScopeError("job is outside the immutable run scope")
            attempt = connection.execute(
                "SELECT job_id,lease_token,runtime_generation FROM attempts WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone()
            if attempt is None or attempt["job_id"] != job_id:
                raise RunScopeError("attempt and scoped job differ")
            if (
                attempt["lease_token"] != lease_token
                or attempt["runtime_generation"] != runtime_generation
            ):
                raise LeaseLostError("reservation attempt token or generation differs")
            cost = _price(run, input_tokens_bound, max_output_tokens)
            existing = _reservation(connection, run_id, attempt_id)
            if existing is not None:
                if (
                    existing.job_id,
                    existing.request_sha256,
                    existing.input_tokens_bound,
                    existing.max_output_tokens,
                    existing.output_bytes_bound,
                    existing.reserved_micro_usd,
                ) != (
                    job_id,
                    request_sha256,
                    input_tokens_bound,
                    max_output_tokens,
                    output_bytes_bound,
                    cost,
                ):
                    raise ReservationConflictError(
                        "attempt reservation differs from its original request or bounds"
                    )
                return ReservationAdmission(existing, False, False)
            _, job = require_active_attempt(
                connection,
                attempt_id=attempt_id,
                lease_token=lease_token,
                runtime_generation=runtime_generation,
                now=now,
            )
            if (job.input_hash, job.handler_version) != (
                membership["input_hash"],
                membership["handler_version"],
            ):
                raise RunConflictError("scoped job input or handler version changed")
            base = _base_generation(run, job.subject_id)
            if (base is not None and base.get("execution_versions", {}).get("selector") == "0.9.0"
                    and not _final_generation_rows(connection, run_id=run_id, item_key=job.subject_id)):
                raise RunConflictError("MODEL_SELECTION_NOT_FROZEN")
            budget = _budget(connection, run_id, output_reservation=(job_id, output_bytes_bound))
            if (
                run.blocked
                or budget.charged_tokens + input_tokens_bound + max_output_tokens
                > run.max_tokens
                or budget.charged_micro_usd + cost > run.max_micro_usd
                or budget.charged_output_bytes > run.max_output_bytes
            ):
                raise RunBudgetExceededError(
                    "run is blocked or this request exceeds its remaining budget"
                )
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
                    cost,
                    now,
                ),
            )
            return ReservationAdmission(
                _required_reservation(connection, run_id, attempt_id), True, True
            )

        return self._write(write)

    def settle_model_usage(
        self,
        *,
        run_id: str,
        attempt_id: str,
        usage: ModelUsage | None,
        response_sha256: str | None,
        error_code: str | None,
        settled_at: str,
    ) -> ReservationRecord:
        require_utc_timestamp(settled_at)
        if usage is not None and not isinstance(usage, ModelUsage):
            raise TypeError("usage must be ModelUsage or None")
        if response_sha256 is not None:
            require_sha256(response_sha256, field_name="response_sha256")
        if error_code is not None:
            _name(error_code, "error_code")

        def write(connection):
            run = _required_run(connection, run_id)
            record = _required_reservation(connection, run_id, attempt_id)
            status = "known" if usage is not None else "unknown"
            counts = (
                (
                    usage.input_tokens,
                    usage.output_tokens,
                    _price(run, usage.input_tokens, usage.output_tokens),
                )
                if usage
                else (None, None, None)
            )
            values = (status, *counts, response_sha256, error_code)
            previous = (
                record.usage_status,
                record.input_tokens,
                record.output_tokens,
                record.estimated_micro_usd,
                record.response_sha256,
                record.error_code,
            )
            if record.usage_status == "known" or (
                record.usage_status == "unknown" and status == "unknown"
            ):
                if previous != values:
                    raise ReservationConflictError(
                        "attempt usage receipt conflicts with the durable receipt"
                    )
                return record
            connection.execute(
                "UPDATE narrative_model_reservations SET usage_status=?,input_tokens=?,output_tokens=?,estimated_micro_usd=?,response_sha256=?,error_code=?,usage_settled_at=? WHERE run_id=? AND attempt_id=?",
                values + (settled_at, run_id, attempt_id),
            )
            settled = _required_reservation(connection, run_id, attempt_id)
            if usage is not None and (
                usage.input_tokens > record.input_tokens_bound
                or usage.output_tokens > record.max_output_tokens
                or settled.charged_micro_usd > record.reserved_micro_usd
            ):
                _block(
                    connection, run_id, "MODEL_USAGE_EXCEEDS_RESERVATION", settled_at
                )
            return settled

        return self._write(write)

    def settle_output(
        self,
        *,
        run_id: str,
        attempt_id: str,
        output_bytes: int,
        output_sha256: str | None,
        settled_at: str,
    ) -> ReservationRecord:
        _integer(output_bytes, "output_bytes")
        require_utc_timestamp(settled_at)
        if output_sha256 is not None:
            require_sha256(output_sha256, field_name="output_sha256")
        if (output_bytes > 0) != (output_sha256 is not None):
            raise ValueError(
                "positive final output bytes require a hash; zero output must have no hash"
            )

        return self._write(lambda connection: _settle_output_in_transaction(
            connection, run_id=run_id, attempt_id=attempt_id, output_bytes=output_bytes,
            output_sha256=output_sha256, settled_at=settled_at))

    def settle_published_summary_output(
        self, *, run_id: str, summary_job_id: str, verify_job_id: str,
        final_artifact: FinalArtifactPin, settled_at: str,
    ) -> ReservationRecord | None:
        """Settle only the model operation actually used by the final DAG.

        The application has opened the exact visible artifact. AUTO proves its
        acknowledged effect and successful summary in this same transaction.
        A retry's failed zero output is immutable; it is never another final
        output owner merely because the provider call had no transport error.
        """
        from .terminal_receipt_contracts import FinalArtifactPin
        if not isinstance(final_artifact, FinalArtifactPin):
            raise TypeError("final_artifact must be FinalArtifactPin")
        require_utc_timestamp(settled_at)

        def write(connection):
            run = _required_run(connection, run_id)
            pin = final_artifact
            jobs = {}
            for job_id, kind in ((summary_job_id, "source.narrative_summarize"),
                                 (verify_job_id, "source.narrative_verify")):
                row = connection.execute(
                    "SELECT j.job_id,j.job_type,j.status,j.created_from_event_id,j.input_hash,"
                    "j.handler_version,r.input_hash AS frozen_input,r.handler_version AS frozen_handler "
                    "FROM jobs j JOIN narrative_run_jobs r ON r.job_id=j.job_id "
                    "WHERE r.run_id=? AND j.job_id=?", (run_id, job_id),
                ).fetchone()
                if (row is None or row["job_type"] != kind or row["status"] != "succeeded"
                        or (row["input_hash"], row["handler_version"]) !=
                        (row["frozen_input"], row["frozen_handler"])):
                    raise RunScopeError("published output does not own its immutable run jobs")
                jobs[kind] = row
            if (jobs["source.narrative_summarize"]["created_from_event_id"] !=
                    jobs["source.narrative_verify"]["created_from_event_id"] or not connection.execute(
                        "SELECT 1 FROM job_dependencies WHERE job_id=? AND depends_on_job_id=? "
                        "AND required_status='succeeded'", (verify_job_id, summary_job_id)).fetchone()):
                raise RunScopeError("verification did not depend on this summary")
            effect = connection.execute(
                "SELECT job_id,effect_type,target,status,intended_after_hash,actual_after_hash,verified_at "
                "FROM effects WHERE effect_id=?", (pin.effect_id,),
            ).fetchone()
            if (effect is None or tuple(effect)[:6] != (verify_job_id, "narrative_bundle.publish",
                    pin.effect_target, "verified", pin.artifact_sha256, pin.artifact_sha256)
                    or effect["verified_at"] is None or not connection.execute(
                        "SELECT 1 FROM outbox WHERE effect_id=? AND status='delivered' "
                        "AND lease_token IS NULL AND lease_until IS NULL", (pin.effect_id,)).fetchone()):
                raise ReservationConflictError("published output does not match its acknowledged final effect")
            results = {}
            for job_id in (summary_job_id, verify_job_id):
                row = connection.execute(
                    "SELECT attempt_id,outcome,finished_at,result_json FROM attempts WHERE job_id=? "
                    "ORDER BY attempt_no DESC,attempt_id DESC LIMIT 1", (job_id,),
                ).fetchone()
                if row is None or row["outcome"] != "succeeded" or row["finished_at"] is None:
                    raise RunConflictError("published DAG has no final successful attempt")
                try:
                    result = HandlerResult.from_dict(json.loads(row["result_json"]))
                except (TypeError, ValueError) as exc:
                    raise RunConflictError("published DAG result is invalid") from exc
                if result.outcome is not HandlerOutcome.SUCCEEDED or result.error is not None:
                    raise RunConflictError("published DAG result is not successful")
                results[job_id] = (row["attempt_id"], result)
            summary_attempt_id, summary_result = results[summary_job_id]
            _, verified = results[verify_job_id]
            from .terminal_receipt_contracts import is_terminal_receipt
            compacted = is_terminal_receipt(verified.result)
            if compacted != is_terminal_receipt(summary_result.result):
                raise RunConflictError("published DAG compaction is incomplete")
            if compacted:
                for job_id, (attempt_id, result) in results.items():
                    if (dict(result.result.get("final_artifact", {})) != pin.to_dict()
                            or result.result.get("run_id") != run_id
                            or result.result.get("job_id") != job_id
                            or result.result.get("attempt_id") != attempt_id):
                        raise ReservationConflictError("compacted output is bound to a different final pin")
            else:
                body = canonical_json(verified.to_dict()["result"]).encode("utf-8")
                import hashlib
                if (len(body), hashlib.sha256(body).hexdigest()) != (pin.byte_size, pin.artifact_sha256):
                    raise ReservationConflictError("verification result differs from exact final bytes")
                if len(verified.effects) != 1 or verified.effects[0].effect_id != pin.effect_id:
                    raise RunConflictError("successful verification did not emit the final effect")
            records = tuple(ReservationRecord(**dict(row)) for row in connection.execute(
                f"SELECT {_RESERVATION_COLUMNS} FROM narrative_model_reservations WHERE run_id=? AND job_id=?",
                (run_id, summary_job_id)).fetchall())
            if compacted:
                if not records:
                    return None  # Source-only skip / historical unmetered handler.
                matching = [r for r in records if (r.output_bytes, r.output_sha256) ==
                            (pin.byte_size, pin.artifact_sha256)]
                if len(matching) != 1:
                    raise FinalOutputOwnerUnresolved("compacted output has no unique durable final owner")
                return matching[0]
            from .narrative_summary_execution import parse_summary_job_result
            try:
                summary = parse_summary_job_result(summary_result.result)
            except (TypeError, ValueError) as exc:
                raise RunConflictError("successful summary result is invalid") from exc
            summary_wire = summary.to_dict()
            if verified.to_dict()["result"].get("summary") != {
                    key: summary_wire[key] for key in ("status", "translate", "draft", "model")}:
                raise RunConflictError("verification consumed a different successful summary")
            if not records:
                return None  # Existing unmetered runtime remains readable.
            expected_prompt = model_prompt_version(run.binding_json, job_id=summary_job_id,
                                                   default_prompt=run.prompt_version)
            if (summary.model is None or summary.model.model_id != run.model_id
                    or summary.model.prompt_version != expected_prompt):
                raise RunConflictError("final model identity differs from its immutable run")
            # A successful attempt with its own provider receipt owns that
            # operation. This is not a choice of the latest reservation.
            own = next((r for r in records if r.attempt_id == summary_attempt_id), None)
            if (own is not None and own.error_code is None
                    and own.response_sha256 == summary.model.response_sha256):
                owner = own
            else:
                # Ordinary paid recovery admits exactly one prior paid pin.
                # Multiple historical operations are deliberately not guessed
                # from a coincidentally equal response SHA.
                from .narrative_paid_response import PaidResponsePin, PaidResponseError
                charged = [r for r in records if not (
                    r.usage_status == "known" and r.input_tokens == r.output_tokens == 0
                    and r.paid_response_json is None and r.response_sha256 is None)]
                if len(charged) != 1:
                    raise FinalOutputOwnerUnresolved("successful summary has no provable paid output owner")
                owner = charged[0]
                paid_response_json = owner.paid_response_json
                if paid_response_json is None:
                    raise FinalOutputOwnerUnresolved("successful summary has no provable paid output owner")
                try:
                    paid_pin = PaidResponsePin.from_json(paid_response_json)
                except PaidResponseError as exc:
                    raise FinalOutputOwnerUnresolved("paid replay pin is invalid") from exc
                if (owner.error_code is not None or owner.response_sha256 != summary.model.response_sha256
                        or paid_pin.request_sha256 != owner.request_sha256
                        or paid_pin.model_id != run.model_id or paid_pin.prompt_version != expected_prompt):
                    raise FinalOutputOwnerUnresolved("paid replay does not prove the final output owner")
            if any(r.output_bytes and r.attempt_id != owner.attempt_id for r in records):
                raise ReservationConflictError("another operation already owns this final output")
            if owner.output_bytes == 0:
                raise FinalOutputOwnerUnresolved("legacy final belongs to an immutable failed output slot")
            return _settle_output_in_transaction(connection, run_id=run_id,
                attempt_id=owner.attempt_id, output_bytes=pin.byte_size,
                output_sha256=pin.artifact_sha256, settled_at=settled_at)

        return self._write(write)

    def block_run(self, run_id: str, *, error_code: str, updated_at: str) -> RunRecord:
        _name(error_code, "error_code")
        require_utc_timestamp(updated_at)

        def write(connection):
            _required_run(connection, run_id)
            _block(connection, run_id, error_code, updated_at)
            return _required_run(connection, run_id)

        return self._write(write)


# Keep lazy imports from workers that started before the store extraction valid.
_freeze_select_generation_in_transaction = freeze_select_generation_in_transaction
_settle_failed_summary_output_in_transaction = settle_failed_summary_output_in_transaction


__all__ = [
    "NarrativeRunStore",
    "NarrativeRunError",
    "StorageBudgetExceeded",
    "RunConflictError",
    "RunBudgetExceededError",
    "ReservationConflictError",
    "FinalOutputOwnerUnresolved",
    "RunScopeError",
    "RunOwnershipError",
    "ModelUsage",
    "RunRecord",
    "ReservationRecord",
    "ReservationAdmission",
    "RunBudgetSnapshot",
    "freeze_select_generation_in_transaction",
    "settle_failed_summary_output_in_transaction",
]
