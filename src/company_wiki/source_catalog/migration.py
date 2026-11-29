"""Plan and report resumable source-catalog metadata migration batches."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from company_wiki.catalog_storage import (
    JOURNAL_TABLE as JOURNAL_TABLE,
    ROLLBACK_JOURNAL_TABLE as ROLLBACK_JOURNAL_TABLE,
    CatalogMigrationBatch,
    copy_catalog_migration,
    edit_catalog_migration,
    read_catalog_migration,
)


@dataclass
class MigrationConfig:
    code_hash: str
    plan_hash: str
    batch_size: int = 500


@dataclass
class MigrationResult:
    processed: int = 0
    created_assertions: int = 0
    skipped: int = 0
    errors: int = 0
    resumed_from: str | None = None
    journal: list[dict] = field(default_factory=list)

    def add_skipped_fk(self, count: int) -> None:
        self.skipped += count


def _report_batch(
    state: CatalogMigrationBatch, *, config: MigrationConfig, last_key: str | None,
) -> MigrationResult:
    if state.previous_binding is not None and state.previous_binding != (config.code_hash, config.plan_hash):
        raise ValueError("journal belongs to different code/plan hash — refusing resume")
    result = MigrationResult(processed=len(state.sources), resumed_from=last_key or None)
    if state.sources:
        digest = hashlib.sha256()
        for source in state.sources:
            digest.update(json.dumps(asdict(source), sort_keys=True, default=str).encode("utf-8"))
        source_digest = digest.hexdigest()
        boundary = state.sources[-1].source_id
        result.journal = [{
            "batch_id": f"batch-{boundary}",
            "last_key": boundary,
            "input_hash": source_digest,
            "output_hash": source_digest,
            "created": 0,
        }]
    return result


def migration_start(
    catalog: Path,
    *,
    config: MigrationConfig,
    mode: str = "dry-run",
    last_key: str | None = None,
    batch_size: int | None = None,
    cancel: bool = False,
    validate_on_copy: bool = False,
    copy_path: Path | None = None,
) -> MigrationResult:
    """Run a bounded, resumable pass on an existing catalog.

    Dry-run and verify read a committed SQLite snapshot. Apply and shadow-write
    publish a journaled batch in the specified catalog. Set validate_on_copy to
    use a private snapshot of its committed state, optionally at a new copy_path.
    """
    if mode not in {"dry-run", "shadow-write", "apply", "verify"}:
        raise ValueError(f"unknown mode {mode!r}")
    if cancel:
        return MigrationResult()
    if validate_on_copy:
        with copy_catalog_migration(catalog, copy_path=copy_path) as target:
            return migration_start(
                target, config=config, mode=mode, last_key=last_key, batch_size=batch_size,
            )

    limit = batch_size or config.batch_size
    if mode in {"dry-run", "verify"}:
        state = read_catalog_migration(catalog, last_key=last_key, limit=limit)
        return _report_batch(state, config=config, last_key=last_key)

    with edit_catalog_migration(catalog) as transaction:
        state = transaction.scan(last_key=last_key, limit=limit)
        result = _report_batch(state, config=config, last_key=last_key)
        if result.journal:
            receipt = result.journal[0]
            result.created_assertions, skipped = transaction.append_shadow_batch(
                state, batch_id=receipt["batch_id"], code_hash=config.code_hash,
                plan_hash=config.plan_hash, source_digest=receipt["input_hash"],
            )
            result.add_skipped_fk(skipped)
            receipt["created"] = result.created_assertions
        return result


def rollback_batch(catalog: Path, *, config: MigrationConfig, batch_id: str) -> dict:
    """Revert a known batch to shadow visibility and keep its rollback record."""
    with edit_catalog_migration(catalog) as transaction:
        return transaction.rollback(batch_id=batch_id, code_hash=config.code_hash, plan_hash=config.plan_hash)
