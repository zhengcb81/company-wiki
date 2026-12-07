"""Value objects shared by the source catalog pipeline."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..source_contract.source_version import SourceRef


@dataclass(frozen=True)
class RankedSourceLocation:
    """Catalog-ranked location consumed by the source reader owner."""

    location_id: str
    source_id: str
    root_id: str
    relative_path: str
    role: str
    location_status: str
    candidate_rank: int
    exclusion_reason: str
    manifest_json: str | None


@dataclass(frozen=True)
class SourceCopyAvailabilityRequest:
    """Pathless inputs for the catalog-owned physical copy observation."""

    document_id: str
    source_id: str
    document_kind: str
    byte_size: int
    content_sha256: str


@dataclass(frozen=True)
class SourceCopyAvailability:
    """Logical copy count and current readability, with no physical locator."""

    copy_count: int
    readable: bool


@dataclass(frozen=True)
class CatalogBrowseVersion:
    """Pathless, storage-independent projection for the public browse API."""

    document_id: str
    source_id: str
    content_sha256: str
    byte_size: int
    mime_type: str
    primary: bool
    ordinal: int
    title: str | None
    document_kind: str | None
    published_date: str | None
    source_status: str | None
    fiscal_year: int | None
    period_start: str | None
    period_end: str | None
    language: str | None
    market: str | None
    canonical_entity_id: str | None
    display_name: str | None
    first_seen_at: str
    roles: tuple[str, ...]
    resolvable: bool


@dataclass(frozen=True)
class RegisteredIssuerFacts:
    """Issuer fields explicitly verified on one registered source version."""

    entity: str
    market: str
    security_id: str
    provider: str
    source_url: str
    provider_document_id: str | None = None


@dataclass(frozen=True)
class CatalogBrowseSourceFacts:
    """Indexed hash and the active assertion's exact source reference, if available."""

    content_sha256: str
    verified_ref: SourceRef | None = None
    assertion_id: str | None = None
    issuer_facts: RegisteredIssuerFacts | None = None
    evidence_basis: str | None = None


@dataclass(frozen=True)
class SourceVersionIdentity:
    """Pathless identity needed to reopen a deterministic version token."""

    document_id: str
    source_id: str
    content_sha256: str


# 1.5.0 adds the additive narrative_read_results table (local reading tier);
# see CatalogStore._apply_additive_migrations for the 1.4.0 upgrade path.
CATALOG_SCHEMA_VERSION = "1.5.0"

# Schema versions that may be upgraded in place to CATALOG_SCHEMA_VERSION.
# Any other recorded value is rejected fail-closed (CW-2.28 §12.3 rule 12).
# W19: 1.2.0 became upgradeable when the financial statement long tables
# (schema 1.3.0) joined the single DDL chain above.
CATALOG_UPGRADEABLE_SCHEMA_VERSIONS = frozenset({"1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"})


SCANNER_VERSION = "1.0.2"
NORMALIZER_VERSION = "1.0.0"
SUMMARIZER_VERSION = "1.0.0"
SECTION_EXTRACTOR_VERSION = "1.0.0"


class FingerprintStatus(str, Enum):
    """Persistent per-document fingerprint state (CW-2.28 §12.3).

    The string values are stored in ``document_fingerprint_state.status`` and
    are part of the on-disk contract; do not rename them.
    """

    PENDING = "pending"
    COMPLETED = "completed"
    UNSUPPORTED_TERMINAL = "unsupported_terminal"
    RETRYABLE_FAILED = "retryable_failed"
    FAILED_TERMINAL = "failed_terminal"


# Statuses that are terminal: the scheduler must never re-select them
# automatically. Only reconciliation (source SHA / normalizer version / location
# change) may reset them to PENDING.
FINGERPRINT_TERMINAL_STATUSES = frozenset(
    {FingerprintStatus.UNSUPPORTED_TERMINAL.value, FingerprintStatus.FAILED_TERMINAL.value}
)

COMPANY_RAW_ROOT_KIND = "company_raw"
ROOT_KINDS = frozenset({COMPANY_RAW_ROOT_KIND, "directory", "dayu_portfolio"})
DOCUMENT_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".md",
        ".txt",
        ".html",
        ".htm",
        ".mht",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".xml",
        ".xsd",
        ".json",
        ".csv",
        ".jpg",
        ".jpeg",
        ".png",
    }
)


