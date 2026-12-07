"""Composed public SourceCatalog: storage owner plus reader and fact-write capabilities.

Callers that need only the storage owner (local resolution or explicit reader
composition) use ``service.SourceCatalog`` without loading ``source_reader``
or ``assertion_service``.  Published callers construct the composed
``SourceCatalog`` here via ``company_wiki.source_catalog.SourceCatalog``.
"""

from __future__ import annotations

from typing import Any

import company_wiki.source_catalog.assertion_service as assertion_service
import company_wiki.source_catalog.source_reader as source_reader

from .models import CatalogConfig
from .service import SourceCatalog as CatalogStorageOwner


def _build_version_reader(owner: CatalogStorageOwner) -> source_reader.SourceVersionReader:
    return source_reader.SourceVersionReader(owner)


def _record_source_facts(
    owner: CatalogStorageOwner,
    *,
    ref: Any,
    facts: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    return assertion_service.record_source_facts(
        owner, ref=ref, facts=facts, evidence=evidence,
    )


class SourceCatalog(CatalogStorageOwner):
    """Public source catalog with its version reader and source-fact writer composed."""

    def __init__(self, config: CatalogConfig) -> None:
        super().__init__(
            config,
            version_reader_factory=_build_version_reader,
            source_fact_recorder=_record_source_facts,
        )


__all__ = ["SourceCatalog"]
