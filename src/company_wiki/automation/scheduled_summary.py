"""Public summary execution and read-only usage for scheduled reading."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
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

_logger = logging.getLogger(__name__)

_FALLBACK_MIN_REMAINING_SECONDS = 45.0
_PROVIDER_RATE_LIMIT_COOLDOWN_SECONDS = 3600
_PROVIDER_RATE_LIMIT_MIN_STREAK = 3
_FALLBACK_ELIGIBLE_ERRORS = frozenset({
    "MODEL_RATE_LIMIT",
    "MODEL_TIMEOUT",
    "MODEL_HTTP_SERVER_ERROR",
    "MODEL_HTTP_CLIENT_ERROR",
    "MODEL_OUTPUT_TRUNCATED",
    "MODEL_TRANSPORT_FAILED",
    "MODEL_HTTP_TRANSPORT",
    "MODEL_HTTP_INCOMPLETE",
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


def _run_work_dir(base_work_dir: Path, run_id: str) -> Path:
    return (
        base_work_dir / hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:16]
    ).resolve()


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


def _recently_rate_limited_models(
    automation_db: Path,
    *,
    window_seconds: int = _PROVIDER_RATE_LIMIT_COOLDOWN_SECONDS,
    min_streak: int = _PROVIDER_RATE_LIMIT_MIN_STREAK,
    now_utc: datetime | None = None,
) -> set[str]:
    """Return model_ids whose trailing reservation streak in the window is >= min_streak MODEL_RATE_LIMITs.

    Reads the existing ``automation.sqlite3`` strictly read-only so a freshly
    rate-limited primary provider is temporarily demoted behind healthy
    fallback tiers without creating a second state store.
    """
    if not automation_db.is_file() or window_seconds <= 0 or min_streak <= 0:
        return set()
    cutoff = (
        (now_utc or datetime.now(timezone.utc)) - timedelta(seconds=window_seconds)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        conn = sqlite3.connect(
            f"file:{automation_db.resolve().as_posix()}?mode=ro", uri=True
        )
        try:
            rows = conn.execute(
                """
                SELECT r.model_id, m.error_code, m.usage_status,
                       m.input_tokens, m.output_tokens
                FROM narrative_model_reservations m
                JOIN narrative_runs r ON r.run_id = m.run_id
                WHERE m.reserved_at >= ?
                ORDER BY m.reserved_at ASC, m.rowid ASC
                """,
                (cutoff,),
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return set()

    trailing_rl: dict[str, int] = {}
    for model_id, error_code, usage_status, in_tok, out_tok in rows:
        if not isinstance(model_id, str) or not model_id:
            continue
        if error_code == "MODEL_RATE_LIMIT":
            trailing_rl[model_id] = trailing_rl.get(model_id, 0) + 1
        elif (
            error_code is None
            and usage_status == "known"
            and ((in_tok or 0) > 0 or (out_tok or 0) > 0)
        ):
            trailing_rl[model_id] = 0
    return {mid for mid, streak in trailing_rl.items() if streak >= min_streak}


def _reorder_rate_limited_candidates(
    candidates: list[tuple[LLMConfig, dict[str, Any]]],
    automation_db: Path,
    *,
    now_utc: datetime | None = None,
) -> list[tuple[LLMConfig, dict[str, Any]]]:
    if len(candidates) <= 1:
        return candidates
    cooled = _recently_rate_limited_models(automation_db, now_utc=now_utc)
    if not cooled:
        return candidates
    healthy = [pair for pair in candidates if pair[0].model not in cooled]
    demoted = [pair for pair in candidates if pair[0].model in cooled]
    return healthy + demoted if healthy else candidates


def _resolve_candidate_providers(
    args: argparse.Namespace, batch_config: dict[str, Any],
) -> list[tuple[LLMConfig, dict[str, Any]]]:
    chain = Config.load_llm_chain(args.llm_config, llm_provider=args.llm_provider)
    priced: list[tuple[LLMConfig, dict[str, Any]]] = []
    for idx, llm in enumerate(chain):
        pricing = _pricing_for_provider(batch_config, llm.provider)
        if pricing is None:
            continue
        try:
            llm.generation_options("narrative")
            model_options_from_config(llm)
        except ValueError as exc:
            if idx == 0:
                raise
            _logger.warning(
                "skipping incompatible summary fallback provider=%s error_type=%s",
                llm.provider,
                type(exc).__name__,
            )
            continue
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


def _receipt_tokens(receipt: dict[str, Any]) -> int:
    budget = receipt.get("budget")
    if not isinstance(budget, dict):
        return 0
    value = budget.get("tokens")
    return value if type(value) is int and value >= 0 else 0


def _subrun_charged_totals(automation_db: Path, sub_run_id: str) -> tuple[int, int]:
    if not automation_db.exists():
        return 0, 0
    try:
        store = NarrativeRunStore(automation_db)
        if store.get_run(sub_run_id) is None:
            return 0, 0
        snapshot = store.budget_snapshot(sub_run_id)
        return snapshot.charged_micro_usd, snapshot.charged_tokens
    except (NarrativeRunError, AutomationMigrationError, OSError, ValueError, sqlite3.Error):
        return 0, 0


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
    max_tokens: int | None = None,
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
        "max_tokens": (
            batch_config.get("max_tokens", 200_000)
            if max_tokens is None
            else max_tokens
        ),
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
            started_resume = time.monotonic()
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
                receipt = run_batch(
                    batch, project_root=config_path.parents[1], catalog_config_path=config_path,
                    db_path=automation_db, work_dir=work_dir, on_admitted=capture_resume_admission,
                    require_existing_run=require_original if resume_existing else None,
                    wall_seconds=max_seconds,
                )
            except (FileNotFoundError, FileMutexLockedError) as exc:
                if not resume_existing:
                    raise
                raise _ResumeLedgerUnavailable("reading_summary_ledger_unavailable") from exc

            if not isinstance(receipt, dict) or getattr(args, "summary_batch_config", None) is None:
                return receipt
            try:
                resume_batch_cfg = _load_batch_config(args)
            except (OSError, ValueError):
                return receipt
            if not bool(resume_batch_cfg.get("fallback_on_resume", False)):
                return receipt
            failed_sources = _failed_fallback_sources(receipt, sources)
            if not failed_sources:
                return receipt
            try:
                resume_candidates = _reorder_rate_limited_candidates(
                    _resolve_candidate_providers(args, resume_batch_cfg),
                    automation_db,
                )
            except (OSError, ValueError):
                return receipt
            primary_model_id = batch.model_options.get("model_id")
            fb_candidates = [
                pair for pair in resume_candidates if pair[0].model != primary_model_id
            ]
            if not fb_candidates:
                return receipt
            daily_max_micro_usd = _daily_max_micro_usd(resume_batch_cfg)
            batch_max_micro_usd = _money(resume_batch_cfg.get("max_cost_usd", "2"))
            effective_max_micro_usd = batch_max_micro_usd
            if daily_max_micro_usd is not None:
                spent_today = NarrativeRunStore.read_daily_charged_micro_usd(automation_db)
                remaining_daily = daily_max_micro_usd - spent_today
                if remaining_daily <= 0:
                    return receipt
                effective_max_micro_usd = min(batch_max_micro_usd, remaining_daily)
            base_work_dir = (args.work_dir or automation_db.parent / "reading-run-work").resolve()
            spent_in_call = _receipt_estimated_micro_usd(receipt)
            tokens_spent = _receipt_tokens(receipt)
            total_resume_seconds = float(max_seconds)
            for idx, (fb_llm, fb_pricing) in enumerate(fb_candidates, start=1):
                if not failed_sources:
                    break
                remaining_seconds = total_resume_seconds - (time.monotonic() - started_resume)
                if remaining_seconds < _FALLBACK_MIN_REMAINING_SECONDS:
                    break
                remaining_batch_micro_usd = effective_max_micro_usd - spent_in_call
                if remaining_batch_micro_usd <= 0:
                    break
                remaining_tokens = max(0, int(resume_batch_cfg.get("max_tokens", batch.max_tokens)) - tokens_spent)
                if remaining_tokens <= 0:
                    break
                sources_sig = hashlib.sha256(
                    ",".join(
                        sorted(
                            str(s.get("document_id") or "")
                            for s in failed_sources
                            if isinstance(s, dict)
                        )
                    ).encode("utf-8")
                ).hexdigest()[:8]
                fb_run_id = f"{run_id}-fb{idx}-r{sources_sig}-{fb_llm.provider}"
                try:
                    fb_max_micro_usd = remaining_batch_micro_usd
                    if daily_max_micro_usd is not None:
                        spent_today = NarrativeRunStore.read_daily_charged_micro_usd(automation_db)
                        remaining_daily = daily_max_micro_usd - spent_today
                        if remaining_daily <= 0:
                            break
                        fb_max_micro_usd = min(fb_max_micro_usd, remaining_daily)
                    fb_raw = _build_summary_request(
                        args,
                        remaining_seconds,
                        fb_run_id,
                        failed_sources,
                        batch_config=resume_batch_cfg,
                        llm=fb_llm,
                        pricing=fb_pricing,
                        max_cost_usd=_format_micro_usd(fb_max_micro_usd),
                        max_tokens=remaining_tokens,
                    )
                    fb_batch = NarrativeBatchRequest.from_dict(fb_raw)
                    fb_work_dir = _run_work_dir(base_work_dir, fb_run_id)
                    fb_receipt = run_batch(
                        fb_batch, project_root=config_path.parents[1], catalog_config_path=config_path,
                        db_path=automation_db, work_dir=fb_work_dir, on_admitted=None,
                        require_existing_run=None,
                    )
                except Exception as exc:  # noqa: BLE001 - preserve original resumed receipt
                    _logger.warning(
                        "resume fallback sub-batch failed run_id=%s provider=%s error_type=%s",
                        fb_run_id,
                        fb_llm.provider,
                        type(exc).__name__,
                    )
                    sub_micro, sub_tokens = _subrun_charged_totals(automation_db, fb_run_id)
                    spent_in_call += sub_micro
                    tokens_spent += sub_tokens
                    continue
                if not isinstance(fb_receipt, dict):
                    break
                spent_in_call += _receipt_estimated_micro_usd(fb_receipt)
                tokens_spent += _receipt_tokens(fb_receipt)
                receipt = _merge_fallback_receipt(receipt, fb_receipt)
                failed_sources = _failed_fallback_sources(fb_receipt, failed_sources)
            return receipt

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

        candidates = _reorder_rate_limited_candidates(
            _resolve_candidate_providers(args, batch_config),
            automation_db,
        )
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
        base_work_dir = (args.work_dir or automation_db.parent / "reading-run-work").resolve()
        work_dir = _run_work_dir(base_work_dir, run_id)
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
        tokens_spent = _receipt_tokens(receipt)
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
            remaining_tokens = batch.max_tokens - tokens_spent
            if remaining_tokens <= 0:
                break
            fb_run_id = f"{run_id}-fb{idx}-{fb_llm.provider}"
            try:
                fb_max_micro_usd = remaining_batch_micro_usd
                if daily_max_micro_usd is not None:
                    spent_today = NarrativeRunStore.read_daily_charged_micro_usd(automation_db)
                    remaining_daily = daily_max_micro_usd - spent_today
                    if remaining_daily <= 0:
                        break
                    fb_max_micro_usd = min(fb_max_micro_usd, remaining_daily)
                fb_raw = _build_summary_request(
                    args,
                    remaining_seconds,
                    fb_run_id,
                    failed_sources,
                    batch_config=batch_config,
                    llm=fb_llm,
                    pricing=fb_pricing,
                    max_cost_usd=_format_micro_usd(fb_max_micro_usd),
                    max_tokens=remaining_tokens,
                )
                fb_batch = NarrativeBatchRequest.from_dict(fb_raw)
                fb_work_dir = _run_work_dir(base_work_dir, fb_run_id)
                fb_receipt = run_batch(
                    fb_batch, project_root=config_path.parents[1], catalog_config_path=config_path,
                    db_path=automation_db, work_dir=fb_work_dir, on_admitted=None,
                    require_existing_run=None,
                )
            except Exception as exc:  # noqa: BLE001 - preserve already-succeeded primary items
                _logger.warning(
                    "summary fallback sub-batch failed run_id=%s provider=%s error_type=%s",
                    fb_run_id,
                    fb_llm.provider,
                    type(exc).__name__,
                )
                sub_micro, sub_tokens = _subrun_charged_totals(automation_db, fb_run_id)
                spent_in_call += sub_micro
                tokens_spent += sub_tokens
                continue
            if not isinstance(fb_receipt, dict):
                break
            spent_in_call += _receipt_estimated_micro_usd(fb_receipt)
            tokens_spent += _receipt_tokens(fb_receipt)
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
