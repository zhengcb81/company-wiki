"""High-level source catalog API and human-readable index exports."""

from __future__ import annotations

from company_wiki import runtime_feedback

from contextlib import contextmanager
import csv
import json
import sqlite3
import re
import threading
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, Sequence

from company_wiki.atomic_file import atomic_output
from company_wiki.document_normalization import html_transport_charset
from company_wiki.file_usage import database_file_sizes, file_tree_bytes
from company_wiki.source_contract import normalize_identity_text
from company_wiki.source_contract.source_version import (
    SourceProcessingDescriptor,
    SourceReadBudgetPort,
    SourceReadError,
    SourceRef,
)
from company_wiki.source_contract.source_manifest import SourceManifest

from .assertion_records import get_verified_assertion
from .document_browse_projection import document_version_id as _document_version_id
from .document_kinds import requested_kind_candidates
from .location_read_contract import FilingReuseObservation
from .source_request import SourceRequest

from .models import (
    CatalogBrowseSourceFacts,
    RegisteredIssuerFacts,
    CatalogBrowseVersion,
    CatalogConfig,
    CatalogOwner,
    ProcessingReport,
    RankedSourceLocation,
    ScanReport,
    SourceCopyAvailability,
    SourceCopyAvailabilityRequest,
    SourceVersionIdentity,
)
from .source_location import (
    SourceLocationError,
    relative_segments,
    resolve_source_location,
)
from .location_annotation import (
    CatalogLocationAnnotation,
    CatalogLocationCandidate,
    annotate_locations as rank_location_candidates,
)
from .catalog_query_contract import (
    CatalogDocumentCandidate,
    CatalogDocumentCandidateQuery,
    CatalogDuplicateLocationRecord,
    CatalogEntityRecord,
    CatalogQueryUnavailable,
)
from .acquisition_journal import AcquisitionJournal
from .lock import CatalogOperationLock
from .narrative_artifact_store import (
    LocalNarrativeObjectStore,
    NarrativeArtifactReader,
    NarrativeArtifactStore,
    NarrativeObjectAccess,
    NarrativeObjectWritePolicy,
)
from .normalizer import backfill_text_fingerprints
from .scanner import R4_PROVENANCE_KEY, scan_catalog
from .store import CatalogStore, metadata_object, metadata_state
from .reader import ReadOnlyCatalogReader
from .reader import CatalogReaderUnavailable
from .duplicate_cleanup import DuplicateCleanupJournal
from .source_read_policy import source_read_policy_sha256
from .canonical_scope import source_scope_from_verified_assertion
from .security_identity import (SecurityMasterStore, SecurityIdentityResolver,
            SecurityMasterUnavailableError, IdentityResult, IdentityStatus, load_identity_master)
from .security_listing_evidence import build_sec_20f_listing_evidence
from .registration_scope import register_groups
from .source_bundle import build_source_bundle
from .source_bundle import GENERATOR_REGISTRY

if TYPE_CHECKING:
    from .duplicate_cleanup import DuplicateCleanupJournal
    from .source_reader import SourceVersionReader


# Capture facts are projected here because the catalog owns metadata layout.
# The browser consumes only CatalogBrowseVersion and never knows these paths.
# Acquisition and portfolio records retain their separate canonical containers.
_BROWSE_FACT_PATHS: dict[str, tuple[str, ...]] = {
    "market": ("$.acquisition.market", "$.dayu_meta.market"),
    "language": ("$.acquisition.language", "$.dayu_meta.language",
                 "$.dayu_meta.source_language"),
    "canonical_entity_id": ("$.acquisition.canonical_entity_id",
                            "$.dayu_meta.canonical_entity_id"),
    "display_name": ("$.acquisition.display_name",
                     "$.dayu_meta.display_name"),
    "fiscal_year": ("$.acquisition.fiscal_year", "$.dayu_meta.fiscal_year"),
    "period_start": ("$.acquisition.period_start", "$.dayu_meta.period_start"),
    "period_end": ("$.acquisition.period_end", "$.dayu_meta.period_end"),
}
_BROWSE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_BROWSE_VERSION_ROLES = ("original_primary", "original_attachment", "indexed_only")
_BROWSE_SQL_CHUNK_SIZE = 500
_CN_LEGAL_NAME_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "集团有限公司",
    "控股有限公司",
    "有限公司",
)
_BROWSE_ENTITY_PREDICATE = """(
    d.document_id IN (SELECT document_id FROM document_entities WHERE entity_id = ?)
    OR (json_valid(d.metadata_json) AND (
        json_extract(d.metadata_json, '$.acquisition.canonical_entity_id') = ?
        OR json_extract(d.metadata_json, '$.dayu_meta.canonical_entity_id') = ?
    ))
)"""


def _read_shared_metadata(raw: Any) -> dict[str, Any]:
    """The v1 adapter NAME for the single read chain (B10), not a second implementation.

    The column is written by several modules, so its shape is not this module's to
    assume (work package b05-read-side-malformed-columns).  Malformed content becomes an
    empty object here; the *state* is reported by the caller that also reads the reserved
    provenance key (`metadata_problem="unreadable_metadata"`), which is how a malformed
    document is distinguished from one that simply carries no metadata.

    B10 converged this function onto ``store.metadata_object``: the two were separate
    implementations of the SAME contract for every input the column can actually hold (both
    return ``{}`` for anything that is not a JSON object; equivalence measured on 24 inputs
    including deep-nesting ``RecursionError`` and non-UTF-8 bytes).  The catch sets are NOT
    identical - the chain catches ``json.JSONDecodeError``/``UnicodeDecodeError`` where this
    function caught the wider ``ValueError`` - so a hypothetical object whose ``__bool__``
    raises a bare ``ValueError`` would now propagate instead of degrading to ``{}``
    (B-VR-B10-07); the only caller passes sqlite TEXT, where that difference is unreachable.
    The name stays because callers use it, and it is registered in
    ``read_chain.LEGACY_READ_ADAPTERS`` with its removal condition; what must NOT come back
    is a second parse here, which ``tests/contract/test_b10_read_chain.py`` now refuses.
    """
    return metadata_object(raw)


def _utc_now() -> str:
    """UTC wall-clock stamp for bundle queries without an explicit ``now``."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _required_catalog_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{field} must be non-empty trimmed text")
    return value


_VERSION_IDENTITY_INDEX_LOCK = threading.Lock()
_VERSION_IDENTITY_INDEX_MAX = 8
_VERSION_IDENTITY_INDEX_CACHE: dict[
    tuple[str, tuple[Any, ...]],
    dict[str, SourceVersionIdentity],
] = {}


def _catalog_db_generation(db_path: Path) -> tuple[Any, ...] | None:
    """Read-only O(1) SQLite header + WAL signature that changes on any commit."""
    try:
        st = db_path.stat()
        with db_path.open("rb") as stream:
            header = stream.read(100)
        change_counter = header[24:28]
        version_valid = header[92:96]
    except OSError:
        return None
    wal_path = db_path.with_name(db_path.name + "-wal")
    try:
        wal_st = wal_path.stat()
        wal_size = wal_st.st_size
        with wal_path.open("rb") as stream:
            wal_head = stream.read(32)
            if wal_size > 256:
                stream.seek(wal_size - 256)
            wal_tail = stream.read(256)
        wal_sig: tuple[Any, ...] = (wal_size, wal_st.st_mtime_ns, wal_head, wal_tail)
    except OSError:
        wal_sig = ()
    return (st.st_size, st.st_mtime_ns, change_counter, version_valid, wal_sig)


def _browse_projection_sql(where_clause: str) -> str:
    fact_columns = ",\n".join(
        "CASE WHEN json_valid(d.metadata_json) THEN COALESCE("
        + ", ".join(f"json_extract(d.metadata_json, {path!r})" for path in paths)
        + ") END AS fact_" + name
        for name, paths in _BROWSE_FACT_PATHS.items()
    )
    return (
        "SELECT d.document_id, d.primary_source_id, d.title, d.document_kind, "
        "d.published_date, d.source_status, " + fact_columns
        + " FROM documents d" + where_clause
    )


def _require_browse_limit(limit: int) -> None:
    if type(limit) is not int or limit < 1:
        raise ValueError("browse limit must be a positive integer")


def _browse_text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _browse_int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _optional_catalog_integer(value: Any) -> int | None:
    """Read an optional diagnostic integer without making it a query gate."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        try:
            return int(value.strip())
        except (ValueError, OverflowError):
            return None
    return None


def _browse_date_or_none(value: Any) -> str | None:
    text = _browse_text_or_none(value)
    return text if text is not None and _BROWSE_DATE.fullmatch(text) else None


def _browse_document(row: Any) -> dict[str, Any]:
    facts = {name: row[f"fact_{name}"] for name in _BROWSE_FACT_PATHS}
    return {
        "document_id": str(row["document_id"]),
        "primary_source_id": (
            str(row["primary_source_id"]) if row["primary_source_id"] else None
        ),
        "title": str(row["title"] or "") or None,
        "document_kind": str(row["document_kind"] or "") or None,
        "published_date": str(row["published_date"] or "") or None,
        "source_status": str(row["source_status"] or "") or None,
        "market": _browse_text_or_none(facts.get("market")),
        "language": _browse_text_or_none(facts.get("language")),
        "canonical_entity_id": _browse_text_or_none(facts.get("canonical_entity_id")),
        "display_name": _browse_text_or_none(facts.get("display_name")),
        "fiscal_year": _browse_int_or_none(facts.get("fiscal_year")),
        "period_start": _browse_date_or_none(facts.get("period_start")),
        "period_end": _browse_date_or_none(facts.get("period_end")),
    }


def _is_full_cn_legal_name(name: str) -> bool:
    for suffix in _CN_LEGAL_NAME_SUFFIXES:
        if name.endswith(suffix):
            stem = name[: -len(suffix)]
            return sum(1 for ch in stem if "\u4e00" <= ch <= "\u9fff") >= 2
    return False


def _normalize_browse_hints(
    security_hints: Sequence[dict[str, Any]],
) -> tuple[tuple[str | None, str], ...]:
    normalized: list[tuple[str | None, str]] = []
    seen: set[tuple[str | None, str]] = set()
    for item in security_hints:
        if not isinstance(item, dict):
            raise ValueError("each security hint must be a dict")
        raw_ticker = _browse_text_or_none(item.get("ticker"))
        if raw_ticker is None:
            raise ValueError("security hint ticker must be non-empty text")
        raw_market = _browse_text_or_none(item.get("market"))
        market = raw_market.upper() if raw_market is not None else None
        pair = (market, raw_ticker)
        if pair not in seen:
            seen.add(pair)
            normalized.append(pair)
    return tuple(normalized)


def _token_eligible(market: str | None, candidate: str) -> bool:
    return len(candidate) >= 4 or (
        market == "US" and candidate.isalpha() and len(candidate) >= 2
    )


