"""Assemble pipeline status wire facts with the catalog owner's diagnostics."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from company_wiki.catalog_storage import PipelineInventoryUnavailable, read_pipeline_inventory

from .llm_failure_policy import effective_llm_summary_failure_scope
from .lock import operation_lock_status
from .models import NORMALIZER_VERSION

__all__ = ["read_pipeline_status"]

_NORMALIZER_NAME = "source_catalog_normalizer"
_LLM_SUMMARIZER_NAME = "source_catalog_llm_summary"


def _empty_pipeline_status(*, error: str | None = None) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "available": False,
        "error": error,
        "last_scan": None,
        "index": {
            "physical_locations": 0,
            "active_locations": 0,
            "missing_locations": 0,
            "quarantined_locations": 0,
            "unique_sources": 0,
            "documents": 0,
            "active_documents": 0,
            "incomplete_documents": 0,
            "quarantined_documents": 0,
            "upstream_rejected_documents": 0,
            "duplicate_copies": 0,
            "unlinked_active_locations": 0,
        },
        "markdown": {
            "eligible": 0,
            "pending": 0,
            "blocked": 0,
            "blocked_quarantined": 0,
            "blocked_incomplete": 0,
            "blocked_other": 0,
            "in_progress": 0,
            "completed": 0,
            "partial": 0,
            "unsupported": 0,
            "failed": 0,
        },
        "llm_summary": {
            "eligible": 0,
            "pending": 0,
            "in_progress": 0,
            "completed": 0,
            "partial": 0,
            "failed": 0,
            "retryable_failed": 0,
            "permanent": 0,
            "legacy_scope_mismatch": 0,
            "deferred": False,
            "global_deferred": False,
            "global_retry_after": None,
            "global_error": None,
            "next_document_retry_after": None,
            "last_failed_document_id": None,
            "last_permanent_document_id": None,
        },
        "health": {
            "scan": {
                "latest_running_scan": None,
                "stale_running_scan": False,
                "last_completed_scan": None,
                "recent_interrupted_count": 0,
                "interrupted_total": 0,
            },
            "locks": {
                "operation_lock": "absent",
                "operation_lock_pid": None,
                "operation_lock_operation": None,
                "operation_lock_identity_verification": "absent",
                "operation_lock_process_creation_time": None,
                "operation_lock_observed_process_creation_time": None,
            },
            "artifacts": {
                "artifact_rows": 0,
                "artifact_index_empty": True,
                "derived_detached_count": 0,
                "reconciliation_needed": False,
            },
        },
        "explanations": {"markdown_pending_reason": "database unavailable"},
        "current": {"stage": "unavailable", "active_documents": 0},
    }


def read_pipeline_status(database_path: Path) -> dict[str, Any]:
    """Read pipeline status without opening the writer or mutating the catalog."""
    if not isinstance(database_path, Path):
        raise TypeError("database_path must be pathlib.Path")
    status_now = time.time()
    try:
        inventory = read_pipeline_inventory(
            database_path, normalizer=(_NORMALIZER_NAME, NORMALIZER_VERSION),
            summary_generator=_LLM_SUMMARIZER_NAME, observed_at=status_now,
        )
        if inventory is None:
            return _empty_pipeline_status()
        classified_failures = [
            {
                **row,
                "effective_scope": effective_llm_summary_failure_scope(
                    str(row["failure_scope"]), str(row["error"])
                ),
            }
            for row in inventory.summary_failures
        ]
        active_failures = [
            row
            for row in classified_failures
            if float(row["retry_after"]) > status_now
        ]
        retryable_failures = [
            row
            for row in active_failures
            if row["effective_scope"] != "permanent_document"
        ]
        permanent_failures = [
            row
            for row in classified_failures
            if row["effective_scope"] == "permanent_document"
        ]
        latest_retryable = max(
            retryable_failures,
            key=lambda row: float(row["last_failed_at"]),
            default=None,
        )
        latest_permanent = max(
            permanent_failures,
            key=lambda row: float(row["last_failed_at"]),
            default=None,
        )
        llm_summary = {
            **inventory.summary_counts,
            "in_progress": 0,
            "failed": len(active_failures),
            "retryable_failed": len(retryable_failures),
            "permanent": len(permanent_failures),
            "legacy_scope_mismatch": sum(
                1
                for row in classified_failures
                if row["failure_scope"] != row["effective_scope"]
            ),
            "deferred": False,
            "next_document_retry_after": min(
                (float(row["retry_after"]) for row in retryable_failures),
                default=None,
            ),
            "last_failed_document_id": (
                latest_retryable["document_id"] if latest_retryable else None
            ),
            "last_permanent_document_id": (
                latest_permanent["document_id"] if latest_permanent else None
            ),
        }
        derived_count = inventory.derived_file_count
        artifact_rows = inventory.artifact_rows
        lock_health = operation_lock_status(database_path.parent)
        health = {
            "scan": inventory.scan_health,
            "locks": {
                "operation_lock": lock_health["state"],
                "operation_lock_pid": lock_health["pid"],
                "operation_lock_operation": lock_health["operation"],
                "operation_lock_identity_verification": lock_health[
                    "identity_verification"
                ],
                "operation_lock_process_creation_time": lock_health[
                    "process_creation_time"
                ],
                "operation_lock_observed_process_creation_time": lock_health[
                    "observed_process_creation_time"
                ],
            },
            "artifacts": {
                "artifact_rows": artifact_rows,
                "artifact_index_empty": artifact_rows == 0,
                "derived_detached_count": derived_count
                if artifact_rows == 0
                else 0,
                "reconciliation_needed": artifact_rows == 0 and derived_count > 0,
            },
        }
        if artifact_rows > 0:
            pending_reason = ""
        elif derived_count > 0:
            pending_reason = "DB artifact index empty; derived files detached and need reconciliation"
        else:
            pending_reason = "no normalized artifacts yet"
        explanations = {
            "markdown_pending_reason": pending_reason,
        }
        return {
            "schema_version": "1.0",
            "available": True,
            "error": None,
            "last_scan": inventory.last_scan,
            "index": inventory.index,
            "markdown": inventory.markdown,
            "llm_summary": llm_summary,
            "health": health,
            "explanations": explanations,
            "current": {"stage": "idle", "active_documents": 0},
        }
    except PipelineInventoryUnavailable as exc:
        return _empty_pipeline_status(error=str(exc))
    except (OSError, ValueError) as exc:
        return _empty_pipeline_status(error=f"{type(exc).__name__}: {str(exc)[:500]}")
