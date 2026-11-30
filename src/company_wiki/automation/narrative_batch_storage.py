"""Storage budget baselines and historical recovery locators of a finite batch."""

from __future__ import annotations

import json
import os
import sqlite3

from company_wiki import runtime_feedback
from company_wiki.file_usage import database_file_sizes

from .migrations import AutomationMigrationError
from .models import canonical_json
from .narrative_batch_ports import BatchCatalogStorage
from .narrative_batch_request import BatchResumeError
from .narrative_generation import generation_sha256
from .narrative_paid_reuse import GenerationOwner
from .narrative_run_reader import NarrativeRunReader
from .narrative_run_store import NarrativeRunError, StorageBudgetExceeded
from .narrative_storage_budget import BatchStorageBudget, LegacyStorageFootprint

__all__ = ["build_batch_storage_budget", "check_generation_owner", "generation_owner_finished", "generation_pointer", "write_generation_owner"]



def build_batch_storage_budget(request, storage: BatchCatalogStorage, db_path, work_dir, input_hash, *, read_only=False):
    def shared_database_sizes() -> tuple[int, ...]:
        return database_file_sizes(db_path) + storage.narrative_database_sizes()

    baseline_path = work_dir / "storage-baseline.json"
    baseline = None
    owned_accounting = None
    if read_only and not baseline_path.is_file():
        raise BatchResumeError("BATCH_WORK_BASELINE_MISSING")
    if baseline_path.exists():
        saved = json.loads(baseline_path.read_text(encoding="utf-8"))
        if saved.get("input_hash") != input_hash:
            raise ValueError("BATCH_WORK_DIRECTORY_CONFLICT")
        baseline = tuple(saved["sizes"])
        if saved.get("schema_version") == "narrative-storage-baseline/2":
            owned_accounting = (db_path, request.run_id)
    elif not read_only:
        owned_accounting = (db_path, request.run_id)
    if owned_accounting is not None:
        # Shared SQLite pages/WAL and the shared CAS tree have no meaningful
        # per-run physical delta. CAS writes are attributed by their owner in
        # the existing AUTO ledger; only this run's private work tree is sampled.
        guard = BatchStorageBudget(files=(), persistent_dirs=(work_dir,), scratch_dirs=(),
            max_persistent_bytes=request.max_persistent_bytes,
            max_scratch_bytes=request.max_scratch_bytes, baseline=baseline,
            owned_accounting=owned_accounting, database_sizes=shared_database_sizes)
        if baseline is None:
            baseline_bytes = canonical_json({
                "schema_version": "narrative-storage-baseline/2", "input_hash": input_hash,
                "sizes": list(guard.baseline),
            }).encode("utf-8")
            if len(baseline_bytes) > request.max_persistent_bytes:
                raise StorageBudgetExceeded("PERSISTENT_BYTES_EXCEEDED")
            baseline_path.write_bytes(baseline_bytes)
        return guard
    # Some pre-ledger baselines have a ninth slot for AUTO recovery locators.
    control_dir = (storage.legacy_narrative_generation_directory()
                   if len(baseline or ()) == LegacyStorageFootprint.WORK_INDEX + 2 else None)
    legacy_footprint = LegacyStorageFootprint(
        shared_database_sizes, storage.narrative_object_bytes, work_dir, control_dir,
    )
    guard = BatchStorageBudget(files=(), persistent_dirs=(work_dir,),
        scratch_dirs=(), max_persistent_bytes=request.max_persistent_bytes,
        max_scratch_bytes=request.max_scratch_bytes, baseline=baseline, legacy_footprint=legacy_footprint)
    if db_path.is_file():
        guard.adopt_owned_accounting(db_path, request.run_id, work_dir, create_floor=False)
    return guard


def generation_pointer(storage: BatchCatalogStorage, manifest):
    return storage.legacy_narrative_generation_directory() / (generation_sha256(manifest) + ".json")



def generation_owner_finished(db_path, run_id, unconfirmed_item_key=None):
    if not db_path.is_file():
        return False
    with NarrativeRunReader.open(db_path) as reader:
        return reader.generation_execution_finished(run_id, unconfirmed_item_key=unconfirmed_item_key)


def check_generation_owner(pointer, db_path, run_id, *, unconfirmed_item_key):
    if not pointer.exists():
        return
    try:
        owner = GenerationOwner.from_pointer(pointer)
        if owner.database.resolve() == db_path.resolve() and owner.run_id == run_id:
            return
        if generation_owner_finished(owner.database, owner.run_id, unconfirmed_item_key):
            pointer.unlink()
            return
        runtime_feedback.checkpoint("original-generation-owner-required", related_run_id=owner.run_id)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError,
            NarrativeRunError, AutomationMigrationError) as original_error:
        raise BatchResumeError("BATCH_GENERATION_RECOVERY_REQUIRED") from original_error
    raise BatchResumeError("BATCH_GENERATION_RECOVERY_REQUIRED")


def write_generation_owner(pointer, db_path, run_id, *, storage_guard=None):
    content = canonical_json({"schema_version": "narrative-generation-recovery/1",
                              "automation_db": str(db_path), "run_id": run_id})
    size = len(content.encode("utf-8"))
    if storage_guard is not None and size > storage_guard.max_scratch_bytes:
        raise StorageBudgetExceeded("SCRATCH_BYTES_EXCEEDED")
    def write(admit):
        created = not pointer.exists()
        if created:
            admit(pointer.name, size)
        temporary = pointer.with_suffix(".partial")
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, pointer)
            return pointer.name, size if created else 0
        finally:
            temporary.unlink(missing_ok=True)
    if storage_guard is not None and storage_guard.owned_accounting is not None:
        accounting = storage_guard.accounting_store()
        if accounting is None:
            raise ValueError("BATCH_STORAGE_ACCOUNTING_UNAVAILABLE")
        current = storage_guard.snapshot()
        store_id = "control:" + str(pointer.parent.resolve())
        accounting.account_storage_write(run_id=run_id, store_id=store_id,
            max_bytes=max(0, storage_guard.max_persistent_bytes - current.run_file_bytes), write=write)
    else:
        write(lambda _key, _size: None)
