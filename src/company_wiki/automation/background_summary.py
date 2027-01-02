"""Finite single-tick background LLM summary worker over catalog + 2-table SummaryLedger.

Uses exactly ONE lock (``bg-summary-tick.lock``), processes documents item-by-item
through ``summary_pipeline.summarize_item`` with inline 3-tier fallback and the
``$2.00/day`` hard cost cap, and includes the Windows Task Scheduler XML installer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading
import time
from typing import Any
from xml.etree import ElementTree as xml_et

from company_wiki.atomic_file import atomic_output
from company_wiki.file_mutex import FileMutexLockedError, os_file_mutex
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.incremental_read import (
    STATE_DEFERRED,
    STATE_FAILED,
    STATE_SKIPPED,
    STATE_SUMMARIZED,
    STATE_UNCERTAIN,
)
from company_wiki.source_catalog.narrative_contracts import SourceRefValue
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
from company_wiki.source_catalog.reader import ReadOnlyCatalogReader
from company_wiki.source_catalog.source_reader import SourceVersionReader

from .background_telemetry import (
    BACKGROUND_LLM_TELEMETRY_SCHEMA,
    read_background_llm_telemetry,
)
from .model_switches import is_provider_disabled
from .narrative_batch_request import NarrativeBatchItem, _money
from .scheduled_summary import resolve_model_tiers
from .summary_pipeline import ModelTierSpec, SummaryItemOutcome, summarize_item
from .summary_store import DAILY_HARD_CAP_MICRO_USD, SummaryLedger

__all__ = [
    "BACKGROUND_LLM_TELEMETRY_SCHEMA",
    "BACKGROUND_SUMMARY_REPORT_SCHEMA",
    "BACKGROUND_SUMMARY_STATUS_SCHEMA",
    "BackgroundWorkerSettings",
    "DEFAULT_WINDOWS_TASK_NAME",
    "cooled_down_subjects",
    "install_windows_task",
    "load_background_summary_config",
    "rank_unsummarized_candidates",
    "read_background_llm_telemetry",
    "read_background_summary_status",
    "render_windows_task_xml",
    "run_background_summary_tick",
    "uninstall_windows_task",
]

_logger = logging.getLogger(__name__)

BACKGROUND_SUMMARY_STATUS_SCHEMA = "cwp-bg-summary-status/1"
BACKGROUND_SUMMARY_REPORT_SCHEMA = "cwp-bg-summary-status-report/1"
DEFAULT_WINDOWS_TASK_NAME = r"\CompanyWiki-BackgroundSummary-Worker"

_TASK_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_TASK_DESCRIPTION = "Company-wiki decoupled background LLM summary worker"
_CREATE_NO_WINDOW = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
xml_et.register_namespace("", _TASK_NAMESPACE)

_DEFAULT_DOCUMENT_KINDS = ("annual_report", "prospectus", "semi_annual_report", "quarterly_report")
_DEFAULT_MIME_TYPES = ("application/pdf", "text/html", "application/xhtml+xml", "text/plain")
_KIND_RANK: dict[str, int] = {
    "annual_report": 0,
    "prospectus": 1,
    "convertible_bond_prospectus": 1,
    "equity_offering_prospectus": 1,
    "semi_annual_report": 2,
    "quarterly_report": 3,
    "investor_call_transcript": 4,
    "investor_relations": 5,
    "broker_research": 6,
    "regulatory_filing": 7,
    "other": 8,
}
_PUBLISHED_YEAR_RE = re.compile(r"^(\d{4})")
_TITLE_YEAR_RE = re.compile(r"(?<!\d)(199\d|20[0-3]\d)")
_TRANSIENT_CODES = frozenset({
    "MODEL_RATE_LIMIT",
    "MODEL_TIMEOUT",
    "MODEL_HTTP_SERVER_ERROR",
    "MODEL_HTTP_TRANSPORT",
    "MODEL_HTTP_INCOMPLETE",
    "MODEL_CREDENTIALS_INVALID",
    "MODEL_BUDGET_DENIED",
    "daily_summary_budget_exceeded",
    "PDF_PARSE_TIMEOUT",
    "IO_TRANSIENT",
})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_micro_usd(micro_usd: int) -> str:
    return format(Decimal(micro_usd).scaleb(-6), "f")


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _nonnegative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _positive_float(value: Any, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number")
    return float(value)


def _nonnegative_float(value: Any, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be a non-negative finite number")
    return float(value)


def _string_tuple(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{name} must be a non-empty list of strings")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{name} entries must be non-empty strings")
        cleaned.append(item.strip())
    return tuple(cleaned)


@dataclass(frozen=True)
class BackgroundWorkerSettings:
    """Validated non-secret worker settings parsed from ``background_summary.json``."""

    document_kinds: tuple[str, ...]
    mime_types: tuple[str, ...]
    batch_size: int
    max_batches_per_tick: int
    tick_seconds: float
    min_batch_remaining_seconds: float
    candidate_scan_limit: int
    failure_cooldown_days: int
    transient_cooldown_hours: int
    max_terminal_failures: int
    batch_max_seconds: float
    daily_cap_micro_usd: int
    parallel_workers: int = 1
    provider_schedule: tuple[str, ...] = ()


def _optional_provider_schedule(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError("worker.provider_schedule must be a list of provider names")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("worker.provider_schedule entries must be non-empty strings")
        cleaned.append(item.strip())
    return tuple(cleaned)


def _tiers_for_slot(
    tiers: Sequence[ModelTierSpec],
    slot_index: int,
    provider_schedule: Sequence[str],
) -> list[ModelTierSpec]:
    """Optionally promote the scheduled provider for this slot while preserving fallbacks."""
    ordered = list(tiers)
    if len(ordered) <= 1 or not provider_schedule:
        return ordered
    preferred = provider_schedule[slot_index % len(provider_schedule)]
    primary = [t for t in ordered if t.provider == preferred]
    if not primary:
        return ordered
    rest = [t for t in ordered if t.provider != preferred]
    return primary + rest


def load_background_summary_config(
    summary_config_path: Path,
) -> tuple[dict[str, Any], BackgroundWorkerSettings]:
    """Load and validate ``config/background_summary.json``."""
    raw = json.loads(summary_config_path.resolve(strict=True).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("background summary config must be a JSON object")
    worker_raw = raw.get("worker") or {}
    if not isinstance(worker_raw, dict):
        raise ValueError("background summary config 'worker' must be a JSON object")
    daily_raw = raw.get("daily_max_cost_usd")
    daily_cap = (
        min(_money(daily_raw), DAILY_HARD_CAP_MICRO_USD)
        if daily_raw is not None
        else DAILY_HARD_CAP_MICRO_USD
    )
    settings = BackgroundWorkerSettings(
        document_kinds=_string_tuple(
            worker_raw.get("document_kinds", list(_DEFAULT_DOCUMENT_KINDS)),
            "worker.document_kinds",
        ),
        mime_types=_string_tuple(
            worker_raw.get("mime_types", list(_DEFAULT_MIME_TYPES)),
            "worker.mime_types",
        ),
        batch_size=_positive_int(worker_raw.get("batch_size", 4), "worker.batch_size"),
        max_batches_per_tick=_positive_int(
            worker_raw.get("max_batches_per_tick", 4), "worker.max_batches_per_tick"
        ),
        tick_seconds=_positive_float(worker_raw.get("tick_seconds", 600), "worker.tick_seconds"),
        min_batch_remaining_seconds=_nonnegative_float(
            worker_raw.get("min_batch_remaining_seconds", 0), "worker.min_batch_remaining_seconds"
        ),
        candidate_scan_limit=_positive_int(
            worker_raw.get("candidate_scan_limit", 8000), "worker.candidate_scan_limit"
        ),
        failure_cooldown_days=_nonnegative_int(
            worker_raw.get("failure_cooldown_days", 7), "worker.failure_cooldown_days"
        ),
        transient_cooldown_hours=_nonnegative_int(
            worker_raw.get("transient_cooldown_hours", 6), "worker.transient_cooldown_hours"
        ),
        max_terminal_failures=_positive_int(
            worker_raw.get("max_terminal_failures", 2), "worker.max_terminal_failures"
        ),
        batch_max_seconds=_positive_float(raw.get("max_seconds", 360), "max_seconds"),
        daily_cap_micro_usd=daily_cap,
        parallel_workers=_positive_int(
            worker_raw.get("parallel_workers", 1), "worker.parallel_workers"
        ),
        provider_schedule=_optional_provider_schedule(worker_raw.get("provider_schedule")),
    )
    return raw, settings


def _infer_effective_year(row: Mapping[str, Any], *, now_utc: datetime) -> int:
    published_date = row.get("published_date")
    if isinstance(published_date, str):
        match = _PUBLISHED_YEAR_RE.match(published_date.strip())
        if match is not None:
            year = int(match.group(1))
            if 1990 <= year <= 2099:
                return year
    title = row.get("title")
    if isinstance(title, str) and title:
        matches = _TITLE_YEAR_RE.findall(title)
        if matches:
            return max(int(item) for item in matches)
    if str(row.get("document_kind") or "") == "prospectus":
        return now_utc.year
    return 0


def rank_unsummarized_candidates(
    rows: Sequence[Mapping[str, Any]],
    *,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Deterministically rank unsummarized filings newest-year and core-kind first."""
    reference = now_utc or _utc_now()
    ranked = [dict(row) for row in rows]
    ranked.sort(key=lambda r: str(r.get("document_id") or ""))
    ranked.sort(key=lambda r: str(r.get("last_seen_at") or ""), reverse=True)
    ranked.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    ranked.sort(
        key=lambda r: (
            -_infer_effective_year(r, now_utc=reference),
            _KIND_RANK.get(str(r.get("document_kind") or ""), 9),
        )
    )
    return ranked


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def cooled_down_subjects(
    failed_rows: Sequence[Mapping[str, Any]],
    *,
    now_utc: datetime | None = None,
    failure_cooldown_days: int = 7,
    transient_cooldown_hours: int = 6,
    max_terminal_failures: int = 2,
) -> set[str]:
    """Return subject IDs currently in cooldown or permanently excluded."""
    reference = now_utc or _utc_now()
    hard_cutoff = reference - timedelta(days=failure_cooldown_days)
    transient_cutoff = reference - timedelta(hours=transient_cooldown_hours)
    excluded: set[str] = set()
    for row in failed_rows:
        subject_id = row.get("subject_id")
        if not isinstance(subject_id, str) or not subject_id.strip():
            continue
        code = row.get("last_error_code")
        ts = _parse_utc_timestamp(row.get("updated_at"))
        is_transient = bool(row.get("is_transient")) or (
            isinstance(code, str) and code in _TRANSIENT_CODES
        )
        failure_count = int(row.get("failure_count") or (0 if is_transient else 1))
        if not is_transient and failure_count >= max_terminal_failures:
            excluded.add(subject_id)
            continue
        if is_transient:
            if ts is not None and transient_cooldown_hours > 0 and ts >= transient_cutoff:
                excluded.add(subject_id)
        else:
            if ts is not None and failure_cooldown_days > 0 and ts >= hard_cutoff:
                excluded.add(subject_id)
    return excluded


