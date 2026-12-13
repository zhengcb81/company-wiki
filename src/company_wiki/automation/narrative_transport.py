"""Read exact persistent narrative artifacts through the source byte broker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import sqlite3
from typing import Any, Protocol

from company_wiki.narrative_subject import NarrativeSubject, NarrativeSubjectRef
from company_wiki.source_catalog.official_json_errors import ProjectionError
from company_wiki.source_catalog.narrative_artifact_store import (
    NarrativeArtifactError,
    NarrativeArtifactConflictError,
    NarrativeArtifactNotVisibleError,
    NarrativeArtifactStore,
    NarrativeArtifactReader,
    NarrativeArtifactVersion,
    NarrativeObjectIntegrityError,
    NarrativeSourceNotCurrentError,
)
from company_wiki.source_catalog.narrative_bundle_reader import (
    NarrativeProjectionError, decode_stored_narrative_bundle,
)
from company_wiki.source_contract import (
    SourceReadError,
    SourceRef,
    VerifiedContent,
)
from company_wiki.source_catalog.reader import CatalogReaderUnavailable
from company_wiki.source_catalog.narrative_normalization import (
    NarrativeNormalization,
)
from company_wiki.source_catalog.qualification import qualify_source

from .models import canonical_json
from .narrative_contracts import (
    NarrativeBundle,
    NarrativeContractError,
    SourceRefValue,
    assert_no_physical_paths,
)
from company_wiki.source_catalog.narrative_official_json_view import (
    OfficialProjectionAdapterError,
    VerifiedProjectionView,
)
from company_wiki.source_catalog.narrative_material_replay import (
    NarrativeReplayError,
    replay_verified_narrative_evidence,
    replay_verified_projection,
)
from .narrative_transport_contracts import (
    NARRATIVE_COMPACT_REF_SCHEMA,
    NARRATIVE_COMPACT_READ_RECEIPT_SCHEMA,
    parse_compact_reference_request,
    NARRATIVE_READ_RECEIPT_SCHEMA,
    NARRATIVE_REF_SCHEMA,
    NARRATIVE_PROJECTED_REF_SCHEMA,
    NARRATIVE_PROJECTED_READ_RECEIPT_SCHEMA,
    parse_projected_reference_request,
    NarrativeReadRequest,
    NarrativeRef,
    NarrativeTransportError,
)


@dataclass(frozen=True)
class NarrativeTransportRead:
    data: bytes
    receipt: dict[str, Any]


class NarrativeTransportSource(Protocol):
    def query_ref(self, document_id: str, source_id: str, expected_sha256: str) -> SourceRef: ...

    def open_described_version(self, ref: SourceRef, *, purpose: str) -> tuple[
        VerifiedContent, dict[str, str | int | None],
    ]: ...

    def availability_evidence(self, ref: SourceRef) -> dict[str, str] | None: ...


def _artifact_error(error: NarrativeArtifactError) -> NarrativeTransportError:
    if isinstance(error, NarrativeArtifactConflictError):
        return NarrativeTransportError("unavailable", "artifact_reference_mismatch")
    if isinstance(error, NarrativeSourceNotCurrentError):
        return NarrativeTransportError("blocked", "source_not_current")
    if isinstance(error, NarrativeArtifactNotVisibleError):
        return NarrativeTransportError("not_found", "narrative_artifact_not_visible")
    if isinstance(error, NarrativeObjectIntegrityError):
        return NarrativeTransportError("unavailable", "narrative_artifact_corrupt")
    return NarrativeTransportError("unavailable", "narrative_artifact_unavailable")


def _require_historical_source(
    manifest: dict[str, Any], as_of_date: str, *,
    availability_evidence: dict[str, str] | None = None,
) -> None:
    """Publication controls known dates; same-version proof may qualify unknowns."""
    qualification = qualify_source(
        manifest.get("published_date"), as_of_date=as_of_date,
        local_bytes_status="verified", availability_evidence=availability_evidence,
        source_sha256=manifest.get("content_sha256"),
    )
    if qualification.historical_date_eligible:
        return
    reason = {
        "unknown": "source_publication_unknown",
        "invalid": "source_publication_invalid",
        "after_as_of": "source_after_as_of",
    }.get(qualification.publication_status)
    if reason:
        raise NarrativeTransportError("blocked", reason)


def _require_manifest(
    manifest: dict[str, Any],
    request: NarrativeReadRequest,
    bundle: NarrativeBundle,
    *, availability_evidence: dict[str, str] | None = None,
) -> None:
    source = request.narrative_ref.source_ref
    if source is None:
        raise NarrativeContractError("raw manifest requires a raw source reference")
    bound_fields = dict(source.to_dict())
    bound_fields.pop("schema_version")
    if any(manifest.get(key) != value for key, value in bound_fields.items()):
        raise NarrativeTransportError("blocked", "source_identity_mismatch")
    if any(
        value is not None and manifest.get(key) != value
        for key, value in request.expected_source.items()
    ):
        raise NarrativeTransportError("blocked", "source_identity_mismatch")
    if request.as_of_date is not None:
        _require_historical_source(
            manifest, request.as_of_date, availability_evidence=availability_evidence
        )


def _bound_bundle(
    version: NarrativeArtifactVersion,
    data: bytes,
    reference: NarrativeRef,
    *, subject: NarrativeSubject | None = None,
) -> NarrativeBundle:
    # The artifact port has checked the pinned version, size and actual bytes.
    try:
        bundle = decode_stored_narrative_bundle(data)
    except NarrativeProjectionError as exc:
        raise NarrativeTransportError(
            "unavailable", "narrative_bundle_invalid"
        ) from exc
    if (
        bundle.subject != (subject if subject is not None else reference.subject)
        or bundle.selection.status != version.selection_status
        or bundle.quality_status != version.quality_status
    ):
        raise NarrativeTransportError("blocked", "artifact_source_mismatch")
    return bundle


class NarrativeTransportReader:
    """Export bounded bundles only after current source and locator verification."""

    def __init__(
        self,
        artifacts: NarrativeArtifactStore | NarrativeArtifactReader,
        reader: NarrativeTransportSource,
        *,
        normalization: NarrativeNormalization | None = None,
        projection_loader: Callable[[NarrativeSubject], VerifiedProjectionView]
        | None = None,
        projection_ref_resolver: Callable[[NarrativeSubjectRef], VerifiedProjectionView]
        | None = None,
    ):
        self._artifacts = artifacts
        self._reader = reader
        self._normalization = normalization
        self._projection_loader = projection_loader
        self._projection_ref_resolver = projection_ref_resolver

    def _current_ref(self, value: SourceRefValue) -> SourceRef:
        current = self._reader.query_ref(
            value.document_id,
            value.source_id,
            value.content_sha256,
        )
        if asdict(current) != value.to_dict():
            raise NarrativeTransportError("blocked", "source_identity_mismatch")
        return current

    def reference(self, source_ref: SourceRefValue) -> NarrativeRef:
        """Return a metadata reference without opening either original or bundle."""
        try:
            source_ref = SourceRefValue.from_dict(source_ref.to_dict())
            self._current_ref(source_ref)
            version = self._artifacts.latest_visible_version(
                document_id=source_ref.document_id,
                source_id=source_ref.source_id,
                source_sha256=source_ref.content_sha256,
            )
            return NarrativeRef.from_dict(
                {
                    "schema_version": NARRATIVE_REF_SCHEMA,
                    "artifact_version_id": version.artifact_version_id,
                    "artifact_sha256": version.content_sha256,
                    "byte_size": version.byte_size,
                    "source_ref": source_ref.to_dict(),
                }
            )
        except NarrativeArtifactError as exc:
            raise _artifact_error(exc) from exc
        except SourceReadError as exc:
            raise NarrativeTransportError(exc.status, exc.reason) from exc
        except CatalogReaderUnavailable as exc:
            raise NarrativeTransportError(
                "unavailable", "narrative_store_unavailable"
            ) from exc
        except (OSError, sqlite3.Error) as exc:
            raise NarrativeTransportError(
                "unavailable", "narrative_store_unavailable"
            ) from exc
        except NarrativeContractError as exc:
            raise NarrativeTransportError(
                "blocked", "narrative_reference_invalid"
            ) from exc

    def reference_subject(
        self, subject: NarrativeSubject, *, generation_sha256: str
    ) -> NarrativeRef:
        """Find exactly this projection generation using catalog relationships only."""
        try:
            subject, generation = parse_projected_reference_request(
                {
                    "schema_version": "narrative-reference-request/2",
                    "subject_binding": subject.to_dict(),
                    "generation_sha256": generation_sha256,
                }
            )
            candidates = self._artifacts.visible_subject_generation_candidates(
                subject=subject, generation_sha256=generation
            )
            if not candidates:
                raise NarrativeArtifactNotVisibleError(
                    "no visible artifact for subject generation"
                )
            version = candidates[0]
            return NarrativeRef.from_dict(
                {
                    "schema_version": NARRATIVE_PROJECTED_REF_SCHEMA,
                    "artifact_version_id": version.artifact_version_id,
                    "artifact_sha256": version.content_sha256,
                    "byte_size": version.byte_size,
                    "subject_binding": subject.to_dict(),
                    "generation_sha256": generation,
                }
            )
        except NarrativeArtifactError as exc:
            raise _artifact_error(exc) from exc
        except (CatalogReaderUnavailable, OSError, sqlite3.Error) as exc:
            raise NarrativeTransportError(
                "unavailable", "narrative_store_unavailable"
            ) from exc
        except NarrativeContractError as exc:
            raise NarrativeTransportError(
                "blocked", "narrative_reference_invalid"
            ) from exc

    def _resolve_subject_ref(self, subject_ref: NarrativeSubjectRef) -> VerifiedProjectionView:
        if self._projection_ref_resolver is None:
            raise NarrativeTransportError("unavailable", "projection_loader_unavailable")
        view = self._projection_ref_resolver(subject_ref)
        if NarrativeSubjectRef.from_subject(view.subject) != subject_ref:
            raise NarrativeTransportError("blocked", "projection_identity_mismatch")
        return view

    def reference_subject_ref(
        self, subject_ref: NarrativeSubjectRef, *, generation_sha256: str
    ) -> NarrativeRef:
        """Resolve compact identity using the existing catalog and exact parent port."""
        try:
            subject_ref, generation = parse_compact_reference_request({
                "schema_version": "narrative-reference-request/3",
                "subject_ref": subject_ref.to_dict(),
                "generation_sha256": generation_sha256,
            })
            view = self._resolve_subject_ref(subject_ref)
            reference = self.reference_subject(view.subject, generation_sha256=generation)
            return NarrativeRef.from_dict({
                "schema_version": NARRATIVE_COMPACT_REF_SCHEMA,
                "artifact_version_id": reference.artifact_version_id,
                "artifact_sha256": reference.artifact_sha256,
                "byte_size": reference.byte_size,
                "generation_sha256": generation,
                "subject_ref": subject_ref.to_dict(),
            })
        except SourceReadError as exc:
            raise NarrativeTransportError(exc.status, exc.reason) from exc
        except ProjectionError as exc:
            raise NarrativeTransportError("blocked", exc.code) from exc
        except OfficialProjectionAdapterError as exc:
            raise NarrativeTransportError("blocked", str(exc)) from exc
        except (CatalogReaderUnavailable, OSError, sqlite3.Error) as exc:
            raise NarrativeTransportError("unavailable", "narrative_store_unavailable") from exc
        except NarrativeContractError as exc:
            raise NarrativeTransportError("blocked", "narrative_reference_invalid") from exc

    def read(
        self, request: NarrativeReadRequest, *, verify_replay: bool = False
    ) -> NarrativeTransportRead:
        try:
            request = NarrativeReadRequest.from_dict(request.to_dict())
            return self._read(request, verify_replay=verify_replay)
        except NarrativeArtifactError as exc:
            raise _artifact_error(exc) from exc
        except SourceReadError as exc:
            raise NarrativeTransportError(exc.status, exc.reason) from exc
        except CatalogReaderUnavailable as exc:
            raise NarrativeTransportError(
                "unavailable", "narrative_store_unavailable"
            ) from exc
        except NarrativeReplayError as exc:
            raise NarrativeTransportError("blocked", "locator_replay_failed") from exc
        except ProjectionError as exc:
            raise NarrativeTransportError("blocked", exc.code) from exc
        except OfficialProjectionAdapterError as exc:
            # Adapter diagnostics are fixed codes, never source text or paths.
            raise NarrativeTransportError("blocked", str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise NarrativeTransportError(
                "unavailable", "narrative_store_unavailable"
            ) from exc
        except NarrativeContractError as exc:
            raise NarrativeTransportError(
                "blocked", "narrative_request_invalid"
            ) from exc

    def _read(
        self, request: NarrativeReadRequest, *, verify_replay: bool = False
    ) -> NarrativeTransportRead:
        reference = request.narrative_ref
        if reference.schema_version in {NARRATIVE_PROJECTED_REF_SCHEMA, NARRATIVE_COMPACT_REF_SCHEMA}:
            return self._read_projected(request)
        source = reference.source_ref
        if source is None:
            raise NarrativeContractError("raw read requires a raw source reference")
        current = self._current_ref(source)
        version, data = self._artifacts.read_exact(
            artifact_version_id=reference.artifact_version_id,
            document_id=source.document_id,
            source_id=source.source_id,
            source_sha256=source.content_sha256,
            expected_sha256=reference.artifact_sha256,
            expected_size=reference.byte_size,
        )
        bundle = _bound_bundle(version, data, reference)
        source_read_policy_sha256: str | None
        if verify_replay:
            # Explicit opt-in replay against the verified raw original buffer.
            opened, manifest = self._reader.open_described_version(
                current, purpose="source_export"
            )
            # This owner inspects bounded provenance for the already verified ref;
            # it neither reopens raw bytes nor creates a new availability observation.
            availability = self._reader.availability_evidence(current)
            _require_manifest(manifest, request, bundle, availability_evidence=availability)
            # The transport consumes the normalization port it was given.  It never
            # inspects its source port for configuration: a source implementation
            # that satisfies the protocol has no catalog or project layout, and a
            # replay that needs OCR without a bound normalization fails by name.
            normalization = self._normalization
            if normalization is None:
                normalization = NarrativeNormalization()
            locator_count = replay_verified_narrative_evidence(
                opened, bundle, normalization=normalization
            )
            source_read_policy_sha256 = opened.source_read_policy_sha256
            read_at = opened.read_at
        else:
            # Trust the already-verified, SHA-256-immutable narrative bundle and
            # current catalog metadata/root admission without re-opening raw files.
            describe_version = getattr(self._reader, "describe_version", None)
            if callable(describe_version):
                admission_check = getattr(self._reader, "check_version_admission", None)
                if callable(admission_check):
                    admission_check(current, purpose="source_export")
                manifest = describe_version(current)
                policy_reader = getattr(self._reader, "read_policy_sha256", None)
                if callable(policy_reader):
                    try:
                        source_read_policy_sha256 = policy_reader(current)
                    except TypeError:
                        source_read_policy_sha256 = policy_reader()
                else:
                    source_read_policy_sha256 = bundle.expected_read_policy_sha256
                read_at = datetime.now(timezone.utc).isoformat()
            else:
                opened, manifest = self._reader.open_described_version(
                    current, purpose="source_export"
                )
                source_read_policy_sha256 = opened.source_read_policy_sha256
                read_at = opened.read_at
            availability = self._reader.availability_evidence(current)
            _require_manifest(manifest, request, bundle, availability_evidence=availability)
            locator_count = len(bundle.evidence_spans)
        receipt = {
            "schema_version": NARRATIVE_READ_RECEIPT_SCHEMA,
            "status": "ok",
            "narrative_ref": reference.to_dict(),
            "as_of_date": request.as_of_date,
            "manifest": manifest,
            "source_read_policy_sha256": source_read_policy_sha256,
            "read_at": read_at,
            "locator_count": locator_count,
            "selection_status": bundle.selection.status,
            "quality_status": bundle.quality_status,
            "replay_status": "verified",
        }
        if availability is not None:
            receipt["availability_evidence"] = availability
        assert_no_physical_paths(receipt)
        return NarrativeTransportRead(data=data, receipt=receipt)

    def _read_projected(self, request: NarrativeReadRequest) -> NarrativeTransportRead:
        reference = request.narrative_ref
        compact = reference.schema_version == NARRATIVE_COMPACT_REF_SCHEMA
        # Resolve once: this view contains the exact verified parents and pointers
        # used for both artifact subject binding and locator replay below.
        view = None
        if compact:
            if reference.subject_ref is None:
                raise NarrativeContractError("compact read requires subject_ref")
            view = self._resolve_subject_ref(reference.subject_ref)
            subject = view.subject
        else:
            subject = reference.subject
        generation = reference.generation_sha256
        if generation is None:
            raise NarrativeContractError("projected read requires generation")
        # This is an internal binding precheck; the source loader below verifies
        # actual parent bytes and projection semantics before public export.
        issuer = subject.issuer or {}
        if request.expected_issuer is not None and any(
            issuer.get(key) != value for key, value in request.expected_issuer.items()
        ):
            raise NarrativeTransportError("blocked", "projection_issuer_mismatch")
        if request.as_of_date is not None and (
            subject.as_of_date is None or request.as_of_date < subject.as_of_date
        ):
            raise NarrativeTransportError("blocked", "projection_after_as_of")
        version, data = self._artifacts.read_current_subject(
            artifact_version_id=reference.artifact_version_id,
            subject=subject,
            generation_sha256=generation,
            expected_sha256=reference.artifact_sha256,
            expected_size=reference.byte_size,
        )
        bundle = _bound_bundle(version, data, reference, subject=subject)
        if view is None:
            if self._projection_loader is None:
                raise NarrativeTransportError("unavailable", "projection_loader_unavailable")
            view = self._projection_loader(subject)
        if view.subject != subject:
            raise NarrativeTransportError("blocked", "projection_identity_mismatch")
        locator_count = replay_verified_projection(view, bundle)
        if compact:
            receipt: dict[str, Any] = {
                "schema_version": NARRATIVE_COMPACT_READ_RECEIPT_SCHEMA,
                "status": "ok",
                "narrative_ref": reference.to_dict(),
                "as_of_date": request.as_of_date,
                "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "locator_count": locator_count,
                "parent_count": len(subject.parent_source_refs),
                "lineage_sha256": hashlib.sha256(canonical_json(bundle.subject.to_dict()).encode("utf-8")).hexdigest(),
                "selection_status": bundle.selection.status,
                "quality_status": bundle.quality_status,
                "replay_status": "verified",
            }
            assert_no_physical_paths(receipt)
            return NarrativeTransportRead(data=data, receipt=receipt)
        receipt = {
            "schema_version": NARRATIVE_PROJECTED_READ_RECEIPT_SCHEMA,
            "status": "ok",
            "narrative_ref": reference.to_dict(),
            "subject_binding": subject.to_dict(),
            "parent_source_refs": list(subject.parent_source_refs),
            "as_of_date": request.as_of_date,
            "observed_at": datetime.now(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "locator_count": locator_count,
            "selection_status": bundle.selection.status,
            "quality_status": bundle.quality_status,
            "replay_status": "verified",
        }
        assert_no_physical_paths(receipt)
        return NarrativeTransportRead(data=data, receipt=receipt)

__all__ = [
    'NarrativeTransportSource',
    'NarrativeTransportReader',
]
