"""Local sqlite store owner for the finite narrative coordinator.

Only this adapter constructs ``AutomationStore`` / ``NarrativeRunStore``.
The coordinator itself depends on the published store Protocols so an
in-memory owner can drive the same execution and recovery paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .narrative_batch_ports import BatchStoreHandles
from .narrative_run_store import NarrativeRunStore
from .store import AutomationStore

__all__ = ["LocalBatchStorePorts"]


@dataclass(frozen=True, slots=True)
class LocalBatchStorePorts:
    """Bind the store Protocols to one local automation database path."""

    db_path: Path

    def read_existing_run(self, run_id: str):
        if not self.db_path.is_file():
            return None
        return NarrativeRunStore.read_existing_run(self.db_path, run_id)

    def open_existing(self) -> BatchStoreHandles | None:
        if not self.db_path.exists():
            return None
        return BatchStoreHandles(
            store=AutomationStore(self.db_path),
            runs=NarrativeRunStore(self.db_path),
        )

    def open_new(self) -> BatchStoreHandles:
        return BatchStoreHandles(
            store=AutomationStore(self.db_path),
            runs=NarrativeRunStore(self.db_path),
        )
