"""Path-independent, exact-version reads from the local source catalog.

This is the first v2 read slice.  The public reference contains identity only;
each open checks the current catalog, root policy and actual bytes again.
Period and historical availability belong to selection. Capture descriptions
and old read fingerprints are observations, never byte access prerequisites.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Protocol

from .document_kinds import PERIODIC_DOCUMENT_KINDS
from .policy import export_policy_2x_sha256
from .qualification import qualify_source, latest_source_index
from .filing_scope_qualification import source_scope_qualification
from .source_read_policy import exact_source_read_policy_sha256, source_read_policy_sha256
from .reader import CatalogReaderUnavailable
from .metadata_observation import observe_metadata
from company_wiki.source_catalog.read_budget import ReadBudget
from .resolver import (
    SourceRequest,
    SourceResolver,
    effective_filing_language,
    is_english_companion_title,
)
from .catalog_read_port import CatalogReadAccess
from .identity_candidates import iter_identity_filing_candidates
from .location_read_contract import FilingReuseObservation as FilingReuseObservation
from .store import metadata_state
from .security_code import canonical_security_code
from .source_location import relative_segments
from .source_reported_period import reported_fiscal_year


from company_wiki.source_contract import (
    normalize_identity_text,
    SOURCE_REF_SCHEMA_VERSION, ReviewSnapshot, SourceChunkSink,
    SourceChunkSinkError, SourceExportPort, SourceProcessingDescriptor, SourceReadBudgetPort,
    SourceReadError, SourceRef, SourceVersionPort, VerifiedContent, VerifiedVersionReceipt,
)
from company_wiki.source_contract.source_version import (
    SOURCE_READ_RECEIPT_SCHEMA_VERSION as SOURCE_READ_RECEIPT_SCHEMA_VERSION,
)
from .source_references import query_source_reference
from .source_references import query_exact_pair_reference
import company_wiki.source_catalog.source_availability as source_availability
from .canonical_scope import qualified_source_scope
from .security_identity import (
                    SecurityIdentityError,
                    SecurityMasterStore,
                    SecurityMasterUnavailableError,
                )

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_SUPPORTED_READ_PURPOSES = frozenset(
    {"preview", "filing_reuse", "source_export", "narrative_derivation"}
)
_ADMISSION_NONPRIMARY_ROLES = frozenset(
    {"original_primary", "original_attachment", "indexed_only"}
)
_EXACT_SOURCE_FACT_FIELDS = (
    "document_kind", "canonical_entity_id", "market", "security_id",
    "fiscal_year", "fiscal_period", "period_end", "published_date", "form_type",
    "title", "language",
)
_SCOPE_UNOBSERVED = object()


@dataclass(frozen=True)
class _VersionMetadataSnapshot:
    """Keep recorded read identity independent of derived presentation."""

    recorded: dict[str, str | int | None]
    reported_year: int | None

    def public_manifest(self) -> dict[str, str | int | None]:
        return {**self.recorded, "fiscal_year": self.reported_year}


def _call_source_chunk_sink(operation: Callable[..., None], *args: Any) -> None:
    try:
        operation(*args)
    except SourceChunkSinkError:
        raise
    except Exception as exc:
        raise SourceChunkSinkError("source chunk sink operation failed") from exc


class SourceScopeVerifier(Protocol):
    """Public plugin contract for checking source facts against verified bytes."""

    ref: SourceRef
    needs_original: bool

    def verify(self, data: bytes, *, budget: SourceReadBudgetPort) -> Any: ...












@dataclass(frozen=True)
class SourceQueryResult:
    status: str
    matches: tuple[SourceRef, ...]
    reason: str
    schema_version: str = SOURCE_REF_SCHEMA_VERSION
    excluded_candidates: tuple[dict[str, object], ...] = ()


class SourceVersionReader:
    """Read an exact catalog version without accepting or returning a raw path."""

    __slots__ = ("__catalog", "__runtime_policy", "__cached_read_policy")

    def __init__(self, catalog: CatalogReadAccess, *, runtime_policy: dict[str, Any] | None = None):
        self.__catalog = catalog
        self.__runtime_policy = deepcopy(runtime_policy) if runtime_policy is not None else None
        self.__cached_read_policy: tuple[Any, str] | None = None

    def as_export_port(self) -> SourceExportPort:
        """Give the exporter verified bytes and metadata through its own port."""
        return _ExportReader(self)

    def as_version_port(self) -> SourceVersionPort:
        """Give the parser verified bytes, metadata and a transactional stream."""
        return _ProcessingReader(self)

    def __read_context(self) -> tuple[SourceResolver, dict[str, Any] | None, str]:
        """Use current steady facts, or a caller's explicit compatibility view.

        An automatically discovered rollout file cannot grant or deny reads.
        """
        policy = self.__runtime_policy
        config = self.__catalog.config
        cached = self.__cached_read_policy
        if cached is not None and cached[0] == config:
            read_policy_sha256 = cached[1]
        else:
            read_policy_sha256 = source_read_policy_sha256(config, policy)
            self.__cached_read_policy = (config, read_policy_sha256)
        resolver = SourceResolver(self.__catalog, runtime_policy=policy)
        return resolver, policy, read_policy_sha256

    def __resolver_and_read_policy(
        self, expected_read_policy_sha256: str | None = None, *, ref: SourceRef | None = None,
    ) -> tuple[SourceResolver, str]:
        """Report the current fingerprint; stored fingerprints are lineage."""
        resolver, policy, read_policy_sha256 = self.__read_context()
        self.__validate_read_policy_pin(expected_read_policy_sha256)
        if expected_read_policy_sha256 is not None:
            if expected_read_policy_sha256 != read_policy_sha256 and ref is not None:
                read_policy_sha256 = self.__exact_read_policy(ref, resolver, policy)
        return resolver, read_policy_sha256

    @staticmethod
    def __validate_read_policy_pin(value: str | None) -> None:
        if value is not None and (not isinstance(value, str) or not _SHA256.fullmatch(value)):
            raise SourceReadError("blocked", "invalid_read_policy_pin")

    def __resolver_for_request(self) -> SourceResolver:
        return self.__resolver_and_read_policy()[0]

    def read_policy_sha256(self, ref: SourceRef | None = None) -> str:
        """Return scoped schema-3 identity, or global schema-2 selection identity.

        No-argument calls retain their existing selection/legacy semantics.
        Physical location is resolved and actual bytes checked again on open.
        """
        resolver, policy, global_pin = self.__read_context()
        if ref is None:
            return global_pin
        return self.__exact_read_policy(ref, resolver, policy)

    def __exact_read_policy(
        self, ref: SourceRef, resolver: SourceResolver, runtime_policy: dict[str, Any] | None,
        *, metadata: _VersionMetadataSnapshot | None = None,
    ) -> str:
        if metadata is None:
            metadata = self.__describe_version(ref, resolver)
        try:
            locations = self.__catalog.reader.exact_source_locations(ref.document_id, ref.source_id)
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error
        return exact_source_read_policy_sha256(
            self.__catalog.config, runtime_policy, source_ref=asdict(ref),
            source_facts={field: metadata.recorded.get(field) for field in _EXACT_SOURCE_FACT_FIELDS},
            registered_root_ids=(location["root_id"] for location in locations),
        )

    def __candidate_pages(
        self, request: SourceRequest, *, include_unknown_publication: bool = False,
        identity_tokens: tuple[str, ...] | None = None,
    ) -> Iterator[dict[str, Any]]:
        tokens = identity_tokens if identity_tokens is not None else (normalize_identity_text(request.entity),)
        candidates = iter_identity_filing_candidates(
            self.__catalog, document_kind=request.document_kind, identity_tokens=tokens,
            published_on_or_before=None if include_unknown_publication else request.as_of_date,
        )
        try:
            for number, document in enumerate(candidates, start=1):
                if number > 20_000:
                    raise SourceReadError("unavailable", "candidate_budget_exceeded")
                yield document
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error

    def query_ref(self, document_id: str, source_id: str, expected_sha256: str) -> SourceRef:
        """Resolve the document's primary source version by its exact identity."""
        return query_source_reference(
            lambda: self.__catalog.reader, document_id, source_id, expected_sha256
        )

    def query_exact_pair_ref(
        self, document_id: str, source_id: str, expected_sha256: str,
    ) -> SourceRef:
        """Resolve an exact registered (document, source, sha) version pair.

        This explicit operation includes non-primary history and attachment
        versions.  It never substitutes the document's primary source; callers
        that need the established primary-only lookup keep using ``query_ref``.
        Availability and current action policy remain open gates.
        """
        return query_exact_pair_reference(
            lambda: self.__catalog.reader, document_id, source_id, expected_sha256
        )

    def query_local(self, request: SourceRequest) -> SourceQueryResult:
        """Find indexed versions by business identity without opening source bytes.

        This lookup never scans, downloads, or grants permission to reuse a
        filing.  The selected action is checked again by open_version.
        """
        return self.__query_local(request, include_unknown_publication=False)

    def lookup_transcript_import(self, request: SourceRequest) -> SourceQueryResult:
        """Find an exact stored transcript for duplicate suppression.

        A missing publication date is reported explicitly and never changes
        the normal as-of query contract. This lookup is for import idempotency,
        not historical evidence selection.
        """
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        if (
            request.document_kind != "investor_call_transcript"
            or request.market is None
            or request.security_id is None
            or request.fiscal_year is None
            or request.fiscal_period is None
            or request.provider is None
            or request.mode not in {None, "exact"}
        ):
            raise ValueError("transcript import lookup requires exact company and period")
        return self.__query_local(request, include_unknown_publication=True)

    def __query_local(
        self, request: SourceRequest, *, include_unknown_publication: bool
    ) -> SourceQueryResult:
        if not isinstance(request, SourceRequest):
            raise TypeError("request must be SourceRequest")
        resolver = self.__resolver_for_request()
        found: list[tuple[str, str, SourceRef, str, str, bool, bool]] = []
        possible_period_matches: list[SourceRef] = []
        found_scopes: list[dict] = []
        excluded: list[dict[str, object]] = []

        def make_query_result(status: str, matches: tuple[SourceRef, ...], reason: str) -> SourceQueryResult:
            return SourceQueryResult(status, matches, reason,
                                     excluded_candidates=tuple(excluded))

        candidate_tokens = resolver.filing_identity_tokens(request)
        for document in self.__candidate_pages(
            request, include_unknown_publication=True, identity_tokens=candidate_tokens,
        ):
            document = observe_metadata(document.get("metadata")).project_document(document)
            metadata = resolver.project_source_metadata(document)
            if not resolver.entity_matches(
                request.entity, document, metadata=metadata,
                identity_tokens=candidate_tokens,
            ):
                continue
            if "published_date" in metadata:
                document["published_date"] = metadata["published_date"]
            if resolver.match_source_identity(
                market=request.market,
                security_id=request.security_id,
                issuer_link_id=request.issuer_link_id,
                metadata=metadata,
            ) != "match":
                continue
            period_unconfirmed = False
            if request.fiscal_year is not None:
                year = reported_fiscal_year(document["document_kind"], metadata)
                if year != request.fiscal_year:
                    period_unconfirmed = (
                        year is None and resolver.fiscal_year(document, metadata) == request.fiscal_year
                    )
                    if not period_unconfirmed:
                        continue
            if request.form_type and metadata.get("form_type") != request.form_type:
                continue
            if request.fiscal_period and (
                metadata.get("fiscal_period") != request.fiscal_period
            ):
                continue
            eff_language = effective_filing_language(
                metadata.get("language"), document.get("title"), request.market,
            )
            if request.language:
                lang_ok = eff_language == request.language or (
                    eff_language is not None
                    and eff_language.partition("-")[0].lower() == request.language.partition("-")[0].lower()
                )
                if not lang_ok:
                    continue
            provider, provider_document_id, identities = resolver.provider_identity(metadata)
            if request.provider and (
                provider != request.provider
                if include_unknown_publication
                else provider is not None and provider != request.provider
            ):
                continue
            if request.provider_document_id and (
                request.provider_document_id not in identities
                or (request.provider and provider != request.provider)
            ):
                continue
            source_id = str(document["source_id"] or "")
            digest = str(document["content_sha256"] or "")
            if not source_id or not _SHA256.fullmatch(digest):
                continue
            try:
                ref = self.query_ref(document["document_id"], source_id, digest)
            except SourceReadError:
                continue
            availability = source_availability.stored_availability_evidence(self.__catalog, ref) if not document["published_date"] else None
            qualification = qualify_source(document["published_date"], as_of_date=request.as_of_date,
                                           availability_evidence=availability, source_sha256=ref.content_sha256)
            if not qualification.historical_date_eligible and not (
                include_unknown_publication and qualification.publication_status == "unknown"
            ):
                excluded.append({"source_ref": asdict(ref), "qualification": qualification.to_dict()})
                continue
            if period_unconfirmed:
                possible_period_matches.append(ref)
                continue
            published = str(document["published_date"] or "")
            retrieved = str(document.get("retrieved_at") or metadata.get("retrieved_at") or "")
            has_url = bool(metadata.get("source_url") or metadata.get("https_url"))
            is_en_companion = is_english_companion_title(document.get("title")) or (
                (eff_language or "").lower().startswith("en")
            )
            found.append((published, provider_document_id or "", ref, provider or "", retrieved, has_url, is_en_companion))
            scope = qualified_source_scope(self.__catalog, ref, document)
            scope_verified = scope.authority == "source-facts"
            scope_entry = dict(scope.facts)
            if not scope_verified:
                if scope_entry.get("fiscal_year") is None and metadata.get("fiscal_year") is not None:
                    scope_entry["fiscal_year"] = metadata.get("fiscal_year")
                if not scope_entry.get("fiscal_period") and metadata.get("fiscal_period"):
                    scope_entry["fiscal_period"] = metadata.get("fiscal_period")
            found_scopes.append({**scope_entry, "scope_verified": scope_verified,
                                 "published_date": published, "provider_document_id": provider_document_id,
                                 "source_id": source_id})
        if not found:
            if possible_period_matches:
                return make_query_result(
                    "ambiguous", tuple(possible_period_matches), "reported_fiscal_year_unconfirmed",
                )
            return make_query_result("not_found", (), "no_local_match")
        if request.mode == "latest_as_of":
            selected = latest_source_index(found_scopes)
            if selected is None:
                return make_query_result("ambiguous", tuple(item[2] for item in found), "latest_period_or_revision_unknown")
            return make_query_result("found", (found[selected][2],), "latest_as_of")
        if len(found) > 1:
            # FG-22 / FG-27: If multiple local copies represent the exact same provider filing
            # (identical non-empty provider + provider_document_id), or if dated canonical copies
            # / primary statutory CN copies (vs English companion 英文版) narrow the set to one
            # filing, pick deterministically instead of deadlocking with multiple_local_matches.
            def _rank(entry: tuple[str, str, SourceRef, str, str, bool, bool]) -> tuple[bool, str, bool, str, int, str]:
                pub, _pid, ref_obj, _prov, ret, url_ok, _en = entry
                return (bool(pub), pub, url_ok, ret, ref_obj.byte_size, ref_obj.source_id)

            dated = [item for item in found if item[0]]
            pool = dated if dated else found
            if request.market == "CN" and not request.language and len(pool) > 1:
                primary_cn = [item for item in pool if not item[6]]
                if primary_cn:
                    pool = primary_cn
            provider_keys = {(item[3], item[1]) for item in pool if item[3] and item[1]}
            if len(pool) == 1:
                found = pool
            elif len(provider_keys) == 1 and all(item[3] and item[1] for item in pool):
                found = [max(pool, key=_rank)]
            else:
                return make_query_result(
                    "ambiguous", tuple(item[2] for item in found),
                    "multiple_local_matches",
                )
        if not found[0][0] and include_unknown_publication:
            return make_query_result(
                "unknown_publication", (found[0][2],), "publication_date_unknown"
            )
        return make_query_result("found", (found[0][2],), "one_local_match")

    def describe_version(self, ref: SourceRef) -> dict[str, str | int | None]:
        """Project catalog-owned display and capture facts for an exact version.

        A reported year may be read from the captured disclosure title. A
        scanner title derived from a filename stays outside the manifest.
        """
        return self.__describe_version(ref, self.__resolver_for_request()).public_manifest()

    def __describe_version(
        self, ref: SourceRef, resolver: SourceResolver,
    ) -> _VersionMetadataSnapshot:
        """Project recorded and derived facts under one visibility context."""
        snapshot, _ = self.__describe_version_with_row(ref, resolver)
        return snapshot

    def __describe_version_with_row(
        self,
        ref: SourceRef,
        resolver: SourceResolver,
        *,
        version_row: Any = None,
        ref_verified: bool = False,
    ) -> tuple[_VersionMetadataSnapshot, Any]:
        """Project recorded and derived facts alongside the fetched version row."""
        if not isinstance(ref, SourceRef):
            raise TypeError("ref must be SourceRef")
        if not ref_verified and self.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256) != ref:
            raise SourceReadError("unavailable", "source_ref_changed")
        if version_row is None:
            try:
                version_row = self.__catalog.reader.exact_source_version(ref.document_id)
            except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
                raise SourceReadError("unavailable", "catalog_unavailable") from original_error
            if version_row is None:
                raise SourceReadError("not_indexed", "document_not_indexed")
        observation = observe_metadata(version_row["metadata_json"])
        shared = observation.metadata
        row: dict[str, Any] = observation.project_document(dict(version_row))
        visible = resolver.project_source_metadata(
            {"source_id": ref.source_id, "metadata": shared}
        )
        def claim(key: str) -> str | None:
            value = visible.get(key)
            return str(value).strip() or None if value is not None else None

        source_url = claim("source_url") or claim("https_url")
        if source_url and not source_url.startswith(("https://", "http://")):
            source_url = None
        document_kind = str(row["document_kind"] or "")
        declared_year = claim("fiscal_year")
        recorded_year = int(declared_year) if declared_year and re.fullmatch(r"\d{4}", declared_year) else None
        recorded = {
            "document_id": ref.document_id,
            "source_id": ref.source_id,
            "content_sha256": ref.content_sha256,
            "byte_size": ref.byte_size,
            "mime_type": ref.mime_type,
            "title": claim("source_title"),
            "document_kind": document_kind or None,
            "published_date": visible.get("published_date", str(row["published_date"] or "") or None),
            "source_url": source_url,
            "retrieved_at": claim("retrieved_at"),
            "collector_name": claim("collector_name"),
            "collector_version": claim("collector_version"),
            "canonical_entity_id": claim("canonical_entity_id"),
            "display_name": claim("display_name"),
            "market": claim("market"),
            "security_id": claim("security_id"),
            "fiscal_year": recorded_year,
            "fiscal_period": claim("fiscal_period"),
            "period_end": claim("period_end"),
            "form_type": claim("form_type"),
            "provider": claim("provider"),
            "provider_document_id": claim("provider_document_id"),
            "language": claim("language"),
        }
        return _VersionMetadataSnapshot(recorded, reported_fiscal_year(document_kind, visible)), version_row

    def metadata_diagnostics(self, ref: SourceRef) -> dict[str, object]:
        """Read-only field quality for an exact source, outside the v2 manifest."""
        self.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256)
        row = self.__catalog.reader.exact_source_version(ref.document_id)
        if row is None:
            raise SourceReadError("not_indexed", "document_not_indexed")
        return observe_metadata(row["metadata_json"]).to_dict()

    def availability_evidence(self, ref: SourceRef) -> dict[str, str] | None:
        """Read recorded historical availability for the exact source reference."""

        return source_availability.verified_availability_evidence(self.__catalog, ref)

    def open_described_version(
        self, ref: SourceRef, *, purpose: str = "source_export",
        expected_read_policy_sha256: str | None = None,
        identity_cache_dir: Path | None = None,
        budget: SourceReadBudgetPort | None = None,
    ) -> tuple[VerifiedContent, dict[str, str | int | None]]:
        """Observe facts once and verify the actual buffer under one read context."""
        self.__validate_read_policy_pin(expected_read_policy_sha256)
        resolver, policy, global_pin = self.__read_context()
        metadata, version_row = self.__describe_version_with_row(ref, resolver)
        pin = (global_pin if expected_read_policy_sha256 == global_pin else
               self.__exact_read_policy(ref, resolver, policy, metadata=metadata))
        qualification = None
        if purpose == "filing_reuse":
            qualification = source_scope_qualification(
                self.__catalog, ref, metadata=metadata.recorded,
                identity_cache_dir=identity_cache_dir,
            )
        opened = self.__verified_version(
            ref, purpose=purpose, expected_read_policy_sha256=None,
            retain_bytes=True, current_read_policy_sha256=pin,
            budget=budget, scope_qualification=qualification,
            resolver=resolver, version_row=version_row, metadata=metadata, ref_verified=True,
        )
        assert isinstance(opened, VerifiedContent)
        return opened, metadata.public_manifest()

    def describe_candidate(self, ref: SourceRef) -> dict[str, object]:
        """DB-only, pathless prequalification for a filing consumer.

        Capture fields are observations from an indexed location, not source
        version identity. Security code is the source identity's canonical
        market representation; describe_version retains the observed value.
        The final open must still verify the current bytes.
        """
        snapshot, version = self.__describe_version_with_row(ref, self.__resolver_for_request())
        manifest = snapshot.public_manifest()
        try:
            locations = self.__catalog.source_location_candidates(
                ref.document_id, ref.source_id
            )
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error
        roots = {root.root_id: root for root in self.__catalog.config.roots}
        capture: dict[str, object] | None = None
        for location in sorted(
            locations,
            key=lambda item: (item.candidate_rank or 2**31, item.root_id,
                              item.relative_path, item.location_id),
        ):
            root = roots.get(location.root_id)
            if root is None or location.candidate_rank <= 0 or relative_segments(
                location.relative_path
            ) is None:
                continue
            if root.allowed_document_kinds and version["document_kind"] not in (
                root.allowed_document_kinds
            ):
                continue
            if root.allowed_statuses and version["source_status"] not in (
                root.allowed_statuses
            ):
                continue
            if root.max_file_size is not None and ref.byte_size > root.max_file_size:
                continue
            observed, problem = metadata_state(location.manifest_json)
            if problem is not None:
                continue
            if observed.get("content_sha256") not in (None, "", ref.content_sha256):
                continue
            # Prefer a complete observation, but retain a sparse one without
            # discarding its known fields or combining different locations.
            if capture is None:
                capture = observed
            if all(
                isinstance(observed.get(key), str) and observed[key].strip()
                for key in ("retrieved_at", "collector_name", "collector_version")
            ):
                capture = observed
                break

        review_status = self.__current_review(ref).status
        url = manifest["source_url"]
        https_url = url if isinstance(url, str) and url.startswith("https://") else None
        period_known = bool(
            manifest["fiscal_year"] is not None
            or manifest["fiscal_period"]
            or manifest["period_end"]
        )
        capture_complete = all(
            isinstance(value, str) and value.strip()
            for value in (
                (capture or {}).get(key)
                for key in ("retrieved_at", "collector_name", "collector_version")
            )
        )
        candidate: dict[str, object] = {
            "source_ref": asdict(ref),
            "document_id": ref.document_id,
            "source_id": ref.source_id,
            "title": manifest["title"],
            "document_kind": manifest["document_kind"],
            "fiscal_year": manifest["fiscal_year"],
            "fiscal_period": manifest["fiscal_period"],
            "period_end": manifest["period_end"],
            "form_type": manifest["form_type"],
            "published_date": manifest["published_date"],
            "https_url": https_url,
            "snapshot_sha256": ref.content_sha256,
            "byte_size": ref.byte_size,
            "mime_type": ref.mime_type,
            "retrieved_at": capture.get("retrieved_at") if capture else None,
            "collector_name": capture.get("collector_name") if capture else None,
            "collector_version": capture.get("collector_version") if capture else None,
            "provider": manifest["provider"],
            "provider_document_id": manifest["provider_document_id"],
            "canonical_entity_id": manifest["canonical_entity_id"],
            "display_name": manifest["display_name"],
            "market": manifest["market"],
            "security_id": canonical_security_code(
                str(manifest["security_id"]) if manifest["security_id"] is not None else None,
                str(manifest["market"]) if manifest["market"] is not None else None,
            ),
            "language": manifest["language"],
            "capture_ready": bool(
                capture_complete and https_url and manifest["published_date"]
                and (period_known or manifest["document_kind"] not in PERIODIC_DOCUMENT_KINDS)
            ),
            "prompt_injection_status": review_status,
            "capture_provenance": "indexed_location_manifest" if capture else None,
        }
        market = candidate.get("market")
        security_id = candidate.get("security_id")
        if isinstance(market, str) and isinstance(security_id, str) and security_id:
            try:

                store = SecurityMasterStore(
                    Path(self.__catalog.config.catalog_dir) / "security_master"
                )
                issuer_link_id = store.issuer_link_id_for_security(market, security_id)
            except (OSError, SecurityIdentityError, SecurityMasterUnavailableError):
                issuer_link_id = None
            if issuer_link_id is not None:
                candidate["issuer_link_id"] = issuer_link_id
        return candidate

    def __current_review(self, ref: SourceRef) -> ReviewSnapshot:
        """Return default diagnostic without extra DB lookups (prompt_review retired)."""
        del ref
        return ReviewSnapshot("not_reviewed", None, None, None, None)

    def __review_for_result(
        self, ref: SourceRef, *, purpose: str, retain_bytes: bool
    ) -> ReviewSnapshot | None:
        if purpose == "narrative_derivation":
            return self.__current_review(ref)
        if retain_bytes and purpose == "filing_reuse":
            return self.__current_review(ref)
        return None

    def open_version(
        self, ref: SourceRef, *, purpose: str = "filing_reuse",
        expected_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedContent:
        """Return only fully verified bytes of the pinned version, or refuse."""
        result = self.__verified_version(
            ref, purpose=purpose,
            expected_read_policy_sha256=expected_read_policy_sha256,
            retain_bytes=True,
            budget=budget,
        )
        assert isinstance(result, VerifiedContent)
        return result

    def open_original_range(
        self, ref: SourceRef, *, start: int, end: int, verify_pair: bool = True,
    ) -> bytes:
        """Read the inclusive byte range of this exact current version copy.

        The contract is O(range): the admitted registered copy is sought
        directly.  Identity, current root admission, containment and file size
        checks still apply; whole-file SHA-256 verification remains the rule
        for :meth:`open_version` / :meth:`stream_version`.  An in-process
        caller that has just resolved the same exact pair may pass
        ``verify_pair=False`` to avoid repeating that indexed lookup; the
        resolver still revalidates the current version and admitted location.
        """
        if not isinstance(ref, SourceRef):
            raise TypeError("ref must be SourceRef")
        if verify_pair:
            current = self.query_exact_pair_ref(
                ref.document_id, ref.source_id, ref.content_sha256,
            )
            if current != ref:
                raise SourceReadError("unavailable", "source_ref_changed")
        return self.__resolver_for_request().open_original_range(
            ref, start=start, end=end,
        )

    def describe_processing_version(
        self, ref: SourceRef,
    ) -> SourceProcessingDescriptor:
        """Return parser metadata without exposing a stored location or manifest."""
        if self.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256) != ref:
            raise SourceReadError("unavailable", "source_ref_changed")
        try:
            descriptor = self.__catalog.processing_descriptor(ref)
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error
        if descriptor is None:
            raise SourceReadError("unavailable", "source_manifest_unavailable")
        return descriptor

    def verify_version(
        self, ref: SourceRef, *, purpose: str = "source_export",
        expected_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedVersionReceipt:
        """Stream-verify the version with open_version's exact read rules."""
        result = self.__verified_version(
            ref, purpose=purpose,
            expected_read_policy_sha256=expected_read_policy_sha256,
            retain_bytes=False, budget=budget,
        )
        assert isinstance(result, VerifiedVersionReceipt)
        return result

    def check_version_admission(
        self, ref: SourceRef, *, purpose: str = "source_export",
    ) -> None:
        """Verify catalog & current root admission without opening raw bytes."""
        if not isinstance(ref, SourceRef):
            raise TypeError("ref must be SourceRef")
        if ref.schema_version != SOURCE_REF_SCHEMA_VERSION:
            raise SourceReadError("unavailable", "unsupported_version")
        if purpose not in _SUPPORTED_READ_PURPOSES:
            raise SourceReadError("blocked", "unsupported_purpose")
        current = self.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256)
        if current != ref:
            raise SourceReadError("unavailable", "source_ref_changed")
        try:
            version_row = self.__catalog.reader.exact_source_version(ref.document_id)
            candidates = self.__catalog.source_location_candidates(
                ref.document_id, ref.source_id
            )
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error
        if version_row is None:
            raise SourceReadError("not_indexed", "document_not_indexed")
        if not candidates:
            raise SourceReadError("unavailable", "no_indexed_location")
        version_map = dict(version_row)
        roots = {root.root_id: root for root in self.__catalog.config.roots}
        denied_by_root = False
        for location in sorted(candidates, key=lambda item: item.candidate_rank):
            root = roots.get(location.root_id)
            if root is None:
                continue
            allowed = location.candidate_rank > 0
            if (
                not allowed
                and str(version_map.get("primary_source_id") or "") != ref.source_id
                and location.role in _ADMISSION_NONPRIMARY_ROLES
                and location.location_status == "active"
                and ".rejections"
                not in str(location.relative_path).replace("\\", "/").split("/")
            ):
                allowed = True
            allowed = (
                allowed
                and not (
                    root.allowed_document_kinds
                    and version_map["document_kind"] not in root.allowed_document_kinds
                )
                and not (
                    root.max_file_size is not None and ref.byte_size > root.max_file_size
                )
                and not (
                    root.allowed_statuses
                    and version_map["source_status"] not in root.allowed_statuses
                )
            )
            if not allowed:
                denied_by_root = True
                continue
            if relative_segments(location.relative_path) is None:
                denied_by_root = True
                continue
            return
        if denied_by_root:
            raise SourceReadError("blocked", "root_admission_denied")
        raise SourceReadError("unavailable", "no_indexed_location")

    def stream_version(
        self,
        ref: SourceRef,
        *,
        sink: SourceChunkSink,
        purpose: str = "source_export",
        expected_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedVersionReceipt:
        """Stream bytes to a transactional sink under the same owner policy.

        The sink may stage chunks while the digest is in flight, but must not
        publish them until the reader calls ``commit_verified`` with the exact
        verified receipt. A failed location is discarded before a same-SHA
        copy can be tried. The supplied request budget is used as-is.
        """
        if not isinstance(sink, SourceChunkSink):
            raise TypeError("sink must implement the SourceChunkSink contract")
        result = self.__verified_version(
            ref,
            purpose=purpose,
            expected_read_policy_sha256=expected_read_policy_sha256,
            retain_bytes=False,
            budget=budget,
            chunk_sink=sink,
        )
        assert isinstance(result, VerifiedVersionReceipt)
        return result

    def verify_version_with_scope(
        self,
        ref: SourceRef,
        *,
        scope_qualification: SourceScopeVerifier | None,
        purpose: str = "filing_reuse",
        expected_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedVersionReceipt:
        """Verify without retaining bytes and apply a caller-owned scope check.

        The verifier supplies only a public structural contract: identity,
        whether the complete original is needed, and a check over the exact
        bytes already verified by this reader.
        """
        result = self.__verified_version(
            ref,
            purpose=purpose,
            expected_read_policy_sha256=expected_read_policy_sha256,
            retain_bytes=False,
            budget=budget,
            scope_qualification=scope_qualification,
        )
        assert isinstance(result, VerifiedVersionReceipt)
        return result

    def verify_reusable_version(
        self, ref: SourceRef, *, request: SourceRequest, metadata: dict[str, Any],
        budget: SourceReadBudgetPort,
    ) -> FilingReuseObservation:
        """Verify the selected version under filing-root and SEC scope rules."""

        scope = source_scope_qualification(self.__catalog, ref, metadata=metadata, request=request)
        receipt, admitted_copy = self.__verified_location(
            ref, purpose="filing_reuse", expected_read_policy_sha256=None,
            retain_bytes=False, budget=budget, scope_qualification=scope,
            reusable_only=True,
        )
        assert isinstance(receipt, VerifiedVersionReceipt) and admitted_copy is not None
        observation = object.__new__(FilingReuseObservation)
        object.__setattr__(observation, "source_ref", ref)
        object.__setattr__(observation, "receipt", receipt)
        object.__setattr__(observation, "admitted_copy", admitted_copy)
        object.__setattr__(observation, "request_id", request.request_id)
        return observation

    def __verified_version(
        self, ref: SourceRef, *, purpose: str,
        expected_read_policy_sha256: str | None,
        retain_bytes: bool, current_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None, scope_qualification=_SCOPE_UNOBSERVED,
        chunk_sink: SourceChunkSink | None = None,
        resolver: SourceResolver | None = None,
        version_row: Any = None,
        metadata: _VersionMetadataSnapshot | None = None,
        ref_verified: bool = False,
    ) -> VerifiedContent | VerifiedVersionReceipt:
        verified, _ = self.__verified_location(
            ref, purpose=purpose, expected_read_policy_sha256=expected_read_policy_sha256,
            retain_bytes=retain_bytes, current_read_policy_sha256=current_read_policy_sha256,
            budget=budget, scope_qualification=scope_qualification,
            chunk_sink=chunk_sink, resolver=resolver, version_row=version_row,
            metadata=metadata, ref_verified=ref_verified,
        )
        return verified

    def __verified_location(
        self, ref: SourceRef, *, purpose: str,
        expected_read_policy_sha256: str | None,
        retain_bytes: bool, current_read_policy_sha256: str | None = None,
        budget: SourceReadBudgetPort | None = None, scope_qualification=_SCOPE_UNOBSERVED,
        reusable_only: bool = False,
        chunk_sink: SourceChunkSink | None = None,
        resolver: SourceResolver | None = None,
        version_row: Any = None,
        metadata: _VersionMetadataSnapshot | None = None,
        ref_verified: bool = False,
    ) -> tuple[VerifiedContent | VerifiedVersionReceipt, Mapping[str, Any] | None]:
        """Verify through the current policy and same-SHA location fallback.

        The current catalog, root policy and registered relative locations are
        re-evaluated on every call.  Stored absolute_path is never trusted.
        """
        if not isinstance(ref, SourceRef):
            raise TypeError("ref must be SourceRef")
        if ref.schema_version != SOURCE_REF_SCHEMA_VERSION:
            raise SourceReadError("unavailable", "unsupported_version")
        if purpose not in _SUPPORTED_READ_PURPOSES:
            raise SourceReadError("blocked", "unsupported_purpose")
        if not ref_verified:
            current = self.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256)
            if current != ref:
                raise SourceReadError("unavailable", "source_ref_changed")
        if current_read_policy_sha256 is None:
            read_resolver, read_policy_sha256 = self.__resolver_and_read_policy(
                expected_read_policy_sha256, ref=ref,
            )
        else:
            read_resolver = resolver if resolver is not None else self.__resolver_for_request()
            read_policy_sha256 = current_read_policy_sha256
        if version_row is None:
            try:
                version_row = self.__catalog.reader.exact_source_version(ref.document_id)
            except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
                raise SourceReadError("unavailable", "catalog_unavailable") from original_error
            if version_row is None:
                raise SourceReadError("not_indexed", "document_not_indexed")

        if purpose == "filing_reuse":
            if scope_qualification is _SCOPE_UNOBSERVED:
                if metadata is None:
                    metadata, version_row = self.__describe_version_with_row(
                        ref, read_resolver, version_row=version_row, ref_verified=True,
                    )
                scope_qualification = source_scope_qualification(
                    self.__catalog, ref, metadata=metadata.public_manifest(),
                )
            elif scope_qualification is not None and scope_qualification.ref != ref:
                raise SourceReadError("unavailable", "source_scope_ref_changed")
        elif scope_qualification is _SCOPE_UNOBSERVED:
            scope_qualification = None
        config = self.__catalog.config
        try:
            candidates = self.__catalog.source_location_candidates(
                ref.document_id, ref.source_id
            )
        except (CatalogReaderUnavailable, sqlite3.Error) as original_error:
            raise SourceReadError("unavailable", "catalog_unavailable") from original_error
        if not candidates:
            raise SourceReadError("unavailable", "no_indexed_location")

        supplied_budget = budget is not None
        if budget is None:
            request_budget = ReadBudget()
            request_budget.begin_request()
            budget = request_budget
        elif not isinstance(budget, SourceReadBudgetPort):
            raise TypeError("budget must be a read budget")
        failures: list[str] = []
        saw_non_denied_location = False
        all_admitted_missing = True
        all_root_denied = True
        policy_sha256 = export_policy_2x_sha256(config)
        for location in sorted(candidates, key=lambda item: item.candidate_rank):
            sink_active = False
            try:
                if chunk_sink is not None:
                    sink_active = True
                    _call_source_chunk_sink(chunk_sink.begin_candidate)
                read = read_resolver.read_verified_source_location(
                    ref, location.location_id, budget=budget,
                    retain_bytes=retain_bytes or bool(
                        scope_qualification and scope_qualification.needs_original
                    ),
                    reusable_only=reusable_only,
                    chunk_consumer=(
                        (lambda chunk: _call_source_chunk_sink(chunk_sink.write_chunk, chunk))
                        if chunk_sink is not None else None
                    ),
                )
            except SourceReadError as exc:
                if sink_active and chunk_sink is not None:
                    _call_source_chunk_sink(chunk_sink.discard_candidate)
                    sink_active = False
                # A location may disappear after the catalog returns its
                # candidate list. Retry the remaining same-SHA copies; keep
                # identity/configuration failures visible to the caller.
                if exc.reason != "location_not_indexed":
                    raise
                failures.append(exc.reason)
                saw_non_denied_location = True
                # A disappearing catalog row proves neither that the backing
                # bytes are gone nor that the location remains admitted.
                all_admitted_missing = False
                all_root_denied = False
                continue
            except Exception:
                if sink_active and chunk_sink is not None:
                    _call_source_chunk_sink(chunk_sink.discard_candidate)
                raise
            location = read.location
            observation, status, reason, detail = (
                read.observation, read.status, read.reason, read.detail,
            )
            all_root_denied = all_root_denied and reason == "root_admission_denied"
            if not status:
                try:
                    assert observation is not None
                    if scope_qualification is not None:
                        scope_qualification.verify(observation.data, budget=budget)
                    review = self.__review_for_result(
                        ref, purpose=purpose, retain_bytes=retain_bytes
                    )
                    read_at = datetime.now(UTC).isoformat()
                    if retain_bytes:
                        content = VerifiedContent.from_observation(
                            ref, observation, read_at=read_at, policy_sha256=policy_sha256,
                            source_read_policy_sha256=read_policy_sha256, review=review,
                        )
                        if chunk_sink is not None:
                            receipt = VerifiedVersionReceipt(
                                document_id=ref.document_id, source_id=ref.source_id,
                                content_sha256=ref.content_sha256, byte_size=observation.byte_size,
                                read_at=read_at, policy_sha256=policy_sha256,
                                source_read_policy_sha256=read_policy_sha256, review=review,
                            )
                            _call_source_chunk_sink(chunk_sink.commit_verified, receipt)
                            sink_active = False
                        return content, None
                    receipt = VerifiedVersionReceipt(
                        document_id=ref.document_id, source_id=ref.source_id,
                        content_sha256=ref.content_sha256, byte_size=observation.byte_size,
                        read_at=read_at, policy_sha256=policy_sha256,
                        source_read_policy_sha256=read_policy_sha256, review=review,
                    )
                    if chunk_sink is not None:
                        _call_source_chunk_sink(chunk_sink.commit_verified, receipt)
                        sink_active = False
                    # Only the catalog's legacy handle projection needs physical
                    # coordinates. Use this exact admitted copy, even if the
                    # same location ID was rebound after candidate lookup.
                    admitted_copy = MappingProxyType({
                        "location_id": location.location_id,
                        "source_id": location.source_id,
                        "candidate_rank": location.candidate_rank,
                        "root_id": location.root_id,
                        "relative_path": location.relative_path,
                        "manifest_json": location.manifest_json,
                        "verified_sha256": observation.content_sha256,
                    }) if reusable_only else None
                    return receipt, admitted_copy
                except Exception:
                    if sink_active and chunk_sink is not None:
                        _call_source_chunk_sink(chunk_sink.discard_candidate)
                    raise
            if sink_active and chunk_sink is not None:
                _call_source_chunk_sink(chunk_sink.discard_candidate)
                sink_active = False
            failures.append(reason or status or detail or "read_failed")
            # Root admission is an eligibility decision, not evidence that an
            # admitted original is missing. Ignore denied copies when deciding
            # whether the reusable set has disappeared from disk.
            if reason != "root_admission_denied":
                saw_non_denied_location = True
                all_admitted_missing = (
                    all_admitted_missing
                    and reason == "read_failed"
                    and detail == "FileNotFoundError"
                )
            if reason in {"cancelled", "budget_exceeded"}:
                if supplied_budget:
                    raise SourceReadError("unavailable", reason)
                break
        if reusable_only and saw_non_denied_location and all_admitted_missing:
            raise SourceReadError("not_found", "local_original_missing")
        if all_root_denied:
            raise SourceReadError("blocked", "root_admission_denied")
        raise SourceReadError(
            "unavailable", "no_verified_location", ",".join(sorted(set(failures)))
        )


class _ExportReader:
    __slots__ = ("__reader",)

    def __init__(self, reader: SourceVersionReader) -> None:
        self.__reader = reader

    def open_version(
        self, ref: SourceRef, *, purpose: str, budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedContent:
        return self.__reader.open_version(ref, purpose=purpose, budget=budget)

    def verify_version(self, ref: SourceRef, *, purpose: str) -> VerifiedVersionReceipt:
        return self.__reader.verify_version(ref, purpose=purpose)

    def describe_version(self, ref: SourceRef) -> dict[str, str | int | None]:
        return self.__reader.describe_version(ref)


class _ProcessingReader(_ExportReader):
    __slots__ = ("__describe_processing", "__stream")

    def __init__(self, reader: SourceVersionReader) -> None:
        super().__init__(reader)
        self.__describe_processing = reader.describe_processing_version
        self.__stream = reader.stream_version

    def describe_processing_version(self, ref: SourceRef) -> SourceProcessingDescriptor:
        return self.__describe_processing(ref)

    def stream_version(
        self, ref: SourceRef, *, sink: SourceChunkSink, purpose: str,
        budget: SourceReadBudgetPort | None = None,
    ) -> VerifiedVersionReceipt:
        return self.__stream(ref, sink=sink, purpose=purpose, budget=budget)


__all__ = [
    'SourceReadError',
    'SourceRef',
    'SourceScopeVerifier',
    'SourceVersionReader',
    'VerifiedContent',
]
