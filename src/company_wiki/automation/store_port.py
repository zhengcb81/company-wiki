"""The published AUTO store surface consumed by automation collaborators.

The scheduler, the narrative effect dispatcher and the finite narrative batch
all read and write through this port. Keeping it in one Protocol lets an
in-memory owner drive the same code paths without constructing the sqlite
implementation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, TYPE_CHECKING

if TYPE_CHECKING:
    from .dag_persistence import DAGPutResult
    from .effect_repo import EffectDelivery
    from .idempotency import PutResult
    from .models import (
        Attempt, Effect, Event, HandlerResult, Job, JobStatus, MaterializedDAG,
        OutboxLease, RuntimeGate, RuntimeState,
    )

__all__ = ["AutomationStorePort"]


class AutomationStorePort(Protocol):
    """Every store member the automation collaborators actually call."""

    @property
    def db_path(self) -> Path: ...

    def read_runtime_gate(self) -> RuntimeGate: ...

    def set_runtime_gate(
        self, desired_state: RuntimeState, *, updated_at: str,
        expected_generation: int | None = None,
    ) -> RuntimeGate: ...

    def put_event(self, value: Event) -> PutResult[Event]: ...

    def get_event(self, event_id: str) -> Event | None: ...

    def list_jobs(
        self, *, status: JobStatus | None = None,
        job_ids: tuple[str, ...] | None = None,
        event_ids: tuple[str, ...] | None = None,
    ) -> tuple[Job, ...]: ...

    def has_running_jobs_outside_scope(self, job_ids: tuple[str, ...]) -> bool: ...

    def list_attempts(self, job_id: str) -> tuple[Attempt, ...]: ...

    def retry_paid_narrative_summary(
        self, *, run_id: str, job_id: str, request_sha256: str,
        now: str, expected_generation: int,
    ) -> tuple[str, ...]: ...

    def list_effects(self, job_id: str) -> tuple[Effect, ...]: ...

    def get_effect(self, effect_id: str) -> Effect | None: ...

    def result_for_effect(self, effect_id: str) -> HandlerResult: ...

    def effect_ids_for_jobs(
        self, allowed_job_ids: tuple[str, ...], *, effect_type: str,
    ) -> tuple[str, ...]: ...

    def effect_deliveries_for_jobs(
        self, job_ids: tuple[str, ...],
    ) -> tuple[EffectDelivery, ...]: ...

    def list_outbox_entries(
        self, *, status: str | None = None, limit: int = 100,
        allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[dict, ...]: ...

    def materialize_dag(self, event: Event, dag: MaterializedDAG) -> DAGPutResult: ...

    def promote_ready_jobs(
        self, *, now: str, allowed_job_ids: tuple[str, ...] | None = None,
    ) -> tuple[str, ...]: ...

    def claim_next_outbox(
        self, *, worker_id: str, lease_token: str, now: str, lease_until: str,
        expected_generation: int, allowed_effect_types: tuple[str, ...] | None = None,
        allowed_job_ids: tuple[str, ...] | None = None,
    ) -> OutboxLease | None: ...

    def ack_outbox(
        self, *, outbox_id: str, lease_token: str, runtime_generation: int,
        verified_at: str, actual_after_hash: str,
    ) -> Job: ...

    def retry_outbox(
        self, *, outbox_id: str, lease_token: str, runtime_generation: int,
        now: str, not_before: str, error: str, max_attempts: int,
    ) -> dict: ...
