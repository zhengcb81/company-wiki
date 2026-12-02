"""Page through a storage-owned candidate superset for domain qualification."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .catalog_read_port import FilingCandidateIndex


def iter_identity_filing_candidates(
    catalog: FilingCandidateIndex, *, document_kind: str, identity_tokens: tuple[str, ...],
    published_on_or_before: str | None = None,
    source_statuses: tuple[str, ...] = ("active",),
) -> Iterator[dict[str, Any]]:
    """Page through an issuer's candidate superset in stable document-ID order."""
    page_size = 1000
    cursor = None
    while True:
        page = catalog.query_filing_candidates(
            document_kind=document_kind, source_statuses=source_statuses,
            identity_tokens=identity_tokens, after_document_id=cursor,
            published_on_or_before=published_on_or_before, limit=page_size,
        )
        yield from page
        if len(page) < page_size:
            return
        cursor = page[-1]["document_id"]
