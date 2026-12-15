"""Public summary execution and read-only usage for scheduled reading."""

from __future__ import annotations

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Any

from company_wiki.file_mutex import FileMutexLockedError
from company_wiki.runtime_config import Config, LLMConfig

from .migrations import AutomationMigrationError
from .models import canonical_json_hash
from .narrative_batch import run_batch
from .narrative_batch_request import NarrativeBatchRequest, _money
from .narrative_http_model import model_options_from_config
from .narrative_run_store import NarrativeRunError, NarrativeRunStore


__all__ = ["ConfiguredReadingSummaries"]

_FALLBACK_MIN_REMAINING_SECONDS = 45.0
_FALLBACK_ELIGIBLE_ERRORS = frozenset({
    "MODEL_RATE_LIMIT",
    "MODEL_TIMEOUT",
    "MODEL_HTTP_SERVER_ERROR",
    "MODEL_HTTP_CLIENT_ERROR",
    "MODEL_OUTPUT_TRUNCATED",
    "MODEL_TRANSPORT_FAILED",
    "MODEL_HTTP_TRANSPORT",
    "MODEL_CREDENTIALS_INVALID",
    "MODEL_RESPONSE_INVALID",
})
_FALLBACK_DISQUALIFYING_ERRORS = frozenset({
    "MODEL_REQUEST_TOO_LARGE",
    "PARSER_INCOMPLETE",
    "SUMMARY_INVALID",
})


class _ResumeLedgerUnavailable(ValueError):
    error_code = "reading_summary_ledger_unavailable"


class _DailySummaryBudgetExceeded(ValueError):
    error_code = "daily_summary_budget_exceeded"
    defer_items = True


def _format_micro_usd(micro_usd: int) -> str:
    return format(Decimal(micro_usd) / 1_000_000, "f")


def _load_batch_config(args: argparse.Namespace) -> dict[str, Any]:
    batch_config = json.loads(
        args.summary_batch_config.resolve(strict=True).read_text(encoding="utf-8")
    )
    if not isinstance(batch_config, dict):
        raise ValueError("summary batch config must be a JSON object")
    return batch_config


def _daily_max_micro_usd(batch_config: dict[str, Any]) -> int | None:
    raw_daily = batch_config.get("daily_max_cost_usd")
    if raw_daily is None:
        return None
    return _money(raw_daily)


def _pricing_for_provider(
    batch_config: dict[str, Any], provider: str,
) -> dict[str, Any] | None:
    by_provider = batch_config.get("pricing_by_provider")
    if by_provider is not None:
        if not isinstance(by_provider, dict):
            raise ValueError("pricing_by_provider must be a JSON object")
        if provider in by_provider and by_provider[provider] is not None:
            provider_pricing = by_provider[provider]
            if not isinstance(provider_pricing, dict):
                raise ValueError(f"pricing_by_provider[{provider!r}] must be a JSON object")
            return provider_pricing
    fallback_pricing = batch_config.get("pricing")
    if fallback_pricing is None:
        return None
    if not isinstance(fallback_pricing, dict):
        raise ValueError("pricing must be a JSON object")
    return fallback_pricing


def _resolve_candidate_providers(
    args: argparse.Namespace, batch_config: dict[str, Any],
) -> list[tuple[LLMConfig, dict[str, Any]]]:
    chain = Config.load_llm_chain(args.llm_config, llm_provider=args.llm_provider)
    priced: list[tuple[LLMConfig, dict[str, Any]]] = []
    for llm in chain:
        pricing = _pricing_for_provider(batch_config, llm.provider)
        if pricing is not None:
            priced.append((llm, pricing))
    if not priced:
        raise ValueError("explicit versioned pricing is required")
    if len(priced) > 1:
        with_key = [
            (llm, pricing)
            for llm, pricing in priced
            if isinstance(llm.api_key, str) and llm.api_key.strip()
        ]
        if with_key:
            return with_key
        return [priced[0]]
    return priced


