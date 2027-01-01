"""Recoverable writer from validated staging into company-owned immutable raw."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
import hashlib
import json
import logging
import os

from pathlib import Path
import re
import unicodedata
from typing import TYPE_CHECKING, Any, Mapping

from company_wiki.atomic_file import atomic_output, atomic_replace
from company_wiki.source_contract import SourceReadError, SourceRef, source_id_for_sha256

from .acquisition_contracts import DownloadCandidate, DownloadReceipt
from .assertion_records import get_verified_assertion
from .assertion_values import (
    evidence_payload,
    official_capture_facts,
    validate_source_facts,
)
from .assertion_writes import (
    prepare_source_fact_write,
    require_capture_entity,
    write_source_fact_projection,
)
from .document_kinds import SOURCE_FACT_KINDS
from .download_budget import AcquisitionBudget
from .lock import CatalogOperationLock, DEFAULT_LOCK_WAIT_SECONDS
from .models import CatalogOwner
from .source_request import SourceRequest
from .registration_scope import SourceRegistrationScope, register_catalog_sources
from .store import CatalogStore, canonical_json
from .source_location import SourceLocationError, resolve_source_location
from .source_references import query_source_reference
from .acquisition_validation import candidate_scope_problem, receipt_binding_problem
from .security_identity import SecurityMasterStore

if TYPE_CHECKING:
    from .service import SourceCatalog

_logger = logging.getLogger(__name__)


CANONICAL_IMPORT_SCHEMA_VERSION = "1.0"
CANONICAL_IMPORT_RESULT_SCHEMA_VERSION = "2.0"
_INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_SAFE_EXTENSION = re.compile(r"^\.[a-z0-9]{1,10}$")
_RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class CanonicalImportError(RuntimeError):
    """Raised when staged bytes cannot be safely committed as canonical raw."""


class CanonicalImportStatus(str, Enum):
    IMPORTED_NEW = "imported_new"
    DEDUPLICATED_AFTER_DOWNLOAD = "deduplicated_after_download"


@dataclass(frozen=True)
class CanonicalImportResult:
    schema_version: str
    status: CanonicalImportStatus
    request_id: str
    source_id: str
    content_sha256: str
    canonical_path: str
    provenance_path: str | None
    source_ref: SourceRef

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "status": self.status.value,
            "request_id": self.request_id,
            "source_id": self.source_id,
            "content_sha256": self.content_sha256,
            "canonical_path": self.canonical_path,
            "provenance_path": self.provenance_path,
            "source_ref": asdict(self.source_ref),
        }


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_component(value: str, *, limit: int) -> str:
    normalized = unicodedata.normalize("NFC", value).strip()
    normalized = _INVALID_WINDOWS_CHARS.sub("_", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip(" .")
    if not normalized:
        normalized = "document"
    if normalized.upper() in _RESERVED_WINDOWS_NAMES:
        normalized = "_" + normalized
    return normalized[:limit].rstrip(" .") or "document"


def _destination_subdirectory(document_kind: str) -> Path:
    mapping = {
        "annual_report": Path("financial_reports") / "annual",
        "semi_annual_report": Path("financial_reports") / "semi_annual",
        "quarterly_report": Path("financial_reports") / "quarterly",
        "prospectus": Path("prospectus"),
        "broker_research": Path("research"),
        "research": Path("research"),
        "investor_relations": Path("investor_relations"),
        "investor_call_transcript": Path("investor_relations") / "transcripts",
        "news": Path("news"),
        # W19: third-party statement datasets (multi-period JSON), one
        # directory per company alongside the raw filings.
        "financial_statement_dataset": Path("financial_statements"),
    }
    return mapping.get(document_kind, Path("other"))


def _extension(receipt: DownloadReceipt) -> str:
    suffix = Path(receipt.staged_path).suffix.lower()
    if _SAFE_EXTENSION.fullmatch(suffix):
        return suffix
    by_mime = {
        "application/pdf": ".pdf",
        "text/html": ".html",
        "application/xhtml+xml": ".html",
        "text/plain": ".txt",
        "application/json": ".json",
    }
    return by_mime.get(receipt.mime_type, ".bin")


@dataclass(frozen=True)
class _OfficialOriginal:
    """Actual source metadata, deliberately not a fiscal DownloadCandidate."""
    entity: str
    market: str | None
    title: str
    source_url: str
    document_kind: str
    filing_date: str | None
    fiscal_year: int | None
    fiscal_period: str | None
    language: str | None
    publisher: str
    provider: str
    provider_document_id: str
    form_type: str | None = None
    amended: bool = False
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if key != "metadata"}


@dataclass(frozen=True)
class _OriginalStorageReceipt:
    """Local byte observation; no fabricated HTTP status or download event."""
    staged_path: str
    content_sha256: str
    byte_size: int
    mime_type: str
    retrieved_at: str
    adapter_name: str = "official-original-import"
    adapter_version: str = "1.0.0"
    etag: str | None = None
    last_modified: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ThirdPartyDatasetOriginal:
    """A third-party, multi-period dataset original owned by one company.

    Deliberately not a DownloadCandidate and never ``official``: no single
    fiscal year applies to a statement dataset, and the publisher is a third
    party (W19: sina_finance). Storage reuses the single commit algorithm.
    """

    entity: str
    market: str | None
    security_id: str | None
    title: str
    source_url: str | None
    document_kind: str
    publisher: str
    provider: str
    provider_document_id: str
    language: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if key != "metadata"}


@dataclass(frozen=True)
class _ThirdPartyImportIntent:
    """Minimal commit intent: an id plus the dataset's owner identity."""

    request_id: str
    document_kind: str
    entity: str
    market: str | None = None
    security_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "storage_intent": "third_party_dataset",
            "document_kind": self.document_kind,
            "entity": self.entity,
            "market": self.market,
            "security_id": self.security_id,
        }


