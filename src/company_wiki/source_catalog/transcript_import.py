"""Validate and canonically store one earnings-transcript tool result."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from company_wiki.source_contract import SourceRef

from .acquisition_contracts import DownloadCandidate, DownloadReceipt
from .canonical_writer import (
    CanonicalImportError,
    CanonicalImportResult,
    CanonicalImportStatus,
    CanonicalSourceWriter,
)
from .read_budget import ReadBudget
from .source_request import SourceRequest
from .transcript_text_extract import (
    TranscriptMaterial,
    TranscriptMaterialError,
    extract_transcript_material,
)
from .transcript_projection_scope import TranscriptScopeIndex
from .transcript_projection import ReadTranscriptView, publish_selected_transcript_view
from .transcript_tool_contract import (
    MAX_PROVIDER_PAYLOAD_BYTES,
    MAX_TOOL_RESULT_BYTES,
    TranscriptToolContractError,
    ValidatedTranscriptPayload,
    parse_transcript_tool_result,
)


class TranscriptImportError(ValueError):
    """The tool result is invalid or cannot be safely stored as canonical raw."""


@dataclass(frozen=True)
class TranscriptImportResult:
    canonical_import: CanonicalImportResult
    material: TranscriptMaterial
    provider_payload_sha256: str
    provider_extraction_version: str
    provider_content_verification: str


@dataclass(frozen=True)
class SelectedTranscriptImport:
    source_ref: SourceRef
    canonical_status: str
    selected: ReadTranscriptView


def _check_time(retrieved_at: str, now: str) -> None:
    try:
        retrieved = datetime.strptime(retrieved_at, "%Y-%m-%dT%H:%M:%SZ")
        checked = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError) as exc:
        raise TranscriptImportError("invalid acquisition timestamp") from exc
    if retrieved > checked:
        raise TranscriptImportError("tool result retrieval time is in the future")


def _stage_original(
    writer: CanonicalSourceWriter, original: bytes, mime_type: str
) -> Path:
    root = writer.staging_root
    root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir() or root.is_symlink():
        raise TranscriptImportError("allocated staging root is unsafe")
    suffix = {
        "text/plain": ".txt",
        "application/json": ".json",
    }.get(mime_type, ".html")
    fd, path_text = tempfile.mkstemp(prefix="transcript-", suffix=suffix, dir=root)
    with open(fd, "wb", closefd=True) as stream:
        stream.write(original)
        stream.flush()
    return Path(path_text)


def _remove_staged(staged: Path, root: Path) -> None:
    if not staged.exists():
        return
    if staged.is_symlink():
        raise TranscriptImportError("refusing to remove unsafe staged path")
    try:
        resolved = staged.resolve(strict=True)
        resolved.relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise TranscriptImportError("staged path escaped its temporary root") from exc
    resolved.unlink()


def _validate_import_context(
    request: SourceRequest,
    candidate: DownloadCandidate,
    writer: CanonicalSourceWriter,
) -> None:
    if not isinstance(request, SourceRequest):
        raise TranscriptImportError("request is required")
    if not isinstance(candidate, DownloadCandidate):
        raise TranscriptImportError("candidate is required")
    if not isinstance(writer, CanonicalSourceWriter):
        raise TranscriptImportError("canonical writer is required")
    if request.document_kind != "investor_call_transcript":
        raise TranscriptImportError("request is not for an earnings transcript")


def _validated_payload(
    raw_result: bytes | str, request: SourceRequest, candidate: DownloadCandidate,
    writer: CanonicalSourceWriter, now: str, max_original_bytes: int,
) -> ValidatedTranscriptPayload:
    _validate_import_context(request, candidate, writer)
    try:
        payload = parse_transcript_tool_result(
            raw_result, request=request, candidate=candidate, max_bytes=max_original_bytes,
        )
    except TranscriptToolContractError as exc:
        raise TranscriptImportError(str(exc)) from exc
    _check_time(payload.retrieved_at, now)
    return payload


def import_transcript_tool_result(
    raw_result: bytes | str,
    *,
    request: SourceRequest,
    candidate: DownloadCandidate,
    writer: CanonicalSourceWriter,
    now: str,
    max_original_bytes: int = MAX_PROVIDER_PAYLOAD_BYTES,
) -> TranscriptImportResult:
    """Check source, period and bytes, then save the unchanged original once.

    The caller has already chosen the exact company and period and invoked the
    transcript provider. This importer needs no per-document authorization
    receipt or provider policy file; it still validates that the returned
    document matches that request and candidate before writing anything.
    """
    payload = _validated_payload(raw_result, request, candidate, writer, now, max_original_bytes)
    # Import wire v2 carries the listing in its adapter payload. Promote it
    # only once the transcript contract has bound it to the request and tool
    # result, so the canonical writer sees the same verified listing.
    if candidate.security_id is None:
        candidate = replace(candidate, security_id=payload.security_id)
    try:
        material = extract_transcript_material(
            payload.original, mime_type=payload.mime_type,
            max_original_bytes=max_original_bytes, max_lines=len(payload.original),
        )
    except TranscriptMaterialError as exc:
        raise TranscriptImportError(str(exc)) from exc
    # The ET /2 original and its provider-selected body can have different scopes.
    # FMP's original record is already checked by the JSON contract owner. For
    # other carriers, matching our replayable text proves the same bytes.
    if payload.json_content_verified:
        provider_content_verification = "verified_json_field"
    elif (material.text_sha256, material.text_byte_size) == (payload.canonical_content_sha256, payload.content_bytes):
        provider_content_verification = "verified_source_material"
    else:
        provider_content_verification = "provider_reported"

    staged = _stage_original(writer, payload.original, payload.mime_type)
    receipt = DownloadReceipt(
        candidate_id=candidate.candidate_id,
        provider=candidate.provider,
        provider_document_id=candidate.provider_document_id,
        source_url=candidate.source_url,
        staged_path=str(staged),
        content_sha256=payload.provider_payload_sha256,
        byte_size=len(payload.original),
        mime_type=payload.mime_type,
        retrieved_at=payload.retrieved_at,
        http_status=payload.http_status,
        adapter_name=payload.adapter_name,
        adapter_version=payload.adapter_version,
        etag=candidate.etag,
        last_modified=candidate.last_modified,
    )
    try:
        imported = writer.import_staged(
            request,
            candidate,
            receipt,
            provenance_extensions={
                "transcript_acquisition": {
                    "schema_version": "transcript-acquisition-audit/2",
                    "provider_payload_sha256": payload.provider_payload_sha256,
                    "provider_extraction_version": payload.extraction_version,
                    "effective_url": payload.effective_url,
                    "http_status": payload.http_status,
                    "retrieved_at": payload.retrieved_at,
                    "derived_extractor_version": material.extractor_version,
                    "derived_text_sha256": material.text_sha256,
                    "derived_text_bytes": material.text_byte_size,
                    "provider_content_verification": provider_content_verification,
                    "call_date": payload.call_date,
                    "publication_date": payload.publication_date,
                    "as_of_cutoff_verified": payload.as_of_cutoff_verified,
                    "provider_canonical_content_sha256": payload.canonical_content_sha256,
                    "provider_canonical_content_bytes": payload.content_bytes,
                }
            },
        )
    except CanonicalImportError as exc:
        raise TranscriptImportError(str(exc)) from exc
    finally:
        if staged.exists():
            _remove_staged(staged, writer.staging_root)

    if imported.source_id != material.original_source_id:
        raise TranscriptImportError(
            "canonical source identity differs from original transcript bytes"
        )
    return TranscriptImportResult(
        canonical_import=imported,
        material=material,
        provider_payload_sha256=payload.provider_payload_sha256,
        provider_extraction_version=payload.extraction_version,
        provider_content_verification=provider_content_verification,
    )


def import_selected_transcript_tool_result(
    raw_result: bytes | str, *, request: SourceRequest, candidate: DownloadCandidate,
    writer: CanonicalSourceWriter, now: str, max_original_bytes: int = MAX_PROVIDER_PAYLOAD_BYTES,
) -> SelectedTranscriptImport:
    """Adopt the verified capture and selected view entirely inside CWP."""
    payload = _validated_payload(raw_result, request, candidate, writer, now, max_original_bytes)
    selected = payload.selected_record
    if selected is None or payload.exchange is None:
        raise TranscriptImportError("selected FMP transcript record and its listing are required")
    scope = TranscriptScopeIndex(writer.catalog, request=request, exchange=payload.exchange)
    scope.mark_pending(record_key=selected.key, parent_sha=payload.provider_payload_sha256)

    status = "reused_existing"
    try:
        source_ref = writer.source_ref_for_import(request, candidate, payload.provider_payload_sha256)
    except CanonicalImportError:
        staged = _stage_original(writer, payload.original, payload.mime_type)
        try:
            imported = writer.import_shared_original_staged(
                request_id=request.request_id, document_kind=request.document_kind,
                title="FMP earnings transcript response", source_url=candidate.source_url,
                publisher="Financial Modeling Prep", provider="fmp",
                staged_path=staged, content_sha256=payload.provider_payload_sha256,
                byte_size=len(payload.original), mime_type=payload.mime_type,
                retrieved_at=payload.retrieved_at,
                adapter_name=payload.adapter_name, adapter_version=payload.adapter_version,
                capture_receipt={},
                provenance_extensions={
                    "transcript_acquisition": {
                        "schema_version": "transcript-acquisition-audit/2",
                        "provider_payload_sha256": payload.provider_payload_sha256,
                        "provider_extraction_version": payload.extraction_version,
                        "effective_url": payload.effective_url,
                        "http_status": payload.http_status,
                        "retrieved_at": payload.retrieved_at,
                    }
                },
            )
        except CanonicalImportError as exc:
            raise TranscriptImportError(str(exc)) from exc
        finally:
            if staged.exists():
                _remove_staged(staged, writer.staging_root)
        source_ref = imported.source_ref
        if imported.status is CanonicalImportStatus.IMPORTED_NEW:
            status = "imported_new"

    view = publish_selected_transcript_view(
        writer.catalog, source_ref, request=request, selected=selected,
        budget=ReadBudget(max_bytes=max_original_bytes), listing=scope.listing,
    )
    scope.publish(view.view)
    return SelectedTranscriptImport(source_ref, status, view)


__all__ = [
    "MAX_PROVIDER_PAYLOAD_BYTES",
    "MAX_TOOL_RESULT_BYTES",
    "TranscriptImportError",
    "SelectedTranscriptImport",
    "TranscriptImportResult",
    "import_selected_transcript_tool_result",
    "import_transcript_tool_result",
]