def _persist_status(catalog_dir: Path, payload: dict[str, Any]) -> None:
    status_path = catalog_dir / "background-summary-status.json"
    with atomic_output(status_path, mode="w", encoding="utf-8", sync=True) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def run_background_summary_tick(
    *,
    config_path: Path,
    summary_config_path: Path,
    llm_config_path: Path,
    llm_provider: str | None = None,
    automation_db: Path | None = None,
    work_dir: Path | None = None,
    batch_size: int | None = None,
    max_batches: int | None = None,
    tick_seconds: float | None = None,
    dry_run: bool = False,
    allow_local_model_http: bool = False,
    tiers_override: Sequence[ModelTierSpec] | None = None,
    item_executor: Callable[[NarrativeBatchItem], SummaryItemOutcome] | None = None,
    isolate_pdf: bool = True,
    now_fn: Callable[[], datetime] = _utc_now,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Execute one finite background summarization tick under a single mutex lock."""
    del work_dir
    resolved_config = config_path.resolve(strict=True)
    resolved_summary_cfg = summary_config_path.resolve(strict=True)
    resolved_llm_cfg = llm_config_path.resolve(strict=True)
    project_root = resolved_config.parents[1]
    catalog_config = load_catalog_config(resolved_config, project_root=project_root)
    auto_db = (automation_db or (catalog_config.catalog_dir / "automation.sqlite3")).resolve()
    raw_cfg, settings = load_background_summary_config(resolved_summary_cfg)

    eff_batch_size = _positive_int(batch_size, "batch_size") if batch_size is not None else settings.batch_size
    eff_max_batches = _positive_int(max_batches, "max_batches") if max_batches is not None else settings.max_batches_per_tick
    eff_tick_seconds = _positive_float(tick_seconds, "tick_seconds") if tick_seconds is not None else settings.tick_seconds
    max_docs = eff_batch_size * eff_max_batches

    started_utc = now_fn()
    started_mono = monotonic_fn()
    tick_id = f"bg-tick-{started_utc.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"
    daily_cap = settings.daily_cap_micro_usd
    daily_cap_usd = _format_micro_usd(daily_cap)

    def _run_body() -> dict[str, Any]:
        with ReadOnlyCatalogReader(catalog_config.database_path) as reader:
            raw_candidates = reader.candidate_reads.unsummarized_core_filings(
                document_kinds=settings.document_kinds,
                mime_types=settings.mime_types,
                limit=settings.candidate_scan_limit,
            )
        unsummarized_ids = {str(row["document_id"]) for row in raw_candidates}
        ranked = rank_unsummarized_candidates(raw_candidates, now_utc=started_utc)
        failed_rows = SummaryLedger.read_failed_documents(auto_db)
        cooled_down = cooled_down_subjects(
            failed_rows,
            now_utc=started_utc,
            failure_cooldown_days=settings.failure_cooldown_days,
            transient_cooldown_hours=settings.transient_cooldown_hours,
            max_terminal_failures=settings.max_terminal_failures,
        )
        eligible = [row for row in ranked if str(row["document_id"]) not in cooled_down]
        counts = {
            STATE_SUMMARIZED: 0,
            STATE_SKIPPED: 0,
            STATE_DEFERRED: 0,
            STATE_FAILED: 0,
            STATE_UNCERTAIN: 0,
        }

        if dry_run:
            spent_today = SummaryLedger.read_daily_charged_micro_usd(auto_db, now=started_utc)
            selected = eligible[:eff_batch_size]
            dry_stop = (
                "daily_summary_budget_exceeded"
                if daily_cap - spent_today <= 0
                else ("queue_empty" if not selected else "dry_run")
            )
            return {
                "schema_version": BACKGROUND_SUMMARY_STATUS_SCHEMA,
                "tick_id": tick_id,
                "started_at": _utc_iso(started_utc),
                "finished_at": _utc_iso(now_fn()),
                "dry_run": True,
                "status": "dry_run",
                "stop_reason": dry_stop,
                "batches_executed": 0,
                "counts": counts,
                "selected_document_ids": [str(row["document_id"]) for row in selected],
                "daily_spent_micro_usd": spent_today,
                "daily_cap_micro_usd": daily_cap,
                "daily_spent_usd": _format_micro_usd(spent_today),
                "daily_cap_usd": daily_cap_usd,
                "unsummarized_remaining": len(raw_candidates),
                "eligible_count": len(eligible),
                "cooled_down_count": len(cooled_down & unsummarized_ids),
                "items": [],
            }

        ledger = SummaryLedger(auto_db)
        ledger.recover_stale_reservations(now=started_utc)
        spent_today = ledger.daily_charged_micro_usd(now=started_utc)
        if daily_cap - spent_today <= 0:
            stop_reason = "daily_summary_budget_exceeded"
            items_out: list[dict[str, Any]] = []
        elif not eligible:
            stop_reason = "queue_empty"
            items_out = []
        else:
            tiers = (
                list(tiers_override)
                if tiers_override is not None
                else resolve_model_tiers(
                    llm_config_path=resolved_llm_cfg,
                    batch_config=raw_cfg,
                    llm_provider=llm_provider,
                    allow_local_model_http=allow_local_model_http,
                )
            )
            if item_executor is None and tiers and all(
                is_provider_disabled(t.provider, worker="company_wiki") for t in tiers
            ):
                stop_reason = "all_models_disabled_by_user"
                items_out = []
                selected_rows: list[dict[str, Any]] = []
            else:
                stop_reason = "max_batches_reached"
                items_out = []
                selected_rows = list(eligible[:max_docs])
            normalization = NarrativeNormalization.deferred_from_project(project_root)
            selector_version = raw_cfg.get("selector_version")
            deadline = started_mono + eff_tick_seconds
            state_map = {
                "completed": STATE_SUMMARIZED,
                "skipped": STATE_SKIPPED,
                "deferred": STATE_DEFERRED,
                "failed": STATE_FAILED,
            }
            worker_count = min(settings.parallel_workers, max(1, len(selected_rows)))
            if not selected_rows:
                pass
            elif item_executor is not None or worker_count <= 1:
                catalog: SourceCatalog | None = None
                if item_executor is None:
                    catalog = SourceCatalog(catalog_config)
                try:
                    source_reader = SourceVersionReader(catalog) if catalog is not None else None
                    artifacts = catalog.open_narrative_artifact_store() if catalog is not None else None
                    for idx, row in enumerate(selected_rows):
                        spent_today = ledger.daily_charged_micro_usd(now=now_fn())
                        if daily_cap - spent_today <= 0:
                            stop_reason = "daily_summary_budget_exceeded"
                            break
                        if monotonic_fn() >= deadline:
                            stop_reason = "tick_time_budget_reached"
                            break
                        ref = SourceRefValue.from_dict(
                            {
                                "schema_version": "2.0",
                                "document_id": str(row["document_id"]),
                                "source_id": str(row["primary_source_id"]),
                                "content_sha256": str(row["content_sha256"]),
                                "byte_size": int(row["byte_size"]),
                                "mime_type": str(row["mime_type"]),
                            }
                        )
                        batch_item = NarrativeBatchItem("raw", source_ref=ref)
                        if item_executor is not None:
                            outcome = item_executor(batch_item)
                        else:
                            assert source_reader is not None and artifacts is not None
                            slot_tiers = _tiers_for_slot(tiers, idx, settings.provider_schedule)
                            outcome = summarize_item(
                                batch_item,
                                run_id=tick_id,
                                reader=source_reader,
                                artifacts=artifacts,
                                ledger=ledger,
                                tiers=slot_tiers,
                                selector_version=selector_version,
                                normalization=normalization,
                                catalog_config_path=resolved_config,
                                project_root=project_root,
                                isolate_pdf=isolate_pdf,
                                daily_cap_micro_usd=daily_cap,
                                deadline=deadline,
                            )
                        mapped_state = state_map.get(outcome.status, STATE_UNCERTAIN)
                        counts[mapped_state] += 1
                        items_out.append(
                            {
                                "document_id": ref.document_id,
                                "state": mapped_state,
                                "reused": outcome.reused,
                                "reason_codes": list(outcome.errors),
                            }
                        )
                        if "daily_summary_budget_exceeded" in outcome.errors:
                            stop_reason = "daily_summary_budget_exceeded"
                            break
                        if "MODELS_DISABLED_BY_USER" in outcome.errors:
                            stop_reason = "all_models_disabled_by_user"
                            break
                    else:
                        if len(eligible) <= max_docs:
                            stop_reason = "queue_empty"
                finally:
                    if catalog is not None:
                        catalog.close()
            else:
                work_iter = iter(enumerate(selected_rows))
                iter_lock = threading.Lock()
                stop_event = threading.Event()
                stop_reason_box: list[str] = []
                indexed_results: list[tuple[int, str, dict[str, Any]]] = []
                results_lock = threading.Lock()

                def _set_stop(reason: str) -> None:
                    with results_lock:
                        if not stop_reason_box:
                            stop_reason_box.append(reason)
                    stop_event.set()

                def _worker_loop(worker_slot: int) -> None:
                    local_catalog = SourceCatalog(catalog_config)
                    try:
                        local_reader = SourceVersionReader(local_catalog)
                        local_artifacts = local_catalog.open_narrative_artifact_store()
                        local_tiers = _tiers_for_slot(tiers, worker_slot, settings.provider_schedule)
                        while not stop_event.is_set():
                            spent_now = ledger.daily_charged_micro_usd(now=now_fn())
                            if daily_cap - spent_now <= 0:
                                _set_stop("daily_summary_budget_exceeded")
                                break
                            if monotonic_fn() >= deadline:
                                _set_stop("tick_time_budget_reached")
                                break
                            with iter_lock:
                                pair = next(work_iter, None)
                            if pair is None:
                                break
                            idx, row = pair
                            ref = SourceRefValue.from_dict(
                                {
                                    "schema_version": "2.0",
                                    "document_id": str(row["document_id"]),
                                    "source_id": str(row["primary_source_id"]),
                                    "content_sha256": str(row["content_sha256"]),
                                    "byte_size": int(row["byte_size"]),
                                    "mime_type": str(row["mime_type"]),
                                }
                            )
                            batch_item = NarrativeBatchItem("raw", source_ref=ref)
                            outcome = summarize_item(
                                batch_item,
                                run_id=tick_id,
                                reader=local_reader,
                                artifacts=local_artifacts,
                                ledger=ledger,
                                tiers=local_tiers,
                                selector_version=selector_version,
                                normalization=normalization,
                                catalog_config_path=resolved_config,
                                project_root=project_root,
                                isolate_pdf=isolate_pdf,
                                daily_cap_micro_usd=daily_cap,
                                deadline=deadline,
                            )
                            mapped_state = state_map.get(outcome.status, STATE_UNCERTAIN)
                            entry = {
                                "document_id": ref.document_id,
                                "state": mapped_state,
                                "reused": outcome.reused,
                                "reason_codes": list(outcome.errors),
                            }
                            with results_lock:
                                indexed_results.append((idx, mapped_state, entry))
                            if "daily_summary_budget_exceeded" in outcome.errors:
                                _set_stop("daily_summary_budget_exceeded")
                                break
                            if "MODELS_DISABLED_BY_USER" in outcome.errors:
                                _set_stop("all_models_disabled_by_user")
                                break
                    finally:
                        local_catalog.close()

                with ThreadPoolExecutor(max_workers=worker_count) as pool:
                    futures = [pool.submit(_worker_loop, slot) for slot in range(worker_count)]
                    for fut in futures:
                        fut.result()

                indexed_results.sort(key=lambda item: item[0])
                for _idx, mapped_state, entry in indexed_results:
                    counts[mapped_state] += 1
                    items_out.append(entry)
                if stop_reason_box:
                    stop_reason = stop_reason_box[0]
                elif len(eligible) <= max_docs:
                    stop_reason = "queue_empty"

        finished_utc = now_fn()
        final_spent = SummaryLedger.read_daily_charged_micro_usd(auto_db, now=finished_utc)
        if items_out:
            with ReadOnlyCatalogReader(catalog_config.database_path) as post_reader:
                remaining_rows = post_reader.candidate_reads.unsummarized_core_filings(
                    document_kinds=settings.document_kinds,
                    mime_types=settings.mime_types,
                    limit=settings.candidate_scan_limit,
                )
            remaining_count = len(remaining_rows)
            remaining_ids = {str(r["document_id"]) for r in remaining_rows}
            post_cooled = cooled_down_subjects(
                SummaryLedger.read_failed_documents(auto_db),
                now_utc=finished_utc,
                failure_cooldown_days=settings.failure_cooldown_days,
                transient_cooldown_hours=settings.transient_cooldown_hours,
                max_terminal_failures=settings.max_terminal_failures,
            )
            cooled_count = len(post_cooled & remaining_ids)
        else:
            remaining_count = len(raw_candidates)
            cooled_count = len(cooled_down & unsummarized_ids)

        if not items_out and stop_reason == "all_models_disabled_by_user":
            tick_status = "paused_by_user"
        elif not items_out and stop_reason in {
            "daily_summary_budget_exceeded",
            "queue_empty",
            "tick_time_budget_reached",
        }:
            tick_status = stop_reason
        elif items_out and counts[STATE_SUMMARIZED] == 0 and counts[STATE_SKIPPED] == 0 and counts[STATE_FAILED] > 0:
            tick_status = "batch_failed"
        else:
            tick_status = "completed"

        payload: dict[str, Any] = {
            "schema_version": BACKGROUND_SUMMARY_STATUS_SCHEMA,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": tick_status,
            "stop_reason": stop_reason,
            "batches_executed": 1 if items_out else 0,
            "counts": counts,
            "daily_spent_micro_usd": final_spent,
            "daily_cap_micro_usd": daily_cap,
            "daily_spent_usd": _format_micro_usd(final_spent),
            "daily_cap_usd": daily_cap_usd,
            "unsummarized_remaining": remaining_count,
            "cooled_down_count": cooled_count,
            "items": items_out,
        }
        _persist_status(catalog_config.catalog_dir, payload)
        return payload

    if dry_run:
        return _run_body()

    catalog_config.catalog_dir.mkdir(parents=True, exist_ok=True)
    lock_path = catalog_config.catalog_dir / "bg-summary-tick.lock"
    try:
        with os_file_mutex(lock_path, timeout_seconds=0.1):
            return _run_body()
    except FileMutexLockedError:
        finished_utc = now_fn()
        spent_today = SummaryLedger.read_daily_charged_micro_usd(auto_db, now=finished_utc)
        return {
            "schema_version": BACKGROUND_SUMMARY_STATUS_SCHEMA,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": "already_running",
            "stop_reason": "already_running",
            "batches_executed": 0,
            "counts": {
                STATE_SUMMARIZED: 0,
                STATE_SKIPPED: 0,
                STATE_DEFERRED: 0,
                STATE_FAILED: 0,
                STATE_UNCERTAIN: 0,
            },
            "daily_spent_micro_usd": spent_today,
            "daily_cap_micro_usd": daily_cap,
            "daily_spent_usd": _format_micro_usd(spent_today),
            "daily_cap_usd": daily_cap_usd,
            "items": [],
        }


def read_background_summary_status(
    *,
    config_path: Path,
    summary_config_path: Path,
    automation_db: Path | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Pure read-only status summary for the background summary worker."""
    resolved_config = config_path.resolve(strict=True)
    resolved_summary_cfg = summary_config_path.resolve(strict=True)
    project_root = resolved_config.parents[1]
    catalog_config = load_catalog_config(resolved_config, project_root=project_root)
    auto_db = (automation_db or (catalog_config.catalog_dir / "automation.sqlite3")).resolve()
    _, settings = load_background_summary_config(resolved_summary_cfg)
    observed = now_fn()

    spent_today = SummaryLedger.read_daily_charged_micro_usd(auto_db, now=observed)
    daily_cap = settings.daily_cap_micro_usd
    unsummarized_rows: list[dict[str, Any]] = []
    if catalog_config.database_path.exists():
        with ReadOnlyCatalogReader(catalog_config.database_path) as reader:
            unsummarized_rows = reader.candidate_reads.unsummarized_core_filings(
                document_kinds=settings.document_kinds,
                mime_types=settings.mime_types,
                limit=settings.candidate_scan_limit,
            )

    by_kind: dict[str, int] = {}
    for row in unsummarized_rows:
        kind = str(row.get("document_kind") or "unknown")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    unsummarized_ids = {str(row["document_id"]) for row in unsummarized_rows}

    cooled_down = cooled_down_subjects(
        SummaryLedger.read_failed_documents(auto_db),
        now_utc=observed,
        failure_cooldown_days=settings.failure_cooldown_days,
        transient_cooldown_hours=settings.transient_cooldown_hours,
        max_terminal_failures=settings.max_terminal_failures,
    )

    last_tick: dict[str, Any] | None = None
    status_file = catalog_config.catalog_dir / "background-summary-status.json"
    if status_file.is_file():
        try:
            loaded = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                last_tick = loaded
        except (OSError, ValueError):
            last_tick = None

    return {
        "schema_version": BACKGROUND_SUMMARY_REPORT_SCHEMA,
        "observed_at": _utc_iso(observed),
        "daily_spent_micro_usd": spent_today,
        "daily_cap_micro_usd": daily_cap,
        "daily_spent_usd": _format_micro_usd(spent_today),
        "daily_cap_usd": _format_micro_usd(daily_cap),
        "unsummarized_total": len(unsummarized_rows),
        "unsummarized_by_kind": by_kind,
        "cooled_down_count": len(cooled_down & unsummarized_ids),
        "last_tick": last_tick,
    }


# ----------------------------------------------------------------------
# Windows Task Scheduler XML installer
# ----------------------------------------------------------------------
def _xml_node(
    parent: xml_et.Element, name: str, text: str | None = None, **attributes: str
) -> xml_et.Element:
    element = xml_et.SubElement(parent, f"{{{_TASK_NAMESPACE}}}{name}", attributes)
    if text is not None:
        element.text = text
    return element


def _resolve_windows_launcher(python_executable: Path) -> Path:
    abs_path = Path(os.path.abspath(os.fspath(python_executable)))
    if abs_path.name.lower() == "pythonw.exe":
        return abs_path
    sibling = abs_path.with_name("pythonw.exe")
    return sibling if sibling.is_file() else abs_path


def _current_windows_user_sid() -> str | None:
    if os.name != "nt":
        return None
    try:
        result = subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            check=False,
            encoding="mbcs",
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    try:
        _, sid = next(csv.reader(result.stdout.splitlines()))
    except (StopIteration, ValueError):
        return None
    return sid if sid.startswith("S-") else None


def render_windows_task_xml(
    *,
    script_path: Path,
    config_path: Path,
    summary_config_path: Path,
    llm_config_path: Path,
    python_executable: Path,
    task_name: str = DEFAULT_WINDOWS_TASK_NAME,
    interval_minutes: int = 15,
    working_directory: Path | None = None,
    start_boundary: str | None = None,
    user_id: str | None = None,
) -> str:
    """Render a UTF-16 Windows Task Scheduler 1.3 XML definition."""
    _positive_int(interval_minutes, "interval_minutes")
    if not isinstance(task_name, str) or not task_name.strip():
        raise ValueError("task_name must be a non-empty string")
    uri = task_name if task_name.startswith("\\") else "\\" + task_name
    launcher = _resolve_windows_launcher(python_executable)
    boundary = start_boundary or (datetime.now().replace(microsecond=0) + timedelta(minutes=1)).isoformat()
    work_dir = (working_directory or config_path.resolve().parents[1]).resolve()

    task = xml_et.Element(f"{{{_TASK_NAMESPACE}}}Task", {"version": "1.3"})
    registration = _xml_node(task, "RegistrationInfo")
    _xml_node(registration, "Description", _TASK_DESCRIPTION)
    _xml_node(registration, "URI", uri)

    triggers = _xml_node(task, "Triggers")
    logon = _xml_node(triggers, "LogonTrigger")
    _xml_node(logon, "Enabled", "true")
    _xml_node(logon, "Delay", "PT2M")
    if user_id:
        _xml_node(logon, "UserId", user_id)

    periodic = _xml_node(triggers, "TimeTrigger")
    repetition = _xml_node(periodic, "Repetition")
    _xml_node(repetition, "Interval", f"PT{interval_minutes}M")
    _xml_node(repetition, "StopAtDurationEnd", "false")
    _xml_node(periodic, "StartBoundary", boundary)
    _xml_node(periodic, "Enabled", "true")

    principals = _xml_node(task, "Principals")
    principal = _xml_node(principals, "Principal", id="Author")
    if user_id:
        _xml_node(principal, "UserId", user_id)
    _xml_node(principal, "LogonType", "InteractiveToken")
    _xml_node(principal, "RunLevel", "LeastPrivilege")

    settings_node = _xml_node(task, "Settings")
    for field_name, field_value in (
        ("MultipleInstancesPolicy", "IgnoreNew"),
        ("DisallowStartIfOnBatteries", "false"),
        ("StopIfGoingOnBatteries", "false"),
        ("StartWhenAvailable", "true"),
        ("RunOnlyIfIdle", "false"),
        ("ExecutionTimeLimit", "PT30M"),
        ("Enabled", "true"),
    ):
        _xml_node(settings_node, field_name, field_value)

    actions = _xml_node(task, "Actions", Context="Author")
    exec_action = _xml_node(actions, "Exec")
    _xml_node(exec_action, "Command", str(launcher))
    arguments = subprocess.list2cmdline(
        [
            "-B",
            "-X",
            "utf8",
            str(script_path.resolve()),
            "tick",
            "--config",
            str(config_path.resolve()),
            "--summary-config",
            str(summary_config_path.resolve()),
            "--llm-config",
            str(llm_config_path.resolve()),
        ]
    )
    _xml_node(exec_action, "Arguments", arguments)
    _xml_node(exec_action, "WorkingDirectory", str(work_dir))

    body = xml_et.tostring(task, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-16"?>\n' + body


def install_windows_task(
    *,
    script_path: Path,
    config_path: Path,
    summary_config_path: Path,
    llm_config_path: Path,
    python_executable: Path,
    task_name: str = DEFAULT_WINDOWS_TASK_NAME,
    interval_minutes: int = 15,
    working_directory: Path | None = None,
) -> dict[str, Any]:
    """Create or replace the current user's Windows Scheduled Task via ``schtasks``."""
    if os.name != "nt":
        raise RuntimeError("Windows Task Scheduler requires Windows")
    definition = render_windows_task_xml(
        script_path=script_path,
        config_path=config_path,
        summary_config_path=summary_config_path,
        llm_config_path=llm_config_path,
        python_executable=python_executable,
        task_name=task_name,
        interval_minutes=interval_minutes,
        working_directory=working_directory,
        user_id=_current_windows_user_sid(),
    )
    with tempfile.TemporaryDirectory(prefix="cwp-bg-summary-task-") as tmp_dir:
        xml_path = Path(tmp_dir) / "task.xml"
        xml_path.write_text(definition, encoding="utf-16")
        result = subprocess.run(
            ["schtasks.exe", "/Create", "/TN", task_name, "/XML", str(xml_path), "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=20,
            creationflags=_CREATE_NO_WINDOW,
            check=False,
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("oem", errors="replace").strip()
        raise RuntimeError(f"schtasks /Create failed (exit {result.returncode}): {detail}")
    return {"installed": True, "task_name": task_name, "interval_minutes": interval_minutes}


def uninstall_windows_task(*, task_name: str = DEFAULT_WINDOWS_TASK_NAME) -> dict[str, Any]:
    """Delete the Windows Scheduled Task via ``schtasks``."""
    if os.name != "nt":
        raise RuntimeError("Windows Task Scheduler requires Windows")
    result = subprocess.run(
        ["schtasks.exe", "/Delete", "/TN", task_name, "/F"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("oem", errors="replace").strip()
        raise RuntimeError(f"schtasks /Delete failed (exit {result.returncode}): {detail}")
    return {"uninstalled": True, "task_name": task_name}