@dataclass(frozen=True)
class _SharedOriginal:
    """A source-oriented page with no single company owner.

    The storage layer places shared pages in one shared location inside the
    configured company root; consumers reach them through SourceRef 2.0 and
    issuer projections, never through a fabricated company directory.
    """

    title: str
    source_url: str | None
    document_kind: str
    publisher: str
    provider: str
    provider_document_id: str
    market: str | None = None
    language: str | None = None
    storage_group: str = "_shared"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if key != "metadata"}


@dataclass(frozen=True)
class _SharedImportIntent:
    """Minimal commit intent for shared pages: an id, no company."""

    request_id: str
    document_kind: str
    storage_group: str = "_shared"

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "storage_intent": "shared_source",
            "document_kind": self.document_kind,
            "storage_group": self.storage_group,
        }


class CanonicalSourceWriter:
    """Own canonical paths, immutable provenance, hash reuse, and catalog registration."""

    def __init__(self, catalog: SourceCatalog, *, staging_root: Path | None = None):
        if not isinstance(catalog, CatalogOwner):
            raise TypeError("catalog must be SourceCatalog")
        if staging_root is not None and not isinstance(staging_root, Path):
            raise TypeError("staging_root must be pathlib.Path or null")
        company_roots = tuple(
            root for root in catalog.config.roots if root.kind == "company_raw"
        )
        if len(company_roots) != 1:
            raise CanonicalImportError("exactly one company_raw root is required")
        self.catalog = catalog
        company_root = company_roots[0]
        self.company_root = replace(company_root, path=company_root.path.resolve(strict=False))
        self.staging_root = (
            staging_root or catalog.config.catalog_dir / "staging"
        ).resolve(strict=False)

    def read_existing_original(
        self, content_sha256: str, *, max_bytes: int,
    ) -> bytes | None:
        """Read a verified canonical original without exposing its storage path.

        At most ``max_bytes + 1`` bytes are returned. The extra byte lets the
        caller distinguish an over-limit original without unbounded reads.
        """
        if not isinstance(content_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", content_sha256,
        ):
            raise ValueError("invalid original content SHA-256")
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        for path in self._existing_original_candidates(content_sha256):
            try:
                with path.open("rb") as stream:
                    data = stream.read(max_bytes + 1)
            except FileNotFoundError:
                continue
            if len(data) > max_bytes:
                return data
            if hashlib.sha256(data).hexdigest() == content_sha256:
                return data
        return None

    def discard_staged(self, staged: Path) -> None:
        """Discard one writer-owned staging file through its storage owner."""
        self._remove_staged(staged)

    def import_staged(
        self,
        request: SourceRequest,
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
        *,
        provenance_extensions: Mapping[str, Any] | None = None,
        budget: AcquisitionBudget | None = None,
    ) -> CanonicalImportResult:
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        if not isinstance(candidate, DownloadCandidate):
            raise TypeError("candidate must be DownloadCandidate")
        if not isinstance(receipt, DownloadReceipt):
            raise TypeError("receipt must be DownloadReceipt")
        if provenance_extensions is not None:
            if not isinstance(provenance_extensions, Mapping):
                raise TypeError("provenance_extensions must be a mapping or null")
            if any(
                not isinstance(key, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", key)
                for key in provenance_extensions
            ):
                raise CanonicalImportError("invalid provenance extension name")
            try:
                canonical_json(dict(provenance_extensions)).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise CanonicalImportError("provenance extensions must be canonical JSON") from exc
        staged = self._validate_staged(request, candidate, receipt)
        result = self._commit_staged(
            request,
            candidate,
            receipt,
            staged,
            provenance_extensions=provenance_extensions,
            budget=budget,
        )
        self._register_sec_20f_listing_evidence(request, candidate, result)
        return result

    def _register_sec_20f_listing_evidence(
        self, request: SourceRequest, candidate: Any, result: CanonicalImportResult,
    ) -> None:
        """Refresh the derived issuer-link cache after committing a SEC 20-F.

        This is a best-effort projection of an already committed, immutable
        filing. A parsing or cache error must never turn a successful original
        import into a failed acquisition; the public identity-link command can
        replay the derivation from the exact SourceRef later.
        """
        metadata = getattr(candidate, "metadata", None)
        if not isinstance(metadata, Mapping):
            metadata = {}
        provider = str(getattr(candidate, "provider", "") or "").casefold()
        market = str(getattr(candidate, "market", None) or request.market).upper()
        document_kind = str(
            getattr(candidate, "document_kind", None) or request.document_kind
        ).casefold()
        form_type = str(
            getattr(candidate, "form_type", None) or metadata.get("form_type") or ""
        ).upper()
        if (
            provider not in {"sec", "official"}
            or market != "US"
            or document_kind not in {"annual_report", "regulatory_filing"}
            or form_type not in {"20-F", "20-F/A"}
        ):
            return
        source_ref = result.source_ref
        try:
            outcome = self.catalog.register_sec_20f_listing_link(
                document_id=source_ref.document_id,
                source_id=source_ref.source_id,
                content_sha256=source_ref.content_sha256,
            )
        except Exception as exc:
            _logger.warning(
                "SEC 20-F issuer-link projection failed for %s (%s); source remains committed",
                source_ref.source_id,
                type(exc).__name__,
                exc_info=True,
            )
            return
        logging.getLogger(__name__).info(
            "SEC 20-F issuer-link projection for %s: %s",
            source_ref.source_id,
            outcome.get("status", "unknown"),
        )

    def _commit_staged(self, request, candidate, receipt, staged, *,
                       provenance_extensions=None, budget=None, reactivate_retired=True, cleanup_staged=True):
        """One immutable commit algorithm shared by provider and local originals."""
        entity = getattr(request, "entity", None)
        if entity is None:
            scope_key = "shared:" + str(getattr(request, "storage_group", "_shared"))
        else:
            market = getattr(request, "market", None) or ""
            scope_key = f"company:{market}:{getattr(request, 'security_id', None) or entity}"
        with CatalogOperationLock(
            self.catalog.config.catalog_dir,
            operation="canonical_import",
            budget=budget,
            scope_key=scope_key,
            wait_timeout_seconds=DEFAULT_LOCK_WAIT_SECONDS if budget is None else None,
        ):
            if budget is not None:
                budget.ensure_open()
            official_basis = None
            if not reactivate_retired:
                # A local import cannot turn a withdrawal into fresh provider approval.
                source_id = source_id_for_sha256(receipt.content_sha256)
                document_id = source_id.replace("urn:company-wiki:source:", "urn:company-wiki:document:")
                current = (self.catalog.reader.exact_source_version(document_id)
                           if self.catalog.config.database_path.exists() else None)
                if current is not None:
                    if current["source_status"] != "active":
                        raise CanonicalImportError("local import requires atomic metadata reconciliation")
                    if isinstance(candidate, _OfficialOriginal):
                        ref = SourceRef(document_id, source_id, receipt.content_sha256,
                                        receipt.byte_size, receipt.mime_type)
                        official_basis = self.catalog.describe_source_version(ref)
                        require_capture_entity(official_basis.get("display_name"), candidate.entity)
            existing = self._existing_original(receipt.content_sha256)
            if existing is not None:
                with self.catalog.store.coalesced_transactions():
                    self._complete_registration(
                        request, candidate, receipt, self.catalog.store,
                        reactivate_retired=reactivate_retired, official_basis=official_basis,
                    )
                source_ref = self.source_ref_for_import(request, candidate, receipt.content_sha256)
                if cleanup_staged:
                    self._remove_staged(staged)
                return CanonicalImportResult(
                    schema_version=CANONICAL_IMPORT_RESULT_SCHEMA_VERSION,
                    status=CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD,
                    request_id=request.request_id,
                    source_id=source_id_for_sha256(receipt.content_sha256),
                    content_sha256=receipt.content_sha256,
                    canonical_path=str(existing),
                    provenance_path=None,
                    source_ref=source_ref,
                )

            destination = self._destination(request, candidate, receipt)
            provenance = destination.with_name(destination.name + ".source.json")
            try:
                relative = destination.relative_to(self.company_root.path).as_posix()
                resolve_source_location(self.company_root, relative)
                resolve_source_location(self.company_root, relative + ".source.json")
                registration = SourceRegistrationScope(self.company_root.root_id, frozenset({relative}))
            except (ValueError, SourceLocationError) as exc:
                raise CanonicalImportError("canonical_destination_outside_root") from exc
            destination.parent.mkdir(parents=True, exist_ok=True)
            bytes_already_present = destination.exists()
            if bytes_already_present and _hash_file(destination) != receipt.content_sha256:
                raise CanonicalImportError("canonical_content_name_collision")
            has_first_capture = provenance.exists()
            if has_first_capture:
                # An original can be lost independently of its first capture
                # record. Verify that record before putting restored bytes on disk.
                self._verify_committed_provenance(provenance, candidate, receipt)
            if not bytes_already_present:
                self._atomic_copy(staged, destination, receipt)
            if not has_first_capture:
                self._write_provenance(
                    provenance,
                    request,
                    candidate,
                    receipt,
                    provenance_extensions=provenance_extensions,
                )
            # Registration proves the committed content exists in the catalog.
            # Business identity, reporting periods and historical cutoffs belong
            # to selection; storage returns the exact committed version directly.
            register_catalog_sources(
                self.catalog.config, self.catalog.store,
                registration,
                on_registered=lambda store: self._complete_registration(
                    request, candidate, receipt, store,
                    reactivate_retired=reactivate_retired, official_basis=official_basis,
                ),
            )
            source_ref = self.source_ref_for_import(request, candidate, receipt.content_sha256)
            if cleanup_staged:
                self._remove_staged(staged)
            return CanonicalImportResult(
                schema_version=CANONICAL_IMPORT_RESULT_SCHEMA_VERSION,
                status=(
                    CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD
                    if bytes_already_present or has_first_capture
                    else CanonicalImportStatus.IMPORTED_NEW
                ),
                request_id=request.request_id,
                source_id=source_id_for_sha256(receipt.content_sha256),
                content_sha256=receipt.content_sha256,
                canonical_path=str(destination.resolve()),
                provenance_path=str(provenance.resolve()),
                source_ref=source_ref,
            )

    def import_original_staged(
        self, *, request: SourceRequest, metadata: Mapping[str, Any],
        staged_path: Path, content_sha256: str, byte_size: int, mime_type: str,
        retrieved_at: str, capture_receipt: Mapping[str, Any], cleanup_staged: bool = True,
        html_charset: str | None = None,
    ) -> CanonicalImportResult:
        """Commit already verified local original through the same storage path.

        OfficialSourceFlow owns MIME/capture/metadata validation. This storage
        boundary checks the staged byte identity and owns the immutable copy,
        deduplication, provenance and atomic fact registration. It does not label a local
        import as an HTTP download or manufacture a financial reporting year.
        """
        staged = staged_path.resolve(strict=True)
        staged.relative_to(self.staging_root.resolve(strict=True))
        if (not staged.is_file() or staged.is_symlink() or staged.stat().st_size != byte_size
                or _hash_file(staged) != content_sha256):
            raise CanonicalImportError("staged original byte identity mismatch")
        candidate = _OfficialOriginal(
            entity=request.entity, market=request.market, title=metadata["title"],
            source_url=metadata["source_url"], document_kind=request.document_kind,
            filing_date=metadata.get("filing_date"), fiscal_year=metadata.get("fiscal_year"),
            fiscal_period=metadata.get("fiscal_period"), language=metadata.get("language"),
            publisher=metadata["publisher"], provider="official",
            provider_document_id=metadata.get("provider_document_id") or content_sha256,
            metadata=dict(metadata),
        )
        receipt = _OriginalStorageReceipt(str(staged), content_sha256, byte_size,
                                          mime_type, retrieved_at)
        provenance: dict[str, Any] = {"official_capture": dict(capture_receipt)}
        if html_charset is not None:
            provenance["html_transport_charset"] = html_charset
        result = self._commit_staged(
            request,
            candidate,
            receipt,
            staged,
            provenance_extensions=provenance,
            reactivate_retired=False,
            cleanup_staged=cleanup_staged,
        )
        self._register_sec_20f_listing_evidence(request, candidate, result)
        return result

    def import_third_party_dataset_bytes(self, *, request_id: str,
            original: ThirdPartyDatasetOriginal, data: bytes, content_sha256: str,
            mime_type: str, retrieved_at: str, capture_receipt: Mapping[str, Any],
            budget: AcquisitionBudget | None = None) -> CanonicalImportResult:
        import tempfile
        self.staging_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="dataset-", dir=self.staging_root) as folder:
            staged = Path(folder) / "source.json"
            staged.write_bytes(data)
            return self.import_third_party_dataset_staged(request_id=request_id, original=original,
                staged_path=staged, content_sha256=content_sha256, byte_size=len(data),
                mime_type=mime_type, retrieved_at=retrieved_at, capture_receipt=capture_receipt,
                budget=budget)

    def import_third_party_dataset_staged(
        self, *, request_id: str, original: ThirdPartyDatasetOriginal,
        staged_path: Path, content_sha256: str, byte_size: int, mime_type: str,
        retrieved_at: str, capture_receipt: Mapping[str, Any],
        cleanup_staged: bool = True,
        budget: AcquisitionBudget | None = None,
    ) -> CanonicalImportResult:
        """Commit verified third-party dataset bytes through the one storage path.

        The caller (W19 financial statements service) owns provider/metadata
        validation. This boundary refuses the ``official`` provider, checks
        the staged byte identity, and reuses the single immutable commit
        algorithm — no fabricated fiscal year, no second original writer.
        """
        if original.provider == "official":
            raise CanonicalImportError(
                "third-party dataset provider must not be official"
            )
        staged = staged_path.resolve(strict=True)
        staged.relative_to(self.staging_root.resolve(strict=True))
        if (not staged.is_file() or staged.is_symlink()
                or staged.stat().st_size != byte_size
                or _hash_file(staged) != content_sha256):
            raise CanonicalImportError("staged dataset byte identity mismatch")
        intent = _ThirdPartyImportIntent(
            request_id=request_id,
            document_kind=original.document_kind,
            entity=original.entity,
            market=original.market,
            security_id=original.security_id,
        )
        receipt = _OriginalStorageReceipt(
            str(staged), content_sha256, byte_size, mime_type, retrieved_at,
            adapter_name="third-party-dataset-import",
        )
        return self._commit_staged(
            intent, original, receipt, staged,
            provenance_extensions={"third_party_capture": dict(capture_receipt)},
            budget=budget, reactivate_retired=False, cleanup_staged=cleanup_staged,
        )

    def import_shared_original_staged(
        self, *, request_id: str, document_kind: str, title: str,
        source_url: str | None, publisher: str, staged_path: Path, content_sha256: str,
        byte_size: int, mime_type: str, retrieved_at: str,
        capture_receipt: Mapping[str, Any], provenance_extensions: Mapping[str, Any],
        cleanup_staged: bool = True, market: str | None = None,
        language: str | None = None, storage_group: str = "_shared",
        provider: str = "official", adapter_name: str = "official-json-import",
        adapter_version: str = "1.0.0",
    ) -> CanonicalImportResult:
        """Commit a shared, source-oriented page without a company owner.

        The same immutable commit algorithm as company originals, but the
        storage intent carries no entity: the destination is one shared group
        inside the configured company root, chosen here by the storage layer.
        """
        staged = staged_path.resolve(strict=True)
        staged.relative_to(self.staging_root.resolve(strict=True))
        if (not staged.is_file() or staged.is_symlink() or staged.stat().st_size != byte_size
                or _hash_file(staged) != content_sha256):
            raise CanonicalImportError("staged original byte identity mismatch")
        candidate = _SharedOriginal(
            title=title, source_url=source_url, document_kind=document_kind,
            publisher=publisher, provider=provider,
            provider_document_id=content_sha256, market=market,
            language=language, storage_group=storage_group,
        )
        receipt = _OriginalStorageReceipt(str(staged), content_sha256, byte_size,
                                          mime_type, retrieved_at,
                                          adapter_name=adapter_name, adapter_version=adapter_version)
        intent = _SharedImportIntent(request_id=request_id,
                                     document_kind=document_kind,
                                     storage_group=storage_group)
        return self._commit_staged(intent, candidate, receipt, staged,
                                  provenance_extensions=dict(provenance_extensions),
                                  reactivate_retired=False, cleanup_staged=cleanup_staged)

    def _complete_registration(
        self, request, candidate, receipt, store, *, reactivate_retired, official_basis,
    ):
        if isinstance(candidate, _OfficialOriginal):
            self._record_official_capture(candidate, receipt, store, official_basis)
        else:
            self._record_validated_capture(request, candidate, receipt, store)
        if reactivate_retired:
            self._reactivate_if_retired(receipt.content_sha256)

    def _record_official_capture(
        self,
        candidate: _OfficialOriginal,
        receipt: _OriginalStorageReceipt,
        store: CatalogStore,
        current: Mapping[str, Any] | None,
    ) -> None:
        """Append a v1 capture's facts using the registration write transaction."""
        sha = receipt.content_sha256
        source_id = source_id_for_sha256(sha)
        document_id = source_id.replace("urn:company-wiki:source:", "urn:company-wiki:document:")
        registered = store.registered_primary_source(document_id, source_id)
        if registered is None or (registered["content_sha256"], registered["byte_size"]) != (sha, receipt.byte_size):
            raise CanonicalImportError("canonical_registered_version_conflict")
        if registered["source_status"] == "retired":
            raise SourceReadError("blocked", "retirement_not_metadata_only")
        if registered["source_status"] != "active":
            raise SourceReadError("unavailable", "local_observation_changed")
        ref = SourceRef(document_id, source_id, sha, receipt.byte_size, registered["mime_type"])
        facts, evidence = official_capture_facts(candidate.metadata, sha)
        basis = current if current is not None else {
            **candidate.metadata, "display_name": candidate.entity,
            "provider_document_id": candidate.provider_document_id,
        }
        assertion, projection, _ = prepare_source_fact_write(
            self.catalog, ref, basis, facts, evidence, assertion_store=store,
            capture_entity=candidate.entity,
        )
        if assertion is not None:
            with store.fact_write_transaction() as writer:
                write_source_fact_projection(writer, ref, assertion, projection)

    def _record_third_party_dataset_capture(
        self,
        request: _ThirdPartyImportIntent,
        candidate: ThirdPartyDatasetOriginal,
        receipt: _OriginalStorageReceipt,
        store: CatalogStore,
    ) -> None:
        """Bind a committed third-party dataset to its non-periodic source facts."""
        if not candidate.entity or candidate.document_kind not in SOURCE_FACT_KINDS:
            return
        source_id = source_id_for_sha256(receipt.content_sha256)
        document_id = source_id.replace("urn:company-wiki:source:", "urn:company-wiki:document:")
        registered = store.registered_original(source_id)
        if registered is None or registered[:2] != (receipt.content_sha256, receipt.byte_size):
            raise CanonicalImportError("canonical_registered_version_conflict")
        ref = SourceRef(document_id, source_id, receipt.content_sha256, receipt.byte_size, receipt.mime_type)
        facts: dict[str, Any] = {
            "entity": candidate.entity,
            "market": candidate.market,
            "security_id": candidate.security_id,
            "document_kind": candidate.document_kind,
            "published_date": None,
            "provider": candidate.provider,
            "provider_document_id": candidate.provider_document_id,
            "source_url": candidate.source_url,
            "language": candidate.language,
            "title": candidate.title,
        }
        claim = {
            "owner": "CanonicalSourceWriter",
            "schema_version": "1.0",
            "request": request.to_dict(),
            "candidate": candidate.to_dict(),
            "receipt": {
                key: getattr(receipt, key)
                for key in ("content_sha256", "byte_size", "mime_type", "adapter_name", "adapter_version")
            },
        }
        claim_sha = hashlib.sha256(canonical_json(claim).encode("utf-8")).hexdigest()
        evidence = {
            key: {
                "locator": "canonical-commit:/candidate/" + key,
                "value": value,
                "content_sha256": ref.content_sha256,
                "commit_sha256": claim_sha,
                "extraction_method": "provider-metadata-import/1",
            }
            for key, value in facts.items()
        }
        prior = get_verified_assertion(store, ref.source_id, ref.content_sha256, reader="steady")
        if prior:
            old = evidence_payload(prior["evidence_json"], prior["assertion_id"])
            previous = old.get("source_fact_patch") or {}
            for key, value in previous.items():
                if (
                    key in {"entity", "market", "security_id", "document_kind"}
                    and key in facts and value is not None and facts[key] is not None
                    and str(value).casefold() != str(facts[key]).casefold()
                ):
                    raise CanonicalImportError("canonical_scope_conflict:" + key)
            facts = {key: value for key, value in facts.items() if key not in previous}
            evidence = {key: value for key, value in evidence.items() if key in facts}
        if not facts:
            return
        validate_source_facts(facts, evidence)
        assertion, projection, _ = prepare_source_fact_write(
            self.catalog, ref, {"display_name": candidate.entity}, facts, evidence,
            assertion_store=store, capture_evidence={**claim, "sha256": claim_sha},
        )
        if assertion is not None:
            with store.fact_write_transaction() as writer:
                write_source_fact_projection(writer, ref, assertion, projection)

    def _record_validated_capture(self, request, candidate, receipt, store):
        """Internal writer event, never reconstructed from a scanner-side declaration."""
        if isinstance(request, _ThirdPartyImportIntent) and isinstance(candidate, ThirdPartyDatasetOriginal):
            self._record_third_party_dataset_capture(request, candidate, receipt, store)
            return
        if not isinstance(request, SourceRequest) or not isinstance(candidate, DownloadCandidate):
            # Shared originals carry no single-company owner.
            return

        source_id = source_id_for_sha256(receipt.content_sha256)
        document_id = source_id.replace("urn:company-wiki:source:", "urn:company-wiki:document:")
        registered = store.registered_original(source_id)
        if registered is None or registered[:2] != (receipt.content_sha256, receipt.byte_size):
            raise CanonicalImportError("canonical_registered_version_conflict")
        if registered[2] != receipt.mime_type:
            # A previous scan may have guessed HTML from a .htm path containing
            # these same PDF bytes. Intake has verified the complete SHA and PDF
            # magic; fix only that actual type observation, not scope or identity.
            if receipt.mime_type != "application/pdf":
                raise CanonicalImportError("canonical_registered_version_conflict")
            store.update_verified_original_mime(source_id, receipt.mime_type)
        ref = SourceRef(document_id, source_id, receipt.content_sha256, receipt.byte_size, receipt.mime_type)
        facts = {"entity": request.entity, "market": candidate.market,
            "security_id": getattr(candidate, "security_id", None) or request.security_id,
            "document_kind": candidate.document_kind,
            "fiscal_year": candidate.fiscal_year, "fiscal_period": candidate.fiscal_period,
            "form_type": candidate.form_type, "published_date": candidate.filing_date,
            "filing_date": candidate.filing_date, "provider": candidate.provider,
            "provider_document_id": candidate.provider_document_id, "source_url": candidate.source_url,
            "language": candidate.language, "title": candidate.title}
        claim = {"owner": "CanonicalSourceWriter", "schema_version": "1.0",
            "request": request.identity_dict(),
            "candidate": {key:getattr(candidate,key) for key in (
                "candidate_id", "provider", "provider_document_id", "market", "entity",
                "title", "source_url", "document_kind", "filing_date", "fiscal_year",
                "fiscal_period", "form_type", "language", "security_id")
                if hasattr(candidate, key)},
            "receipt": {key:getattr(receipt,key) for key in (
                "candidate_id", "provider", "provider_document_id", "source_url",
                "content_sha256", "byte_size", "mime_type", "adapter_name", "adapter_version")}}
        claim_sha = hashlib.sha256(canonical_json(claim).encode("utf-8")).hexdigest()
        evidence = {key:{"locator":"canonical-commit:/" + (
                ("candidate/security_id" if getattr(candidate, "security_id", None)
                 else "request/security_id")
                if key=="security_id" else "candidate/" + key),
                "value":value, "content_sha256":ref.content_sha256,
                "commit_sha256":claim_sha, "extraction_method":"provider-metadata-import/1"}
            for key,value in facts.items()}
        prior = get_verified_assertion(store, ref.source_id, ref.content_sha256, reader="steady")
        if prior:
            old = evidence_payload(prior["evidence_json"],prior["assertion_id"])
            previous = old.get("source_fact_patch") or {}
            security_master = SecurityMasterStore(
                self.catalog.config.catalog_dir / "security_master"
            )
            for key,value in previous.items():
                if key in {"entity","market","security_id","document_kind","fiscal_year","fiscal_period","form_type"} and key in facts and value is not None and facts[key] is not None:
                    left, right = str(value).casefold(), str(facts[key]).casefold()
                    if left != right:
                        if key == "security_id" and security_master.same_market_issuer_equivalent(
                            candidate.market, str(value), str(facts[key])
                        ):
                            continue
                        raise CanonicalImportError("canonical_scope_conflict:" + key)
            # An explicit correction/unknown is stronger than another provider
            # declaration — with ONE carve-out: a recorded UNKNOWN (None/"") is
            # an EMPTY stored column, not a correction.  A capture whose
            # acquisition candidate DECLARES a non-empty provenance or date
            # field fills it through the same source-facts mechanism (stored
            # empty column + declaring capture); no value is ever guessed, and
            # a prior non-empty value still wins.
            facts = {
                key: value for key, value in facts.items()
                if key not in previous
                or (previous[key] in (None, "") and value not in (None, ""))
            }
            evidence = {key:value for key,value in evidence.items() if key in facts}
        if not facts:
            return
        validate_source_facts(facts,evidence)
        assertion, projection, _ = prepare_source_fact_write(
            self.catalog,ref,{"display_name":request.entity},facts,evidence,
            assertion_store=store,capture_evidence={**claim,"sha256":claim_sha})
        if assertion is not None:
            with store.fact_write_transaction() as writer:
                write_source_fact_projection(writer, ref, assertion, projection)

    def source_ref_for_import(
        self,
        request: SourceRequest,
        candidate: DownloadCandidate,
        sha256: str,
    ) -> SourceRef:
        """Return the committed content version without repeating selection.

        Request/candidate remain in this compatibility signature. Their scope
        was checked at the write boundary; neither capture metadata nor a
        historical cutoff is required to identify committed bytes.
        """

        source_id = source_id_for_sha256(sha256)
        document_id = source_id.replace("urn:company-wiki:source:", "urn:company-wiki:document:")
        try:
            return query_source_reference(lambda: self.catalog.reader, document_id, source_id, sha256)
        except SourceReadError as exc:
            raise CanonicalImportError("committed source was not indexed to its bytes") from exc

    def _validate_staged(
        self,
        request: SourceRequest,
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
    ) -> Path:


        security_master = SecurityMasterStore(
            self.catalog.config.catalog_dir / "security_master"
        )
        problem = candidate_scope_problem(
            request,
            candidate,
            issuer_link_lookup=security_master.issuer_link_id_for_security,
            same_market_issuer_equivalent=security_master.same_market_issuer_equivalent,
        )
        if problem is not None:
            raise CanonicalImportError(f"candidate {problem} does not match request")
        problem = receipt_binding_problem(candidate, receipt)
        if problem is not None:
            raise CanonicalImportError(f"receipt {problem} does not match candidate")
        staged = Path(receipt.staged_path).resolve(strict=True)
        staging_root = self.staging_root.resolve(strict=True)
        try:
            staged.relative_to(staging_root)
        except ValueError as exc:
            raise CanonicalImportError("staged file is outside configured staging root") from exc
        if not staged.is_file():
            raise CanonicalImportError("staged path is not a regular file")
        if staged.stat().st_size != receipt.byte_size:
            raise CanonicalImportError("staged byte_size does not match receipt")
        digest = hashlib.sha256()
        first_chunk = True
        with staged.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                if first_chunk:
                    first_chunk = False
                    if receipt.mime_type == "application/pdf" and not chunk.startswith(b"%PDF-"):
                        raise CanonicalImportError("staged PDF does not have PDF magic")
                digest.update(chunk)
        if first_chunk and receipt.mime_type == "application/pdf":
            raise CanonicalImportError("staged PDF does not have PDF magic")
        if digest.hexdigest() != receipt.content_sha256:
            raise CanonicalImportError("staged SHA-256 does not match receipt")
        return staged

    def _reactivate_if_retired(self, content_sha256: str) -> None:
        """Phase 15.6: a user-authorized re-download of bytes whose
        content-addressed document was retired must bring that document back
        to active (identical document_id, both the import and the dedup
        paths).  Plain rescans never revive retired documents — this is the
        explicit re-acquisition path only."""
        document_id = source_id_for_sha256(content_sha256).replace(
            "urn:company-wiki:source:", "urn:company-wiki:document:"
        )
        self.catalog.store.reactivate_retired_original(document_id)

    def _existing_original(self, content_sha256: str) -> Path | None:
        # Reuse only the currently configured canonical root. DB root kinds
        # and absolute paths are historical observations and may outlive a move.
        for path in self._existing_original_candidates(content_sha256):
            if _hash_file(path) == content_sha256:
                return path
        return None

    def _existing_original_candidates(self, content_sha256: str) -> Iterator[Path]:
        paths = self.catalog.store.active_original_paths(self.company_root.root_id, content_sha256)
        for relative_path in paths:
            try:
                path = resolve_source_location(self.company_root, relative_path)
            except SourceLocationError:
                continue
            if path.is_file():
                yield path

    def _destination(
        self,
        request: SourceRequest,
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
    ) -> Path:
        # Human title/provider IDs are immutable metadata, never physical names.
        # Count UTF-16 units for the portable Win32 limit and reserve the longest
        # provenance atomic suffix (including a ten-digit PID) before any write.
        if isinstance(candidate, _SharedOriginal):
            directory = (
                self.company_root.path
                / _safe_component(candidate.storage_group, limit=80)
                / "raw"
                / _destination_subdirectory(candidate.document_kind)
            ).resolve(strict=False)
        else:
            directory = (self.company_root.path / _safe_component(request.entity, limit=80)
                         / "raw" / _destination_subdirectory(candidate.document_kind)).resolve(strict=False)
        extension = _extension(receipt)
        suffix_reserve = len(".source.json.9999999999.tmp")
        units = len(str(directory).encode("utf-16-le")) // 2
        available = 259 - units - 1 - len(extension) - suffix_reserve
        if available < 16:
            raise CanonicalImportError("canonical_root_path_limit")
        name = receipt.content_sha256[:min(64, available)] + extension
        return directory / name

    @staticmethod
    def _atomic_copy(
        staged: Path,
        destination: Path,
        receipt: DownloadReceipt,
    ) -> None:
        temporary = destination.with_name(
            destination.name + f".{os.getpid()}.importing"
        )
        try:
            digest = hashlib.sha256()
            written = 0
            with staged.open("rb") as src, temporary.open("wb") as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    dst.write(chunk)
                    digest.update(chunk)
                    written += len(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            if written != receipt.byte_size:
                raise CanonicalImportError("temporary canonical copy has wrong size")
            if digest.hexdigest() != receipt.content_sha256:
                raise CanonicalImportError("temporary canonical copy has wrong SHA-256")
            atomic_replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()

    @staticmethod
    def _write_provenance(
        path: Path,
        request: SourceRequest,
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
        *,
        provenance_extensions: Mapping[str, Any] | None = None,
    ) -> None:
        payload = {
            "schema_version": CANONICAL_IMPORT_SCHEMA_VERSION,
            "request_id": request.request_id,
            "company_name": getattr(request, "entity", None),
            # Top-level identity field: the resolver and the scanner's
            # prefer-new metadata merge both read market at top level, while
            # security_id already sits here (portfolio-promotion spike).
            "market": candidate.market,
            "security_id": getattr(candidate, "security_id", None)
                or getattr(request, "security_id", None),
            "source_title": candidate.title,
            "provider": candidate.provider,
            "provider_document_id": candidate.provider_document_id,
            "source_url": candidate.source_url,
            "document_kind": candidate.document_kind,
            "form_type": getattr(candidate, "form_type", None),
            "filing_date": getattr(candidate, "filing_date", None),
            "fiscal_year": getattr(candidate, "fiscal_year", None),
            "fiscal_period": getattr(candidate, "fiscal_period", None),
            "language": candidate.language,
            "amended": getattr(candidate, "amended", False),
            "content_sha256": receipt.content_sha256,
            "byte_size": receipt.byte_size,
            "mime_type": receipt.mime_type,
            "retrieved_at": receipt.retrieved_at,
            "adapter_name": receipt.adapter_name,
            "adapter_version": receipt.adapter_version,
            "etag": receipt.etag,
            "last_modified": receipt.last_modified,
            "request": request.to_dict(),
            "candidate": candidate.to_dict(),
            "receipt": receipt.to_dict(),
        }
        if isinstance(candidate, _OfficialOriginal):
            payload.update({"display_name": candidate.entity,
                            "published_date": candidate.metadata["published_date"],
                            "period_end": candidate.metadata.get("period_end"),
                            "publisher": candidate.publisher,
                            "collector_name": "official-original-import",
                            "collector_version": "1.0.0"})
            if candidate.metadata.get("canonical_entity_id") is not None:
                payload["canonical_entity_id"] = candidate.metadata["canonical_entity_id"]
        if isinstance(candidate, _SharedOriginal):
            # No display owner and no publication guess: shared pages carry
            # their subject identity in provenance extensions instead.
            payload.update({"company_name": None,
                            "publisher": candidate.publisher,
                            "collector_name": ("official-json-import" if candidate.provider == "official"
                                               else receipt.adapter_name),
                            "collector_version": ("2.0.0" if candidate.provider == "official"
                                                  else receipt.adapter_version)})
        if isinstance(candidate, ThirdPartyDatasetOriginal):
            payload.update({"publisher": candidate.publisher,
                            "collector_name": "third-party-dataset-import",
                            "collector_version": "1.0.0"})
        if provenance_extensions is not None:
            payload["provenance_extensions"] = dict(provenance_extensions)
        encoded = (canonical_json(payload) + "\n").encode("utf-8")
        if path.exists():
            if path.read_bytes() != encoded:
                raise CanonicalImportError("immutable provenance sidecar conflict")
            return
        with atomic_output(path, sync=True) as stream:
            stream.write(encoded)

    @staticmethod
    def _verify_committed_provenance(
        path: Path,
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
    ) -> None:
        """Bind restored or re-served bytes to the immutable first capture."""
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CanonicalImportError("immutable provenance sidecar conflict") from exc
        if (
            not isinstance(existing, dict)
            or existing.get("content_sha256") != receipt.content_sha256
            or existing.get("provider") != candidate.provider
            or existing.get("provider_document_id")
            != candidate.provider_document_id
            or existing.get("byte_size") != receipt.byte_size
        ):
            raise CanonicalImportError("immutable provenance sidecar conflict")

    def _remove_staged(self, staged: Path) -> None:
        try:
            staged.resolve(strict=True).relative_to(self.staging_root.resolve(strict=True))
        except (FileNotFoundError, ValueError) as exc:
            raise CanonicalImportError("refusing to remove file outside staging") from exc
        staged.unlink()


__all__ = [
    "CANONICAL_IMPORT_SCHEMA_VERSION",
    "CANONICAL_IMPORT_RESULT_SCHEMA_VERSION",
    "CanonicalImportError",
    "CanonicalImportResult",
    "CanonicalImportStatus",
    "CanonicalSourceWriter",
    "ThirdPartyDatasetOriginal",
]
