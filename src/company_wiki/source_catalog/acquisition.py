"""Staging-only acquisition contracts and explicit market routing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum
import hashlib
import json
import logging
from pathlib import Path
import shutil
import sqlite3
from typing import Any, Protocol, TYPE_CHECKING, cast, runtime_checkable

from company_wiki.source_contract.source_version import SourceReadError

from .acquisition_contracts import (
    ACQUISITION_SCHEMA_VERSION,
    DOWNLOAD_CANDIDATE_SCHEMA_VERSION,
    DiscoveryPage,
    DownloadCandidate,
    DownloadReceipt,
    require_acquisition_date,
    require_acquisition_text,
)
from .authorization import DownloadAuthorization
from .document_kinds import PERIODIC_DOCUMENT_KINDS
from .download_budget import AcquisitionBudget, AcquisitionBudgetExceeded
from .gap_plan import GapPlan, build_gap_plan
from .resolver import (
    ResolutionResult,
    ResolutionStatus,
    SourceRequest,
    SourceResolver,
)
from .service import SourceCatalog
from .local_inventory import LocalPrepareLimits
from .local_reconcile import prepare_local_source_operation
from .metadata_observation import observe_metadata
from .security_identity import (
            SecurityIdentityError,
            SecurityMasterStore,
            SecurityMasterUnavailableError,
        )
from .acquisition_validation import candidate_scope_problem
from .acquisition_failure import attach_acquisition_failure, published_acquisition_failure
from .acquisition_validation import receipt_binding_problem

if TYPE_CHECKING:
    from .source_reader import FilingReuseObservation

_logger = logging.getLogger(__name__)


class AcquisitionError(RuntimeError):
    """Raised when an adapter or staged asset violates the acquisition contract."""


class MarketRoutingError(AcquisitionError):
    """Raised when a security market has no explicitly configured adapter."""


class AcquisitionStatus(str, Enum):
    REUSED = "reused"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    STAGED = "staged"
    GAP = "gap"  # WU-4.2: metadata-only plan returned, nothing downloaded
    SELECTED = "selected"  # internal preparation, never a completed ensure


@runtime_checkable
class DownloadAdapter(Protocol):
    name: str
    version: str

    def discover(self, request: SourceRequest) -> tuple[DownloadCandidate, ...]: ...

    def fetch(
        self,
        candidate: DownloadCandidate,
        staging_dir: Path,
    ) -> DownloadReceipt: ...


@runtime_checkable
class MetadataDiscoveryAdapter(Protocol):
    """Optional metadata-only capability, independent of download adapters."""

    def discover_page(
        self, request: SourceRequest, *, since_date: str | None = None,
    ) -> DiscoveryPage: ...

    def discover_page_bounded(
        self, request: SourceRequest, budget: AcquisitionBudget, *, since_date: str | None = None,
    ) -> DiscoveryPage: ...


def _validate_adapter(adapter: Any, name: str) -> DownloadAdapter:
    if not isinstance(adapter, DownloadAdapter):
        raise TypeError(f"{name} must implement DownloadAdapter")
    require_acquisition_text(adapter.name, f"{name}.name")
    require_acquisition_text(adapter.version, f"{name}.version")
    return adapter


@dataclass(frozen=True)
class AdapterRegistry:
    cn: DownloadAdapter
    hk: DownloadAdapter
    us: DownloadAdapter

    def __post_init__(self) -> None:
        object.__setattr__(self, "cn", _validate_adapter(self.cn, "cn"))
        object.__setattr__(self, "hk", _validate_adapter(self.hk, "hk"))
        object.__setattr__(self, "us", _validate_adapter(self.us, "us"))

    def for_market(self, market: str) -> DownloadAdapter:
        normalized = require_acquisition_text(market, "market").upper()
        if normalized == "CN":
            return self.cn
        if normalized == "HK":
            return self.hk
        if normalized == "US":
            return self.us
        raise MarketRoutingError(f"unsupported market: {market}")


@dataclass(frozen=True)
class AcquisitionResult:
    schema_version: str
    status: AcquisitionStatus
    resolution: ResolutionResult
    adapter_name: str | None = None
    candidate: DownloadCandidate | None = None
    receipt: DownloadReceipt | None = None
    reason: str | None = None
    gap_plan: GapPlan | None = None  # WU-4.2: metadata-only plan (status GAP)
    acquisition_failure: dict[str, Any] | None = None
    local_preparation: dict[str, Any] | None = None
    _recheck_local_after_discovery: bool = field(default=False, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        result = {
            "schema_version": self.schema_version,
            "status": self.status.value,
            "resolution": self.resolution.to_dict(),
            "adapter_name": self.adapter_name,
            "candidate": self.candidate.to_dict() if self.candidate else None,
            "receipt": self.receipt.to_dict() if self.receipt else None,
            "reason": self.reason,
            "gap_plan": self.gap_plan.to_dict() if self.gap_plan else None,
        }
        if self.acquisition_failure is not None:
            result["acquisition_failure"] = self.acquisition_failure
        if self.local_preparation is not None:
            result["local_preparation"] = self.local_preparation
        return result


@dataclass(frozen=True)
class AcquisitionDecision:
    """A staged decision and its process-local proof for the transaction owner."""

    result: AcquisitionResult
    verified_reuse: FilingReuseObservation | None = None


def acquisition_target_sha256(request: SourceRequest, candidate: DownloadCandidate) -> str:
    """Stable target/staging lock identity, excluding modes, limits and TTLs."""
    target = {"market": candidate.market,
              "security": (request.security_id or candidate.security_id or request.entity).upper(),
              "document_kind": candidate.document_kind, "provider": candidate.provider,
              "accession": candidate.provider_document_id, "fiscal_year": candidate.fiscal_year,
              "fiscal_period": candidate.fiscal_period, "form_type": candidate.form_type}
    return hashlib.sha256(json.dumps(target, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


class AcquisitionCoordinator:
    """Reuse catalog sources first; otherwise permit only validated staging writes."""

    def __init__(
        self,
        *,
        catalog: SourceCatalog,
        adapters: AdapterRegistry,
        staging_root: Path,
    ):
        if not isinstance(catalog, SourceCatalog):
            raise TypeError("catalog must be SourceCatalog")
        if not isinstance(adapters, AdapterRegistry):
            raise TypeError("adapters must be AdapterRegistry")
        if not isinstance(staging_root, Path):
            raise TypeError("staging_root must be pathlib.Path")
        self.catalog = catalog
        self.adapters = adapters
        self.staging_root = staging_root
        staging = staging_root.resolve()
        for original_root in catalog.config.roots:
            original = original_root.path.resolve()
            if staging.is_relative_to(original) or original.is_relative_to(staging):
                raise AcquisitionError("staging root must not overlap configured original roots")
        # ZR-203: this coordinator is a WRITE flow — the writer initializer
        # may create the catalog, so the resolver's read-only reader then
        # opens an existing database (read paths never create it).
        _ = self.catalog.store

    def resolve_or_stage(
        self,
        request: SourceRequest,
        *,
        authorization: DownloadAuthorization | None = None,
        budget: AcquisitionBudget | None = None,
    ) -> AcquisitionResult:
        """Compatibility staging API; production transactions use select/stage.

        Legacy authorization objects describe requested target/caps only.
        Their unsigned policy/gap digests and expiry are not permissions.
        """
        scope = None
        if authorization is not None:
            if not isinstance(authorization, DownloadAuthorization):
                raise TypeError("authorization must be DownloadAuthorization")
            def scope(c):
                return (c.provider == authorization.provider
                        and c.provider_document_id in authorization.allowed_accessions)
            if authorization.max_items < 1:
                raise AcquisitionError("candidate scope allows no items")
            if budget is None:
                budget = AcquisitionBudget.from_limits(max_response_bytes=authorization.max_bytes,
                    max_seconds=30, max_cost_usd="0")
            else:
                budget.max_response_bytes = min(budget.max_response_bytes, authorization.max_bytes)
                if budget.response_bytes_used > budget.max_response_bytes:
                    raise AcquisitionError("candidate byte scope already exceeded")
        selected = self.select(request, budget=budget, candidate_scope=scope)
        if selected.status is not AcquisitionStatus.SELECTED:
            return selected
        return self.stage_selected(request, selected, budget=budget)

    def select(
        self, request: SourceRequest, *, budget: AcquisitionBudget | None = None,
        candidate_scope: Callable[[DownloadCandidate], bool] | None = None,
    ) -> AcquisitionResult:
        return self.select_for_ensure(request, budget=budget, candidate_scope=candidate_scope).result

    def discover_page(
        self, request: SourceRequest, *, budget: AcquisitionBudget | None = None,
        since_date: str | None = None,
    ) -> DiscoveryPage:
        """Enumerate one target's metadata without fetching any original bytes.

        This is the public metadata surface the scheduled refresh uses.  It
        reuses the same market routing, issuer-to-listing narrowing and
        candidate validation as ``ensure``; it only stops before the single
        target selection, so a range may return more than one candidate.
        """
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        if budget is not None and not isinstance(budget, AcquisitionBudget):
            raise TypeError("budget must be AcquisitionBudget")
        if request.market is None:
            raise MarketRoutingError("market is required before adapter discovery")
        if since_date is not None and require_acquisition_date(since_date, "since_date") > request.as_of_date:
            raise ValueError("since_date cannot be after the as-of date")
        adapter = self.adapters.for_market(request.market)
        if not isinstance(adapter, MetadataDiscoveryAdapter):
            return DiscoveryPage((), coverage="partial", reason_codes=("provider_metadata_only_unavailable",))
        adapter_request, identity_reason = self._provider_request_for_identity(request)
        if adapter_request is None:
            raise MarketRoutingError(identity_reason or "issuer_scope_has_no_target_listing")
        if budget is None:
            page = adapter.discover_page(adapter_request, since_date=since_date)
        else:
            if not getattr(adapter, "supports_acquisition_budget", False):
                return DiscoveryPage((), coverage="partial", reason_codes=("provider_metadata_budget_unavailable",))
            budget.ensure_open()
            page = adapter.discover_page_bounded(adapter_request, budget, since_date=since_date)
        self._validate_candidates(adapter_request, page.candidates, catalog=self.catalog)
        return page

    def select_for_ensure(
        self, request: SourceRequest, *, budget: AcquisitionBudget | None = None,
        candidate_scope: Callable[[DownloadCandidate], bool] | None = None,
    ) -> AcquisitionDecision:
        """Resolve or discover one target without fetching any original bytes."""
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        if budget is not None and not isinstance(budget, AcquisitionBudget):
            raise TypeError("budget must be AcquisitionBudget")
        if budget is not None:
            budget.ensure_open()
        resolution, verified = SourceResolver(self.catalog).resolve_for_acquisition(request, reconcile_scope=True)
        if resolution.status in {
            ResolutionStatus.REUSED_EXACT,
            ResolutionStatus.REUSED_EQUIVALENT,
        }:
            if request.mode == "latest_as_of":
                # WU-4.2: a local reuse is not proof of being up-to-date —
                # the provider must be consulted (metadata only) to decide
                # reuse vs gap. Fall through to the gap-plan path.
                pass
            elif candidate_scope is None:
                return AcquisitionDecision(AcquisitionResult(
                    schema_version=ACQUISITION_SCHEMA_VERSION,
                    status=AcquisitionStatus.REUSED,
                    resolution=resolution,
                    reason="existing_catalog_source_reused_before_adapter",
                ), verified)
        if resolution.status is ResolutionStatus.AMBIGUOUS:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.AMBIGUOUS,
                resolution=resolution,
                reason=resolution.reason,
            ))
        # Explicit intake may reconcile existing local declarations. A proven
        # local gap is not byte absence and must not trigger another fetch.
        local = self._prepare_local(request, budget=budget, verified_reuse=verified)
        recheck_local = False
        if local["status"] == "ready":
            if verified is None or local["operations"] or local["source_ref"] != verified.source_ref.to_dict():
                resolution, verified = SourceResolver(self.catalog).resolve_for_acquisition(request)
            if request.mode != "latest_as_of" and candidate_scope is None:
                if resolution.status is ResolutionStatus.AMBIGUOUS:
                    return AcquisitionDecision(AcquisitionResult(schema_version=ACQUISITION_SCHEMA_VERSION,
                        status=AcquisitionStatus.AMBIGUOUS, resolution=resolution, reason=resolution.reason))
                if verified is None:
                    raise SourceReadError("unavailable", "source_ref_changed", resolution.reason)
                return AcquisitionDecision(AcquisitionResult(schema_version=ACQUISITION_SCHEMA_VERSION,
                    status=AcquisitionStatus.REUSED, resolution=resolution,
                    reason="existing_local_source_reconciled_before_adapter"), verified)
        elif local["blocks_download"]:
            # Local scan resource/timeout limits never veto an explicit download.
            # Unrelated-file metadata noise and pinned-accession metadata gaps
            # defer to post-discovery recheck so true URL/accession or target-
            # period conflicts on an existing local file are still caught
            # fail-closed.
            if self._local_block_is_scan_limit(request, local):
                recheck_local = False
            elif self._local_block_defers_to_post_discovery(request, local):
                recheck_local = True
            else:
                if self._local_has_corruption_diagnostic(local):
                    raise SourceReadError("unavailable", "content_sha256_mismatch")
                return self._blocked_local(local, resolution)
        if request.mode == "latest_as_of":
            decision = self._gap_plan_result(request, resolution, budget=budget,
                                             candidate_scope=candidate_scope)
            if recheck_local:
                if decision.result.status is AcquisitionStatus.SELECTED:
                    return replace(decision, result=replace(decision.result, _recheck_local_after_discovery=True))
                if self._local_block_has_deferred_same_kind_diagnostic(request, local):
                    return self._blocked_local(local, resolution)
            return decision
        if not request.allow_download:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.MISSING,
                resolution=resolution,
                reason="download_required_but_not_allowed",
            ))
        if request.market is None:
            raise MarketRoutingError("market is required before adapter discovery")
        adapter = self.adapters.for_market(request.market)
        adapter_request, identity_reason = self._provider_request_for_identity(request)
        if adapter_request is None:
            status = (AcquisitionStatus.AMBIGUOUS
                      if identity_reason == "issuer_scope_has_multiple_target_listings"
                      else AcquisitionStatus.MISSING)
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=status,
                resolution=resolution,
                reason=identity_reason or "issuer_scope_has_no_target_listing",
            ))
        if budget is None:
            candidates = tuple(adapter.discover(adapter_request))
        else:
            self._require_bounded_adapter(adapter)
            budget.ensure_open()
            candidates = tuple(cast(Any, adapter).discover_bounded(adapter_request, budget))
        candidates = self._narrow_pinned_accession_candidates(adapter_request, candidates)
        self._validate_candidates(adapter_request, candidates, catalog=self.catalog)
        candidates = tuple(c for c in candidates
                           if (candidate_scope is None or candidate_scope(c))
                           and (c.filing_date is None or c.filing_date <= request.as_of_date))
        if not candidates:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.MISSING, resolution=resolution,
                adapter_name=adapter.name, reason="adapter_discovery_returned_no_candidate",
            ))
        if len(candidates) != 1:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.AMBIGUOUS, resolution=resolution,
                adapter_name=adapter.name, reason="adapter_discovery_returned_multiple_candidates",
            ))
        return AcquisitionDecision(AcquisitionResult(schema_version=ACQUISITION_SCHEMA_VERSION,
            status=AcquisitionStatus.SELECTED, resolution=resolution,
            adapter_name=adapter.name, candidate=candidates[0], reason="candidate_selected",
            _recheck_local_after_discovery=recheck_local))

    def _prepare_local(self, request: SourceRequest, *, budget: AcquisitionBudget | None,
                       verified_reuse: FilingReuseObservation | None = None,
                       verified_original_url: str | None = None) -> dict[str, Any]:

        limits = LocalPrepareLimits(timeout_seconds=budget.remaining_seconds) if budget is not None else None
        result = prepare_local_source_operation(
            self.catalog, request, limits=limits, verified_reuse=verified_reuse,
            verified_original_url=verified_original_url,
        )
        if budget is not None:
            budget.ensure_open()
        return result

    _LOCAL_SCAN_LIMIT_REASONS = frozenset({
        "local_prepare_deadline",
        "budget_exceeded",
        "local_candidate_limit",
        "local_source_group_limit",
        "local_discovery_entry_limit",
        "local_reconcile_busy",
    })
    _LOCAL_METADATA_NOISE_BLOCK_REASONS = frozenset({
        "local_metadata_gap",
        "local_metadata_incomplete",
        "local_document_kind_unresolved",
        "fiscal_period_unresolved",
    })
    _NON_BLOCKING_LOCAL_NOISE_DIAGNOSTICS = frozenset({
        "local_metadata_incomplete",
        "local_document_kind_unresolved",
        "fiscal_period_unresolved",
        "local_candidate_scope_unresolved",
        "local_original_missing",
        "trusted_scope_not_relevant",
        "optional_sec_cache_ignored",
        "sec_publication_sidecar_ignored",
        "inactive_issuer",
    })
    _DOCUMENT_SCOPED_NOISE_DIAGNOSTICS = frozenset({
        "local_metadata_incomplete",
        "local_document_kind_unresolved",
        "fiscal_period_unresolved",
        "local_candidate_scope_unresolved",
    })
    _PINNED_METADATA_GAP_DIAGNOSTICS = frozenset({
        "publication_date_unknown",
        "registered_identity_incomplete",
    })
    _PINNED_DIFFERENT_PERIOD_CONFLICT_DIAGNOSTICS = frozenset({
        "primary_issuer_conflict",
        "registered_identity_conflict",
    })
    _HARD_BLOCK_LOCAL_DIAGNOSTICS = frozenset({
        "content_sha256_mismatch",
        "publication_after_as_of",
        "root_admission_denied",
    })
    _PERIOD_FIELDS = frozenset({"document_kind", "fiscal_year", "fiscal_period"})
    _PROVENANCE_FIELDS = frozenset({
        "provider",
        "provider_document_id",
        "accession_number",
        "source_provider",
        "source_id",
        "document_id",
    })

    @classmethod
    def _local_has_hard_block_diagnostic(cls, local: dict[str, Any]) -> bool:
        diagnostics = local.get("diagnostics")
        if diagnostics is None:
            return False
        if not isinstance(diagnostics, (list, tuple)):
            return True
        for item in diagnostics:
            if not isinstance(item, dict):
                return True
            if item.get("reason") in cls._HARD_BLOCK_LOCAL_DIAGNOSTICS:
                return True
        return False

    @staticmethod
    def _local_has_corruption_diagnostic(local: dict[str, Any]) -> bool:
        diagnostics = local.get("diagnostics")
        if not isinstance(diagnostics, (list, tuple)):
            return False
        return any(
            isinstance(item, dict) and item.get("reason") == "content_sha256_mismatch"
            for item in diagnostics
        )

    @classmethod
    def _local_block_is_scan_limit(
        cls, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """Local-scan timeout/budget ceilings never veto an explicit download."""
        if not request.allow_download or local.get("status") == "ambiguous":
            return False
        reason = local.get("reason")
        if reason not in cls._LOCAL_SCAN_LIMIT_REASONS:
            return False
        diagnostics = local.get("diagnostics")
        if diagnostics is not None:
            if not isinstance(diagnostics, (list, tuple)):
                return False
            for item in diagnostics:
                if not isinstance(item, dict):
                    return False
                diag_reason = item.get("reason")
                if not isinstance(diag_reason, str) or diag_reason not in cls._NON_BLOCKING_LOCAL_NOISE_DIAGNOSTICS:
                    return False
        if request.mode in {"exact", "latest_as_of"}:
            return True
        # Legacy default mode (mode=None) preserves explicit byte-budget stops
        # before provider start while passing through scan timeouts/entry caps.
        return request.mode is None and reason != "budget_exceeded"

    def _local_block_is_verified_pinned_scan_limit(
        self, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """Pinned scan-limit with metadata-gap diagnostics requires per-doc verification and recheck."""
        if not (request.allow_download and request.provider and request.provider_document_id):
            return False
        if local.get("status") == "ambiguous":
            return False
        reason = local.get("reason")
        if reason not in self._LOCAL_SCAN_LIMIT_REASONS:
            return False
        if not (request.mode in {"exact", "latest_as_of"} or (request.mode is None and reason != "budget_exceeded")):
            return False
        diagnostics = local.get("diagnostics")
        if not isinstance(diagnostics, (list, tuple)) or not diagnostics:
            return False
        saw_pinned_gap = False
        for item in diagnostics:
            if not isinstance(item, dict):
                return False
            diag_reason = item.get("reason")
            if not isinstance(diag_reason, str):
                return False
            valid_id, doc_id = self._diagnostic_document_id(item)
            if not valid_id:
                return False
            if diag_reason in self._NON_BLOCKING_LOCAL_NOISE_DIAGNOSTICS:
                if diag_reason in self._DOCUMENT_SCOPED_NOISE_DIAGNOSTICS:
                    if doc_id is None or self._diagnostic_has_same_accession(doc_id, request):
                        return False
                continue
            if diag_reason in self._PINNED_METADATA_GAP_DIAGNOSTICS:
                if doc_id is None:
                    return False
                if self._load_diagnostic_metadata(doc_id, check_provenance=True) is None:
                    return False
                if self._diagnostic_has_same_accession(doc_id, request):
                    return False
                saw_pinned_gap = True
                continue
            return False
        return saw_pinned_gap

    @classmethod
    def _has_disputed_field(cls, fields: Any, target_fields: frozenset[str]) -> bool:
        if not fields:
            return False
        for field_path in fields:
            if not isinstance(field_path, str):
                return True
            leaf = field_path.rsplit(".", 1)[-1]
            if leaf in target_fields:
                return True
        return False

    @classmethod
    def _has_disputed_period_field(cls, fields: Any) -> bool:
        return cls._has_disputed_field(fields, cls._PERIOD_FIELDS)

    @staticmethod
    def _diagnostic_document_id(item: dict[str, Any]) -> tuple[bool, str | None]:
        """Extract a validated document_id from a diagnostic entry, failing closed on bad shapes."""
        if "document_id" in item and item["document_id"] is not None:
            doc_id = item["document_id"]
            if not isinstance(doc_id, str) or not doc_id.strip():
                return False, None
            return True, doc_id
        if "source_ref" in item and item["source_ref"] is not None:
            source_ref = item["source_ref"]
            if not isinstance(source_ref, dict):
                return False, None
            doc_id = source_ref.get("document_id")
            if not isinstance(doc_id, str) or not doc_id.strip():
                return False, None
            return True, doc_id
        return True, None

    def _load_diagnostic_metadata(
        self, document_id: str, *, check_provenance: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Read and project one indexed document's metadata, returning None fail-closed on errors/disputes."""
        try:
            row = self.catalog.reader.exact_source_version(document_id)
            if row is None:
                return None
            row_dict = dict(row)
            obs = observe_metadata(row_dict.get("metadata_json"))
            checked_fields = (
                self._PERIOD_FIELDS | self._PROVENANCE_FIELDS
                if check_provenance
                else self._PERIOD_FIELDS
            )
            if obs.problems or self._has_disputed_field(obs.disputed_declarations, checked_fields):
                return None
            projected = obs.project_document(row_dict)
            metadata = SourceResolver(self.catalog).project_source_metadata(projected)
            if self._has_disputed_field(metadata.get("_conflicted_fields") or (), checked_fields):
                return None
        except (SourceReadError, ValueError, KeyError, TypeError, OSError, sqlite3.Error):
            return None
        return projected, metadata

    def _diagnostic_matches_target_period(
        self, document_id: str, request: SourceRequest,
    ) -> bool:
        """True if an indexed document explicitly declares the exact requested period.

        Fails closed (returns True) on missing catalog rows, corrupt/disputed
        metadata, same-year unresolved fiscal_period, or lookup errors.
        For unperioded ``latest_as_of`` pre-discovery requests (no fiscal_year or
        fiscal_period yet), a valid indexed row is rechecked post-discovery
        against the selected candidate's concrete period.
        For non-periodic document kinds (e.g. ``prospectus``) on a pinned
        official download, period matching delegates to accession matching so
        unrelated legacy/retired files do not veto a distinct pinned filing.
        """
        loaded = self._load_diagnostic_metadata(document_id)
        if loaded is None:
            return True  # unprovable: fail closed
        projected, metadata = loaded
        doc_kind = metadata.get("document_kind") or projected.get("document_kind")
        if doc_kind != request.document_kind:
            return False
        if (
            request.document_kind not in PERIODIC_DOCUMENT_KINDS
            and request.allow_download
            and request.provider
            and request.provider_document_id
        ):
            return self._diagnostic_has_same_accession(document_id, request)
        if (
            request.mode == "latest_as_of"
            and request.fiscal_year is None
            and request.fiscal_period is None
        ):
            return False
        if request.fiscal_year is not None:
            if metadata.get("fiscal_year") != request.fiscal_year:
                return False
            if metadata.get("fiscal_period") is None:
                return True
        if request.fiscal_period is not None and metadata.get("fiscal_period") != request.fiscal_period:
            return False
        return True

    def _local_block_has_deferred_same_kind_diagnostic(
        self, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """True if a deferred latest_as_of block contains a same-kind or unprovable diagnostic."""
        diagnostics = local.get("diagnostics")
        if not isinstance(diagnostics, (list, tuple)) or not diagnostics:
            return True
        for item in diagnostics:
            if not isinstance(item, dict):
                return True
            reason = item.get("reason")
            if not isinstance(reason, str) or reason not in self._NON_BLOCKING_LOCAL_NOISE_DIAGNOSTICS:
                return True
            if reason not in self._DOCUMENT_SCOPED_NOISE_DIAGNOSTICS:
                continue
            valid_id, doc_id = self._diagnostic_document_id(item)
            if not valid_id or doc_id is None:
                return True
            loaded = self._load_diagnostic_metadata(doc_id)
            if loaded is None:
                return True
            projected, metadata = loaded
            doc_kind = metadata.get("document_kind") or projected.get("document_kind")
            if doc_kind == request.document_kind:
                return True
        return False

    def _diagnostic_has_same_accession(
        self, document_id: str, request: SourceRequest,
    ) -> bool:
        """True if an indexed document declares or disputes the same accession as request (fail-closed)."""
        if not request.provider_document_id:
            return False
        loaded = self._load_diagnostic_metadata(document_id, check_provenance=True)
        if loaded is None:
            return True
        projected, metadata = loaded
        containers: list[dict[str, Any]] = [metadata]
        raw_meta = projected.get("metadata")
        if isinstance(raw_meta, dict):
            for container_key in ("acquisition", "dayu_meta"):
                nested = raw_meta.get(container_key)
                if isinstance(nested, dict) and nested:
                    containers.append(nested)
        req_provider = request.provider.strip().casefold() if request.provider else None
        raw_target_id = request.provider_document_id.strip().casefold()
        for container in containers:
            obs_provider, _preferred, identities = SourceResolver.provider_identity(container)
            if not identities:
                continue
            provider_compatible = (
                req_provider is None
                or obs_provider is None
                or obs_provider.casefold() == req_provider
            )
            if not provider_compatible:
                continue
            effective_provider = req_provider or (obs_provider.casefold() if obs_provider else None)
            target_id = raw_target_id.replace("-", "") if effective_provider == "sec" else raw_target_id
            for observed in identities:
                observed_norm = observed.strip().casefold()
                if effective_provider == "sec":
                    observed_norm = observed_norm.replace("-", "")
                if observed_norm == target_id:
                    return True
        return False

    def _local_block_is_unrelated_noise(
        self, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """True only when a local metadata block is proven unrelated non-target noise
        or legacy metadata gaps resolved by an explicitly pinned official download.
        """
        if request.mode not in {None, "exact", "latest_as_of"} or not request.allow_download:
            return False
        if local.get("status") == "ambiguous":
            return False
        pinned = bool(request.provider and request.provider_document_id)
        allowed_block_reasons = (
            self._LOCAL_METADATA_NOISE_BLOCK_REASONS | {"primary_issuer_conflict"}
            if pinned
            else self._LOCAL_METADATA_NOISE_BLOCK_REASONS
        )
        if local.get("reason") not in allowed_block_reasons:
            return False
        diagnostics = local.get("diagnostics")
        if not isinstance(diagnostics, (list, tuple)) or not diagnostics:
            return False
        saw_document_noise = False
        for item in diagnostics:
            if not isinstance(item, dict):
                return False
            reason = item.get("reason")
            if not isinstance(reason, str):
                return False
            valid_id, doc_id = self._diagnostic_document_id(item)
            if not valid_id:
                return False
            if reason in self._NON_BLOCKING_LOCAL_NOISE_DIAGNOSTICS:
                if reason in self._DOCUMENT_SCOPED_NOISE_DIAGNOSTICS:
                    if doc_id is None:
                        return False
                    if self._diagnostic_has_same_accession(doc_id, request):
                        return False
                    if self._diagnostic_matches_target_period(doc_id, request):
                        return False
                    saw_document_noise = True
                continue
            if pinned and reason in self._PINNED_METADATA_GAP_DIAGNOSTICS:
                if doc_id is None:
                    return False
                if self._load_diagnostic_metadata(doc_id, check_provenance=True) is None:
                    return False
                if self._diagnostic_has_same_accession(doc_id, request):
                    return False
                saw_document_noise = True
                continue
            if pinned and reason in self._PINNED_DIFFERENT_PERIOD_CONFLICT_DIAGNOSTICS:
                if doc_id is None:
                    return False
                if self._diagnostic_has_same_accession(doc_id, request):
                    return False
                if self._diagnostic_matches_target_period(doc_id, request):
                    return False
                saw_document_noise = True
                continue
            return False
        return saw_document_noise

    def _local_block_defers_to_post_discovery(
        self, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """Allow discovery before a locked post-discovery local recheck."""
        if not request.allow_download or local.get("status") == "ambiguous":
            return False
        if self._local_has_hard_block_diagnostic(local):
            return False
        if self._local_block_is_verified_pinned_scan_limit(request, local):
            return True
        if (
            request.provider
            and request.provider_document_id
            and local.get("reason") in self._LOCAL_METADATA_NOISE_BLOCK_REASONS
        ):
            return True
        return self._local_block_is_unrelated_noise(request, local)

    def _local_block_allows_exact_download(
        self, request: SourceRequest, local: dict[str, Any],
    ) -> bool:
        """Unrelated local-scan limits or metadata noise must not veto an explicit download.

        Genuine target integrity, tampering, issuer-conflict, root-admission,
        ambiguity, publication-after-as-of, and exact-accession conflicts still
        block fail-closed.
        """
        if self._local_block_is_scan_limit(request, local):
            return True
        if self._local_block_is_verified_pinned_scan_limit(request, local):
            return True
        return self._local_block_is_unrelated_noise(request, local)

    @staticmethod
    def _blocked_local(local: dict[str, Any], resolution: ResolutionResult,
                       selection: AcquisitionResult | None = None) -> AcquisitionDecision:
        diagnostics = local.get("diagnostics", ())
        causes = sorted({
            item["reason"]
            for item in (diagnostics if isinstance(diagnostics, (list, tuple)) else ())
            if isinstance(item, dict) and isinstance(item.get("reason"), str)
        })
        observation = {
            "status": local["status"], "reason": local["reason"],
            "blocks_download": True,
            "causes": causes,
        }
        local_read_budgets = [item for item in local.get("operations", ())
                              if isinstance(item, dict) and item.get("operation") == "local_read_budget"]
        if len(local_read_budgets) > 1:
            raise AcquisitionError("local preparation returned multiple owner budget observations")
        if local_read_budgets:
            observation["local_read_budget"] = local_read_budgets[0]
        return AcquisitionDecision(AcquisitionResult(schema_version=ACQUISITION_SCHEMA_VERSION,
            status=AcquisitionStatus.AMBIGUOUS if local["status"] == "ambiguous" else AcquisitionStatus.MISSING,
            resolution=resolution, reason=local["reason"], local_preparation=observation,
            candidate=selection.candidate if selection else None,
            adapter_name=selection.adapter_name if selection else None,
            gap_plan=selection.gap_plan if selection else None))

    def _provider_request_for_identity(
        self, request: SourceRequest,
    ) -> tuple[SourceRequest | None, str | None]:
        """Resolve an issuer request to one exact provider listing, if possible.

        Providers download by a market-local listing ID. An issuer link may
        contain several listings in that market; choosing one by name or
        ordering would be unsafe, so callers must narrow it explicitly.
        """
        if request.identity_scope != "issuer":
            return request, None

        try:
            store = SecurityMasterStore(
                self.catalog.config.catalog_dir / "security_master"
            )
            security_ids = store.security_ids_for_issuer_link(
                request.market or "", request.issuer_link_id or "",
            )
        except (OSError, SecurityIdentityError, SecurityMasterUnavailableError):
            security_ids = ()
        if len(security_ids) != 1:
            return None, (
                "issuer_scope_has_multiple_target_listings"
                if len(security_ids) > 1
                else "issuer_scope_has_no_target_listing"
            )
        return replace(request, identity_scope="listing", security_id=security_ids[0]), None

    @staticmethod
    def _narrow_pinned_accession_candidates(
        request: SourceRequest,
        candidates: tuple[DownloadCandidate, ...],
    ) -> tuple[DownloadCandidate, ...]:
        """Drop sibling announcements when a pinned accession is present in the result.

        If zero returned candidates match the requested accession (or any element
        is not a DownloadCandidate), return ``candidates`` unchanged so
        ``_validate_candidates`` still fails closed.
        """
        if not request.provider_document_id or len(candidates) <= 1:
            return candidates
        if not all(isinstance(candidate, DownloadCandidate) for candidate in candidates):
            return candidates
        target_doc_id = request.provider_document_id.casefold()
        target_provider = request.provider.casefold() if request.provider else None
        matched = tuple(
            candidate
            for candidate in candidates
            if candidate.provider_document_id.casefold() == target_doc_id
            and (target_provider is None or candidate.provider.casefold() == target_provider)
        )
        return matched if matched else candidates

    @staticmethod
    def _validate_candidates(
        request: SourceRequest,
        candidates: tuple[DownloadCandidate, ...],
        *,
        catalog: SourceCatalog | None = None,
    ) -> None:

        link_store = (
            SecurityMasterStore(catalog.config.catalog_dir / "security_master")
            if catalog is not None else None
        )

        def issuer_link_lookup(market: str, security_id: str) -> str | None:
            if link_store is None:
                return None
            return link_store.issuer_link_id_for_security(market, security_id)

        for candidate in candidates:
            if not isinstance(candidate, DownloadCandidate):
                raise AcquisitionError("adapter returned a non-DownloadCandidate value")
            problem = candidate_scope_problem(
                request, candidate,
                issuer_link_lookup=issuer_link_lookup if link_store is not None else None,
            )
            if problem is not None:
                raise AcquisitionError(f"adapter candidate {problem} does not match request")

    def stage_selected(
        self, request: SourceRequest, selection: AcquisitionResult, *,
        budget: AcquisitionBudget | None = None,
    ) -> AcquisitionResult:
        return self.stage_for_ensure(request, selection, budget=budget).result

    def stage_for_ensure(
        self, request: SourceRequest, selection: AcquisitionResult, *,
        budget: AcquisitionBudget | None = None,
    ) -> AcquisitionDecision:
        """Recheck local identity, then stage the chosen target without rediscovery.

        The transaction service holds the target lock across this and import.
        """
        candidate = selection.candidate
        if selection.status is not AcquisitionStatus.SELECTED or candidate is None:
            raise AcquisitionError("staging requires a selected candidate")
        if not request.allow_download:
            raise AcquisitionError("staging requires a download request")
        self._validate_candidates(request, (candidate,), catalog=self.catalog)
        if candidate.filing_date and candidate.filing_date > request.as_of_date:
            raise AcquisitionError("candidate publication exceeds as-of")
        adapter = self.adapters.for_market(candidate.market)
        discovered_request = self.target_request(request, candidate)
        resolver = SourceResolver(self.catalog)
        discovered_resolution, verified = resolver.resolve_for_acquisition(
            discovered_request, observed_original_url=candidate.source_url,
        )
        if discovered_resolution.status is ResolutionStatus.MISSING and selection._recheck_local_after_discovery:
            local = self._prepare_local(discovered_request, budget=budget, verified_original_url=candidate.source_url)
            if local["blocks_download"] and not self._local_block_allows_exact_download(discovered_request, local):
                return self._blocked_local(local, replace(discovered_resolution, request_id=request.request_id),
                                           selection)
            if local["status"] == "ready":
                # The local inventory can register an original during the scoped retry.
                discovered_resolution, verified = resolver.resolve_for_acquisition(
                    discovered_request, observed_original_url=candidate.source_url,
                )
                if discovered_resolution.status is ResolutionStatus.MISSING:
                    raise SourceReadError("unavailable", "source_ref_changed", discovered_resolution.reason)
        if discovered_resolution.status in {
            ResolutionStatus.REUSED_EXACT,
            ResolutionStatus.REUSED_EQUIVALENT,
        }:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.REUSED,
                resolution=replace(discovered_resolution, request_id=request.request_id),
                adapter_name=adapter.name,
                candidate=candidate,
                reason="existing_catalog_source_reused_after_discovery",
                gap_plan=selection.gap_plan,
            ), verified)
        if discovered_resolution.status is ResolutionStatus.AMBIGUOUS:
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=AcquisitionStatus.AMBIGUOUS,
                resolution=replace(discovered_resolution, request_id=request.request_id),
                adapter_name=adapter.name, candidate=candidate,
                reason=discovered_resolution.reason,
                gap_plan=selection.gap_plan,
            ))
        request_directory = self.staging_root / acquisition_target_sha256(request, candidate)
        request_directory.mkdir(parents=True, exist_ok=True)
        if budget is None:
            receipt = adapter.fetch(candidate, request_directory)
        else:
            self._require_bounded_adapter(adapter)
            budget.ensure_open()
            bytes_before_fetch = budget.response_bytes_used
            receipt = cast(Any, adapter).fetch_bounded(candidate, request_directory, budget)
            budget.ensure_open()
            bytes_charged_during_fetch = (
                budget.response_bytes_used - bytes_before_fetch
            )
            if receipt.byte_size > bytes_charged_during_fetch:
                raise AcquisitionError(
                    "bounded adapter did not charge the staged response bytes"
                )
            if receipt.byte_size > budget.max_response_bytes - bytes_before_fetch:
                raise AcquisitionError(
                    "staged response exceeds remaining acquisition byte budget"
                )
        self._validate_receipt(candidate, receipt, request_directory)
        return AcquisitionDecision(AcquisitionResult(
            schema_version=ACQUISITION_SCHEMA_VERSION,
            status=AcquisitionStatus.STAGED,
            resolution=selection.resolution,
            adapter_name=adapter.name,
            candidate=candidate,
            receipt=receipt,
            reason="missing_source_downloaded_to_staging_pending_canonical_import",
            gap_plan=selection.gap_plan,
        ))

    @staticmethod
    def target_request(request: SourceRequest, candidate: DownloadCandidate) -> SourceRequest:
        """Pin the verified selection for lock recheck and final byte resolution."""
        return replace(
            request,
            mode="exact",
            identity_scope=(
                "listing" if request.identity_scope == "issuer" and candidate.security_id
                else request.identity_scope
            ),
            security_id=(
                candidate.security_id
                if request.identity_scope == "issuer" and candidate.security_id
                else request.security_id
            ),
            provider=candidate.provider,
            provider_document_id=candidate.provider_document_id,
            fiscal_year=request.fiscal_year or candidate.fiscal_year,
            fiscal_period=request.fiscal_period or candidate.fiscal_period,
            form_type=request.form_type or candidate.form_type,
            language=request.language or candidate.language,
        )

    def cleanup_target(self, request: SourceRequest, candidate: DownloadCandidate) -> None:
        """Remove only this transaction's scratch while its target lock is held."""
        target = self.staging_root / acquisition_target_sha256(request, candidate)
        if not target.exists() and not target.is_symlink():
            return
        root = self.staging_root.resolve(strict=True)
        try:
            target.resolve(strict=True).relative_to(root)
        except ValueError as exc:
            raise AcquisitionError("staging cleanup target escapes configured root") from exc
        if not target.is_dir():
            raise AcquisitionError("staging cleanup target is not a directory")
        for path in (target, *target.rglob("*")):
            if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
                raise AcquisitionError("staging cleanup refuses reparse or symbolic paths")
        shutil.rmtree(target)

    def _gap_plan_result(
        self,
        request: SourceRequest,
        resolution: ResolutionResult,
        *,
        budget: AcquisitionBudget | None = None,
        candidate_scope: Callable[[DownloadCandidate], bool] | None = None,
    ) -> AcquisitionDecision:
        """Discover once and align periods; an explicit intent can select a target."""
        if request.market is None:
            raise MarketRoutingError("market is required before adapter discovery")
        adapter = self.adapters.for_market(request.market)
        discovery_request, identity_reason = self._provider_request_for_identity(request)
        if discovery_request is None:
            status = (AcquisitionStatus.AMBIGUOUS
                      if identity_reason == "issuer_scope_has_multiple_target_listings"
                      else AcquisitionStatus.MISSING)
            plan = build_gap_plan(
                request_id=request.request_id,
                as_of_date=request.as_of_date,
                document_kind=request.document_kind,
                entity=request.entity,
                market=request.market,
                local_handles=list(resolution.matches),
                remote_candidates=[],
                provider_error=identity_reason,
            )
            return AcquisitionDecision(AcquisitionResult(
                schema_version=ACQUISITION_SCHEMA_VERSION,
                status=status,
                resolution=resolution,
                adapter_name=adapter.name,
                gap_plan=plan,
                reason=identity_reason or "issuer_scope_has_no_target_listing",
            ))
        # Latest discovery belongs to the provider, including its bounded
        # completeness window. Never guess a fiscal year from the cutoff.
        provider_error: str | None = None
        acquisition_failure = None
        try:
            if budget is None:
                discovered = tuple(adapter.discover(discovery_request))
            else:
                if not callable(getattr(adapter, "discover_bounded", None)):
                    raise AcquisitionError(
                        f"adapter {adapter.name} does not support bounded acquisition"
                    )
                if not getattr(adapter, "supports_acquisition_budget", False):
                    raise AcquisitionError(
                        f"adapter {adapter.name} does not support bounded acquisition"
                    )
                budget.ensure_open()
                discovered = tuple(
                    cast(Any, adapter).discover_bounded(discovery_request, budget)
                )
                budget.ensure_open()
        except AcquisitionBudgetExceeded:
            raise
        except Exception as exc:  # offline / rate-limit / adapter failure
            _logger.debug("acquisition discovery adapter failed", exc_info=True)
            provider_error = f"{type(exc).__name__}: {exc}"
            attach_acquisition_failure(exc, budget=budget, code="acquisition_validation_failed")
            acquisition_failure = published_acquisition_failure(exc)
            discovered = ()
        discovered = self._narrow_pinned_accession_candidates(discovery_request, discovered)
        self._validate_candidates(discovery_request, discovered, catalog=self.catalog)
        discovered = tuple(c for c in discovered if candidate_scope is None or candidate_scope(c))
        candidate = None
        verified = None
        status = AcquisitionStatus.GAP
        reason = "metadata_only_gap_plan" if provider_error is None else "metadata_only_gap_plan_provider_unavailable"
        if request.allow_download and provider_error is None:
            eligible = tuple(c for c in discovered if c.filing_date and c.filing_date <= request.as_of_date)
            if eligible:
                if request.provider_document_id:
                    target_doc_id = request.provider_document_id.casefold()
                    target_provider = request.provider.casefold() if request.provider else None
                    pinned_matches = tuple(
                        c for c in dict.fromkeys(eligible)
                        if c.provider_document_id.casefold() == target_doc_id
                        and (target_provider is None or c.provider.casefold() == target_provider)
                    )
                    if len(pinned_matches) == 1:
                        candidate, status, reason = (
                            pinned_matches[0], AcquisitionStatus.SELECTED, "latest_candidate_selected",
                        )
                    elif len(pinned_matches) > 1:
                        status, reason = AcquisitionStatus.AMBIGUOUS, "latest_candidate_identity_ambiguous"
                else:
                    period_order = {"Q1": 1, "H1": 2, "Q2": 2, "Q3": 3, "H2": 4, "Q4": 4, "FY": 4}
                    ranks = {
                        c: (
                            c.fiscal_year or 0,
                            period_order.get((c.fiscal_period or "").upper(), 0),
                            c.filing_date,
                            c.amended,
                        )
                        for c in eligible
                    }
                    top = tuple(c for c in dict.fromkeys(eligible) if ranks[c] == max(ranks.values()))
                    if len(top) == 1:
                        candidate, status, reason = top[0], AcquisitionStatus.SELECTED, "latest_candidate_selected"
                    else:
                        status, reason = AcquisitionStatus.AMBIGUOUS, "latest_candidate_identity_ambiguous"
            elif candidate_scope is None and resolution.status in {
                ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT,
            }:
                # Provider discovery may have run long enough for the local
                # version to change. Observe current bytes at this boundary.
                resolution, verified = SourceResolver(self.catalog).resolve_for_acquisition(request)
                if verified is not None:
                    status, reason = AcquisitionStatus.REUSED, "local_source_latest_as_of_provider_metadata"
                elif resolution.status is ResolutionStatus.AMBIGUOUS:
                    status, reason = AcquisitionStatus.AMBIGUOUS, resolution.reason
        plan = build_gap_plan(
            request_id=request.request_id,
            as_of_date=request.as_of_date,
            document_kind=request.document_kind,
            entity=request.entity,
            market=request.market,
            local_handles=list(resolution.matches),
            remote_candidates=list(discovered),
            provider_error=provider_error,
        )
        return AcquisitionDecision(AcquisitionResult(
            schema_version=ACQUISITION_SCHEMA_VERSION,
            status=status,
            resolution=resolution,
            adapter_name=adapter.name,
            gap_plan=plan,
            candidate=candidate,
            reason=reason,
            acquisition_failure=acquisition_failure,
        ), verified)

    @staticmethod
    def _require_bounded_adapter(adapter: Any) -> None:
        if (
            not callable(getattr(adapter, "discover_bounded", None))
            or not callable(getattr(adapter, "fetch_bounded", None))
            or not getattr(adapter, "supports_acquisition_budget", False)
        ):
            raise AcquisitionError(
                f"adapter {adapter.name} does not support bounded acquisition"
            )

    @staticmethod
    def _validate_receipt(
        candidate: DownloadCandidate,
        receipt: DownloadReceipt,
        staging_directory: Path,
    ) -> None:
        if not isinstance(receipt, DownloadReceipt):
            raise AcquisitionError("adapter returned a non-DownloadReceipt value")
        problem = receipt_binding_problem(candidate, receipt)
        if problem is not None:
            raise AcquisitionError(f"receipt {problem} does not match candidate")
        path = Path(receipt.staged_path).resolve(strict=True)
        allocated = staging_directory.resolve(strict=True)
        try:
            path.relative_to(allocated)
        except ValueError as exc:
            raise AcquisitionError("receipt path is outside allocated staging") from exc
        if not path.is_file():
            raise AcquisitionError("receipt staged_path is not a regular file")
        stat = path.stat()
        if stat.st_size != receipt.byte_size:
            raise AcquisitionError("receipt byte_size does not match staged file")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != receipt.content_sha256:
            raise AcquisitionError("receipt SHA-256 does not match staged file")
        if (
            receipt.mime_type == "application/pdf"
        ):
            with path.open("rb") as stream:
                if stream.read(5) != b"%PDF-":
                    raise AcquisitionError("staged PDF does not have PDF magic")
        if not 200 <= receipt.http_status < 300:
            raise AcquisitionError("receipt HTTP status is not successful")


__all__ = [
    "ACQUISITION_SCHEMA_VERSION",
    "DOWNLOAD_CANDIDATE_SCHEMA_VERSION",
    "DiscoveryPage",
    "AcquisitionCoordinator",
    "AcquisitionDecision",
    "AcquisitionError",
    "AcquisitionResult",
    "AcquisitionStatus",
    "AdapterRegistry",
    "DownloadAdapter",
    "DownloadCandidate",
    "DownloadReceipt",
    "MarketRoutingError",
]
