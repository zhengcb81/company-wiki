"""Local source-owner footprints and artifact publishing for narrative batches."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from company_wiki.file_usage import database_file_sizes, file_tree_bytes

from .lock import CatalogOperationLock
from .models import CatalogConfig
from .narrative_artifact_store import (
    LocalNarrativeObjectStore,
    NarrativeArtifactReader,
    NarrativeArtifactStore,
    NarrativeObjectWritePolicy,
)
from .store import CatalogStore

__all__ = ["CatalogNarrativeFiles", "CatalogNarrativePublication"]


class CatalogNarrativeFiles:
    """Read footprint facts without admitting a writer or opening a catalog."""

    __slots__ = ("__catalog_dir", "__database", "__roots")

    def __init__(self, config: CatalogConfig) -> None:
        self.__catalog_dir = config.catalog_dir
        self.__database = config.database_path
        self.__roots = tuple(root.path for root in config.roots)

    def storage_is_within(self, directory: Path) -> bool:
        directory = directory.resolve()
        return any(path.resolve().is_relative_to(directory) for path in (self.__catalog_dir, *self.__roots))

    def narrative_database_sizes(self) -> tuple[int, int, int]:
        return database_file_sizes(self.__database)

    def narrative_object_bytes(self) -> int:
        return file_tree_bytes(self.__catalog_dir / "objects")

    def legacy_narrative_generation_directory(self) -> Path:
        return self.__catalog_dir / "narrative-generations"


class CatalogNarrativePublication:
    """Open only the requested artifact role against the existing source owner."""

    __slots__ = ("__catalog_dir", "__database", "__store")

    def __init__(self, config: CatalogConfig) -> None:
        self.__database = config.database_path
        self.__catalog_dir = config.catalog_dir
        self.__store: CatalogStore | None = None

    def open_narrative_artifact_reader(self) -> NarrativeArtifactReader:
        objects = LocalNarrativeObjectStore(self.__catalog_dir)
        return NarrativeArtifactStore.for_reading(self.__database, objects)

    def open_narrative_artifact_store(
        self, *, write_policy: NarrativeObjectWritePolicy | None = None,
    ) -> NarrativeArtifactStore:
        if self.__store is None:
            self.__store = CatalogStore(self.__database)
        return NarrativeArtifactStore(
            self.__store, LocalNarrativeObjectStore(self.__catalog_dir, write_policy=write_policy),
        )

    @contextmanager
    def operation_lock(self, *, operation: str) -> Iterator[None]:
        with CatalogOperationLock(self.__catalog_dir, operation=operation):
            yield