def _hint_ticker_variants(
    market: str | None, ticker: str,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Return (assertion_vars, null_mkt_vars, ticker_entity_ids, identity_tokens)."""
    upper = ticker.upper()
    is_hk_numeric = market == "HK" and upper.isdigit() and 1 <= len(upper) <= 5
    if is_hk_numeric:
        stripped = upper.lstrip("0") or "0"
        padded5 = upper.zfill(5)
        assertion_set = {upper, padded5, stripped}
        if len(stripped) <= 4:
            assertion_set.add(stripped.zfill(4))
        null_mkt_set = {padded5}
        if len(upper) >= 4:
            null_mkt_set.add(upper)
        ticker_eids = tuple(f"ticker:{variant}" for variant in sorted({upper, padded5}))
        token_sources = {padded5}
        if len(upper) >= 4:
            token_sources.add(upper)
        if len(stripped) <= 4:
            token_sources.add(stripped.zfill(4))
    else:
        assertion_set = {upper}
        null_mkt_set = {upper}
        ticker_eids = (f"ticker:{upper}",)
        token_sources = {upper} if _token_eligible(market, upper) else set()

    token_keys: set[str] = set()
    for source in token_sources:
        norm = normalize_identity_text(source)
        if norm and _token_eligible(market, norm):
            token_keys.add(norm)
        if _token_eligible(market, source):
            token_keys.add(source.lower())
            token_keys.add(source.upper())
            token_keys.add(source)

    return (
        tuple(sorted(assertion_set)),
        tuple(sorted(null_mkt_set)),
        ticker_eids,
        tuple(sorted(token_keys)),
    )


class SourceCatalog(CatalogOwner):
    def duplicate_cleanup_journal(self) -> "DuplicateCleanupJournal":
        """Open the retired maintenance journal through its storage owner."""

        return DuplicateCleanupJournal(self.config.catalog_dir)

    def duplicate_cleanup_location_records(
        self,
    ) -> tuple[CatalogDuplicateLocationRecord, ...]:
        """Return typed exact-copy inventory rows from the catalog owner."""
        try:
            rows = self.reader.fetchall(
                """WITH duplicate_keys AS (
                    SELECT document_id,source_id
                    FROM locations
                    WHERE role='original_primary' AND location_status='active'
                      AND document_id IS NOT NULL AND source_id IS NOT NULL
                    GROUP BY document_id,source_id HAVING COUNT(*) > 1
                )
                SELECT l.location_id,l.document_id,l.root_id,l.relative_path,l.absolute_path,
                       l.source_id,l.role,l.location_status,l.observed_size,
                       l.observed_mtime_ns,r.priority AS root_priority,d.title,
                       d.document_kind,d.published_date,s.content_sha256,l.manifest_json
                FROM duplicate_keys k
                JOIN locations l ON l.document_id=k.document_id AND l.source_id=k.source_id
                JOIN roots r ON r.root_id=l.root_id
                JOIN documents d ON d.document_id=l.document_id
                JOIN sources s ON s.source_id=l.source_id
                WHERE l.role='original_primary' AND l.location_status='active'
                ORDER BY d.document_id,l.source_id,r.priority,l.root_id,
                         l.relative_path,l.location_id"""
            )
            document_ids = tuple(dict.fromkeys(str(row["document_id"]) for row in rows))
            entities_by_document: dict[str, list[str]] = {}
            for start in range(0, len(document_ids), 500):
                batch = document_ids[start:start + 500]
                for row in self.reader.fetchall(
                    """SELECT de.document_id,e.name FROM document_entities de
                       JOIN entities e ON e.entity_id=de.entity_id
                       WHERE de.document_id IN ({})
                       ORDER BY de.document_id,e.entity_id""".format(
                        ",".join("?" for _ in batch)
                    ),
                    batch,
                ):
                    entities_by_document.setdefault(str(row["document_id"]), []).append(
                        str(row["name"] or "")
                    )
        except (CatalogReaderUnavailable, sqlite3.Error) as exc:
            raise CatalogQueryUnavailable("catalog_unavailable") from exc

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(
                (str(row["document_id"]), str(row["source_id"])), []
            ).append(dict(row))

        records: list[CatalogDuplicateLocationRecord] = []
        for (document_id, source_id), locations in grouped.items():
            candidates = tuple(
                CatalogLocationCandidate(
                    location_id=str(item["location_id"]),
                    source_id=source_id,
                    root_id=str(item["root_id"]),
                    relative_path=str(item["relative_path"]),
                    role=str(item["role"]),
                    location_status=str(item["location_status"]),
                    root_priority=int(item["root_priority"]),
                    manifest_json=(
                        str(item["manifest_json"])
                        if item.get("manifest_json") is not None else None
                    ),
                )
                for item in locations
            )
            annotations = {
                annotation.location_id: annotation
                for annotation in self.annotate_locations(document_id, candidates)
            }
            for item in locations:
                records.append(
                    CatalogDuplicateLocationRecord(
                        document_id=document_id,
                        source_id=source_id,
                        content_sha256=str(item["content_sha256"]),
                        title=str(item["title"] or ""),
                        document_kind=str(item["document_kind"] or ""),
                        published_date=(
                            str(item["published_date"])
                            if item["published_date"] is not None else None
                        ),
                        absolute_path=str(item["absolute_path"]),
                        observed_size=(
                            _optional_catalog_integer(item["observed_size"])
                        ),
                        observed_mtime_ns=(
                            _optional_catalog_integer(item["observed_mtime_ns"])
                        ),
                        entities=tuple(entities_by_document.get(document_id, ())),
                        annotation=annotations[str(item["location_id"])],
                    )
                )
        return tuple(records)

    def document_candidates(
        self, query: CatalogDocumentCandidateQuery,
    ) -> tuple[CatalogDocumentCandidate, ...]:
        """Return identity-matched document records without exposing SQL rows.

        The Catalog owns identity-index lookup, schema joins, and batched entity
        projection. Consumers receive detached pathless values and decide the
        domain-level identity match themselves.
        """
        try:
            page = self.reader.candidate_reads.documents(
                identity_tokens=query.identity_tokens, as_of_date=query.as_of_date,
                document_kinds=query.document_kinds, after_document_id=query.after_document_id,
                order=query.order, limit=query.limit,
            )
        except (CatalogReaderUnavailable, sqlite3.Error) as exc:
            raise CatalogQueryUnavailable("catalog_unavailable") from exc

        candidates: list[CatalogDocumentCandidate] = []
        for row in page.documents:
            metadata, problem = metadata_state(row["metadata_json"])
            candidates.append(
                CatalogDocumentCandidate(
                    document_id=str(row["document_id"]),
                    source_id=(
                        str(row["document_source_id"])
                        if row["document_source_id"] is not None else None
                    ),
                    title=str(row["title"] or ""),
                    document_kind=str(row["document_kind"] or ""),
                    published_date=(
                        str(row["published_date"])
                        if row["published_date"] is not None else None
                    ),
                    source_status=str(row["source_status"] or ""),
                    metadata=metadata if problem is None else {},
                    content_sha256=(
                        str(row["content_sha256"])
                        if row["content_sha256"] is not None else None
                    ),
                    byte_size=(
                        int(row["byte_size"])
                        if row["byte_size"] is not None else None
                    ),
                    mime_type=(
                        str(row["mime_type"])
                        if row["mime_type"] is not None else None
                    ),
                    entities=tuple(
                        CatalogEntityRecord(
                            entity_id=str(entity["entity_id"]),
                            name=str(entity["name"] or ""),
                            entity_kind=str(entity["entity_kind"] or ""),
                        )
                        for entity in page.entities.get(str(row["document_id"]), ())
                    ),
                )
            )
        return tuple(candidates)

    def source_read_policy_digest(self) -> str:
        """Expose the configured read policy without exposing CatalogConfig."""

        return source_read_policy_sha256(self.config, None)

    def source_location_candidates(
        self, document_id: str, source_id: str,
    ) -> tuple[RankedSourceLocation, ...]:
        """Return immutable catalog-ranked locations for one exact source.

        Ranking and duplicate annotation remain owned by the catalog. The
        resolver applies current RootSpec admission and verifies bytes through
        the SourceRef-bound read port. Physical locators are confined to this
        source-catalog package.
        """
        roots = {root.root_id: root for root in self.config.roots}
        locations: list[dict[str, Any]] = []
        for row in self.reader.exact_source_locations(document_id, source_id):
            location = dict(row)
            root = roots.get(str(location["root_id"]))
            if root is None:
                continue
            location["root_priority"] = root.priority
            locations.append(location)
        ranked = self._annotate_location_rows(document_id, locations)
        return tuple(
            RankedSourceLocation(
                location_id=str(item["location_id"]),
                source_id=str(item["source_id"]),
                root_id=str(item["root_id"]),
                relative_path=str(item["relative_path"]),
                role=str(item["role"]),
                location_status=str(item["location_status"]),
                candidate_rank=int(item["candidate_rank"]),
                exclusion_reason=str(item["exclusion_reason"]),
                manifest_json=(
                    str(item["manifest_json"])
                    if item.get("manifest_json") is not None else None
                ),
            )
            for item in ranked
        )

    def processing_descriptor(
        self, ref: SourceRef,
    ) -> SourceProcessingDescriptor | None:
        """Return pathless parser metadata for one exact registered source.

        Manifest JSON and physical locators stay within the catalog owner.
        Consumers receive only source identity, the logical format hint and
        validated provenance fields required by the parser runtime.
        """
        if not isinstance(ref, SourceRef):
            raise TypeError("ref must be SourceRef")
        for location in self.source_location_candidates(
            ref.document_id, ref.source_id,
        ):
            if location.candidate_rank <= 0 or not location.manifest_json:
                continue
            try:
                payload = json.loads(location.manifest_json)
                manifest = SourceManifest.from_dict(payload)
            except Exception as exc:  # malformed location metadata is one bad candidate
                runtime_feedback.record_optional_failure("catalog_location_metadata_invalid", exc)
                continue
            if (
                manifest.source_id != ref.source_id
                or manifest.content_sha256 != ref.content_sha256
                or manifest.byte_size != ref.byte_size
                or manifest.mime_type != ref.mime_type
            ):
                continue
            suffix = Path(manifest.original_path).suffix.lower()
            return SourceProcessingDescriptor(
                source_ref=ref,
                format_hint=suffix.lstrip(".") or None,
                source_type=manifest.source_type.value,
                entity_ids=manifest.entity_ids,
                published_date=manifest.published_date,
                retrieved_at=manifest.retrieved_at,
                collector_name=manifest.collector_name,
                collector_version=manifest.collector_version,
                immutable_status=manifest.immutable_status.value,
                html_transport_charset=self._html_transport_charset(ref),
            )
        return None

    def _html_transport_charset(self, ref: SourceRef) -> str | None:
        if ref.mime_type not in {"text/html", "application/xhtml+xml"}:
            return None
        row = self.reader.exact_source_version(ref.document_id)
        if row is None or row["source_id"] != ref.source_id:
            return None
        acquisition = metadata_object(row["metadata_json"]).get("acquisition")
        if not isinstance(acquisition, dict) or acquisition.get("provider") != "official":
            return None
        if (acquisition.get("content_sha256"), acquisition.get("byte_size"), acquisition.get("mime_type")) != (
            ref.content_sha256, ref.byte_size, ref.mime_type,
        ):
            return None
        provenance = acquisition.get("provenance_extensions")
        charset = provenance.get("html_transport_charset") if isinstance(provenance, dict) else None
        return html_transport_charset(f"{ref.mime_type}; charset={charset}") if isinstance(charset, str) else None

    def source_copy_availability(
        self, request: SourceCopyAvailabilityRequest,
    ) -> SourceCopyAvailability:
        """Observe registered copies while keeping storage details in Catalog.

        Company-level projections need only copy count and current readability.
        This port intentionally returns no root objects or physical locators.
        The actual version read still verifies complete bytes through the
        SourceRef-bound reader.
        """
        try:
            rows = self.reader.exact_source_locations(
                request.document_id, request.source_id
            )
        except (CatalogReaderUnavailable, sqlite3.Error):
            return SourceCopyAvailability(copy_count=0, readable=False)

        roots = {root.root_id: root for root in self.config.roots}
        candidates: list[CatalogLocationCandidate] = []
        accepted_rows: list[tuple[dict[str, Any], Any]] = []
        for row in rows:
            location = dict(row)
            root = roots.get(str(location["root_id"]))
            if root is None:
                continue
            if relative_segments(str(location["relative_path"])) is None:
                continue
            candidates.append(
                CatalogLocationCandidate(
                    location_id=str(location["location_id"]),
                    source_id=(
                        str(location["source_id"])
                        if location.get("source_id") is not None else None
                    ),
                    root_id=str(location["root_id"]),
                    relative_path=str(location["relative_path"]),
                    role=str(location["role"]),
                    location_status=str(location["location_status"]),
                    root_priority=root.priority,
                    manifest_json=(
                        str(location["manifest_json"])
                        if location.get("manifest_json") is not None else None
                    ),
                )
            )
            accepted_rows.append((location, root))

        annotations = {
            item.location_id: item
            for item in self.annotate_locations(request.document_id, tuple(candidates))
        }
        copy_count = 0
        readable = False
        for location, root in accepted_rows:
            annotation = annotations[str(location["location_id"])]
            if annotation.candidate_rank <= 0:
                continue
            if root.allowed_document_kinds and request.document_kind not in (
                root.allowed_document_kinds
            ):
                continue
            if root.allowed_statuses and "active" not in root.allowed_statuses:
                continue
            if root.max_file_size is not None and request.byte_size > root.max_file_size:
                continue
            observed, problem = metadata_state(location.get("manifest_json"))
            if problem is not None:
                continue
            if observed.get("content_sha256") not in (
                None, "", request.content_sha256
            ):
                continue
            copy_count += 1
            try:
                path = resolve_source_location(root, annotation.relative_path)
            except SourceLocationError:
                continue
            if path.is_file():
                readable = True
        return SourceCopyAvailability(copy_count=copy_count, readable=readable)

    def browse_entity_records(self, canonical_entity_id: str) -> tuple[CatalogBrowseVersion, ...]:
        """Return the catalog-owned pathless browse projection for an entity."""
        entity = _required_catalog_text(canonical_entity_id, "canonical_entity_id")
        return self._browse_versions_joined(
            f" WHERE {_BROWSE_ENTITY_PREDICATE}",
            (entity, entity, entity),
        )

    def browse_entity_records_by_hints(
        self,
        *,
        security_hints: Sequence[dict[str, str | None]] = (),
        display_name: str | None = None,
    ) -> tuple[CatalogBrowseVersion, ...]:
        """Read-only fallback browse by security hints and/or display name."""
        normalized_hints = _normalize_browse_hints(security_hints)
        clean_name = _browse_text_or_none(display_name)
        if not normalized_hints and clean_name is None:
            return ()

        matched_ids: set[str] = set()
        corroborated_ids: set[str] = set()

        if normalized_hints:
            superseded_ids = self._browse_active_superseded_assertion_ids()
            has_identity_tokens = (
                self.reader.fetchone(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_identity_tokens'"
                )
                is not None
            )
            hint_specs = [
                (market, ticker, *_hint_ticker_variants(market, ticker))
                for market, ticker in normalized_hints
            ]
            all_assertion_tickers = sorted({
                variant
                for _, _, assert_vars, null_vars, _, _ in hint_specs
                for variant in (*assert_vars, *null_vars)
            })
            assertion_rows_by_sec: dict[str, list[tuple[str, str | None]]] = {}
            if all_assertion_tickers:
                for start in range(0, len(all_assertion_tickers), _BROWSE_SQL_CHUNK_SIZE):
                    batch = all_assertion_tickers[start : start + _BROWSE_SQL_CHUNK_SIZE]
                    marks = ", ".join("?" for _ in batch)
                    for row in self.reader.fetchall(
                        f"""SELECT assertion_id, document_id, market, UPPER(security_id) AS sec
                            FROM source_metadata_assertions
                            WHERE decision = 'verified'
                              AND visibility_state IN ('legacy', 'active')
                              AND security_id IS NOT NULL
                              AND UPPER(security_id) IN ({marks})""",
                        tuple(batch),
                    ):
                        if str(row["assertion_id"]) in superseded_ids:
                            continue
                        mkt_raw = _browse_text_or_none(row["market"])
                        assertion_rows_by_sec.setdefault(str(row["sec"]), []).append(
                            (str(row["document_id"]), mkt_raw.upper() if mkt_raw else None)
                        )

            for market, _ticker, assert_vars, null_vars, ticker_eids, id_tokens in hint_specs:
                # Pass 1: highest precision — market-scoped verified assertions
                pass1_direct: set[str] = set()
                pass1_null_mkt: set[str] = set()
                for sec in assert_vars:
                    for doc_id, amkt in assertion_rows_by_sec.get(sec, ()):
                        if market is None or amkt == market:
                            pass1_direct.add(doc_id)
                if market is not None:
                    for sec in null_vars:
                        for doc_id, amkt in assertion_rows_by_sec.get(sec, ()):
                            if amkt is None:
                                pass1_null_mkt.add(doc_id)
                if pass1_null_mkt:
                    assert market is not None
                    pass1_null_mkt = self._browse_filter_hint_consistent(
                        pass1_null_mkt,
                        market=market,
                        allowed_securities=set(null_vars),
                        superseded_ids=superseded_ids,
                    )
                pass1_ids = self._browse_exclude_unresolved_only(
                    pass1_direct | pass1_null_mkt
                )
                matched_ids.update(pass1_ids)
                corroborated_ids.update(pass1_ids)

                # Pass 2a: entities.entity_id = 'ticker:' || UPPER(ticker)
                pass2_candidates: set[str] = set()
                if ticker_eids:
                    marks = ", ".join("?" for _ in ticker_eids)
                    for row in self.reader.fetchall(
                        f"""SELECT DISTINCT de.document_id
                            FROM document_entities de
                            JOIN entities e ON e.entity_id = de.entity_id
                            WHERE e.entity_id IN ({marks})
                              AND e.entity_id NOT LIKE 'unresolved:%'
                              AND e.entity_kind != 'unresolved'""",
                        ticker_eids,
                    ):
                        pass2_candidates.add(str(row["document_id"]))

                # Pass 2b: source_identity_tokens
                if has_identity_tokens and id_tokens:
                    marks = ", ".join("?" for _ in id_tokens)
                    for row in self.reader.fetchall(
                        f"""SELECT DISTINCT document_id
                            FROM source_identity_tokens
                            WHERE token IN ({marks})""",
                        id_tokens,
                    ):
                        pass2_candidates.add(str(row["document_id"]))

                if pass2_candidates:
                    pass2_ids = self._browse_exclude_unresolved_only(pass2_candidates)
                    if pass2_ids:
                        pass2_ids = self._browse_filter_hint_consistent(
                            pass2_ids,
                            market=market,
                            allowed_securities=set(assert_vars) | set(null_vars),
                            superseded_ids=superseded_ids,
                        )
                    matched_ids.update(pass2_ids)
                    corroborated_ids.update(pass2_ids)

        # Pass 2c: exact display_name match in entities, or ticker-corroborated CN legal name
        if clean_name is not None:
            exact_eids = [
                str(row["entity_id"])
                for row in self.reader.fetchall(
                    """SELECT entity_id
                       FROM entities
                       WHERE entity_id NOT LIKE 'unresolved:%'
                         AND entity_kind != 'unresolved'
                         AND (entity_id = ? OR LOWER(name) = LOWER(?))""",
                    (f"company-name:{clean_name}", clean_name),
                )
            ]
            if exact_eids:
                for start in range(0, len(exact_eids), _BROWSE_SQL_CHUNK_SIZE):
                    batch = exact_eids[start : start + _BROWSE_SQL_CHUNK_SIZE]
                    marks = ", ".join("?" for _ in batch)
                    for row in self.reader.fetchall(
                        f"SELECT DISTINCT document_id FROM document_entities WHERE entity_id IN ({marks})",
                        tuple(batch),
                    ):
                        matched_ids.add(str(row["document_id"]))

            if _is_full_cn_legal_name(clean_name) and corroborated_ids:
                corroborated_list = sorted(corroborated_ids)
                cn_eids: set[str] = set()
                for start in range(0, len(corroborated_list), _BROWSE_SQL_CHUNK_SIZE):
                    batch = corroborated_list[start : start + _BROWSE_SQL_CHUNK_SIZE]
                    marks = ", ".join("?" for _ in batch)
                    for row in self.reader.fetchall(
                        f"""SELECT DISTINCT e.entity_id, e.name
                            FROM document_entities de
                            JOIN entities e ON e.entity_id = de.entity_id
                            WHERE de.document_id IN ({marks})
                              AND e.entity_id NOT LIKE 'unresolved:%'
                              AND e.entity_kind != 'unresolved'
                              AND e.entity_id NOT LIKE 'ticker:%'
                              AND e.entity_kind != 'ticker'""",
                        tuple(batch),
                    ):
                        ent_name = _browse_text_or_none(row["name"])
                        if ent_name is not None and len(ent_name) >= 2 and ent_name in clean_name:
                            cn_eids.add(str(row["entity_id"]))
                if cn_eids:
                    eid_list = sorted(cn_eids)
                    for start in range(0, len(eid_list), _BROWSE_SQL_CHUNK_SIZE):
                        batch = eid_list[start : start + _BROWSE_SQL_CHUNK_SIZE]
                        marks = ", ".join("?" for _ in batch)
                        for row in self.reader.fetchall(
                            f"SELECT DISTINCT document_id FROM document_entities WHERE entity_id IN ({marks})",
                            tuple(batch),
                        ):
                            matched_ids.add(str(row["document_id"]))

        if not matched_ids:
            return ()
        return self._browse_records_for_document_ids(sorted(matched_ids))

    def _browse_active_superseded_assertion_ids(self) -> set[str]:
        rows = self.reader.fetchall(
            """SELECT supersedes_assertion_id
               FROM source_metadata_assertions
               WHERE decision = 'verified'
                 AND visibility_state IN ('legacy', 'active')
                 AND supersedes_assertion_id IS NOT NULL"""
        )
        return {str(row["supersedes_assertion_id"]) for row in rows}

    def _browse_exclude_unresolved_only(self, document_ids: set[str]) -> set[str]:
        if not document_ids:
            return set()
        ordered = sorted(document_ids)
        excluded: set[str] = set()
        for start in range(0, len(ordered), _BROWSE_SQL_CHUNK_SIZE):
            batch = ordered[start : start + _BROWSE_SQL_CHUNK_SIZE]
            marks = ", ".join("?" for _ in batch)
            for row in self.reader.fetchall(
                f"""SELECT document_id,
                           MAX(CASE WHEN entity_id LIKE 'unresolved:%' THEN 1 ELSE 0 END) AS has_unresolved,
                           MAX(CASE WHEN entity_id NOT LIKE 'unresolved:%' THEN 1 ELSE 0 END) AS has_resolved
                    FROM document_entities
                    WHERE document_id IN ({marks})
                    GROUP BY document_id""",
                tuple(batch),
            ):
                if int(row["has_unresolved"]) == 1 and int(row["has_resolved"]) == 0:
                    excluded.add(str(row["document_id"]))
        return document_ids - excluded

    def _browse_filter_hint_consistent(
        self,
        document_ids: set[str],
        *,
        market: str | None,
        allowed_securities: set[str],
        superseded_ids: set[str],
    ) -> set[str]:
        """Reject candidates contradicted by active verified assertions or market."""
        if not document_ids:
            return set()
        ordered = sorted(document_ids)
        asserted_markets: dict[str, set[str]] = {}
        asserted_securities: dict[str, set[str]] = {}
        meta_markets: dict[str, str | None] = {}
        for start in range(0, len(ordered), _BROWSE_SQL_CHUNK_SIZE):
            batch = ordered[start : start + _BROWSE_SQL_CHUNK_SIZE]
            marks = ", ".join("?" for _ in batch)
            for row in self.reader.fetchall(
                f"""SELECT assertion_id, document_id, market, UPPER(security_id) AS sec
                    FROM source_metadata_assertions
                    WHERE decision = 'verified'
                      AND visibility_state IN ('legacy', 'active')
                      AND document_id IN ({marks})""",
                tuple(batch),
            ):
                if str(row["assertion_id"]) in superseded_ids:
                    continue
                doc_id = str(row["document_id"])
                mkt = _browse_text_or_none(row["market"])
                if mkt is not None:
                    asserted_markets.setdefault(doc_id, set()).add(mkt.upper())
                sec = _browse_text_or_none(row["sec"])
                if sec is not None:
                    asserted_securities.setdefault(doc_id, set()).add(sec.upper())
            if market is not None:
                for row in self.reader.fetchall(
                    f"""SELECT d.document_id,
                               CASE WHEN json_valid(d.metadata_json) THEN COALESCE(
                                   json_extract(d.metadata_json, '$.acquisition.market'),
                                   json_extract(d.metadata_json, '$.dayu_meta.market')
                               ) END AS meta_market
                        FROM documents d
                        WHERE d.document_id IN ({marks})""",
                    tuple(batch),
                ):
                    mkt = _browse_text_or_none(row["meta_market"])
                    meta_markets[str(row["document_id"])] = mkt.upper() if mkt is not None else None
        kept: set[str] = set()
        for doc_id in ordered:
            if doc_id in asserted_securities and not (
                asserted_securities[doc_id] & allowed_securities
            ):
                continue
            if market is not None:
                if doc_id in asserted_markets:
                    if market not in asserted_markets[doc_id]:
                        continue
                else:
                    meta_mkt = meta_markets.get(doc_id)
                    if meta_mkt is not None and meta_mkt != market:
                        continue
            kept.add(doc_id)
        return kept

    def _browse_records_for_document_ids(
        self, document_ids: Sequence[str],
    ) -> tuple[CatalogBrowseVersion, ...]:
        records: list[CatalogBrowseVersion] = []
        for start in range(0, len(document_ids), _BROWSE_SQL_CHUNK_SIZE):
            batch = document_ids[start : start + _BROWSE_SQL_CHUNK_SIZE]
            marks = ", ".join("?" for _ in batch)
            records.extend(
                self._browse_versions_joined(
                    f" WHERE d.document_id IN ({marks})",
                    tuple(batch),
                )
            )
        return tuple(records)

    def _browse_versions_joined(
        self, where_clause: str, where_params: tuple[Any, ...],
    ) -> tuple[CatalogBrowseVersion, ...]:
        """Project all document versions and locations in one SQL JOIN query."""
        role_clause = ", ".join("?" for _ in _BROWSE_VERSION_ROLES)
        fact_columns = ",\n".join(
            "CASE WHEN json_valid(d.metadata_json) THEN COALESCE("
            + ", ".join(f"json_extract(d.metadata_json, {path!r})" for path in paths)
            + ") END AS fact_" + name
            for name, paths in _BROWSE_FACT_PATHS.items()
        )
        fact_select = ", ".join(f"md.fact_{name}" for name in _BROWSE_FACT_PATHS)
        sql = (
            f"WITH matched_docs AS ("
            f" SELECT d.document_id, d.primary_source_id, d.title, d.document_kind, "
            f" d.published_date, d.source_status, {fact_columns}"
            f" FROM documents d{where_clause}"
            f"), original_sources(document_id, source_id) AS ("
            f" SELECT l.document_id, l.source_id"
            f" FROM locations l JOIN matched_docs md ON md.document_id = l.document_id"
            f" WHERE l.source_id IS NOT NULL AND l.role IN ({role_clause})"
            f" UNION"
            f" SELECT md.document_id, md.primary_source_id"
            f" FROM matched_docs md"
            f" WHERE md.primary_source_id IS NOT NULL"
            f"), ranked AS ("
            f" SELECT os.document_id, s.source_id, s.content_sha256, s.byte_size,"
            f" s.mime_type, s.first_seen_at,"
            f" ROW_NUMBER() OVER ("
            f"   PARTITION BY os.document_id ORDER BY s.first_seen_at, s.source_id"
            f" ) AS ordinal"
            f" FROM original_sources os JOIN sources s ON s.source_id = os.source_id"
            f") "
            f"SELECT md.document_id, md.primary_source_id, md.title, md.document_kind,"
            f" md.published_date, md.source_status, {fact_select},"
            f" r.source_id, r.content_sha256, r.byte_size, r.mime_type,"
            f" r.first_seen_at, r.ordinal,"
            f" l.root_id AS loc_root_id, l.role AS loc_role,"
            f" l.location_status AS loc_status, l.relative_path AS loc_relative_path"
            f" FROM ranked r"
            f" JOIN matched_docs md ON md.document_id = r.document_id"
            f" LEFT JOIN locations l"
            f"   ON l.document_id = r.document_id"
            f"  AND l.source_id = r.source_id"
            f"  AND l.role IN ({role_clause})"
            f" ORDER BY md.document_id, r.ordinal"
        )
        rows = self.reader.fetchall(
            sql,
            (*where_params, *_BROWSE_VERSION_ROLES, *_BROWSE_VERSION_ROLES),
        )
        if not rows:
            return ()
        config_root_ids = {root.root_id for root in self.config.roots}
        grouped_order: list[tuple[str, str]] = []
        grouped_meta: dict[tuple[str, str], tuple[dict[str, Any], Any]] = {}
        grouped_roles: dict[tuple[str, str], set[str]] = {}
        grouped_resolvable: dict[tuple[str, str], bool] = {}
        docs_by_id: dict[str, dict[str, Any]] = {}
        for row in rows:
            doc_id = str(row["document_id"])
            source_id = str(row["source_id"])
            key = (doc_id, source_id)
            if key not in grouped_meta:
                document = docs_by_id.get(doc_id)
                if document is None:
                    document = _browse_document(row)
                    docs_by_id[doc_id] = document
                grouped_order.append(key)
                grouped_meta[key] = (document, row)
                grouped_roles[key] = set()
                grouped_resolvable[key] = False
            loc_role = row["loc_role"]
            if loc_role is not None:
                grouped_roles[key].add(str(loc_role))
                if (
                    not grouped_resolvable[key]
                    and str(row["loc_status"]) == "active"
                    and str(row["loc_root_id"]) in config_root_ids
                    and isinstance(row["loc_relative_path"], str)
                    and relative_segments(row["loc_relative_path"]) is not None
                ):
                    grouped_resolvable[key] = True
        records: list[CatalogBrowseVersion] = []
        for key in grouped_order:
            doc_id, source_id = key
            document, row = grouped_meta[key]
            records.append(
                CatalogBrowseVersion(
                    document_id=doc_id,
                    source_id=source_id,
                    content_sha256=str(row["content_sha256"]),
                    byte_size=int(row["byte_size"]),
                    mime_type=str(row["mime_type"]),
                    primary=document["primary_source_id"] == source_id,
                    ordinal=int(row["ordinal"]),
                    title=document["title"],
                    document_kind=document["document_kind"],
                    published_date=document["published_date"],
                    source_status=document["source_status"],
                    fiscal_year=document["fiscal_year"],
                    period_start=document["period_start"],
                    period_end=document["period_end"],
                    language=document["language"],
                    market=document["market"],
                    canonical_entity_id=document["canonical_entity_id"],
                    display_name=document["display_name"],
                    first_seen_at=str(row["first_seen_at"]),
                    roles=tuple(sorted(grouped_roles[key])),
                    resolvable=grouped_resolvable[key],
                )
            )
        return tuple(records)

    def browse_entity_document_ids(self, canonical_entity_id: str, *, limit: int) -> tuple[str, ...]:
        """Return a bounded document-id prefix without projecting any versions."""
        entity = _required_catalog_text(canonical_entity_id, "canonical_entity_id")
        _require_browse_limit(limit)
        role_marks = ", ".join("?" for _ in _BROWSE_VERSION_ROLES)
        rows = self.reader.fetchall(
            f"""SELECT d.document_id FROM documents d
                WHERE {_BROWSE_ENTITY_PREDICATE}
                  AND (EXISTS (SELECT 1 FROM sources s WHERE s.source_id = d.primary_source_id)
                       OR EXISTS (SELECT 1 FROM locations l JOIN sources s ON s.source_id = l.source_id
                                  WHERE l.document_id = d.document_id AND l.role IN ({role_marks})))
                ORDER BY d.document_id LIMIT ?""",
            (entity, entity, entity, *_BROWSE_VERSION_ROLES, limit),
        )
        return tuple(str(row["document_id"]) for row in rows)

    def browse_document_entity_ids(self, document_id: str, *, limit: int) -> tuple[str, ...]:
        """Return a bounded prefix of the entity keys attached to a document."""
        document = _required_catalog_text(document_id, "document_id")
        _require_browse_limit(limit)
        rows = self.reader.fetchall(
            "SELECT entity_id FROM document_entities WHERE document_id = ? ORDER BY entity_id LIMIT ?",
            (document, limit),
        )
        return tuple(str(row["entity_id"]) for row in rows)

    def browse_document_records(
        self, document_id: str, *, limit: int | None = None,
    ) -> tuple[CatalogBrowseVersion, ...]:
        """Return original versions. A bounded prefix is current first, then newest."""
        document = _required_catalog_text(document_id, "document_id")
        if limit is not None:
            _require_browse_limit(limit)
        row = self.reader.fetchone(
            _browse_projection_sql(" WHERE d.document_id = ?"), (document,)
        )
        if row is None:
            return ()
        return tuple(self._browse_versions_for_document(_browse_document(row), limit=limit))

    def browse_source_facts(self, source_id: str) -> CatalogBrowseSourceFacts | None:
        """Get pathless source identity and current hash-bound facts for issuer browse."""

        row = self.reader.fetchone(
            "SELECT content_sha256, byte_size, mime_type FROM sources WHERE source_id = ?",
            (source_id,),
        )
        if row is None:
            return None
        content_sha256 = str(row["content_sha256"])
        assertion = get_verified_assertion(self.reader, source_id, content_sha256, reader="steady")
        if assertion is None:
            return CatalogBrowseSourceFacts(content_sha256)
        ref = SourceRef(
            document_id=str(assertion["document_id"]),
            source_id=source_id,
            content_sha256=content_sha256,
            byte_size=int(row["byte_size"]),
            mime_type=str(row["mime_type"]),
        )
        return CatalogBrowseSourceFacts(
            content_sha256=content_sha256,
            verified_ref=ref,
            assertion_id=str(assertion["assertion_id"]),
            evidence_basis=str(assertion["evidence_basis"]),
            issuer_facts=self._asserted_issuer_facts(ref, assertion) if assertion["market"] == "HK" else None,
        )

    @staticmethod
    def _asserted_issuer_facts(ref: SourceRef, assertion: dict[str, Any]) -> RegisteredIssuerFacts | None:

        try:
            scope = source_scope_from_verified_assertion(ref, assertion)
        except (ValueError, SourceReadError):
            return None
        if scope is None or scope.authority != "source-facts":
            return None
        verified: dict[str, str] = {}
        for field in ("entity", "market", "security_id", "provider", "source_url"):
            value = scope.facts.get(field)
            if not isinstance(value, str) or not value:
                return None
            verified[field] = value
        provider_document_id = scope.facts.get("provider_document_id")
        return RegisteredIssuerFacts(
            **verified,
            provider_document_id=provider_document_id if isinstance(provider_document_id, str) else None,
        )

    def browse_verified_source_pairs(
        self, *, limit: int, market: str | None = None, security_id: str | None = None,
    ) -> tuple[tuple[str, str], ...]:
        """List candidates; the resolver rechecks each pair's current assertion."""
        _require_browse_limit(limit)
        scope = "" if market is None else " AND market = ? AND security_id = ?"
        params = (limit + 1,) if market is None else (market, security_id, limit + 1)
        rows = self.reader.fetchall(
            f"""SELECT assertion_id, source_id, document_id,
                      evidence_basis, created_at, supersedes_assertion_id
               FROM source_metadata_assertions
               WHERE decision='verified'
                 AND visibility_state IN ('legacy','active'){scope}
               ORDER BY created_at, assertion_id LIMIT ?""",
            params,
        )
        if len(rows) > limit:
            raise SourceReadError("unavailable", "issuer_scan_budget_exceeded")
        superseded = {str(row["supersedes_assertion_id"]) for row in rows if row["supersedes_assertion_id"] is not None}
        latest: dict[str, str] = {}
        for row in rows:
            if str(row["evidence_basis"]) == "source-facts" and str(row["assertion_id"]) not in superseded:
                latest[str(row["source_id"])] = str(row["document_id"])
        return tuple((document_id, source_id) for source_id, document_id in latest.items())

    def iter_original_version_identities(self) -> tuple[SourceVersionIdentity, ...]:
        """Return pathless identities for exact reopen-token resolution."""
        role_clause = ", ".join("?" for _ in _BROWSE_VERSION_ROLES)
        rows = self.reader.fetchall(
            f"""SELECT l.document_id, l.source_id, s.content_sha256
                FROM locations l JOIN sources s ON s.source_id=l.source_id
                WHERE l.source_id IS NOT NULL AND l.role IN ({role_clause})
                UNION
                SELECT d.document_id, d.primary_source_id AS source_id,
                       s.content_sha256
                FROM documents d JOIN sources s ON s.source_id=d.primary_source_id
                WHERE d.primary_source_id IS NOT NULL
                ORDER BY 1, 2""",
            _BROWSE_VERSION_ROLES,
        )
        return tuple(
            SourceVersionIdentity(
                str(row["document_id"]),
                str(row["source_id"]),
                str(row["content_sha256"]),
            )
            for row in rows
        )

    def resolve_original_version_identity(
        self, version_id: str,
    ) -> SourceVersionIdentity | None:
        """O(1) generation-cached lookup from opaque ``cwpdv1-...`` token to identity."""
        db_path = self.config.database_path.resolve(strict=False)
        generation = _catalog_db_generation(db_path)
        cache_key = (str(db_path), generation) if generation is not None else None
        if cache_key is not None:
            with _VERSION_IDENTITY_INDEX_LOCK:
                cached = _VERSION_IDENTITY_INDEX_CACHE.get(cache_key)
            if cached is not None:
                return cached.get(version_id)
        identities = self.iter_original_version_identities()
        index = {
            _document_version_id(
                item.document_id, item.source_id, item.content_sha256,
            ): item
            for item in identities
        }
        if cache_key is not None:
            with _VERSION_IDENTITY_INDEX_LOCK:
                stale = [
                    key for key in _VERSION_IDENTITY_INDEX_CACHE
                    if key[0] == cache_key[0] and key != cache_key
                ]
                for key in stale:
                    _VERSION_IDENTITY_INDEX_CACHE.pop(key, None)
                if len(_VERSION_IDENTITY_INDEX_CACHE) >= _VERSION_IDENTITY_INDEX_MAX:
                    _VERSION_IDENTITY_INDEX_CACHE.pop(next(iter(_VERSION_IDENTITY_INDEX_CACHE)))
                _VERSION_IDENTITY_INDEX_CACHE[cache_key] = index
        return index.get(version_id)

    def _browse_versions_for_document(
        self, document: dict[str, Any], *, limit: int | None = None,
    ) -> list[CatalogBrowseVersion]:
        document_id = str(document["document_id"])
        role_clause = ", ".join("?" for _ in _BROWSE_VERSION_ROLES)
        primary_source_id = document["primary_source_id"]
        # The complete history determines the ordinal. Apply the limit after
        # ordering so even a one-item prefix retains its full-history label.
        params: tuple[Any, ...] = (document_id, *_BROWSE_VERSION_ROLES, primary_source_id)
        order = "ORDER BY ordinal"
        if limit is not None:
            order = "ORDER BY CASE WHEN source_id = ? THEN 0 ELSE 1 END, ordinal DESC LIMIT ?"
            params = (*params, primary_source_id, limit)
        source_rows = self.reader.fetchall(
            f"""WITH original_sources(source_id) AS (
                    SELECT source_id FROM locations WHERE document_id = ? AND role IN ({role_clause})
                    UNION SELECT ?
                ), ranked AS (
                    SELECT s.source_id, s.content_sha256, s.byte_size, s.mime_type, s.first_seen_at,
                           ROW_NUMBER() OVER (ORDER BY s.first_seen_at, s.source_id) AS ordinal
                    FROM sources s JOIN original_sources originals ON originals.source_id = s.source_id
                )
                SELECT * FROM ranked {order}""",
            params,
        )
        if not source_rows:
            return []
        location_rows = self.reader.fetchall(
            f"""SELECT source_id, root_id, role, location_status, relative_path
               FROM locations
               WHERE document_id = ? AND role IN ({role_clause})
                 AND source_id IN (SELECT value FROM json_each(?))""",
            (document_id, *_BROWSE_VERSION_ROLES,
             json.dumps([str(source["source_id"]) for source in source_rows])),
        )
        config_root_ids = {root.root_id for root in self.config.roots}

        locations_by_source: dict[str, list[Any]] = {}
        for location in location_rows:
            locations_by_source.setdefault(str(location["source_id"]), []).append(location)
        records: list[CatalogBrowseVersion] = []
        for source in source_rows:
            source_id = str(source["source_id"])
            locations = locations_by_source.get(source_id, [])
            resolvable = any(
                str(location["location_status"]) == "active"
                and str(location["root_id"]) in config_root_ids
                and isinstance(location["relative_path"], str)
                and relative_segments(location["relative_path"]) is not None
                for location in locations
            )
            records.append(CatalogBrowseVersion(
                document_id=document_id,
                source_id=source_id,
                content_sha256=str(source["content_sha256"]),
                byte_size=int(source["byte_size"]),
                mime_type=str(source["mime_type"]),
                primary=primary_source_id == source_id,
                ordinal=int(source["ordinal"]),
                title=document["title"],
                document_kind=document["document_kind"],
                published_date=document["published_date"],
                source_status=document["source_status"],
                fiscal_year=document["fiscal_year"],
                period_start=document["period_start"],
                period_end=document["period_end"],
                language=document["language"],
                market=document["market"],
                canonical_entity_id=document["canonical_entity_id"],
                display_name=document["display_name"],
                first_seen_at=str(source["first_seen_at"]),
                roles=tuple(sorted({str(item["role"]) for item in locations})),
                resolvable=resolvable,
            ))
        return records

    def identify_company(self, query: str, *, market: str):
        store = SecurityMasterStore(self.config.catalog_dir / "security_master")
        try:
            master = load_identity_master(store, market=market)
        except SecurityMasterUnavailableError:
            return IdentityResult(query=query, normalized_query=query, market_hint=market,
                exchange_hint=None, status=IdentityStatus.MISSING,
                reason="company_identity_snapshot_unavailable", resolved=None, candidates=())
        return SecurityIdentityResolver(master).identify(query, market=market)

    def _version_reader(self) -> SourceVersionReader:
        if self._version_reader_factory is None:
            raise RuntimeError(
                "SourceCatalog storage owner has no version reader bound; "
                "construct company_wiki.source_catalog.SourceCatalog"
            )
        return self._version_reader_factory(self)

    def describe_source_version(self, ref: SourceRef) -> dict[str, str | int | None]:
        """Return existing source facts without exposing the read-side assembly."""
        return self._version_reader().describe_version(ref)

    def verify_reusable_filing(
        self, ref: SourceRef, *, request: SourceRequest, metadata: dict[str, Any],
        budget: SourceReadBudgetPort,
    ) -> FilingReuseObservation:
        """Compose the one version reader for the resolver's acquisition result."""
        return self._version_reader().verify_reusable_version(
            ref, request=request, metadata=metadata, budget=budget,
        )

    def register_sec_20f_listing_link(
        self, *, document_id: str, source_id: str, content_sha256: str,
    ) -> dict[str, Any]:
        """Import SEC cross-market listing rows from an exact CWP SourceRef.

        The caller supplies only the public source identifiers.  CWP resolves
        the exact SourceRef, reads it through SourceVersionReader, verifies its
        bytes, and stores a versioned issuer-link fact beside the owned market
        snapshots. No physical document path crosses the public boundary.
        """
        reader = self._version_reader()
        ref = reader.query_ref(document_id, source_id, content_sha256)
        content, metadata = reader.open_described_version(ref, purpose="filing_reuse")
        store = SecurityMasterStore(self.config.catalog_dir / "security_master")
        master = store.load()
        evidence = build_sec_20f_listing_evidence(
            content, metadata=metadata, master=master,
        )
        if evidence is None:
            return {
                "status": "no_verified_cross_market_equity_rows",
                "source_id": ref.source_id,
                "content_sha256": ref.content_sha256,
            }
        with self.operation_lock(operation="source-identity-link"):
            created = store.register_issuer_link_evidence(evidence)
        return {
            "status": "registered" if created else "already_registered",
            "issuer_link_id": evidence.issuer_link_id,
            "issuer_cik": evidence.issuer_cik,
            "source_id": evidence.source_id,
            "content_sha256": evidence.source_sha256,
            "listing_count": len(evidence.listings),
            "markets": sorted({item.market for item in evidence.listings}),
        }

    def __init__(
        self,
        config: CatalogConfig,
        *,
        version_reader_factory: Callable[["SourceCatalog"], "SourceVersionReader"] | None = None,
        source_fact_recorder: Callable[..., dict[str, Any]] | None = None,
    ):
        if not isinstance(config, CatalogConfig):
            raise TypeError("config must be CatalogConfig")
        self.config = config
        self._store: CatalogStore | None = None
        self._reader: ReadOnlyCatalogReader | None = None
        self._version_reader_factory = version_reader_factory
        self._source_fact_recorder = source_fact_recorder

    @property
    def store(self) -> CatalogStore:
        if self._store is None:
            self._store = CatalogStore(self.config.database_path)
        return self._store

    @property
    def reader(self) -> ReadOnlyCatalogReader:
        """Zero-write read model (ZR-203): read entrypoints use this reader,
        never the writable store.  Opening the real catalog is therefore
        possible under OS-read-only permissions."""
        if self._reader is None:
            self._reader = ReadOnlyCatalogReader(self.config.database_path)
        return self._reader

    def check_readable(self) -> None:
        """Open and probe the catalog's read-only session."""
        self.reader.fetchone("SELECT 1")

    def open_narrative_artifact_reader(self) -> NarrativeArtifactReader:
        """Open a caller-owned read-only artifact session without initializing storage."""
        return NarrativeArtifactStore.for_reading(
            self.config.database_path, self._narrative_objects(),
        )

    def open_narrative_artifact_store(
        self, *, write_policy: NarrativeObjectWritePolicy | None = None,
    ) -> NarrativeArtifactStore:
        """Open the artifact writer, optionally with caller-owned write accounting."""
        return NarrativeArtifactStore(
            self.store, self._narrative_objects(write_policy=write_policy),
        )

    def open_narrative_object_access(
        self, *, write_policy: NarrativeObjectWritePolicy,
    ) -> NarrativeObjectAccess:
        """Open the paid-response byte port without initializing the catalog database."""
        return NarrativeObjectAccess(self._narrative_objects(write_policy=write_policy))

    def _narrative_objects(
        self, *, write_policy: NarrativeObjectWritePolicy | None = None,
    ) -> LocalNarrativeObjectStore:
        return LocalNarrativeObjectStore(self.config.catalog_dir, write_policy=write_policy)

    @contextmanager
    def operation_lock(self, *, operation: str) -> Iterator[None]:
        """Use the same catalog lock as source registration and publication."""
        with CatalogOperationLock(self.config.catalog_dir, operation=operation):
            yield

    def narrative_database_sizes(self) -> tuple[int, int, int]:
        """Read catalog SQLite/WAL/SHM sizes for legacy budget and diagnostics."""
        return database_file_sizes(self.config.database_path)

    def narrative_object_bytes(self) -> int:
        """Read CAS bytes for frozen pre-ledger storage baselines."""
        return file_tree_bytes(self.config.catalog_dir / "objects")

    def legacy_narrative_generation_directory(self) -> Path:
        """Keep the existing AUTO-owned recovery locator across upgrades."""
        return self.config.catalog_dir / "narrative-generations"

    def storage_is_within(self, directory: Path) -> bool:
        """Check a work-directory ancestor without disclosing catalog or raw paths."""
        directory = directory.resolve()
        return any(path.resolve().is_relative_to(directory) for path in (
            self.config.catalog_dir, *(root.path for root in self.config.roots),
        ))

    def close(self) -> None:
        """Release the cached reader connection (ZR-203).  Callers that keep
        a SourceCatalog alive across temp-directory teardown (tests, runners)
        must close it so Windows can delete the catalog file."""
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def scan(
        self,
        *,
        dry_run: bool = False,
        root_ids: set[str] | None = None,
        progress: Callable[..., None] | None = None,
        v2_scan_shadow: bool | None = None,
    ) -> ScanReport:
        if v2_scan_shadow is None:
            # Root.adapter_id selects its configured adapter in the scanner.
            # Do not force the historical 2.x-only mode onto compatible roots
            # without an adapter, or let rollout snapshots change the choice.
            v2_scan_shadow = False
        if dry_run:
            return scan_catalog(
                self.config,
                None,
                dry_run=True,
                root_ids=root_ids,
                progress=progress,
                v2_scan_shadow=v2_scan_shadow,
            )
        with CatalogOperationLock(self.config.catalog_dir, operation="scan"):
            return scan_catalog(
                self.config,
                self.store,
                dry_run=False,
                root_ids=root_ids,
                progress=progress,
                v2_scan_shadow=v2_scan_shadow,
            )

    def register_sources(self, *, root_id: str, relative_paths: set[str], budget=None) -> ScanReport:
        """Register explicit groups without full-root discovery or reconciliation."""

        # FF-1 B2: the directed registration now lives in the library function
        # the ensure self-heal shares; behavior (lock + scan + report) is
        # unchanged for the ``catalog register`` subcommand.
        return register_groups(self, root_id, relative_paths, budget=budget)

    def record_source_facts(self, *, ref: Any, facts: dict[str, Any],
                            evidence: dict[str, Any]) -> dict[str, Any]:
        """Verify bytes and atomically append facts plus their query projection."""
        if self._source_fact_recorder is None:
            raise RuntimeError(
                "SourceCatalog storage owner has no source-fact writer bound; "
                "construct company_wiki.source_catalog.SourceCatalog"
            )
        return self._source_fact_recorder(self, ref=ref, facts=facts, evidence=evidence)

    def backfill_text_fingerprints(
        self,
        *,
        limit: int | None = None,
        progress: Callable[..., None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        retry_limit: int = 3,
        retry_backoff_seconds: int = 900,
        now_epoch: float | None = None,
        parser_timeout_seconds: float = 3600,
        parser_heartbeat_interval_seconds: float = 15,
        parser_result_max_bytes: int = 268_435_456,
    ) -> ProcessingReport:
        with CatalogOperationLock(
            self.config.catalog_dir, operation="backfill_text_fingerprints"
        ):
            return backfill_text_fingerprints(
                self.config,
                self.store,
                limit=limit,
                progress=progress,
                should_stop=should_stop,
                retry_limit=retry_limit,
                retry_backoff_seconds=retry_backoff_seconds,
                now_epoch=now_epoch,
                parser_timeout_seconds=parser_timeout_seconds,
                parser_heartbeat_interval_seconds=parser_heartbeat_interval_seconds,
                parser_result_max_bytes=parser_result_max_bytes,
            )

    def status(self) -> dict[str, int]:
        return self.reader.status()

    def query_filing_candidates(
        self,
        *,
        entity: str | None = None,
        document_kind: str,
        source_statuses: tuple[str, ...],
        root_ids: tuple[str, ...] | None = None,
        fiscal_year: int | None = None,
        published_on_or_before: str | None = None,
        limit: int = 100,
        offset: int = 0,
        identity_tokens: tuple[str, ...] | None = None,
        after_document_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """WU-3.2: SQL-pushdown filing-candidate lookup (F-021/F-026).

        ``identity_tokens`` uses the source identity projection and supports
        paging by document ID. It narrows to a superset, including dirty and
        historical declarations. The resolver qualifies current identity,
        period and location after lookup. The legacy ``entity`` filter uses
        exact document-entity names and is useful for inventory queries.
        """
        if limit <= 0:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not document_kind or not source_statuses:
            raise ValueError("document_kind/source_statuses required")
        page = self.reader.candidate_reads.filings(
            kind_values=requested_kind_candidates(document_kind), source_statuses=source_statuses,
            entity=entity, root_ids=root_ids, fiscal_year=fiscal_year,
            published_on_or_before=published_on_or_before, limit=limit, offset=offset,
            identity_tokens=identity_tokens, after_document_id=after_document_id,
        )
        results: list[dict[str, Any]] = []
        for row in page.documents:
            document_id = row["document_id"]
            doc_locations = self._annotate_location_rows(
                document_id, page.locations.get(document_id, [])
            )
            # B05 read contract (work package b05-read-side-malformed-columns, from
            # B-VR06-02's second half): the shared column is written by several modules,
            # so the READ side must not assume its shape.  It used to raise straight out
            # of here - JSONDecodeError for invalid JSON, TypeError for NULL,
            # AttributeError when `r4_provenance.fields` was a list - turning a data
            # problem into a process failure and disagreeing with the B06 envelope,
            # which called the same document verified_input.  Malformed content is now a
            # named state (`metadata_problem`), blocked, with no provenance claims.
            metadata: Any = {}
            metadata_problem: str | None = None
            provenance_fields: dict[str, Any] = {}
            # B10-3: the parse is the single chain's reporting half (store.metadata_state);
            # both of its states map to this caller's named state below.  History
            # (B-VR05M-02): RecursionError is a RuntimeError, NOT a ValueError - deeply
            # nested JSON raised straight past the first version of this guard, so "never a
            # crash" was literally false for that shape.  The chain's catch set covers it
            # now (and is narrower than the old bare ValueError - B-VR-B10-07).
            payload, parse_state = metadata_state(row["metadata_json"])
            if parse_state is not None:
                metadata_problem = "unreadable_metadata"
            else:
                metadata = payload
                reserved = metadata.get(R4_PROVENANCE_KEY)
                if reserved is not None and not isinstance(reserved, dict):
                    metadata_problem = "unreadable_metadata"
                else:
                    candidate_fields = (
                        reserved.get("fields") if isinstance(reserved, dict) else None
                    )
                    if candidate_fields is None:
                        provenance_fields = {}
                    elif isinstance(candidate_fields, dict):
                        provenance_fields = candidate_fields
                    else:
                        metadata_problem = "unreadable_metadata"
            conflicted_fields = sorted(
                name
                for name, record in provenance_fields.items()
                if isinstance(record, dict) and record.get("conflicts")
            )
            if conflicted_fields and metadata_problem is None:
                metadata_problem = "field_conflicts"
            results.append(
                {
                    "document_id": document_id,
                    "source_id": row["primary_source_id"],
                    "content_sha256": row["content_sha256"],
                    "byte_size": row["byte_size"],
                    "title": row["title"],
                    "source_type": row["source_type"],
                    "document_kind": row["document_kind"],
                    "published_date": row["published_date"],
                    "source_status": row["source_status"],
                    "metadata": metadata,
                    "provenance": provenance_fields,
                    "conflicts": conflicted_fields,
                    "metadata_status": "blocked" if metadata_problem else "ok",
                    "metadata_problem": metadata_problem,
                    "entities": page.entities.get(document_id, []),
                    "locations": doc_locations,
                    **self._duplicate_summary(doc_locations),
                    "artifacts": [],
                }
            )
        return results

    def explain_filing_candidates_plan(
        self,
        *,
        entity: str | None = None,
        document_kind: str,
        source_statuses: tuple[str, ...],
        root_ids: tuple[str, ...] | None = None,
    ) -> list[str]:
        """WU-3.2: EXPLAIN QUERY PLAN for the pushdown query (index gate)."""
        placeholders = ", ".join("?" for _ in source_statuses)
        root_clause = ""
        root_params: tuple[str, ...] = ()
        if root_ids:
            root_placeholders = ", ".join("?" for _ in root_ids)
            root_clause = (
                "AND d.document_id IN ("
                f"SELECT document_id FROM locations WHERE root_id IN ({root_placeholders}) "
                "AND role = 'original_primary' AND location_status = 'active')"
            )
            root_params = root_ids
        entity_clause = (
            "AND d.document_id IN (SELECT document_id FROM document_entities de "
            "JOIN entities e ON e.entity_id = de.entity_id WHERE e.name = ?)"
            if entity
            else ""
        )
        entity_params = (entity,) if entity else ()
        rows = self.reader.fetchall(
            f"""EXPLAIN QUERY PLAN
                SELECT d.document_id
                FROM documents d
                WHERE d.document_kind = ?
                  AND d.source_status IN ({placeholders})
                  {entity_clause}
                  {root_clause}
                LIMIT 1
                """,
            (document_kind, *source_statuses, *entity_params, *root_params),
        )
        return [str(row[3]) for row in rows]

    def query_source_bundle(
        self,
        *,
        document_id: str,
        registry: dict[str, set[str]],
        allowed_roots: tuple[Path, ...],
        now: str,
        expected_content_sha256: str | None = None,
    ) -> dict[str, Any] | None:
        """WU-5.3 + FC-902: one query returns the source document + verified
        artifacts as a SourceBundle (None when the document is unknown).

        ``expected_content_sha256`` (FC-902 snapshot consistency): when the
        caller's handle claims a content hash that differs from the catalog's
        current source bytes, NO bundle is served — a bundle built from other
        bytes would be a stale/forged derivation.  Fail closed.
        """
        row = self.reader.fetchone(
            "SELECT * FROM documents WHERE document_id = ?", (document_id,)
        )
        if row is None:
            return None
        document = dict(row)
        source = dict(
            document_id=document["document_id"],
            primary_source_id=document["primary_source_id"] or "",
            source_sha256="",
            as_of_date=document["published_date"] or "",
        )
        if document.get("primary_source_id"):
            src = self.reader.fetchone(
                "SELECT content_sha256 FROM sources WHERE source_id = ?",
                (document["primary_source_id"],),
            )
            if src is not None:
                if (
                    expected_content_sha256 is not None
                    and expected_content_sha256 != src["content_sha256"]
                ):
                    return None  # fail closed: bytes drifted from the claim
                source["source_sha256"] = src["content_sha256"]
        artifacts = [
            dict(artifact)
            for artifact in self.reader.fetchall(
                """SELECT artifact_id,artifact_role,source_id,path,content_sha256,
                          byte_size,mime_type,generator_name,generator_version,status,
                          error,schema_version,source_sha256,created_at
                   FROM artifacts WHERE document_id = ?
                   ORDER BY artifact_role,created_at,artifact_id""",
                (document_id,),
            )
        ]

        bundle = build_source_bundle(
            source=source,
            artifacts=artifacts,
            registry=registry,
            allowed_roots=allowed_roots,
            now=now,
        )
        return bundle.to_dict()

    def bundle_for_resolution(
        self,
        resolution: Any,
        *,
        registry: dict[str, set[str]] | None = None,
        allowed_roots: tuple[Path, ...] | None = None,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """FC-902: production bundle builder for the resolve/envelope path.

        Returns the snapshot-consistent SourceBundle for a reuse outcome, or
        None when no bundle can honestly be built (non-reuse outcome, unknown
        document, or a content-hash drift vs the handle — the caller then
        reports bundle_status=unavailable, never a faked green).
        """
        if not getattr(resolution, "matches", None):
            return None
        status = getattr(resolution, "status", None)
        if status is None or status.value not in ("reused_exact", "reused_equivalent"):
            return None
        match = resolution.matches[0]

        effective_registry = registry if registry is not None else GENERATOR_REGISTRY
        effective_roots = (
            allowed_roots
            if allowed_roots is not None
            else tuple(root.path for root in self.config.roots)
            + (self.config.derived_dir,)
        )
        effective_now = now or _utc_now()
        return self.query_source_bundle(
            document_id=match.document_id,
            registry=effective_registry,
            allowed_roots=effective_roots,
            now=effective_now,
            expected_content_sha256=match.content_sha256,
        )

    def query(
        self,
        *,
        text: str | None = None,
        entity: str | None = None,
        document_kind: str | None = None,
        source_status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        documents = self.reader.fetchall(
            "SELECT * FROM documents ORDER BY published_date DESC,title,document_id"
        )
        entity_rows = self.reader.fetchall(
            """SELECT de.document_id,e.entity_id,e.name,e.entity_kind,de.confidence,de.method
            FROM document_entities de JOIN entities e ON e.entity_id=de.entity_id
            ORDER BY de.document_id,e.entity_id"""
        )
        location_rows = self.reader.fetchall(
            """SELECT l.location_id,l.document_id,l.root_id,l.relative_path,l.absolute_path,
            l.source_id,l.role,l.location_status,l.observed_size,l.observed_mtime_ns,l.error,l.manifest_json,
            l.metadata_json,r.priority AS root_priority
            FROM locations l JOIN roots r ON r.root_id=l.root_id
            WHERE l.document_id IS NOT NULL
            ORDER BY l.document_id,r.priority,l.root_id,l.relative_path"""
        )
        artifact_rows = self.reader.fetchall(
            """SELECT document_id,artifact_role,path,status,content_sha256,byte_size,generator_name,
            generator_version,error,source_id,schema_version,source_sha256,created_at
            FROM artifacts ORDER BY document_id,artifact_role,created_at"""
        )
        source_rows = self.reader.fetchall(
            "SELECT source_id,content_sha256,byte_size FROM sources"
        )
        source_by_id = {row["source_id"]: row for row in source_rows}
        entities_by_document: dict[str, list[Any]] = {}
        locations_by_document: dict[str, list[Any]] = {}
        artifacts_by_document: dict[str, list[Any]] = {}
        for item in entity_rows:
            entities_by_document.setdefault(item["document_id"], []).append(item)
        for item in location_rows:
            locations_by_document.setdefault(item["document_id"], []).append(item)
        for item in artifact_rows:
            artifacts_by_document.setdefault(item["document_id"], []).append(item)
        results: list[dict[str, Any]] = []
        for document in documents:
            document_id = document["document_id"]
            entities = entities_by_document.get(document_id, [])
            locations = self._annotate_location_rows(
                document_id,
                [dict(item) for item in locations_by_document.get(document_id, [])],
            )
            artifacts = artifacts_by_document.get(document_id, [])
            searchable = "\n".join(
                [
                    document["document_id"],
                    document["primary_source_id"] or "",
                    document["title"],
                    document["document_kind"],
                    document["source_type"],
                    document["published_date"] or "",
                    *(item["name"] for item in entities),
                    *(item["relative_path"] for item in locations),
                    *(item["absolute_path"] for item in locations),
                    *(item["source_id"] or "" for item in locations),
                ]
            ).casefold()
            if text and text.casefold() not in searchable:
                continue
            if entity and not any(
                entity.casefold() in item["name"].casefold() for item in entities
            ):
                continue
            if document_kind and document["document_kind"] != document_kind:
                continue
            if source_status:
                if document["source_status"] != source_status:
                    continue
            elif document["source_status"] != "active":
                # WU-3.1 (F-024): the default view is active-only. Retired
                # was already hidden (Phase 15.5); quarantined and
                # upstream_rejected are now hidden too. Only an explicit
                # source_status query sees non-active documents.
                continue
            artifact_map = {item["artifact_role"]: dict(item) for item in artifacts}
            primary_source_id = document["primary_source_id"]
            primary_source = (
                source_by_id.get(primary_source_id) if primary_source_id else None
            )
            results.append(
                {
                    "document_id": document["document_id"],
                    "source_id": document["primary_source_id"],
                    "content_sha256": (
                        primary_source["content_sha256"] if primary_source else None
                    ),
                    "byte_size": (
                        int(primary_source["byte_size"]) if primary_source else None
                    ),
                    "title": document["title"],
                    "source_type": document["source_type"],
                    "document_kind": document["document_kind"],
                    "published_date": document["published_date"],
                    "source_status": document["source_status"],
                    "metadata": _read_shared_metadata(document["metadata_json"]),
                    "entities": [dict(item) for item in entities],
                    "locations": locations,
                    **self._duplicate_summary(locations),
                    "normalized_path": artifact_map.get("normalized", {}).get("path"),
                    "summary_path": artifact_map.get("summary", {}).get("path"),
                    "artifacts": [dict(item) for item in artifacts],
                }
            )
            if len(results) >= limit:
                break
        return results

    @staticmethod
    def annotate_locations(
        document_id: str,
        locations: tuple[CatalogLocationCandidate, ...],
    ) -> tuple[CatalogLocationAnnotation, ...]:
        """Return immutable ranking results for pathless logical candidates."""
        return rank_location_candidates(document_id, locations)

    @classmethod
    def _annotate_location_rows(
        cls,
        document_id: str,
        locations: Sequence[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Adapt database rows to the immutable ranking contract internally."""
        candidates = tuple(
            CatalogLocationCandidate(
                location_id=str(location["location_id"]),
                source_id=(
                    str(location["source_id"])
                    if location.get("source_id") is not None else None
                ),
                root_id=str(location["root_id"]),
                relative_path=str(location["relative_path"]),
                role=str(location["role"]),
                location_status=str(location["location_status"]),
                root_priority=int(location["root_priority"]),
                manifest_json=(
                    str(location["manifest_json"])
                    if location.get("manifest_json") is not None else None
                ),
            )
            for location in locations
        )
        annotations = {
            item.location_id: asdict(item)
            for item in cls.annotate_locations(document_id, candidates)
        }
        return [
            {**location, **annotations[str(location["location_id"])]}
            for location in locations
        ]

    @staticmethod
    def _duplicate_summary(locations: list[dict[str, Any]]) -> dict[str, Any]:
        # Unchanged from before B02 (the duplicate/cleanup view must not lose
        # provider-rejected rows: they are exactly what an operator reclaims).
        active_originals = [
            item
            for item in locations
            if item["role"] == "original_primary"
            and item["location_status"] == "active"
            and item["source_id"]
        ]
        duplicates = [
            item
            for item in active_originals
            if item["duplicate_relation"] == "exact_copy"
        ]
        group_ids = sorted(
            {
                item["duplicate_group_id"]
                for item in active_originals
                if item["duplicate_group_id"]
            }
        )
        canonical = next(
            (item for item in active_originals if item["is_canonical"]), None
        )
        return {
            "duplicate_status": "exact_copy" if duplicates else "none",
            "exact_original_copy_count": len(active_originals),
            "exact_duplicate_location_count": len(duplicates),
            "exact_duplicate_group_id": ";".join(group_ids),
            "canonical_location_id": canonical["location_id"] if canonical else "",
            "canonical_path": canonical["absolute_path"] if canonical else "",
        }

    @staticmethod
    def _duplicate_groups_from_documents(
        documents: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        groups: list[dict[str, Any]] = []
        for document in documents:
            by_group: dict[str, list[dict[str, Any]]] = {}
            for location in document["locations"]:
                group_id = location["duplicate_group_id"]
                if group_id:
                    by_group.setdefault(group_id, []).append(location)
            for group_id, locations in sorted(by_group.items()):
                canonical = next(item for item in locations if item["is_canonical"])
                duplicates = sorted(
                    (
                        item
                        for item in locations
                        if item["duplicate_relation"] == "exact_copy"
                    ),
                    key=lambda item: (
                        item["root_priority"],
                        item["root_id"],
                        item["relative_path"],
                    ),
                )
                groups.append(
                    {
                        "duplicate_group_id": group_id,
                        "relation_type": "exact_copy",
                        "document_id": document["document_id"],
                        "source_id": canonical["source_id"],
                        "canonical_location_id": canonical["location_id"],
                        "canonical_path": canonical["absolute_path"],
                        "exact_original_copy_count": 1 + len(duplicates),
                        "exact_duplicate_location_count": len(duplicates),
                        "duplicate_location_ids": ";".join(
                            item["location_id"] for item in duplicates
                        ),
                        "duplicate_paths": ";".join(
                            item["absolute_path"] for item in duplicates
                        ),
                        "match_basis": "document_id+source_id+sha256",
                        "confidence": 1.0,
                    }
                )
        return sorted(
            groups,
            key=lambda item: (
                item["document_id"],
                item["source_id"],
                item["duplicate_group_id"],
            ),
        )

    def duplicate_groups(self) -> list[dict[str, Any]]:
        """Return deterministic exact-copy groups over active original-primary locations."""
        return self._duplicate_groups_from_documents(self.query(limit=10_000_000))

    def semantic_duplicate_groups(self) -> list[dict[str, Any]]:
        """Groups of documents sharing a normalized-text fingerprint but differing bytes.

        Each group has ``relation_type='semantic_copy'`` and
        ``match_basis='normalized_text'``. Exact byte-identical copies collapse to
        one source/content hash, so a semantic group requires >=2 distinct
        ``content_sha256`` values. Members carry their canonical primary location
        so the same public shape as exact-copy groups can be derived downstream.
        """
        rows = self.reader.fetchall(
            """WITH ranked_locations AS (
                   SELECT l.location_id,l.document_id,l.source_id,l.root_id,
                          l.relative_path,l.absolute_path,l.observed_size,
                          r.priority AS root_priority,
                          ROW_NUMBER() OVER (
                              PARTITION BY l.document_id,l.source_id
                              ORDER BY r.priority,l.root_id,l.relative_path,l.location_id
                          ) AS location_rank
                   FROM locations l
                   JOIN roots r ON r.root_id=l.root_id
                   WHERE l.role='original_primary'
                     AND l.location_status='active'
               )
               SELECT d.document_id, d.title, d.document_kind, d.published_date,
               d.text_fingerprint, s.content_sha256, s.source_id,
               l.location_id, l.root_id, l.relative_path, l.absolute_path,
               l.observed_size, l.root_priority,
               (SELECT e.name FROM document_entities de
                  JOIN entities e ON e.entity_id=de.entity_id
                  WHERE de.document_id=d.document_id ORDER BY de.entity_id LIMIT 1) AS entity_name
               FROM documents d
               JOIN sources s ON s.source_id=d.primary_source_id
               JOIN ranked_locations l
                 ON l.document_id=d.document_id
                AND l.source_id=s.source_id
                AND l.location_rank=1
               WHERE d.text_fingerprint IS NOT NULL
               ORDER BY d.text_fingerprint, d.document_id"""
        )
        by_fingerprint: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_fingerprint.setdefault(row["text_fingerprint"], []).append(dict(row))
        groups: list[dict[str, Any]] = []
        for fingerprint, members in sorted(by_fingerprint.items()):
            distinct_shas = {item["content_sha256"] for item in members}
            if len(distinct_shas) <= 1:
                continue
            members_sorted = sorted(members, key=lambda item: item["document_id"])
            canonical = members_sorted[0]
            public_members = [
                {
                    "location_id": item["location_id"],
                    "root_id": item["root_id"],
                    "root_priority": int(item["root_priority"]),
                    "relative_path": item["relative_path"],
                    "absolute_path": item["absolute_path"],
                    "observed_size": item["observed_size"],
                    "is_canonical": item is canonical,
                    "duplicate_relation": "semantic_copy",
                    "document_id": item["document_id"],
                    "source_id": item["source_id"],
                    "content_sha256": item["content_sha256"],
                    "title": item["title"],
                    "document_kind": item["document_kind"],
                    "published_date": item["published_date"],
                    "entity": item["entity_name"] or "",
                }
                for item in members_sorted
            ]
            groups.append(
                {
                    "duplicate_group_id": "urn:company-wiki:duplicate:semantic:sha256:"
                    + fingerprint,
                    "relation_type": "semantic_copy",
                    "match_basis": "normalized_text",
                    "confidence": 0.95,
                    "text_fingerprint": fingerprint,
                    "member_count": len(public_members),
                    "distinct_byte_hashes": len(distinct_shas),
                    "document_id": canonical["document_id"],
                    "source_id": canonical["source_id"],
                    "title": canonical["title"],
                    "document_kind": canonical["document_kind"],
                    "published_date": canonical["published_date"],
                    "entities": [canonical["entity_name"]]
                    if canonical["entity_name"]
                    else [],
                    "content_sha256": canonical["content_sha256"],
                    "copy_count": len(public_members),
                    "reclaimable_copy_count": 0,
                    "reclaimable_bytes": 0,
                    "canonical": public_members[0],
                    "duplicates": public_members[1:],
                    "members": public_members,
                }
            )
        return groups

    @staticmethod
    def _duplicate_group_summaries(
        documents: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Exact-copy groups with human-readable fields, sorted by reclaimable bytes desc.

        Reclaims the bytes of non-canonical exact-copy locations only; the canonical
        copy is always preserved. Used for the index.md duplicate surfacing.
        """
        summaries: list[dict[str, Any]] = []
        for document in documents:
            by_group: dict[str, list[dict[str, Any]]] = {}
            for location in document["locations"]:
                group_id = location["duplicate_group_id"]
                if group_id:
                    by_group.setdefault(group_id, []).append(location)
            for locations in by_group.values():
                duplicates = [
                    item
                    for item in locations
                    if item["duplicate_relation"] == "exact_copy"
                ]
                if not duplicates:
                    continue
                entity = document["entities"][0]["name"] if document["entities"] else ""
                summaries.append(
                    {
                        "entity": entity,
                        "title": document["title"],
                        "document_kind": document["document_kind"],
                        "copy_count": 1 + len(duplicates),
                        "reclaimable_bytes": sum(
                            int(item.get("observed_size") or 0) for item in duplicates
                        ),
                    }
                )
        summaries.sort(
            key=lambda item: (-item["reclaimable_bytes"], item["entity"], item["title"])
        )
        return summaries

    def export_indexes(
        self,
        *,
        progress: Callable[..., None] | None = None,
    ) -> dict[str, Path]:
        with CatalogOperationLock(self.config.catalog_dir, operation="export"):
            return self._export_indexes(progress=progress)

    def _export_indexes(
        self,
        *,
        progress: Callable[..., None] | None = None,
    ) -> dict[str, Path]:
        output_dir = self.config.export_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        def emit(current: int, detail: str) -> None:
            if progress is not None:
                progress(
                    current_path=str(output_dir.resolve(strict=False)),
                    current=current,
                    total=12,
                    detail=detail,
                )

        emit(1, "loading catalog documents")
        documents = self.query(limit=10_000_000)
        emit(2, "building exact duplicate groups")
        duplicate_rows = self._duplicate_groups_from_documents(documents)
        emit(3, "building semantic duplicate groups")
        semantic_groups = self.semantic_duplicate_groups()
        semantic_rows = [
            {
                "duplicate_group_id": group["duplicate_group_id"],
                "relation_type": group["relation_type"],
                "match_basis": group["match_basis"],
                "confidence": group["confidence"],
                "text_fingerprint": group["text_fingerprint"],
                "member_count": group["member_count"],
                "distinct_byte_hashes": group["distinct_byte_hashes"],
                "member_document_ids": ";".join(
                    item["document_id"] for item in group["members"]
                ),
                "member_paths": ";".join(
                    item["absolute_path"] for item in group["members"]
                ),
            }
            for group in semantic_groups
        ]
        emit(4, "loading export journals")
        acquisition_rows = [
            item.to_dict()
            for item in AcquisitionJournal(self.config.catalog_dir).read_all()
        ]

        cleanup_rows = list(DuplicateCleanupJournal(self.config.catalog_dir).read_all())
        emit(5, "building export rows")
        artifact_rows: list[dict[str, Any]] = []
        document_rows: list[dict[str, Any]] = []
        location_rows: list[dict[str, Any]] = []
        for document in documents:
            entity_names = "; ".join(item["name"] for item in document["entities"])
            for location in document["locations"]:
                location_rows.append(
                    {
                        "location_id": location["location_id"],
                        "document_id": document["document_id"],
                        "source_id": location["source_id"] or "",
                        "root_id": location["root_id"],
                        "root_priority": location["root_priority"],
                        "role": location["role"],
                        "status": location["location_status"],
                        "path": location["absolute_path"],
                        "relative_path": location["relative_path"],
                        "is_canonical": location["is_canonical"],
                        "duplicate_relation": location["duplicate_relation"],
                        "duplicate_group_id": location["duplicate_group_id"],
                        "canonical_location_id": location["canonical_location_id"],
                    }
                )
                artifact_rows.append(
                    {
                        "artifact_role": "original",
                        "document_id": document["document_id"],
                        "source_id": location["source_id"] or "",
                        "entity": entity_names,
                        "document_kind": document["document_kind"],
                        "title": document["title"],
                        "published_date": document["published_date"] or "",
                        "status": location["location_status"],
                        "path": location["absolute_path"],
                        "sha256": (location["source_id"] or "").rsplit(":", 1)[-1]
                        if location["source_id"]
                        else "",
                        "byte_size": location["observed_size"] or "",
                        "generator": "filesystem",
                        "version": "1.0.0",
                    }
                )
            for artifact in document["artifacts"]:
                artifact_rows.append(
                    {
                        "artifact_role": artifact["artifact_role"],
                        "document_id": document["document_id"],
                        "source_id": document["source_id"] or "",
                        "entity": entity_names,
                        "document_kind": document["document_kind"],
                        "title": document["title"],
                        "published_date": document["published_date"] or "",
                        "status": artifact["status"],
                        "path": artifact["path"],
                        "sha256": artifact["content_sha256"],
                        "byte_size": artifact["byte_size"],
                        "generator": artifact["generator_name"],
                        "version": artifact["generator_version"],
                    }
                )
            document_rows.append(
                {
                    "document_id": document["document_id"],
                    "source_id": document["source_id"] or "",
                    "entity": entity_names,
                    "document_kind": document["document_kind"],
                    "source_type": document["source_type"],
                    "title": document["title"],
                    "published_date": document["published_date"] or "",
                    "source_status": document["source_status"],
                    "location_count": len(document["locations"]),
                    "exact_original_copy_count": document["exact_original_copy_count"],
                    "exact_duplicate_location_count": document[
                        "exact_duplicate_location_count"
                    ],
                    "duplicate_status": document["duplicate_status"],
                    "exact_duplicate_group_id": document["exact_duplicate_group_id"],
                    "canonical_location_id": document["canonical_location_id"],
                    "canonical_path": document["canonical_path"],
                    "normalized_path": document["normalized_path"] or "",
                    "summary_path": document["summary_path"] or "",
                }
            )
        artifacts_csv = output_dir / "artifacts.csv"
        documents_csv = output_dir / "documents.csv"
        locations_csv = output_dir / "locations.csv"
        duplicates_csv = output_dir / "duplicates.csv"
        acquisition_attempts_csv = output_dir / "acquisition_attempts.csv"
        duplicate_cleanup_events_csv = output_dir / "duplicate_cleanup_events.csv"
        self._write_csv(artifacts_csv, artifact_rows)
        emit(6, "wrote artifacts CSV")
        self._write_csv(documents_csv, document_rows)
        emit(7, "wrote documents CSV")
        self._write_csv(locations_csv, location_rows)
        emit(8, "wrote locations CSV")
        self._write_csv(
            duplicates_csv,
            duplicate_rows,
            fields=[
                "duplicate_group_id",
                "relation_type",
                "document_id",
                "source_id",
                "canonical_location_id",
                "canonical_path",
                "exact_original_copy_count",
                "exact_duplicate_location_count",
                "duplicate_location_ids",
                "duplicate_paths",
                "match_basis",
                "confidence",
            ],
        )
        emit(9, "wrote exact duplicate CSV")
        semantic_duplicates_csv = output_dir / "semantic_duplicates.csv"
        self._write_csv(
            semantic_duplicates_csv,
            semantic_rows,
            fields=[
                "duplicate_group_id",
                "relation_type",
                "match_basis",
                "confidence",
                "text_fingerprint",
                "member_count",
                "distinct_byte_hashes",
                "member_document_ids",
                "member_paths",
            ],
        )
        emit(10, "wrote semantic duplicate CSV")
        self._write_csv(
            acquisition_attempts_csv,
            acquisition_rows,
            fields=[
                "schema_version",
                "attempt_id",
                "recorded_at",
                "request_id",
                "outcome",
                "adapter_name",
                "candidate_id",
                "provider",
                "provider_document_id",
                "source_url",
                "content_sha256",
                "canonical_path",
                "reason",
                "error_type",
                "error",
            ],
        )
        self._write_csv(
            duplicate_cleanup_events_csv,
            cleanup_rows,
            fields=[
                "schema_version",
                "event_id",
                "action_id",
                "event",
                "recorded_at",
                "location_id",
                "absolute_path",
                "canonical_location_id",
                "canonical_path",
                "source_id",
                "content_sha256",
                "error_type",
                "error",
            ],
        )
        emit(11, "wrote journal CSVs")
        status = self.status()
        kinds: dict[str, int] = {}
        for document in documents:
            kinds[document["document_kind"]] = (
                kinds.get(document["document_kind"], 0) + 1
            )
        index_md = output_dir / "index.md"
        lines = [
            "# Source Catalog Index",
            "",
            f"- Documents: {status['documents']}",
            f"- Content-addressed sources: {status['sources']}",
            f"- Active locations: {status['active_locations']}",
            f"- Missing locations: {status['missing_locations']}",
            f"- Normalized Markdown: {status['normalized_artifacts']}",
            f"- Summary Markdown: {status['summary_artifacts']}",
            f"- Evidence spans: {status['evidence_spans']}",
            f"- Exact duplicate groups: {len(duplicate_rows)}",
            f"- Extra exact-copy locations: {sum(row['exact_duplicate_location_count'] for row in duplicate_rows)}",
            f"- Semantic duplicate groups: {len(semantic_groups)}",
            f"- Acquisition attempts: {len(acquisition_rows)}",
            f"- Duplicate cleanup events: {len(cleanup_rows)}",
            "",
            "## Duplicate groups (top 20 by reclaimable bytes)",
            "",
        ]
        summaries = self._duplicate_group_summaries(documents)[:20]
        if not summaries:
            lines.append("_No exact-copy duplicate groups._")
        else:
            lines.extend(
                (
                    "_Display-only summary of exact byte-identical copies. "
                    "Full list: `duplicates` CLI and `duplicates.csv`. "
                    "Recycle only via the control center._",
                    "",
                    "| Entity | Title | Kind | Copies | Reclaimable bytes |",
                    "|---|---|---|---:|---:|",
                )
            )
            lines.extend(
                f"| {item['entity'] or '—'} | {item['title'] or '—'} | {item['document_kind']} | {item['copy_count']} | {item['reclaimable_bytes']} |"
                for item in summaries
            )
        lines.extend(
            (
                "",
                "## Semantic duplicate groups (same text, different bytes — review only, not recyclable)",
                "",
            )
        )
        if not semantic_groups:
            lines.append("_No semantic duplicate groups._")
        else:
            lines.extend(
                (
                    "_Documents whose normalized text is identical but bytes differ "
                    "(re-encoded/watermarked/re-saved). Display-only; not eligible for recycle. "
                    "Full detail: `duplicates --include-semantic` and `semantic_duplicates.csv`._",
                    "",
                    "| Entity | Title | Kind | Members | Distinct byte hashes |",
                    "|---|---|---|---:|---:|",
                )
            )
            top_semantic = sorted(
                semantic_groups,
                key=lambda item: (-item["member_count"], item["title"]),
            )[:20]
            lines.extend(
                f"| {item['entities'][0] if item['entities'] else '—'} | {item['title'] or '—'} | {item['document_kind']} | {item['member_count']} | {item['distinct_byte_hashes']} |"
                for item in top_semantic
            )
        lines.extend(
            (
                "",
                "## Document kinds",
                "",
                "| Kind | Count |",
                "|---|---:|",
            )
        )
        lines.extend(f"| {kind} | {count} |" for kind, count in sorted(kinds.items()))
        lines.extend(
            (
                "",
                "## Full tables",
                "",
                f"- Documents CSV: `{documents_csv}`",
                f"- Locations CSV: `{locations_csv}`",
                f"- Exact duplicates CSV: `{duplicates_csv}`",
                f"- Semantic duplicates CSV: `{semantic_duplicates_csv}`",
                f"- Acquisition attempts CSV: `{acquisition_attempts_csv}`",
                f"- Duplicate cleanup audit CSV: `{duplicate_cleanup_events_csv}`",
                f"- Original and derived artifacts CSV: `{artifacts_csv}`",
                "",
            )
        )
        self._atomic_write(index_md, "\n".join(lines))
        emit(12, "wrote source catalog index")
        return {
            "artifacts_csv": artifacts_csv.resolve(),
            "documents_csv": documents_csv.resolve(),
            "locations_csv": locations_csv.resolve(),
            "duplicates_csv": duplicates_csv.resolve(),
            "semantic_duplicates_csv": semantic_duplicates_csv.resolve(),
            "acquisition_attempts_csv": acquisition_attempts_csv.resolve(),
            "duplicate_cleanup_events_csv": duplicate_cleanup_events_csv.resolve(),
            "index_md": index_md.resolve(),
        }

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        with atomic_output(path, mode="w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)

    @staticmethod
    def _write_csv(
        path: Path,
        rows: list[dict[str, Any]],
        *,
        fields: list[str] | None = None,
    ) -> None:
        output_fields = fields or (list(rows[0]) if rows else ["artifact_role"])
        with atomic_output(path, mode="w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=output_fields)
            writer.writeheader()
            writer.writerows(rows)


__all__ = ["SourceCatalog"]
