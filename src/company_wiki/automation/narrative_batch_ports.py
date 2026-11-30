"""Published source-side capabilities for the finite narrative coordinator."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TYPE_CHECKING

from .narrative_batch_preparation import BatchSourceReader

if TYPE_CHECKING:
    from .narrative_transport import NarrativeTransportSource
    from company_wiki.source_catalog.narrative_artifact_store import (
        NarrativeArtifactReader,
        NarrativeArtifactStore,
        NarrativeObjectWritePolicy,
    )
    from company_wiki.source_catalog.narrative_official_json import ProjectionLoader

__all__ = ["BatchCatalogPorts", "BatchCatalogStorage", "BatchPortsFactory", "BatchPublication"]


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
