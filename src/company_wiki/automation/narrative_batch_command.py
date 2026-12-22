"""Explicit finite narrative batches; stdout contains only a JSON receipt."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sys
from typing import Sequence

from company_wiki import runtime_feedback
from company_wiki.cli_streams import operation_diagnostics
from company_wiki.document_model import NarrativeLanguageError
from company_wiki.source_contract import SourceReadError

from .models import canonical_json
from .narrative_batch_request import BatchResumeError, NarrativeBatchRequest
from .summary_pipeline import run_summary_batch
from .summary_store import SummaryBudgetExceededError, SummaryLedger

_logger = logging.getLogger(__name__)


def _failure_receipt(
    request: NarrativeBatchRequest, db_path: Path, status: str, error: str
) -> dict:
    budget: dict[str, int | None] = {
        "tokens": 0,
        "estimated_micro_usd": 0,
        "unknown_reservations": 0,
        "unsettled_reservations": 0,
    }
    snap = SummaryLedger.read_run_snapshot(db_path, request.run_id)
    if snap is not None:
        budget = snap.to_receipt_budget()
    projected = request.schema_version == "narrative-batch-request/2"
    return {
        "schema_version": "narrative-batch-result/2" if projected else "narrative-batch-result/1",
        "run_id": request.run_id,
        "status": status,
        "error": error,
        **(
            {
                "items": [
                    {
                        "item_key": item.item_key,
                        "kind": item.kind,
                        "status": status,
                        "artifact_ref": None,
                        "errors": [error],
                    }
                    for item in request.work_items
                ]
            }
            if projected
            else {
                "documents": [
                    {
                        "document_id": ref.document_id,
                        "status": status,
                        "artifact_ref": None,
                        "errors": [error],
                    }
                    for ref in request.sources
                ]
            }
        ),
        "budget": budget,
    }


def execute(
    argv: Sequence[str] | None = None, *, loaded_model_options: dict | None = None
) -> int:
    parser = runtime_feedback.ArgumentParser(
        description="Process explicit source references without translation"
    )
    for argument in ("project-root", "catalog-config", "automation-db", "work-dir", "request"):
        parser.add_argument("--" + argument, required=True, type=Path)
    args = parser.parse_args(argv)
    runtime_feedback.checkpoint("load-request", input_path=args.request)
    try:
        content = args.request.read_bytes()
        raw = json.loads(content.decode("utf-8", errors="strict"))
        if loaded_model_options is not None and isinstance(raw, dict):
            limits = raw.get("model", {})
            limits = {
                field: limits[field]
                for field in ("timeout_seconds", "max_request_bytes", "max_response_bytes")
                if isinstance(limits, dict) and field in limits
            }
            raw["model"] = {**limits, **loaded_model_options}
        request = NarrativeBatchRequest.from_dict(raw)
    except (OSError, TypeError, ValueError) as exc:
        runtime_feedback.record(
            "narrative-batch",
            "failed",
            reason="NARRATIVE_BATCH_INVALID_REQUEST",
            error=exc,
            include_error_messages=False,
        )
        sys.stdout.write(
            canonical_json(
                {
                    "schema_version": "narrative-batch-result/1",
                    "status": "failed",
                    "error": "NARRATIVE_BATCH_INVALID_REQUEST",
                }
            )
            + "\n"
        )
        sys.stdout.flush()
        return 1

    runtime_feedback.checkpoint("run-batch", input_path=args.catalog_config, related_run_id=request.run_id)
    error: Exception | None = None
    with operation_diagnostics():
        try:
            receipt = run_summary_batch(
                request,
                project_root=args.project_root,
                catalog_config_path=args.catalog_config,
                db_path=args.automation_db,
                work_dir=args.work_dir,
            )
            exit_code = 0 if receipt["status"] == "completed" else 2
        except NarrativeLanguageError as exc:
            error = exc
            receipt = _failure_receipt(request, args.automation_db, "failed", exc.code)
            exit_code = 2
        except SourceReadError as exc:
            error = exc
            receipt = _failure_receipt(request, args.automation_db, "failed", exc.reason)
            exit_code = 2
        except (BatchResumeError, SummaryBudgetExceededError) as exc:
            error = exc
            receipt = _failure_receipt(request, args.automation_db, "failed", exc.code)
            exit_code = 2
        except Exception as exc:  # noqa: BLE001
            _logger.warning("narrative batch command failed", exc_info=True)
            error = exc
            receipt = _failure_receipt(
                request, args.automation_db, "failed", "NARRATIVE_BATCH_" + type(exc).__name__
            )
            exit_code = 1

    runtime_feedback.document_results("narrative-batch", receipt, error=error)
    sys.stdout.write(canonical_json(receipt) + "\n")
    sys.stdout.flush()
    return exit_code


__all__ = ["execute", "main"]

main = runtime_feedback.command("narrative-batch")(execute)
