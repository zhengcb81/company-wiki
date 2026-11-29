"""Read capabilities needed by source resolution and verified reads."""

from __future__ import annotations

from typing import Any, Protocol, TYPE_CHECKING

from company_wiki.source_contract import SourceProcessingDescriptor, SourceReadBudgetPort, SourceRef

from .location_read_contract import FilingReuseObservation
from .models import CatalogConfig, RankedSourceLocation
from .source_request import SourceRequest

if TYPE_CHECKING:
    from .reader import CatalogReader


class FilingCandidateIndex(Protocol):
    def query_filing_candidates(
        self, *, document_kind: str, source_statuses: tuple[str, ...],
        identity_tokens: tuple[str, ...], after_document_id: str | None,
        published_on_or_before: str | None, limit: int,
    ) -> list[dict[str, Any]]: ...


class CatalogReadAccess(FilingCandidateIndex, Protocol):
    @property
    def config(self) -> CatalogConfig: ...

    @property
    def reader(self) -> CatalogReader: ...

    def source_location_candidates(
        self, document_id: str, source_id: str,
    ) -> tuple[RankedSourceLocation, ...]: ...

    def processing_descriptor(self, ref: SourceRef) -> SourceProcessingDescriptor | None: ...

    def verify_reusable_filing(
        self, ref: SourceRef, *, request: SourceRequest, metadata: dict[str, Any],
        budget: SourceReadBudgetPort,
    ) -> FilingReuseObservation: ...
