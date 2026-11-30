"""Stateless source-only ingest boundary for canonical upstream contracts."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .document_model import ParserResult
from .source_contract import (
    AnnouncementCollectionReceipt,
    SourceExportBundle,
    SourceManifest,
)


class IngestContractError(ValueError):
    """Raised when an ingest request violates the source-only boundary."""


class IngestSourceMismatchError(IngestContractError):
    """Raised when parser output is attached to a different source."""


def _require_sequence(value: Any, field_name: str) -> Sequence[Any]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise TypeError(f"{field_name} must be a sequence")
    return value


class IngestService:
    """Verify immutable raw input and publish deterministic source evidence."""

    def __init__(self, *, root: Path):
        if not isinstance(root, Path):
            raise TypeError("root must be pathlib.Path")
        resolved = root.resolve(strict=True)
        if not resolved.is_dir():
            raise IngestContractError("root must be an existing directory")
        self._root = resolved

    def ingest(
        self,
        *,
        manifest: SourceManifest,
        parser_results: Sequence[ParserResult],
        base: SourceExportBundle | None = None,
    ) -> SourceExportBundle:
        """Bind parser results to one manifest and build a read-only export."""

        if not isinstance(manifest, SourceManifest):
            raise TypeError("manifest must be SourceManifest")
        results = _require_sequence(parser_results, "parser_results")
        if not all(isinstance(item, ParserResult) for item in results):
            raise TypeError("parser_results must contain ParserResult values")

        mismatched = sorted(
            {item.source_id for item in results if item.source_id != manifest.source_id}
        )
        if mismatched:
            raise IngestSourceMismatchError(
                "parser result source_id does not match the supplied manifest"
            )

        return SourceExportBundle.build(
            root=self._root,
            manifests=(manifest,),
            evidence_spans=tuple(item.to_evidence_span() for item in results),
            base=base,
        )

    def ingest_announcement(
        self,
        *,
        receipt: AnnouncementCollectionReceipt,
        parser_results: Sequence[ParserResult],
        base: SourceExportBundle | None = None,
    ) -> SourceExportBundle:
        """Validate a canonical announcement receipt and ingest its manifest."""

        if not isinstance(receipt, AnnouncementCollectionReceipt):
            raise TypeError("receipt must be AnnouncementCollectionReceipt")
        validated = AnnouncementCollectionReceipt.from_dict(receipt.to_dict())
        return self.ingest(
            manifest=validated.manifest,
            parser_results=parser_results,
            base=base,
        )


__all__ = [
    "IngestContractError",
    "IngestService",
    "IngestSourceMismatchError",
    "ParserResult",
]
