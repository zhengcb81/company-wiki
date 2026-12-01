"""Project one exact persisted product over a read-only capability."""

from __future__ import annotations

import json
from typing import Any, Protocol

from company_wiki.document_model import (
    NARRATIVE_BUNDLE_ROLE,
    NARRATIVE_READ_RESULT_ROLE,
    READ_RESULT_PAYLOAD_SCHEMA,
)

__all__ = ["PersistedNarrativeReader", "read_persisted_narrative_result"]


class _OriginalReference(Protocol):
    @property
    def document_id(self) -> str: ...
    @property
    def source_id(self) -> str: ...
    @property
    def content_sha256(self) -> str: ...


class _ProductReference(Protocol):
    @property
    def source_ref(self) -> _OriginalReference: ...
    @property
    def role(self) -> str: ...
    @property
    def artifact_version_id(self) -> str: ...
    @property
    def artifact_sha256(self) -> str: ...
    @property
    def byte_size(self) -> int: ...

    def to_dict(self) -> dict[str, Any]: ...


class _ArtifactVersion(Protocol):
    @property
    def artifact_version_id(self) -> str: ...


class PersistedNarrativeReader(Protocol):
    """The native artifact implementation verifies the requested version and bytes."""

    def read_exact(
        self, *, artifact_version_id: str, document_id: str, source_id: str,
        source_sha256: str, expected_sha256: str, expected_size: int,
    ) -> tuple[_ArtifactVersion, bytes]: ...

    def read_exact_read_result(
        self, *, artifact_version_id: str, document_id: str, source_id: str,
        source_sha256: str, expected_sha256: str, expected_size: int,
    ) -> tuple[_ArtifactVersion, bytes]: ...


def read_persisted_narrative_result(
    reader: PersistedNarrativeReader, result_ref: _ProductReference,
) -> dict[str, Any]:
    """Build the existing result wire without owning catalog or storage lifetime."""
    ref = result_ref.source_ref
    bundle_version: _ArtifactVersion | None = None
    data = b""
    if result_ref.role == NARRATIVE_READ_RESULT_ROLE:
        _, data = reader.read_exact_read_result(
            artifact_version_id=result_ref.artifact_version_id,
            document_id=ref.document_id,
            source_id=ref.source_id,
            source_sha256=ref.content_sha256,
            expected_sha256=result_ref.artifact_sha256,
            expected_size=result_ref.byte_size,
        )
    else:
        bundle_version, _ = reader.read_exact(
            artifact_version_id=result_ref.artifact_version_id,
            document_id=ref.document_id,
            source_id=ref.source_id,
            source_sha256=ref.content_sha256,
            expected_sha256=result_ref.artifact_sha256,
            expected_size=result_ref.byte_size,
        )
    if result_ref.role == NARRATIVE_BUNDLE_ROLE:
        assert bundle_version is not None
        return {
            "schema_version": "cwp-bundle-reference/1",
            "result_ref": result_ref.to_dict(),
            "artifact_version_id": bundle_version.artifact_version_id,
            "note": "bundle_read_via_narrative_transport",
        }
    payload = json.loads(data.decode("utf-8"))
    return {
        "schema_version": READ_RESULT_PAYLOAD_SCHEMA,
        "result_ref": result_ref.to_dict(),
        "artifact_version_id": result_ref.artifact_version_id,
        "source_metadata": payload.get("source_metadata"),
        "parser": payload.get("parser"),
        "selector": payload.get("selector"),
        "selection": payload.get("selection"),
        "evidence_spans": payload.get("evidence_spans", []),
        "reading_level": payload.get("reading_level"),
        "model_requests": payload.get("model_requests", 0),
    }
