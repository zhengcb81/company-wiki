"""Verified parser values and ports for pathless processed-document reads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from company_wiki.source_contract import SourceChunkSink, SourceProcessingDescriptor, VerifiedContent, VerifiedVersionReceipt


@dataclass(frozen=True)
class ProcessedParseOutcome:
    """Parser result in the stable unit vocabulary used by the endpoint."""

    parser_name: str
    parser_version: str
    status: str
    quality_flags: tuple[str, ...]
    coverage_complete: bool | None
    page_count: int | None
    errors: tuple[str, ...]
    reason: str | None
    units: tuple[dict[str, Any], ...]


class ProcessedParseSessionPort(SourceChunkSink, Protocol):
    """Parser-owned staging session for a source reader's verified stream."""

    def parse_verified(
        self, receipt: VerifiedVersionReceipt,
    ) -> ProcessedParseOutcome: ...

    def close(self) -> None: ...


class ProcessedDocumentParserPort(Protocol):
    """Public parser interface; it receives verified values, never storage."""

    def requires_verified_content(
        self, descriptor: SourceProcessingDescriptor,
    ) -> bool: ...

    def parse_verified_content(
        self, content: VerifiedContent, descriptor: SourceProcessingDescriptor,
    ) -> ProcessedParseOutcome: ...

    def begin_stream(
        self, descriptor: SourceProcessingDescriptor,
    ) -> ProcessedParseSessionPort: ...


__all__ = ["ProcessedDocumentParserPort", "ProcessedParseOutcome", "ProcessedParseSessionPort"]