def _is_fallback_eligible_entry(entry: dict[str, Any]) -> bool:
    if entry.get("artifact_ref") is not None:
        return False
    errors = {str(code) for code in (entry.get("errors") or []) if code}
    if not errors:
        return False
    if errors & _FALLBACK_DISQUALIFYING_ERRORS:
        return False
    return bool(errors & _FALLBACK_ELIGIBLE_ERRORS)


def _failed_fallback_sources(
    receipt: dict[str, Any], sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_document: dict[str, dict[str, Any]] = {}
    for entry in receipt.get("documents") or []:
        if isinstance(entry, dict) and isinstance(entry.get("document_id"), str):
            by_document[entry["document_id"]] = entry
    by_item: dict[str, dict[str, Any]] = {}
    for entry in receipt.get("items") or []:
        if isinstance(entry, dict) and isinstance(entry.get("item_key"), str):
            by_item[entry["item_key"]] = entry
    failed: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        document_id = source.get("document_id")
        if not isinstance(document_id, str):
            continue
        entry = by_document.get(document_id) or by_item.get(document_id)
        if entry is not None and _is_fallback_eligible_entry(entry):
            failed.append(source)
    return failed


def _receipt_estimated_micro_usd(receipt: dict[str, Any]) -> int:
    budget = receipt.get("budget")
    if not isinstance(budget, dict):
        return 0
    value = budget.get("estimated_micro_usd")
    return value if type(value) is int and value >= 0 else 0


def _merge_fallback_receipt(
    base_receipt: dict[str, Any], fb_receipt: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(base_receipt)
    fb_docs: dict[str, dict[str, Any]] = {}
    for entry in fb_receipt.get("documents") or []:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("document_id"), str)
            and entry.get("artifact_ref") is not None
        ):
            fb_docs[entry["document_id"]] = entry
    fb_items: dict[str, dict[str, Any]] = {}
    for entry in fb_receipt.get("items") or []:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("item_key"), str)
            and entry.get("artifact_ref") is not None
        ):
            fb_items[entry["item_key"]] = entry

    if isinstance(base_receipt.get("documents"), list):
        merged_docs: list[Any] = []
        for entry in base_receipt["documents"]:
            if (
                isinstance(entry, dict)
                and entry.get("artifact_ref") is None
                and isinstance(entry.get("document_id"), str)
            ):
                doc_id = entry["document_id"]
                replacement = fb_docs.get(doc_id) or fb_items.get(doc_id)
                merged_docs.append(replacement if replacement is not None else entry)
            else:
                merged_docs.append(entry)
        merged["documents"] = merged_docs

    if isinstance(base_receipt.get("items"), list):
        merged_items: list[Any] = []
        for entry in base_receipt["items"]:
            if (
                isinstance(entry, dict)
                and entry.get("artifact_ref") is None
                and isinstance(entry.get("item_key"), str)
            ):
                item_key = entry["item_key"]
                replacement = fb_items.get(item_key) or fb_docs.get(item_key)
                merged_items.append(replacement if replacement is not None else entry)
            else:
                merged_items.append(entry)
        merged["items"] = merged_items

    entries = (
        merged["documents"]
        if isinstance(merged.get("documents"), list)
        else merged.get("items")
        if isinstance(merged.get("items"), list)
        else []
    )
    if entries:
        all_completed = all(
            isinstance(entry, dict)
            and (entry.get("status") == "completed" or entry.get("artifact_ref") is not None)
            for entry in entries
        )
        any_succeeded = any(
            isinstance(entry, dict) and entry.get("artifact_ref") is not None
            for entry in entries
        )
        if all_completed:
            merged["status"] = "completed"
        elif any_succeeded and merged.get("status") == "failed":
            merged["status"] = "partial"

    base_budget = base_receipt.get("budget")
    fb_budget = fb_receipt.get("budget")
    if isinstance(base_budget, dict) and isinstance(fb_budget, dict):
        merged_budget = dict(base_budget)
        for key in (
            "tokens",
            "estimated_micro_usd",
            "unknown_reservations",
            "unsettled_reservations",
        ):
            base_val = base_budget.get(key)
            fb_val = fb_budget.get(key)
            if type(base_val) is int and type(fb_val) is int:
                merged_budget[key] = base_val + fb_val
        merged["budget"] = merged_budget
    return merged


