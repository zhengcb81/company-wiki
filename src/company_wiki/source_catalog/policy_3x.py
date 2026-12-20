"""Compatibility shim for the RootPolicy 3.x surface.

The single policy serializer/loader lives in :mod:`company_wiki.source_catalog.policy`.
This module keeps historical import paths working.
"""

from __future__ import annotations

from .policy import (
    ALLOWED_ROOT_FIELDS_3X,
    ROOT_POLICY_3X_SCHEMA,
    ROOT_POLICY_3X_SCHEMA_VERSION,
    export_root_policy_3x,
    load_root_policy_3x,
)

__all__ = [
    "ALLOWED_ROOT_FIELDS_3X",
    "ROOT_POLICY_3X_SCHEMA",
    "ROOT_POLICY_3X_SCHEMA_VERSION",
    "export_root_policy_3x",
    "load_root_policy_3x",
]
