"""Reconcile pending historical retirement intent against current catalog metadata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from company_wiki import runtime_feedback
from company_wiki.atomic_file import atomic_output
from company_wiki.catalog_storage import RetirementHistory, read_catalog_retirement_history

from .lock import CatalogOperationLock
from .models import CatalogConfig
from .store import CatalogStore

GOVERNANCE_ACTOR = "reconcile-retire-20260806"
_RECONCILIATION_REASON = "phase-15.6 audit reconciliation (reconcile-retire)"


@dataclass(frozen=True)
class RetireReconcileReport:
    dry_run: bool
    already_retired: int = 0
    retire_candidates: int = 0
    stub_physically_deleted: int = 0
    mismatch_remaining: int = 0
    receipt_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = dict(self.__dict__)
        if self.receipt_path is None:
            result.pop("receipt_path", None)
        return result


class ReconcileRetireStateService:
    """Preview or repair registered retirement status while preserving source bytes."""

    def __init__(self, config: CatalogConfig):
        self.config = config

    def reconcile(self, *, apply: bool = False) -> RetireReconcileReport:
        if not apply:
            history = read_catalog_retirement_history(self.config.database_path)
            return RetireReconcileReport(
                dry_run=True,
                already_retired=history.already_retired,
                retire_candidates=len(history.pending),
                mismatch_remaining=len(history.pending) + history.unordered_history,
            )

        if not self.config.database_path.exists():
            return RetireReconcileReport(dry_run=False)
        with CatalogOperationLock(
            self.config.catalog_dir, operation="reconcile_retire_state",
        ):
            history = CatalogStore(self.config.database_path).reconcile_retirement_history(
                reason=_RECONCILIATION_REASON, created_by=GOVERNANCE_ACTOR,
            )
        receipt_path = None
        try:
            receipt_path = str(self._write_receipt(history).resolve())
        except OSError as error:
            runtime_feedback.record(
                "source-catalog", "unavailable", reason="reconcile_retire_receipt_write_failed",
                item="reconcile-retire-receipt", error=error, include_error_messages=False,
                explains_invocation=False, publish_issue=False,
            )
        return RetireReconcileReport(
            dry_run=False,
            already_retired=history.already_retired,
            retire_candidates=len(history.pending),
            mismatch_remaining=history.unordered_history,
            receipt_path=receipt_path,
        )

    def _write_receipt(self, history: RetirementHistory) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        receipt = (
            self.config.catalog_dir / "artifacts" / "gates"
            / f"reconcile-retire-{stamp}-{uuid4().hex[:8]}.jsonl"
        )
        receipt.parent.mkdir(parents=True, exist_ok=True)
        summary = {
            "actor": GOVERNANCE_ACTOR,
            "retired": len(history.pending),
            "stubs_deleted": 0,
            "affected": len(history.pending),
        }
        with atomic_output(receipt, mode="w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(summary, ensure_ascii=False) + "\n")
            for item in history.pending:
                row = {"document_id": item.document_id, "retire_audit_id": item.retire_audit_id}
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        return receipt


__all__ = [
    "GOVERNANCE_ACTOR",
    "ReconcileRetireStateService",
    "RetireReconcileReport",
]