def _native_run_identity(database: Path, run_id: str) -> dict | None:
    """Observe identity fields that neither a new run nor a copied file can inherit."""
    try:
        before = database.stat()
        run = NarrativeRunStore.read_existing_run(database, run_id)
        after = database.stat()
    except (NarrativeRunError, AutomationMigrationError, OSError, ValueError, sqlite3.Error):
        return None
    file_identity = (before.st_dev, before.st_ino)
    if not before.st_ino or file_identity != (after.st_dev, after.st_ino):
        return None
    if run is None or not isinstance(run.binding_json, str):
        return None
    return {
        "file": list(file_identity),
        "run_id": run.run_id,
        "input_sha256": run.input_hash,
        "scope_sha256": run.scope_sha256,
        "binding_sha256": hashlib.sha256(run.binding_json.encode("utf-8")).hexdigest(),
        "created_at": run.created_at,
    }


def _build_summary_request(
    args: argparse.Namespace,
    max_seconds: int | float,
    run_id: str,
    sources: list[dict[str, Any]],
    *,
    batch_config: dict[str, Any] | None = None,
    llm: LLMConfig | None = None,
    pricing: dict[str, Any] | None = None,
    max_cost_usd: str | int | float | None = None,
) -> dict[str, Any]:
    """Compose the existing configured batch entry for the summary tier.

    The model settings come from ``--llm-config`` through the project's own
    loader; the batch engine settings (profile, caps, pricing) come from the
    CWP-owned ``--summary-batch-config`` sidecar.  The caller never carries
    model names, prompt text or engine internals across the boundary.  The
    same ``run_id`` resumes the same AUTO batch, so a retried request reads
    its original ledger instead of paying twice.
    """
    if batch_config is None:
        batch_config = _load_batch_config(args)
    if llm is None:
        llm = Config.load(
            args.llm_config,
            llm_provider=args.llm_provider,
            validation_scope="llm",
        ).llm
    if pricing is None:
        pricing = _pricing_for_provider(batch_config, llm.provider)
        if pricing is None:
            raise ValueError("explicit versioned pricing is required")
    options = model_options_from_config(llm)
    if args.allow_local_model_http:
        options["allow_local_http"] = True
    model_limits = {
        key: value for key, value in (batch_config.get("model") or {}).items()
        if key in {"timeout_seconds", "max_request_bytes", "max_response_bytes"}
    }

    request: dict[str, Any] = {
        "schema_version": "narrative-batch-request/1",
        "run_id": run_id,
        "sources": sources,
        "profile": batch_config.get("profile", "P2"),
        "max_seconds": min(batch_config.get("max_seconds", 600), max_seconds),
        "max_tokens": batch_config.get("max_tokens", 200_000),
        "max_cost_usd": (
            batch_config.get("max_cost_usd", "2")
            if max_cost_usd is None
            else max_cost_usd
        ),
        "model": {**model_limits, **options},
        "pricing": pricing,
    }
    for optional_key in (
        "selector_version",
        "reading_model_projection",
        "max_final_bytes",
        "max_persistent_bytes",
        "max_scratch_bytes",
    ):
        if optional_key in batch_config and batch_config[optional_key] is not None:
            request[optional_key] = batch_config[optional_key]
    return request