@dataclass(frozen=True)
class RouteSpec:
    """WU-301: an ordered include/exclude glob route on a root.

    List order is authoritative: first include match not excluded wins.
    """

    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    adapter_id: str | None = None
    admission_profile_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.include, tuple) or not isinstance(self.exclude, tuple):
            raise TypeError("include/exclude must be tuples of glob strings")
        for name in ("include", "exclude"):
            if not all(isinstance(item, str) and item.strip() for item in getattr(self, name)):
                raise ValueError(f"{name} must contain non-empty glob strings")


@dataclass(frozen=True)
class RootSpec:
    root_id: str
    path: Path
    kind: str
    priority: int = 100
    # WU-301 RootPolicy v2 (additive; defaults preserve v1 behavior)
    adapter_id: str | None = None
    adapter_version_range: str | None = None
    admission_profile_id: str | None = None
    read_only: bool = True
    reusable_for_filing: bool | None = None  # None = follow kind policy
    routes: tuple[RouteSpec, ...] = ()
    allowed_document_kinds: tuple[str, ...] = ()
    allowed_statuses: tuple[str, ...] = ()
    symlink_policy: str = "reject"
    max_file_size: int | None = None
    sidecar_suffixes: tuple[str, ...] = ()
    encoding: str = "utf-8"
    privacy_class: str = "public"
    # FC-301 RootPolicy 2.x: explicit cohort and canonical write target.
    # Only company_raw may set a write target; external roots stay read-only.
    cohort: str | None = None
    canonical_write_target: str | None = None



    def first_matching_route(self, relative_path: str) -> RouteSpec | None:
        """One ordered include/exclude decision for discovery and dispatch."""
        normalized = relative_path.replace("\\", "/")
        for route in self.routes:
            if (any(_glob_matches(pattern, normalized) for pattern in route.include)
                    and not any(_glob_matches(pattern, normalized) for pattern in route.exclude)):
                return route
        return None

    def route_matches(self, relative_path: str) -> bool:
        """Compatibility focus-scope predicate using the same ordered matcher."""
        return self.first_matching_route(relative_path) is not None

    def effective_root_for_path(self, relative_path: str) -> "RootSpec":
        """Route port overrides inherit missing values from the root default."""
        route = self.first_matching_route(relative_path)
        if route is None:
            return self
        adapter_id = route.adapter_id if route.adapter_id is not None else self.adapter_id
        profile = (route.admission_profile_id if route.admission_profile_id is not None
                   else self.admission_profile_id)
        if (adapter_id, profile) == (self.adapter_id, self.admission_profile_id):
            return self
        return replace(self, adapter_id=adapter_id, admission_profile_id=profile)

    def __post_init__(self) -> None:
        if not isinstance(self.root_id, str) or not self.root_id.strip():
            raise ValueError("root_id must be non-empty text")
        if self.root_id != self.root_id.strip():
            raise ValueError("root_id must be trimmed")
        if not isinstance(self.path, Path):
            raise TypeError("path must be pathlib.Path")
        if self.kind not in ROOT_KINDS:
            raise ValueError("unsupported root kind")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise TypeError("priority must be an integer")
        if self.adapter_id is not None and not isinstance(self.adapter_id, str):
            raise TypeError("adapter_id must be a string or None")
        if self.read_only not in (True, False):
            raise TypeError("read_only must be a boolean")
        if self.routes and not all(
            isinstance(route, RouteSpec) for route in self.routes
        ):
            raise TypeError("routes must contain RouteSpec objects")


def _glob_matches(pattern: str, path: str) -> bool:
    """fnmatch with directory-recursive semantics: ``X/**`` also matches ``X``
    itself (the subtree root), not only children."""
    import fnmatch

    if fnmatch.fnmatch(path, pattern):
        return True
    if pattern.endswith("/**") and path == pattern[:-3]:
        return True
    return False


