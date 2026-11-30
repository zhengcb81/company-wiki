"""Compose one local source reader and the separate catalog capabilities."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from company_wiki.source_catalog import SourceCatalog, SourceVersionReader, load_catalog_config
from company_wiki.source_catalog.narrative_batch_access import CatalogNarrativeFiles, CatalogNarrativePublication
from company_wiki.source_catalog.narrative_official_json import bind_projection_loader

from .narrative_batch_ports import BatchCatalogPorts
from .narrative_batch_preparation import check_preparation_deadline

__all__ = ["open_local_batch_ports"]


@contextmanager
def open_local_batch_ports(
    *, project_root: Path, catalog_config_path: Path, deadline: float,
) -> Iterator[BatchCatalogPorts]:
    config = load_catalog_config(catalog_config_path, project_root=project_root)
    check_preparation_deadline(deadline)
    catalog = SourceCatalog(config)
    try:
        reader = SourceVersionReader(catalog)
        yield BatchCatalogPorts(
            reader=reader,
            replay_reader=reader,
            projection_loader=bind_projection_loader(catalog),
            storage=CatalogNarrativeFiles(config),
            publication=CatalogNarrativePublication(config),
        )
    finally:
        catalog.close()