class ConfiguredReadingSummaries:
    """AUTO owns admission, retained attempts and cost reconciliation."""

    def run(self, args, config_path, max_seconds, automation_db, *, run_id, sources,
                                saved_execution, on_admitted, resume_existing=False):
        if saved_execution is not None or resume_existing:
            if saved_execution is None:
                raise _ResumeLedgerUnavailable("reading_summary_ledger_unavailable")
            raw = saved_execution["request"]
            work_dir = Path(saved_execution["work_dir"])
            batch = NarrativeBatchRequest.from_dict(raw)
            execution = {"request": batch.to_dict(), "work_dir": str(work_dir)}

            def capture_resume_admission():
                identity = _native_run_identity(automation_db, run_id)
                on_admitted({
                    **execution, "native_run": identity, "execution_sha256": canonical_json_hash(execution),
                })

            def require_original():
                if batch.run_id != run_id or not self.matches_existing(automation_db, run_id, saved_execution):
                    raise _ResumeLedgerUnavailable("reading_summary_ledger_unavailable")

            if not resume_existing:
                automation_db.parent.mkdir(parents=True, exist_ok=True)
            try:
                return run_batch(
                    batch, project_root=config_path.parents[1], catalog_config_path=config_path,
                    db_path=automation_db, work_dir=work_dir, on_admitted=capture_resume_admission,
                    require_existing_run=require_original if resume_existing else None,
                )
            except (FileNotFoundError, FileMutexLockedError) as exc:
                if not resume_existing:
                    raise
                raise _ResumeLedgerUnavailable("reading_summary_ledger_unavailable") from exc

        started = time.monotonic()
        batch_config = _load_batch_config(args)
        batch_max_micro_usd = _money(batch_config.get("max_cost_usd", "2"))
        daily_max_micro_usd = _daily_max_micro_usd(batch_config)
        effective_max_micro_usd = batch_max_micro_usd
        if daily_max_micro_usd is not None:
            spent_today = NarrativeRunStore.read_daily_charged_micro_usd(automation_db)
            remaining_daily = daily_max_micro_usd - spent_today
            if remaining_daily <= 0:
                raise _DailySummaryBudgetExceeded("daily_summary_budget_exceeded")
            effective_max_micro_usd = min(batch_max_micro_usd, remaining_daily)

        candidates = _resolve_candidate_providers(args, batch_config)
        primary_llm, primary_pricing = candidates[0]
        raw = _build_summary_request(
            args,
            max_seconds,
            run_id,
            sources,
            batch_config=batch_config,
            llm=primary_llm,
            pricing=primary_pricing,
            max_cost_usd=_format_micro_usd(effective_max_micro_usd),
        )
        work_dir = (args.work_dir or automation_db.parent / "reading-run-work").resolve()
        batch = NarrativeBatchRequest.from_dict(raw)
        execution = {"request": batch.to_dict(), "work_dir": str(work_dir)}

        def capture_admission():
            identity = _native_run_identity(automation_db, run_id)
            on_admitted({
                **execution, "native_run": identity, "execution_sha256": canonical_json_hash(execution),
            })

        automation_db.parent.mkdir(parents=True, exist_ok=True)
        receipt = run_batch(
            batch, project_root=config_path.parents[1], catalog_config_path=config_path,
            db_path=automation_db, work_dir=work_dir, on_admitted=capture_admission,
            require_existing_run=None,
        )
        if len(candidates) <= 1 or not isinstance(receipt, dict):
            return receipt

        total_max_seconds = batch.max_seconds
        spent_in_call = _receipt_estimated_micro_usd(receipt)
        failed_sources = _failed_fallback_sources(receipt, sources)
        for idx, (fb_llm, fb_pricing) in enumerate(candidates[1:], start=1):
            if not failed_sources:
                break
            remaining_seconds = total_max_seconds - (time.monotonic() - started)
            if remaining_seconds < _FALLBACK_MIN_REMAINING_SECONDS:
                break
            remaining_batch_micro_usd = effective_max_micro_usd - spent_in_call
            if remaining_batch_micro_usd <= 0:
                break
            fb_max_micro_usd = remaining_batch_micro_usd
            if daily_max_micro_usd is not None:
                spent_today = NarrativeRunStore.read_daily_charged_micro_usd(automation_db)
                remaining_daily = daily_max_micro_usd - spent_today
                if remaining_daily <= 0:
                    break
                fb_max_micro_usd = min(fb_max_micro_usd, remaining_daily)
            fb_run_id = f"{run_id}-fb{idx}-{fb_llm.provider}"
            fb_raw = _build_summary_request(
                args,
                remaining_seconds,
                fb_run_id,
                failed_sources,
                batch_config=batch_config,
                llm=fb_llm,
                pricing=fb_pricing,
                max_cost_usd=_format_micro_usd(fb_max_micro_usd),
            )
            fb_batch = NarrativeBatchRequest.from_dict(fb_raw)
            fb_work_dir = (
                work_dir.parent / f"{work_dir.name or 'work'}-fb{idx}-{fb_llm.provider}"
            ).resolve()
            fb_receipt = run_batch(
                fb_batch, project_root=config_path.parents[1], catalog_config_path=config_path,
                db_path=automation_db, work_dir=fb_work_dir, on_admitted=None,
                require_existing_run=None,
            )
            if not isinstance(fb_receipt, dict):
                break
            spent_in_call += _receipt_estimated_micro_usd(fb_receipt)
            receipt = _merge_fallback_receipt(receipt, fb_receipt)
            failed_sources = _failed_fallback_sources(fb_receipt, failed_sources)
        return receipt

    def matches_existing(self, database: Path, run_id: str, execution: object) -> bool:
        if not isinstance(execution, dict):
            return False
        identity = execution.get("native_run")
        request = execution.get("request")
        work_dir = execution.get("work_dir")
        if (not isinstance(identity, dict) or not isinstance(request, dict)
                or request.get("run_id") != run_id or not isinstance(work_dir, str)):
            return False
        try:
            execution_sha256 = canonical_json_hash({"request": request, "work_dir": work_dir})
        except (TypeError, ValueError):
            return False
        return (execution.get("execution_sha256") == execution_sha256
                and identity == _native_run_identity(database, run_id))

    def exists(self, database: Path, run_id: str) -> bool:
        return database.exists() and NarrativeRunStore.read_existing_run(database, run_id) is not None

    def usage(self, automation_db: Path, run_id: str) -> dict | None:
        if not automation_db.exists():
            return None
        try:
            store = NarrativeRunStore(automation_db)
            if store.get_run(run_id) is None:
                return None
            run_ids = (run_id, *store.fallback_run_ids(run_id))
            budgets = [store.budget_snapshot(rid) for rid in run_ids]
            reservations = [
                record
                for rid in run_ids
                for record in store.reservations_for_run(rid)
            ]
        except (NarrativeRunError, AutomationMigrationError, OSError, ValueError, sqlite3.Error):
            return None
        charged_tokens = sum(budget.charged_tokens for budget in budgets)
        charged_micro_usd = sum(budget.charged_micro_usd for budget in budgets)
        unknown_reservations = sum(budget.unknown_reservations for budget in budgets)
        unsettled_reservations = sum(budget.unsettled_reservations for budget in budgets)
        return {
            "model_requests": sum(record.usage_status == "known" and bool(
                record.input_tokens or record.output_tokens or record.response_sha256
            ) for record in reservations),
            "model_attempts": len(reservations),
            "tokens": charged_tokens,
            "estimated_micro_usd": charged_micro_usd,
            "cost_usd": format(Decimal(charged_micro_usd).scaleb(-6), "f"),
            "cost_state": "unknown" if unknown_reservations or unsettled_reservations else "settled",
            "unknown_reservations": unknown_reservations,
            "unsettled_reservations": unsettled_reservations,
        }
