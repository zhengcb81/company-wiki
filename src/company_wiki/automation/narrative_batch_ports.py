"""Published source-side capabilities for the finite narrative coordinator."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TYPE_CHECKING

from .narrative_batch_preparation import BatchSourceReader
from .store_port import AutomationStorePort as BatchAutomationStore

if TYPE_CHECKING:
    from .models import RuntimeGate
    from .narrative_run_store import ReservationRecord, RunBudgetSnapshot, RunRecord
    from .narrative_transport import NarrativeTransportSource
    from .terminal_receipt_contracts import FinalArtifactPin
    from company_wiki.source_catalog.narrative_artifact_store import (
        NarrativeArtifactReader,
        NarrativeArtifactStore,
        NarrativeObjectWritePolicy,
    )
    from company_wiki.source_catalog.narrative_official_json import ProjectionLoader

__all__ = [
    "BatchAutomationStore", "BatchCatalogPorts", "BatchCatalogStorage", "BatchNarrativeRunStore",
    "BatchPortsFactory", "BatchPublication", "BatchStoreHandles", "BatchStorePorts",
]


class BatchCatalogStorage(Protocol):
    """Measure and locate this source owner's existing footprints."""

    def storage_is_within(self, directory: Path) -> bool: ...

    def narrative_database_sizes(self) -> tuple[int, int, int]: ...

    def narrative_object_bytes(self) -> int: ...

    def legacy_narrative_generation_directory(self) -> Path: ...


class BatchPublication(Protocol):
    """Intersect publication access with the existing owner lock."""

    def open_narrative_artifact_reader(self) -> NarrativeArtifactReader: ...

    def open_narrative_artifact_store(
        self, *, write_policy: NarrativeObjectWritePolicy | None = None,
    ) -> NarrativeArtifactStore: ...

    def operation_lock(self, *, operation: str) -> AbstractContextManager[None]: ...


@dataclass(frozen=True, slots=True)
class BatchCatalogPorts:
    reader: BatchSourceReader
    replay_reader: NarrativeTransportSource
    projection_loader: ProjectionLoader
    storage: BatchCatalogStorage
    publication: BatchPublication


class BatchPortsFactory(Protocol):
    def __call__(
        self, *, project_root: Path, catalog_config_path: Path, deadline: float,
    ) -> AbstractContextManager[BatchCatalogPorts]: ...


class BatchNarrativeRunStore(Protocol):
    """The narrative-run store surface one finite batch actually consumes."""

    def get_run(self, run_id: str) -> RunRecord | None: ...

    def job_bindings(self, run_id: str) -> dict[str, tuple[str, str]]: ...

    def final_generations(self, run_id: str) -> dict[str, dict]: ...

    def final_generation_for_job(self, job_id: str) -> dict | None: ...

    def published_model_request_sha256(
        self, verify_job_id: str, response_sha256: str,
    ) -> str | None: ...

    def activate_run(
        self, run_id: str, *, expected_generation: int, updated_at: str,
    ) -> RuntimeGate: ...

    def reservations_for_run(self, run_id: str) -> tuple[ReservationRecord, ...]: ...

    def settle_finished_attempt_reservations(
        self, *, run_id: str, settled_at: str,
    ) -> tuple[str, ...]: ...

    def budget_snapshot(self, run_id: str) -> RunBudgetSnapshot: ...

    def create_run(
        self, *, run_id: str, input_hash: str, job_ids: tuple[str, ...],
        model_id: str, prompt_version: str, pricing_version: str,
        input_micro_usd_per_million_tokens: int, output_micro_usd_per_million_tokens: int,
        max_tokens: int, max_micro_usd: int, max_output_bytes: int, created_at: str,
        binding_json: str | None = None,
    ) -> RunRecord: ...

    def settle_published_summary_output(
        self, *, run_id: str, summary_job_id: str, verify_job_id: str,
        final_artifact: FinalArtifactPin, settled_at: str,
    ) -> ReservationRecord | None: ...

    def block_run(
        self, run_id: str, *, error_code: str, updated_at: str,
    ) -> RunRecord: ...


@dataclass(frozen=True, slots=True)
class BatchStoreHandles:
    """The pair of store handles handed to one batch execution."""

    store: BatchAutomationStore
    runs: BatchNarrativeRunStore


class BatchStorePorts(Protocol):
    """Open the batch's AUTO/narrative stores without binding the coordinator to sqlite.

    ``read_existing_run`` is a read-only probe used before source preparation;
    ``open_existing`` and ``open_new`` follow the original lazy construction
    order so a failed preparation never creates an automation database.
    """

    def read_existing_run(self, run_id: str) -> RunRecord | None: ...

    def open_existing(self) -> BatchStoreHandles | None: ...

    def open_new(self) -> BatchStoreHandles: ...
