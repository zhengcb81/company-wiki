"""Bounded registered originals, including inactive inventory (never consumer eligibility)."""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from company_wiki.source_contract.source_version import SourceReadError, SourceRef

from .local_read_budget import LocalPrepareLimits as LocalPrepareLimits, LocalReadBudget as LocalReadBudget
from .location_read_contract import RegisteredLocationBinding
from .optional_sec_cache import read_optional_sec_cache
from .resolver import SourceResolver
from .source_location import resolve_source_location


@dataclass(frozen=True)
class LocalOriginal:
    ref: SourceRef
    data: bytes
    locations: tuple[RegisteredLocationBinding, ...]
    failures: tuple[str, ...]


@dataclass(frozen=True)
class RegisteredSidecarObservation:
    metadata: dict[str, Any]
    content_sha256: str
    original_name: str
    locator: str


def _inventory_rows(catalog, sql, parameters, *, budget):
    """Page indexed metadata under the existing discovery account.

    Pages are IO granularity, not a maximum row count. SQL metadata is not an
    original-file read; each observed row charges discovery work, not invented
    serialized byte costs. No partial observation escapes a depleted account.
    """
    after = 0
    while True:
        budget.check()
        size = 128
        if budget.max_discovery_entries is not None:
            size = min(size, max(1, budget.max_discovery_entries - budget.discovery_entries + 1))
        rows = catalog.reader.fetchall(sql + " AND rowid>? ORDER BY rowid LIMIT ?", (*parameters, after, size))
        budget.check()
        for row in rows:
            budget.observe_entry()
            observed = dict(row)
            after = observed.pop("_inventory_rowid")
            yield observed
        if len(rows) < size:
            return


def _location_rows(catalog, document_id, source_id, *, budget):
    return _inventory_rows(catalog,
        "SELECT rowid AS _inventory_rowid,location_id,document_id,source_id,root_id,relative_path,role,location_status,manifest_json "
        "FROM locations WHERE document_id=? AND source_id=?",
        (document_id, source_id), budget=budget)


def observe_document(catalog, document_id: str, *, budget: LocalReadBudget | None = None) -> dict[str, Any]:
    budget = budget if budget is not None else LocalReadBudget(LocalPrepareLimits())
    budget.check()
    row = catalog.reader.exact_source_version(document_id)
    if row is None:
        raise SourceReadError("not_indexed", "document_not_indexed")
    budget.observe_entry()
    audits = list(_inventory_rows(catalog,
        "SELECT rowid AS _inventory_rowid,* FROM document_retire_audit WHERE document_id=?",
        (document_id,), budget=budget))
    locations = sorted(_location_rows(catalog, document_id, row["source_id"], budget=budget),
                       key=lambda x: (x["root_id"], x["relative_path"], x["location_id"]))
    assertions = [
        dict(x)
        for x in catalog.reader.fetchall(
            "SELECT assertion_id,created_at FROM source_metadata_assertions WHERE document_id=? ORDER BY rowid DESC LIMIT 1",
            (document_id,),
        )
    ]
    for _ in assertions:
        budget.observe_entry()
    budget.check()
    return {
        "version": dict(row),
        "retire_audit": audits,
        "locations": locations,
        "latest_assertion": assertions,
    }


_NON_METADATA_RETIRE_TERMS = (
    "withdrew",
    "withdraw",
    "revoked",
    "revoke",
    "retracted",
    "retract",
    "damaged",
    "corrupt",
    "tamper",
    "incorrect issuer",
    "wrong issuer",
    "issuer conflict",
    "forged",
    "fraud",
    "deleted",
)
_METADATA_RETIRE_TERMS = (
    "source_metadata_insufficient",
    "lacks source_url",
    "missing source_url",
    "metadata_insufficient",
    "metadata_incomplete",
    "metadata gap",
    "metadata-only",
    "sidecar",
)


def metadata_retirement(observation: dict[str, Any]) -> bool:
    """True when every retirement audit reflects metadata insufficiency, not withdrawal or corruption."""
    audits = observation["retire_audit"]
    if not audits:
        return False
    proven = False
    for audit in audits:
        reason = str(audit.get("reason") or "").strip().lower()
        actor = str(audit.get("created_by") or "").strip().lower()
        if not reason or not actor or actor == "unknown":
            return False
        if any(term in reason for term in _NON_METADATA_RETIRE_TERMS):
            return False
        if any(term in reason for term in _METADATA_RETIRE_TERMS):
            proven = True
        elif "reconcile-retire" in reason and proven:
            pass
        else:
            return False
    return proven


