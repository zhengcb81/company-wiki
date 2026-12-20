"""Single RootPolicy serializer and loader for the source catalog.

company-wiki is the authoritative RootPolicy source.  This module owns every
versioned policy surface:

- 1.x ``export_policy`` (legacy compatibility);
- 2.x ``load_root_policy_2x`` / ``doctor_root_policy`` / ``export_policy_2x``;
- 3.x ``load_root_policy_3x`` / ``export_root_policy_3x``.

Consumers verify the versioned hash; they never maintain their own allowlists
(POL-01..03).  ``privacy_class`` is an informational legacy label only: it is
accepted for config compatibility but is not part of any hashed snapshot and
grants no access.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from .adapters.registry import admission_profile, registered_adapter
from .config import (
    CatalogConfigError,
    expand_config_path,
    mapping_from_config,
    require_boolean_root_fields,
    route_spec_from_config,
    unresolved_path_variables,
)
from .models import ROOT_KINDS, CatalogConfig, RootSpec, RouteSpec

POLICY_SCHEMA_VERSION = "1.0"
POLICY_2X_SCHEMA_VERSION = "2.0"
ROOT_POLICY_3X_SCHEMA_VERSION = "3.0"
ROOT_POLICY_3X_SCHEMA = "root-policy-3.0"

ALLOWED_ROOT_FIELDS_2X = {
    "root_id",
    "path",
    "kind",
    "priority",
    "adapter_id",
    "adapter_version_range",
    "admission_profile_id",
    "read_only",
    "reusable_for_filing",
    "routes",
    "allowed_document_kinds",
    "allowed_statuses",
    "symlink_policy",
    "max_file_size",
    "sidecar_suffixes",
    "encoding",
    "privacy_class",
    "cohort",
    "canonical_write_target",
}
# Reuse the 2.x vocabulary, including the legacy informational privacy label.
ALLOWED_ROOT_FIELDS_3X = ALLOWED_ROOT_FIELDS_2X
# Only the canonical write root may be writable; external roots (directory /
# dayu_portfolio) are read-only reuse sources by contract.
_WRITABLE_KINDS = frozenset({"company_raw"})


def _redact_path(path: Path, project_root: Path) -> str:
    """Path tokens stay; absolute paths become ${PROJECT_ROOT}-relative."""
    try:
        relative = path.relative_to(project_root)
        return "${PROJECT_ROOT}/" + relative.as_posix()
    except ValueError:
        return "<redacted-absolute-path>"


def _effective_reusable(spec, config) -> bool:
    """Per-root reusable_for_filing if set, else the kind-level
    reusable_root_kinds allowance (resolver-consistent)."""
    if spec.reusable_for_filing is not None:
        return bool(spec.reusable_for_filing)
    return spec.kind in config.reusable_root_kinds


def root_is_reusable_for_filing(spec, config) -> bool:
    """Public owner port for the effective filing-reuse decision."""
    return _effective_reusable(spec, config)


def validate_policy_hash(expected: str, actual: str) -> list[str]:
    if expected != actual:
        return [f"policy hash {actual[:12]} != expected {expected[:12]} (POL-02)"]
    return []


def policy_authorizes_root(policy: dict, root_id: str) -> bool:
    """POL-01: a consumer-local allowance can never widen the policy."""
    return any(
        r.get("root_id") == root_id and r.get("reusable_for_filing")
        for r in policy.get("roots", [])
    )


def export_policy(config, *, project_root: Path | None = None) -> tuple[str, dict]:
    """Return (policy_sha256, canonical_policy_dict) for the 1.x snapshot."""
    root = project_root or config.project_root
    roots = []
    for spec in config.roots:
        roots.append(
            {
                "root_id": spec.root_id,
                "path": _redact_path(spec.path, root),
                "kind": spec.kind,
                "priority": spec.priority,
                "adapter_id": spec.adapter_id,
                "admission_profile_id": spec.admission_profile_id,
                "read_only": spec.read_only,
                # ZR-405: the export reflects the RESOLVER's effective
                # reusability — an unset per-root flag follows the kind-level
                # reusable_root_kinds allowance (the resolver's gate), so a
                # consumer containment check can never diverge from what the
                # wiki would actually reuse.
                "reusable_for_filing": _effective_reusable(spec, config),
                "routes": [
                    {
                        "include": list(route.include),
                        "exclude": list(route.exclude),
                        "adapter_id": route.adapter_id,
                    }
                    for route in spec.routes
                ],
            }
        )
    policy = {
        "schema_version": POLICY_SCHEMA_VERSION,
        "reusable_root_kinds": list(config.reusable_root_kinds),
        "roots": roots,
    }
    payload = json.dumps(policy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest(), policy


# --- RootPolicy 2.x loader --------------------------------------------------


def load_root_policy_2x(
    path: Path, *, project_root: Path | None = None, yaml_schema_version: str = "1.0"
) -> CatalogConfig:
    """Load a RootPolicy 2.x config: per-root explicit policy fields,
    fail-closed on external-writable roots, unknown adapter/profile,
    widening routes and duplicate roots.

    ``yaml_schema_version`` is the YAML ``schema_version`` accepted by the
    shared loader (default "1.0" = 2.x semantics; the ZR-401 3.0 loader
    passes "3.0" so the shared surface checks apply unchanged).
    """
    if not isinstance(path, Path):
        raise TypeError("path must be pathlib.Path")
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    data = mapping_from_config(payload, "config")
    required = {"schema_version", "catalog_dir", "roots"}
    if not set(data) <= (required | {"reusable_root_kinds"}) or not required <= set(data):
        raise CatalogConfigError(
            "2.x config must contain only schema_version/catalog_dir/roots"
        )
    if str(data["schema_version"]) != yaml_schema_version:
        raise CatalogConfigError(
            f"2.x config YAML schema_version must be {yaml_schema_version} (additive)"
        )
    resolved_project = (project_root or path.resolve().parents[1]).resolve(strict=False)
    raw_roots = data["roots"]
    if not isinstance(raw_roots, list) or not raw_roots:
        raise CatalogConfigError("roots must be a non-empty list")
    roots: list[RootSpec] = []
    seen_root_ids: set[str] = set()
    for index, raw in enumerate(raw_roots):
        item = mapping_from_config(raw, f"roots[{index}]")
        unknown = set(item) - ALLOWED_ROOT_FIELDS_2X
        if unknown:
            raise CatalogConfigError(
                f"roots[{index}] unknown fields: {sorted(unknown)}"
            )
        root_id = str(item.get("root_id", ""))
        if root_id in seen_root_ids:
            raise CatalogConfigError(f"duplicate root_id: {root_id}")
        seen_root_ids.add(root_id)
        raw_path = item.get("path", "")
        unresolved = unresolved_path_variables(raw_path)
        if unresolved:
            raise CatalogConfigError(
                f"roots[{index}] path contains unresolved variable(s) "
                f"{sorted(unresolved)}"
            )
        kind = str(item.get("kind", ""))
        if kind not in ROOT_KINDS:
            raise CatalogConfigError(f"roots[{index}] unsupported kind {kind!r}")
        adapter_id = item.get("adapter_id")
        if adapter_id is not None and registered_adapter(str(adapter_id)) is None:
            raise CatalogConfigError(
                f"roots[{index}] adapter_id {adapter_id!r} not registered"
            )
        profile_id = item.get("admission_profile_id")
        if profile_id is not None and admission_profile(str(profile_id)) is None:
            raise CatalogConfigError(
                f"roots[{index}] admission_profile_id {profile_id!r} unknown"
            )
        require_boolean_root_fields(index, item, nullable=("reusable_for_filing",))
        read_only = item.get("read_only", True)
        reusable_for_filing = item.get("reusable_for_filing")
        write_target = item.get("canonical_write_target")
        if write_target is not None:
            if kind not in _WRITABLE_KINDS:
                raise CatalogConfigError(
                    f"roots[{index}] external root {root_id!r} cannot be a "
                    f"canonical write target (only company_raw may write)"
                )
            if read_only is True:
                raise CatalogConfigError(
                    f"roots[{index}] write target requires read_only=false"
                )
        # A reusable root must be read-only UNLESS it is the canonical
        # write target itself (company_raw is both reusable and writable).
        if (
            reusable_for_filing is True
            and read_only is not True
            and write_target is None
        ):
            raise CatalogConfigError(
                f"roots[{index}] reusable external root must be read_only"
            )
        # routes must be a subset of the root's allowed kinds (no widening)
        allowed_kinds = tuple(item.get("allowed_document_kinds", []) or [])
        routes = tuple(
            _parse_route_2x(raw_route, index, route_index, allowed_kinds)
            for route_index, raw_route in enumerate(item.get("routes", []) or [])
        )
        roots.append(
            RootSpec(
                root_id=root_id,
                path=expand_config_path(raw_path, project_root=resolved_project),
                kind=kind,
                priority=int(item.get("priority", 100)),
                adapter_id=str(adapter_id) if adapter_id is not None else None,
                adapter_version_range=item.get("adapter_version_range"),
                admission_profile_id=(
                    str(profile_id) if profile_id is not None else None
                ),
                read_only=read_only,
                reusable_for_filing=reusable_for_filing,
                routes=routes,
                allowed_document_kinds=allowed_kinds,
                allowed_statuses=tuple(item.get("allowed_statuses", []) or []),
                symlink_policy=str(item.get("symlink_policy", "reject")),
                max_file_size=item.get("max_file_size"),
                sidecar_suffixes=tuple(item.get("sidecar_suffixes", []) or []),
                encoding=str(item.get("encoding", "utf-8")),
                privacy_class=str(item.get("privacy_class", "public")),
                cohort=(
                    str(item["cohort"]) if item.get("cohort") is not None else None
                ),
                canonical_write_target=(
                    str(item["canonical_write_target"])
                    if item.get("canonical_write_target") is not None
                    else None
                ),
            )
        )
    raw_kinds = data.get("reusable_root_kinds", ["company_raw"])
    if (
        not isinstance(raw_kinds, list)
        or not raw_kinds
        or not all(isinstance(kind, str) and kind.strip() for kind in raw_kinds)
    ):
        raise CatalogConfigError(
            "reusable_root_kinds must be a non-empty list of non-empty strings"
        )
    return CatalogConfig(
        project_root=resolved_project,
        catalog_dir=expand_config_path(data["catalog_dir"], project_root=resolved_project),
        roots=tuple(roots),
        reusable_root_kinds=tuple(raw_kinds),
    )


def _parse_route_2x(
    raw, root_index: int, route_index: int, allowed_kinds: tuple[str, ...]
) -> RouteSpec:
    item = mapping_from_config(raw, f"roots[{root_index}].routes[{route_index}]")
    unknown = set(item) - {
        "include",
        "exclude",
        "adapter_id",
        "admission_profile_id",
        "allowed_document_kinds",
    }
    if unknown:
        raise CatalogConfigError(
            f"roots[{root_index}].routes[{route_index}] unknown fields: "
            f"{sorted(unknown)}"
        )
    route_kinds = tuple(item.get("allowed_document_kinds", []) or [])
    extra = set(route_kinds) - set(allowed_kinds)
    if extra:
        raise CatalogConfigError(
            f"roots[{root_index}].routes[{route_index}] widens allowed kinds "
            f"beyond root policy: {sorted(extra)}"
        )
    return route_spec_from_config(item, route_index)


# --- 1.x -> 2.x doctor ------------------------------------------------------


_2X_FIELDS = (
    "adapter_id",
    "admission_profile_id",
    "read_only",
    "reusable_for_filing",
    "allowed_document_kinds",
    "cohort",
    "canonical_write_target",
)


def doctor_root_policy(
    path: Path, *, project_root: Path | None = None
) -> dict[str, Any]:
    """Report the config's RootPolicy version and which 2.x fields each root
    is missing.  Read-only; never changes production scan behavior."""
    del project_root
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    data = mapping_from_config(payload, "config")
    schema = str(data.get("schema_version", "?"))
    raw_roots = data.get("roots", [])
    missing: list[str] = []
    for index, raw in enumerate(raw_roots):
        item = mapping_from_config(raw, f"roots[{index}]")
        for field in _2X_FIELDS:
            if field not in item:
                missing.append(f"roots[{index}].{field}")
    # a config is 2.x when every root carries adapter + profile + write target
    every_root_explicit = all(
        "adapter_id" in mapping_from_config(raw, f"roots[{index}]")
        and "admission_profile_id" in mapping_from_config(raw, f"roots[{index}]")
        for index, raw in enumerate(raw_roots)
    )
    return {
        "schema": schema,
        "policy_version": "2.x" if every_root_explicit and not missing else "1.x",
        "missing_2x_fields": missing,
        "root_count": len(raw_roots),
    }


def _compute_policy_2x(config: CatalogConfig) -> tuple[str, dict[str, Any]]:
    roots = []
    for spec in config.roots:
        roots.append(
            {
                "root_id": spec.root_id,
                "path_ref": str(spec.path),
                "adapter_id": spec.adapter_id,
                "admission_profile_id": spec.admission_profile_id,
                "read_only": spec.read_only,
                # ZR-405: resolver-consistent reusability — an unset per-root
                # flag follows the kind-level reusable_root_kinds allowance.
                "reusable_for_filing": _effective_reusable(spec, config),
                "allowed_document_kinds": list(spec.allowed_document_kinds),
                "canonical_write_target": getattr(spec, "canonical_write_target", None),
                "priority": spec.priority,
                "cohort": getattr(spec, "cohort", None),
            }
        )
    policy = {
        "schema_version": POLICY_2X_SCHEMA_VERSION,
        "reusable_root_kinds": list(config.reusable_root_kinds),
        "roots": roots,
    }
    payload = json.dumps(policy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest(), policy


@lru_cache(maxsize=64)
def _export_policy_2x_cached(config: CatalogConfig) -> tuple[str, dict[str, Any]]:
    return _compute_policy_2x(config)


def export_policy_2x_sha256(config: CatalogConfig) -> str:
    """Return only the cached RootPolicySnapshot 2.0 SHA-256 digest."""
    try:
        return _export_policy_2x_cached(config)[0]
    except TypeError:
        return _compute_policy_2x(config)[0]


def export_policy_2x(config: CatalogConfig) -> tuple[str, dict[str, Any]]:
    """RootPolicySnapshot 2.0 canonical export + sha256.

    Consumers (filing-fetch, revenue) verify only the policy hash; the
    snapshot carries the ten contract fields per root (ADR-010).
    """
    try:
        digest, policy = _export_policy_2x_cached(config)
        return digest, deepcopy(policy)
    except TypeError:
        return _compute_policy_2x(config)


# --- RootPolicy 3.x strict loader + snapshot export -------------------------


def load_root_policy_3x(
    path: Path, *, project_root: Path | None = None
) -> CatalogConfig:
    """Strict RootPolicy 3.0 loader.

    Loads via the 2.x loader (which enforces the shared field/vocabulary
    checks: unknown fields, duplicate roots, external write targets,
    unknown adapter/profile, widening routes).  Location does not grant or
    remove read access.
    """
    if not isinstance(path, Path):
        raise TypeError("path must be pathlib.Path")
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    data = payload if isinstance(payload, dict) else {}
    schema = str(data.get("schema_version", ""))
    if schema != ROOT_POLICY_3X_SCHEMA_VERSION:
        raise CatalogConfigError(
            f"RootPolicy schema_version must be {ROOT_POLICY_3X_SCHEMA_VERSION!r} "
            f"(got {schema!r}); 1.x/2.x configs are not auto-upgraded — "
            f"migrate to 3.0 explicitly"
        )
    # Run the 2.x loader first: it validates the shared surface (unknown
    # fields, duplicate roots, external write targets, unknown
    # adapter/profile, widening routes) under the 3.0 YAML schema marker.
    return load_root_policy_2x(
        path, project_root=project_root,
        yaml_schema_version=ROOT_POLICY_3X_SCHEMA_VERSION,
    )


def export_root_policy_3x(
    config: CatalogConfig, *, project_root: Path | None = None
) -> tuple[str, dict[str, Any]]:
    """RootPolicySnapshot 3.0 canonical export + sha256.

    Privacy-redacted: absolute paths become ``${PROJECT_ROOT}/...`` tokens
    (never emitted verbatim).  The legacy ``privacy_class`` label is omitted
    from the hashed snapshot.  The returned sha256 is the envelope-binding
    hash (ZR-404); consumers verify it, never re-derive policy.
    """
    root = project_root or config.project_root
    roots = []
    for spec in config.roots:
        path_ref = str(spec.path)
        try:
            relative = Path(path_ref).resolve(strict=False).relative_to(
                root.resolve(strict=False)
            )
            path_token = "${PROJECT_ROOT}/" + relative.as_posix()
        except ValueError:
            path_token = "<redacted-absolute-path>"
        roots.append({
            "root_id": spec.root_id,
            "path_ref": path_token,
            "kind": spec.kind,
            "adapter_id": spec.adapter_id,
            "admission_profile_id": spec.admission_profile_id,
            "read_only": spec.read_only,
            "reusable_for_filing": spec.reusable_for_filing,
            "allowed_document_kinds": list(spec.allowed_document_kinds),
            "canonical_write_target": getattr(spec, "canonical_write_target", None),
            "priority": spec.priority,
            "cohort": getattr(spec, "cohort", None),
        })
    policy = {
        "schema_version": ROOT_POLICY_3X_SCHEMA_VERSION,
        "schema": ROOT_POLICY_3X_SCHEMA,
        "reusable_root_kinds": list(config.reusable_root_kinds),
        "roots": roots,
    }
    payload = json.dumps(policy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest(), policy


__all__ = [
    "ALLOWED_ROOT_FIELDS_2X",
    "ALLOWED_ROOT_FIELDS_3X",
    "POLICY_2X_SCHEMA_VERSION",
    "POLICY_SCHEMA_VERSION",
    "ROOT_POLICY_3X_SCHEMA",
    "ROOT_POLICY_3X_SCHEMA_VERSION",
    "doctor_root_policy",
    "export_policy",
    "export_policy_2x",
    "export_policy_2x_sha256",
    "export_root_policy_3x",
    "load_root_policy_2x",
    "load_root_policy_3x",
    "policy_authorizes_root",
    "root_is_reusable_for_filing",
    "validate_policy_hash",
]
