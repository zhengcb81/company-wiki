"""RootPolicy 2.0 snapshot serializer and filing-reuse predicate for the source catalog."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from typing import Any

from .models import CatalogConfig

POLICY_2X_SCHEMA_VERSION = "2.0"


def _effective_reusable(spec: Any, config: CatalogConfig) -> bool:
    """Per-root reusable_for_filing if set, else the kind-level allowance."""
    if spec.reusable_for_filing is not None:
        return bool(spec.reusable_for_filing)
    return spec.kind in config.reusable_root_kinds


def root_is_reusable_for_filing(spec: Any, config: CatalogConfig) -> bool:
    """Public owner port for the effective filing-reuse decision."""
    return _effective_reusable(spec, config)


def _compute_policy_2x(config: CatalogConfig) -> tuple[str, dict[str, Any]]:
    roots = [
        {
            "root_id": spec.root_id,
            "path_ref": str(spec.path),
            "adapter_id": spec.adapter_id,
            "admission_profile_id": spec.admission_profile_id,
            "read_only": spec.read_only,
            "reusable_for_filing": _effective_reusable(spec, config),
            "allowed_document_kinds": list(spec.allowed_document_kinds),
            "canonical_write_target": getattr(spec, "canonical_write_target", None),
            "priority": spec.priority,
            "cohort": getattr(spec, "cohort", None),
        }
        for spec in config.roots
    ]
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
    """RootPolicySnapshot 2.0 canonical export + sha256."""
    try:
        digest, policy = _export_policy_2x_cached(config)
        return digest, deepcopy(policy)
    except TypeError:
        return _compute_policy_2x(config)


__all__ = [
    "POLICY_2X_SCHEMA_VERSION",
    "export_policy_2x",
    "export_policy_2x_sha256",
    "root_is_reusable_for_filing",
]