def verify_registered_original(
    catalog, ref: SourceRef, *, budget: LocalReadBudget
) -> LocalOriginal:
    """Verify actual registered inactive bytes without inventing an active handle."""
    row = catalog.reader.exact_source_version(ref.document_id)
    if row is None or (
        row["source_id"],
        row["content_sha256"],
        row["byte_size"],
        row["mime_type"],
    ) != (ref.source_id, ref.content_sha256, ref.byte_size, ref.mime_type):
        raise SourceReadError("unavailable", "source_ref_changed")
    roots = {x.root_id: x for x in catalog.config.roots}
    resolver = SourceResolver(catalog)
    budget.check()
    rows = list(_location_rows(catalog, ref.document_id, ref.source_id, budget=budget))
    valid = []
    failures = []
    first = None
    for loc in sorted(
        rows,
        key=lambda x: (
            roots[x["root_id"]].priority if x["root_id"] in roots else 999999,
            x["root_id"],
            x["relative_path"],
        ),
    ):
        budget.check()
        root = roots.get(loc["root_id"])
        if root is None:
            failures.append("root_admission_denied")
            continue
        result = resolver.read_registered_original(
            ref,
            str(loc["location_id"]),
            budget=budget,
            retain_bytes=first is None,
        )
        if not result.ok:
            reason, detail, status = result.reason, result.detail, result.status
            failures.append(
                "local_original_missing"
                if reason == "read_failed" and detail == "FileNotFoundError"
                else (reason or status)
            )
            if reason in {"cancelled", "budget_exceeded"}:
                raise SourceReadError(status, reason, detail)
            continue
        if first is None:
            assert result.observation is not None
            first = result.observation.data
        if result.binding is None:
            raise SourceReadError("unavailable", "location_binding_missing")
        valid.append(result.binding)
    if first is None:
        if failures and set(failures) == {"local_original_missing"}:
            raise SourceReadError("not_found", "local_original_missing")
        raise SourceReadError(
            "unavailable", "no_verified_location", ",".join(sorted(set(failures)))
        )
    return LocalOriginal(ref, first, tuple(valid), tuple(failures))


def read_registered_sidecar(
    catalog,
    ref: SourceRef,
    location: RegisteredLocationBinding,
    *,
    kind: str,
    budget: LocalReadBudget,
    on_invalid_metadata=None,
) -> RegisteredSidecarObservation | None:
    """Read a known adjacent sidecar without exporting its filesystem path.

    ``location`` is the binding emitted with the verified original. Resolver
    re-reads the catalog mapping before each metadata read and refuses a root or
    relative-locator rebind. The only accepted sidecar forms are the two
    registration conventions already consumed by local reconciliation.
    """
    if kind not in {"sec_provider_meta", "source_sidecar"}:
        raise ValueError("unsupported registered sidecar kind")
    budget.check()
    resolver = SourceResolver(catalog)
    descriptor = resolver.describe_registered_location(
        ref, location, budget=budget
    )
    if not descriptor.ok:
        raise SourceReadError(descriptor.status, descriptor.reason, descriptor.detail)
    roots = {root.root_id: root for root in catalog.config.roots}
    root = roots.get(descriptor.location.root_id)
    if root is None:
        raise SourceReadError("unavailable", "location_root_missing")
    try:
        original_path = resolve_source_location(root, descriptor.location.relative_path)
    except ValueError as exc:
        reason = getattr(exc, "reason", "artifact_path_outside_allowed_root")
        raise SourceReadError("unavailable", reason) from exc
    sidecar_path = (
        original_path.with_name("meta.json")
        if kind == "sec_provider_meta"
        else original_path.with_name(original_path.name + ".source.json")
    )
    def read_sidecar():
        return budget.read_metadata_observation(sidecar_path, root=root.path)

    if on_invalid_metadata is not None:
        observation = read_optional_sec_cache(read_sidecar, on_invalid=on_invalid_metadata)
    else:
        observation = read_sidecar()
    after_read = resolver.describe_registered_location(
        ref, location, budget=budget
    )
    if not after_read.ok or after_read.binding != location:
        raise SourceReadError(
            after_read.status or "unavailable",
            after_read.reason or "location_binding_changed",
            after_read.detail,
        )
    if observation is None:
        return None
    metadata, digest = observation
    return RegisteredSidecarObservation(
        metadata=metadata,
        content_sha256=digest,
        original_name=original_path.name,
        locator=(
            "registered-provider-cache:/meta.json"
            if kind == "sec_provider_meta"
            else "registered-source-sidecar:/.source.json"
        ),
    )
