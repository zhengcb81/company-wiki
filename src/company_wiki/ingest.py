"""Public source-only canonical ingest entry point."""

from __future__ import annotations

from .canonical_ingest import (
    IngestContractError,
    IngestService,
    IngestSourceMismatchError,
    ParserResult,
)

__all__ = [
    "IngestContractError",
    "IngestService",
    "IngestSourceMismatchError",
    "ParserResult",
]
