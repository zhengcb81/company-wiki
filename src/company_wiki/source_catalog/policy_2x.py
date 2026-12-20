"""Compatibility shim for the RootPolicy 2.x surface.

The single policy serializer/loader lives in :mod:`company_wiki.source_catalog.policy`.
This module keeps historical import paths working.
"""

from __future__ import annotations

from .policy import (
    ALLOWED_ROOT_FIELDS_2X,
    POLICY_2X_SCHEMA_VERSION,
    doctor_root_policy,
    export_policy_2x,
    export_policy_2x_sha256,
    load_root_policy_2x,
)

__all__ = [
    "ALLOWED_ROOT_FIELDS_2X",
    "POLICY_2X_SCHEMA_VERSION",
    "doctor_root_policy",
    "export_policy_2x",
    "export_policy_2x_sha256",
    "load_root_policy_2x",
]
