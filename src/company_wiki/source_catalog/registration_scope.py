"""Storage-owned registration orchestration and bounded location access."""

from __future__ import annotations

from typing import Any

from .models import CatalogConfig, ScanReport
from .source_group_scope import SourceRegistrationScope
from .scanner import scan_catalog
from .store import CatalogStore
from .lock import CatalogOperationLock, local_lock_wait_seconds


def register_catalog_sources(config: CatalogConfig, store: CatalogStore,
                             scope: SourceRegistrationScope, *, progress=None, budget=None, on_registered=None) -> ScanReport:
    """Register explicit source groups; caller owns the existing catalog lock.

    Uses the one scanner normalization/transaction implementation. Root adapter
    declarations determine discovery; a historical rollout flag cannot change
    the importer into a different reader or a complete root reconciliation.
    """
    selected = next((root for root in config.roots if root.root_id == scope.root_id), None)
    if selected is None:
        raise ValueError("registration root is not configured")
    return scan_catalog(config, store, root_ids={scope.root_id},
                        relative_paths=set(scope.relative_paths),
                        v2_scan_shadow=bool(selected.adapter_id), progress=progress, budget=budget,
                         on_registered=on_registered)


def register_groups(catalog: Any, root_id: str, relative_paths: set[str], *,
                    budget=None) -> ScanReport:
    """Directed registration of explicit source groups (FF-1 B2).

    The exact storage action the ``catalog register`` CLI subcommand performs,
    extracted as a library function so in-process callers (the ensure
    self-heal) repair a declaring group through the SAME lock and scanner
    choreography instead of a parallel write path.  Takes the catalog
    operation lock itself: callers must NOT hold the ensure/journal locks
    while calling (ADR-008 lock ordering — end the current lock segment,
    register, then re-enter).
    """

    scope = SourceRegistrationScope(root_id, frozenset(relative_paths))
    top_dirs = {p.replace("\\", "/").split("/", 1)[0] for p in relative_paths if p}
    scope_key = f"register:{root_id}:{next(iter(top_dirs))}" if len(top_dirs) == 1 else None
    with CatalogOperationLock(
        catalog.config.catalog_dir,
        operation="source_registration",
        scope_key=scope_key,
        wait_timeout_seconds=local_lock_wait_seconds(budget),
    ):
        return register_catalog_sources(catalog.config, catalog.store, scope, budget=budget)