@dataclass(frozen=True)
class CatalogConfig:
    project_root: Path
    catalog_dir: Path
    roots: tuple[RootSpec, ...]
    # Root *kinds* whose indexed documents are canonical reuse candidates for
    # the resolve pipeline (ADR-008). Config-driven: adding a kind here makes
    # every already-indexed document under such roots directly reusable by
    # filing-fetch (no download), provided its location carries capture fields.
    # Default: company_raw only (legacy behavior).
    reusable_root_kinds: tuple[str, ...] = ("company_raw",)

    def __post_init__(self) -> None:
        if not isinstance(self.project_root, Path) or not isinstance(
            self.catalog_dir, Path
        ):
            raise TypeError("project_root and catalog_dir must be pathlib.Path")
        if not isinstance(self.roots, tuple) or not self.roots:
            raise ValueError("roots must be a non-empty tuple")
        if not all(isinstance(item, RootSpec) for item in self.roots):
            raise TypeError("roots must contain RootSpec values")
        root_ids = [item.root_id for item in self.roots]
        if len(root_ids) != len(set(root_ids)):
            raise ValueError("root_id values must be unique")
        if (
            not isinstance(self.reusable_root_kinds, tuple)
            or not self.reusable_root_kinds
            or not all(isinstance(kind, str) and kind.strip() for kind in self.reusable_root_kinds)
        ):
            raise ValueError("reusable_root_kinds must be a non-empty tuple of non-empty strings")

    @property
    def database_path(self) -> Path:
        return self.catalog_dir / "catalog.sqlite3"

    @property
    def derived_dir(self) -> Path:
        return self.catalog_dir / "derived"

    @property
    def export_dir(self) -> Path:
        return self.catalog_dir / "index"


@dataclass(frozen=True)
class ScanReport:
    run_id: str
    files_seen: int = 0
    files_hashed: int = 0
    files_reused: int = 0
    files_excluded: int = 0
    policy_excluded: int = 0
    locations_active: int = 0
    locations_missing: int = 0
    errors: int = 0
    new_errors: int = 0
    known_quarantined: int = 0
    error_details: tuple[dict[str, Any], ...] = ()
    dry_run: bool = False
    #: root_id -> "adapter" | "legacy".  Reported so the dispatch decision is OBSERVABLE
    #: rather than inferred from the resulting document set (F-BAR-10: a root that declares
    #: an adapter used to be walked by the legacy path whenever no activation snapshot
    #: existed, and the only way to notice was that `.source.json` sidecars appeared as
    #: documents).
    strategy: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        payload = dict(self.__dict__)
        payload["strategy"] = dict(self.strategy)
        return payload


@dataclass(frozen=True)
class ProcessingReport:
    operation: str
    completed: int = 0
    skipped: int = 0
    partial: int = 0
    unsupported: int = 0
    failed: int = 0
    eligible: int = 0
    terminal_reasons: dict[str, int] | None = None
    due_retry: int = 0
    terminal: int = 0
    last_failure_code: str | None = None
    last_failed_document_id: str | None = None
    last_failed_path: str | None = None

    @property
    def pending(self) -> int:
        # ``eligible`` is the global backlog (pending + due-retry) read from the
        # persistent state table before the batch; ``completed``/``unsupported``/
        # ``failed`` are this batch's increments. The subtraction therefore
        # yields the remaining global backlog, not a tautology.
        return max(0, self.eligible - self.completed - self.unsupported - self.failed)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        if self.terminal_reasons is None:
            d.pop("terminal_reasons", None)
        for optional_name in (
            "last_failure_code",
            "last_failed_document_id",
            "last_failed_path",
        ):
            if d[optional_name] is None:
                d.pop(optional_name)
        d["pending"] = self.pending
        return d


@dataclass(frozen=True)
class FingerprintState:
    """One row of ``document_fingerprint_state`` (CW-2.28 §12.3)."""

    document_id: str
    source_id: str
    source_sha256: str
    status: str
    attempt_count: int = 0
    terminal_reason: str | None = None
    last_error_code: str | None = None
    last_error_message_redacted: str | None = None
    normalizer_version: str = NORMALIZER_VERSION
    last_attempt_at: str | None = None
    next_retry_at: str | None = None
    updated_at: str = ""


class CatalogOwner:
    """Base marker for the concrete SourceCatalog storage owner."""


__all__ = [
    "CATALOG_SCHEMA_VERSION",
    "CatalogConfig",
    "CatalogOwner",
    "DOCUMENT_EXTENSIONS",
    "FINGERPRINT_TERMINAL_STATUSES",
    "FingerprintState",
    "FingerprintStatus",
    "NORMALIZER_VERSION",
    "ProcessingReport",
    "ROOT_KINDS",
    "RootSpec",
    "SCANNER_VERSION",
    "SECTION_EXTRACTOR_VERSION",
    "SUMMARIZER_VERSION",
    "ScanReport",
]
