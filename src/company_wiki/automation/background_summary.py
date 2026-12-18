"""Finite single-tick background LLM summary worker over existing catalog and AUTO stores.

This module runs one bounded tick per invocation (never an infinite daemon loop),
reuses ``catalog.sqlite3`` and ``automation.sqlite3`` without creating a second task
database, delegates actual summary generation to the canonical
``IncrementalReadService`` + ``IncrementalRunReceipts`` + ``ConfiguredReadingSummaries``
chain, and emits secret-free, pathless observability receipts.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
from typing import Any
from xml.etree import ElementTree as xml_et

from company_wiki.atomic_file import atomic_output
from company_wiki.file_mutex import FileMutexLockedError, os_file_mutex
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.incremental_read import (
    IncrementalReadRequest,
    IncrementalReadService,
    READING_LEVEL_SUMMARY,
    ReadLimits,
    STATE_DEFERRED,
    STATE_FAILED,
    STATE_SKIPPED,
    STATE_SUMMARIZED,
    STATE_UNCERTAIN,
)
from company_wiki.source_catalog.incremental_run_receipt import (
    IncrementalRunReceipts,
    ReadingSummaryPort,
)
from company_wiki.source_catalog.narrative_contracts import SourceRefValue
from company_wiki.source_catalog.reader import ReadOnlyCatalogReader

from .narrative_batch_request import _money
from .narrative_run_store import NarrativeRunStore
from .scheduled_summary import ConfiguredReadingSummaries


__all__ = [
    "BACKGROUND_SUMMARY_STATUS_SCHEMA",
    "BACKGROUND_SUMMARY_REPORT_SCHEMA",
    "DEFAULT_WINDOWS_TASK_NAME",
    "BackgroundWorkerSettings",
    "cooled_down_subjects",
    "install_windows_task",
    "load_background_summary_config",
    "rank_unsummarized_candidates",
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

_DEFAULT_DOCUMENT_KINDS = (
    "annual_report",
    "prospectus",
    "semi_annual_report",
    "quarterly_report",
)
_DEFAULT_MIME_TYPES = (
    "application/pdf",
    "text/html",
    "application/xhtml+xml",
    "text/plain",
)

_KIND_RANK: dict[str, int] = {
    "annual_report": 0,
    "prospectus": 1,
    "semi_annual_report": 2,
    "quarterly_report": 3,
}

_PUBLISHED_YEAR_RE = re.compile(r"^(\d{4})")
_TITLE_YEAR_RE = re.compile(r"(?<!\d)(199\d|20[0-3]\d)")
_FALLBACK_SUFFIX_RE = re.compile(r"-fb\d+-.+$")

_TRANSIENT_CODES = frozenset({
    "MODEL_RATE_LIMIT",
    "MODEL_TIMEOUT",
    "MODEL_HTTP_SERVER_ERROR",
    "MODEL_TRANSPORT_FAILED",
    "MODEL_HTTP_TRANSPORT",
    "MODEL_HTTP_INCOMPLETE",
    "MODEL_CREDENTIALS_INVALID",
    "MODEL_BUDGET_DENIED",
    "MODEL_ADMISSION_UNAVAILABLE",
    "LEASE_LOST",
})

_PREPARATION_POISON_CODES = frozenset({
    "summary_batch_NarrativeLanguageError",
    "summary_batch_SourceReadError",
    "summary_batch_NarrativeSourceGuardError",
    "summary_batch_ValueError",
    "SOURCE_LANGUAGE_TEXT_INVALID",
    "SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED",
    "SOURCE_LANGUAGE_PDF_UNAVAILABLE",
    "SOURCE_LANGUAGE_PDF_INVALID",
    "SOURCE_LANGUAGE_UNSUPPORTED_MIME",
    "SOURCE_LANGUAGE_UNSUPPORTED_SCRIPT",
    "SOURCE_LANGUAGE_UNDETERMINED",
    "SOURCE_LANGUAGE_UNSUPPORTED_TAG",
    "SOURCE_LANGUAGE_SOURCE_MISMATCH",
    "SOURCE_REF_CHANGED",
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
    daily_cap_micro_usd: int | None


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
    daily_cap = _money(daily_raw) if daily_raw is not None else None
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
        tick_seconds=_positive_float(
            worker_raw.get("tick_seconds", 600), "worker.tick_seconds"
        ),
        min_batch_remaining_seconds=_nonnegative_float(
            worker_raw.get("min_batch_remaining_seconds", 0),
            "worker.min_batch_remaining_seconds",
        ),
        candidate_scan_limit=_positive_int(
            worker_raw.get("candidate_scan_limit", 8000), "worker.candidate_scan_limit"
        ),
        failure_cooldown_days=_nonnegative_int(
            worker_raw.get("failure_cooldown_days", 7), "worker.failure_cooldown_days"
        ),
        transient_cooldown_hours=_nonnegative_int(
            worker_raw.get("transient_cooldown_hours", 6),
            "worker.transient_cooldown_hours",
        ),
        max_terminal_failures=_positive_int(
            worker_raw.get("max_terminal_failures", 2), "worker.max_terminal_failures"
        ),
        batch_max_seconds=_positive_float(raw.get("max_seconds", 360), "max_seconds"),
        daily_cap_micro_usd=daily_cap,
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
    # Multi-pass stable sort (Timsort) preserves exact tie-break precedence:
    # (-effective_year, kind_rank) ASC, published_date DESC, last_seen_at DESC, document_id ASC.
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
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _logical_run_key(run_id: Any, updated_at: Any) -> str:
    if isinstance(run_id, str) and run_id.strip():
        return _FALLBACK_SUFFIX_RE.sub("", run_id.strip())
    text = str(updated_at or "").strip()
    return text[:19] if text else "unknown"


def cooled_down_subjects(
    failed_jobs: Sequence[Mapping[str, Any]],
    *,
    now_utc: datetime | None = None,
    failure_cooldown_days: int = 7,
    transient_cooldown_hours: int = 6,
    max_terminal_failures: int = 2,
) -> set[str]:
    """Return subject IDs currently cooled down or permanently excluded from auto-retry."""
    reference = now_utc or _utc_now()
    hard_cutoff = reference - timedelta(days=failure_cooldown_days)
    transient_cutoff = reference - timedelta(hours=transient_cooldown_hours)

    latest_hard: dict[str, datetime] = {}
    hard_logical_runs: dict[str, set[str]] = {}
    latest_transient: dict[str, datetime] = {}

    for row in failed_jobs:
        subject_id = row.get("subject_id")
        if not isinstance(subject_id, str) or not subject_id.strip():
            continue
        code = row.get("last_error_code")
        ts = _parse_utc_timestamp(row.get("updated_at"))
        if isinstance(code, str) and code in _TRANSIENT_CODES:
            if ts is not None:
                prev = latest_transient.get(subject_id)
                if prev is None or ts > prev:
                    latest_transient[subject_id] = ts
        else:
            hard_logical_runs.setdefault(subject_id, set()).add(
                _logical_run_key(row.get("run_id"), row.get("updated_at"))
            )
            if ts is not None:
                prev = latest_hard.get(subject_id)
                if prev is None or ts > prev:
                    latest_hard[subject_id] = ts

    excluded: set[str] = set()
    all_subjects = set(latest_hard) | set(hard_logical_runs) | set(latest_transient)
    for subject_id in all_subjects:
        if len(hard_logical_runs.get(subject_id, ())) >= max_terminal_failures:
            excluded.add(subject_id)
            continue
        hard_ts = latest_hard.get(subject_id)
        if hard_ts is not None and hard_ts >= hard_cutoff:
            excluded.add(subject_id)
            continue
        transient_ts = latest_transient.get(subject_id)
        if transient_ts is not None and transient_ts >= transient_cutoff:
            excluded.add(subject_id)
    return excluded


def _compact_batch_record(
    run_id: str, receipt: Mapping[str, Any], *, resumed: bool = False
) -> dict[str, Any]:
    items_out: list[dict[str, Any]] = []
    for item in receipt.get("items") or []:
        if not isinstance(item, dict):
            continue
        source_ref = item.get("source_ref")
        doc_id = (
            source_ref.get("document_id")
            if isinstance(source_ref, dict) and isinstance(source_ref.get("document_id"), str)
            else None
        )
        items_out.append(
            {
                "document_id": doc_id,
                "state": item.get("state"),
                "reused": bool(item.get("reused", False)),
                "reason_codes": [
                    str(code) for code in (item.get("reason_codes") or []) if code
                ],
            }
        )
    usage_raw = receipt.get("usage")
    usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
    record: dict[str, Any] = {
        "run_id": run_id,
        "items": items_out,
        "cost_usd": str(usage.get("cost_usd", "0")),
        "tokens": int(usage.get("tokens", 0) or 0),
        "model_requests": int(usage.get("model_requests", 0) or 0),
    }
    if resumed:
        record["resumed"] = True
    return record


def _load_resumable_read_request(
    runs_dir: Path, run_id: str
) -> IncrementalReadRequest | None:
    """Load the exact saved IncrementalReadRequest for an unfinished primary run."""
    if not run_id or _FALLBACK_SUFFIX_RE.search(run_id):
        return None
    receipt_path = runs_dir / (
        hashlib.sha256(run_id.encode("utf-8")).hexdigest() + ".json"
    )
    if not receipt_path.is_file():
        return None
    try:
        record = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("request"), dict):
        return None
    try:
        saved_request = IncrementalReadRequest.from_dict(record["request"])
    except (ValueError, KeyError, TypeError):
        return None
    if saved_request.run_id != run_id:
        return None
    return saved_request


def _receipt_items_and_flags(
    receipt: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], bool, bool]:
    batch_items = [
        item for item in (receipt.get("items") or []) if isinstance(item, dict)
    ]
    usage_raw = receipt.get("usage")
    usage_dict: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
    summary_batch_raw = usage_dict.get("summary_batch")
    summary_batch_usage: dict[str, Any] = (
        summary_batch_raw if isinstance(summary_batch_raw, dict) else {}
    )
    lock_contended = (
        summary_batch_usage.get("error") == "summary_batch_FileMutexLockedError"
        or any(
            "summary_batch_FileMutexLockedError"
            in [str(c) for c in (item.get("reason_codes") or [])]
            for item in batch_items
        )
    )
    daily_exceeded = (
        summary_batch_usage.get("error") == "daily_summary_budget_exceeded"
        or any(
            "daily_summary_budget_exceeded"
            in [str(c) for c in (item.get("reason_codes") or [])]
            for item in batch_items
        )
    )
    return batch_items, lock_contended, daily_exceeded


def _is_preparation_poison_code(code: Any) -> bool:
    if not isinstance(code, str) or not code:
        return False
    return code in _PREPARATION_POISON_CODES or code.startswith("SOURCE_LANGUAGE_")


def _is_preparation_batch_abort(
    receipt: Mapping[str, Any], batch_items: Sequence[Mapping[str, Any]]
) -> bool:
    """True when a batch aborted before model execution due to a per-document source defect."""
    if not batch_items:
        return False
    if not all(item.get("state") in {STATE_FAILED, STATE_UNCERTAIN} for item in batch_items):
        return False
    usage_raw = receipt.get("usage")
    usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
    if int(usage.get("model_requests", 0) or 0) > 0 or int(usage.get("tokens", 0) or 0) > 0:
        return False
    summary_batch = usage.get("summary_batch")
    if isinstance(summary_batch, dict) and _is_preparation_poison_code(summary_batch.get("error")):
        return True
    return any(
        _is_preparation_poison_code(code)
        for item in batch_items
        for code in (item.get("reason_codes") or ())
    )


def _extract_singleton_prep_failures(
    batches: Sequence[Mapping[str, Any]], *, fallback_ts: str
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for batch in batches:
        if not isinstance(batch, Mapping):
            continue
        items = batch.get("items")
        if not isinstance(items, list) or len(items) != 1:
            continue
        item = items[0]
        if not isinstance(item, Mapping):
            continue
        if item.get("state") not in {STATE_FAILED, STATE_UNCERTAIN}:
            continue
        doc_id = item.get("document_id")
        if not isinstance(doc_id, str) or not doc_id.strip():
            continue
        poison_code = next(
            (str(c) for c in (item.get("reason_codes") or ()) if _is_preparation_poison_code(c)),
            None,
        )
        if poison_code is None:
            continue
        rows.append(
            {
                "subject_id": doc_id,
                "last_error_code": poison_code,
                "run_id": str(batch.get("run_id") or ""),
                "updated_at": fallback_ts,
            }
        )
    return rows


def _read_preparation_failure_rows(runs_path: Path) -> list[dict[str, Any]]:
    """Read historical singleton preparation failures from existing background-summary-runs.jsonl."""
    if not runs_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with runs_path.open("r", encoding="utf-8", errors="ignore") as stream:
            for line in stream:
                text = line.strip()
                if not text:
                    continue
                try:
                    entry = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                batches = entry.get("batches")
                if not isinstance(batches, list) or not batches:
                    continue
                tick_ts = str(entry.get("finished_at") or entry.get("started_at") or "")
                rows.extend(_extract_singleton_prep_failures(batches, fallback_ts=tick_ts))
    except OSError:
        return []
    return rows


def _persist_tick_observability(catalog_dir: Path, payload: dict[str, Any]) -> None:
    status_path = catalog_dir / "background-summary-status.json"
    runs_path = catalog_dir / "background-summary-runs.jsonl"
    with atomic_output(status_path, mode="w", encoding="utf-8", sync=True) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with runs_path.open("a", encoding="utf-8") as log_stream:
        log_stream.write(line)


def _batch_owner_busy(automation_db: Path) -> bool:
    """Non-blocking probe for ``automation.sqlite3.batch-owner.lock`` without creating it."""
    lock_path = automation_db.with_name(automation_db.name + ".batch-owner.lock")
    try:
        with os_file_mutex(lock_path, timeout_seconds=0.1, create=False):
            return False
    except FileNotFoundError:
        return False
    except FileMutexLockedError:
        return True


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
    summary_owner: ReadingSummaryPort | None = None,
    read_executor: Callable[[IncrementalReadRequest], dict[str, Any]] | None = None,
    resume_executor: Callable[[IncrementalReadRequest], dict[str, Any]] | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Execute one finite background summarization tick."""
    resolved_config = config_path.resolve(strict=True)
    resolved_summary_cfg = summary_config_path.resolve(strict=True)
    resolved_llm_cfg = llm_config_path.resolve(strict=True)
    project_root = resolved_config.parents[1]
    catalog_config = load_catalog_config(resolved_config, project_root=project_root)
    auto_db = (automation_db or (catalog_config.catalog_dir / "automation.sqlite3")).resolve()
    _, settings = load_background_summary_config(resolved_summary_cfg)

    eff_batch_size = (
        _positive_int(batch_size, "batch_size")
        if batch_size is not None
        else settings.batch_size
    )
    eff_max_batches = (
        _positive_int(max_batches, "max_batches")
        if max_batches is not None
        else settings.max_batches_per_tick
    )
    eff_tick_seconds = (
        _positive_float(tick_seconds, "tick_seconds")
        if tick_seconds is not None
        else settings.tick_seconds
    )

    started_utc = now_fn()
    started_mono = monotonic_fn()
    tick_id = f"bg-tick-{started_utc.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"

    def _run_body() -> dict[str, Any]:
        runs_dir = catalog_config.catalog_dir / "reading-runs"
        unfinished_runs = NarrativeRunStore.read_unfinished_runs(
            auto_db, run_id_prefix="bg-sum-"
        )
        resumable_runs: list[tuple[dict[str, Any], IncrementalReadRequest]] = []
        blocked_unfinished_subjects: set[str] = set()
        with ReadOnlyCatalogReader(catalog_config.database_path) as reader:
            raw_candidates = reader.candidate_reads.unsummarized_core_filings(
                document_kinds=settings.document_kinds,
                mime_types=settings.mime_types,
                limit=settings.candidate_scan_limit,
            )
            for run_info in unfinished_runs:
                u_run_id = str(run_info["run_id"])
                u_subjects = tuple(str(s) for s in (run_info.get("subject_ids") or ()))
                saved_req = _load_resumable_read_request(runs_dir, u_run_id)
                if saved_req is not None:
                    source_triples = tuple(
                        (ref.document_id, ref.source_id, ref.content_sha256)
                        for ref in saved_req.sources
                    )
                    if reader.candidate_reads.all_sources_have_visible_narrative_bundle(
                        source_triples
                    ):
                        continue
                    resumable_runs.append((run_info, saved_req))
                else:
                    blocked_unfinished_subjects.update(u_subjects)
        unsummarized_ids = {str(row["document_id"]) for row in raw_candidates}
        ranked = rank_unsummarized_candidates(raw_candidates, now_utc=started_utc)
        runs_log_path = catalog_config.catalog_dir / "background-summary-runs.jsonl"
        historical_prep_failures = _read_preparation_failure_rows(runs_log_path)
        failed_jobs = [
            *NarrativeRunStore.read_failed_narrative_jobs(auto_db),
            *historical_prep_failures,
        ]
        cooled_down = cooled_down_subjects(
            failed_jobs,
            now_utc=started_utc,
            failure_cooldown_days=settings.failure_cooldown_days,
            transient_cooldown_hours=settings.transient_cooldown_hours,
            max_terminal_failures=settings.max_terminal_failures,
        )

        counts = {
            STATE_SUMMARIZED: 0,
            STATE_SKIPPED: 0,
            STATE_DEFERRED: 0,
            STATE_FAILED: 0,
            STATE_UNCERTAIN: 0,
        }
        daily_cap = settings.daily_cap_micro_usd
        daily_cap_usd = _format_micro_usd(daily_cap) if daily_cap is not None else None

        if dry_run:
            spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
            pending_resume_run_ids = [
                str(info["run_id"]) for info, _ in resumable_runs
            ]
            resume_subjects = {
                subject
                for info, req in resumable_runs
                for subject in (
                    *(str(s) for s in (info.get("subject_ids") or ())),
                    *(ref.document_id for ref in req.sources),
                )
            }
            excluded_dry = cooled_down | blocked_unfinished_subjects | resume_subjects
            eligible = [
                row for row in ranked if str(row["document_id"]) not in excluded_dry
            ]
            selected = eligible[:eff_batch_size]
            if daily_cap is not None and daily_cap - spent_today <= 0:
                dry_stop = "daily_summary_budget_exceeded"
            elif not pending_resume_run_ids and not selected:
                dry_stop = "queue_empty"
            else:
                dry_stop = "dry_run"
            finished_utc = now_fn()
            return {
                "schema_version": BACKGROUND_SUMMARY_STATUS_SCHEMA,
                "tick_id": tick_id,
                "started_at": _utc_iso(started_utc),
                "finished_at": _utc_iso(finished_utc),
                "dry_run": True,
                "status": "dry_run",
                "stop_reason": dry_stop,
                "batches_executed": 0,
                "counts": counts,
                "pending_resume_run_ids": pending_resume_run_ids,
                "selected_document_ids": [str(row["document_id"]) for row in selected],
                "daily_spent_micro_usd": spent_today,
                "daily_cap_micro_usd": daily_cap,
                "daily_spent_usd": _format_micro_usd(spent_today),
                "daily_cap_usd": daily_cap_usd,
                "unsummarized_remaining": len(raw_candidates),
                "eligible_count": len(eligible),
                "cooled_down_count": len(cooled_down & unsummarized_ids),
                "batches": [],
            }

        owner: ReadingSummaryPort = summary_owner or ConfiguredReadingSummaries()
        args_ns = argparse.Namespace(
            llm_config=resolved_llm_cfg,
            llm_provider=llm_provider,
            summary_batch_config=resolved_summary_cfg,
            work_dir=work_dir,
            allow_local_model_http=allow_local_model_http,
        )

        attempted_this_tick: set[str] = set()
        batches_out: list[dict[str, Any]] = []
        stop_reason = "max_batches_reached"
        last_spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
        budget_checked_dirty = False
        halt_tick = False

        need_receipts = (read_executor is None) or (
            bool(resumable_runs) and resume_executor is None
        )
        catalog: SourceCatalog | None = None
        receipts: IncrementalRunReceipts | None = None
        if need_receipts:
            catalog = SourceCatalog(catalog_config)
            service = IncrementalReadService(catalog=catalog)
            receipts = IncrementalRunReceipts(
                service,
                directory=runs_dir,
                automation_db=auto_db,
                summary_owner=owner,
            )

        try:
            # Phase 1: auto-resume interrupted primary bg-sum-* runs before picking fresh docs.
            for run_info, saved_request in resumable_runs:
                if len(batches_out) >= eff_max_batches:
                    stop_reason = "max_batches_reached"
                    halt_tick = True
                    break
                if budget_checked_dirty:
                    last_spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
                    budget_checked_dirty = False
                if daily_cap is not None and daily_cap - last_spent_today <= 0:
                    stop_reason = "daily_summary_budget_exceeded"
                    halt_tick = True
                    break

                remaining_tick_seconds = eff_tick_seconds - (monotonic_fn() - started_mono)
                if not batches_out:
                    if remaining_tick_seconds <= 0:
                        stop_reason = "tick_time_budget_reached"
                        halt_tick = True
                        break
                elif (
                    remaining_tick_seconds <= 0
                    or remaining_tick_seconds < settings.min_batch_remaining_seconds
                ):
                    stop_reason = "tick_time_budget_reached"
                    halt_tick = True
                    break

                if resume_executor is None and _batch_owner_busy(auto_db):
                    stop_reason = "batch_owner_busy"
                    halt_tick = True
                    break

                u_run_id = saved_request.run_id
                resumed_subjects = {
                    *(str(s) for s in (run_info.get("subject_ids") or ())),
                    *(ref.document_id for ref in saved_request.sources),
                }
                effective_resume_seconds = min(
                    settings.batch_max_seconds, remaining_tick_seconds
                )

                if resume_executor is not None:
                    receipt = resume_executor(saved_request)
                else:
                    assert receipts is not None

                    def _resume_summary_runner(
                        *,
                        _max_seconds: float = float(effective_resume_seconds),
                        **kwargs: Any,
                    ) -> dict[str, Any]:
                        return owner.run(
                            args_ns,
                            resolved_config,
                            _max_seconds,
                            auto_db,
                            **kwargs,
                        )

                    receipt = receipts.resume_existing(
                        saved_request,
                        summary_runner=_resume_summary_runner,
                        new_summary_configured=True,
                    )

                batch_items, lock_contended, daily_exceeded = _receipt_items_and_flags(
                    receipt
                )
                if lock_contended:
                    stop_reason = "batch_owner_busy"
                    halt_tick = True
                    break

                resume_status = receipt.get("resume_status")
                if resume_status != "resumed":
                    if (
                        resume_status == "ledger_unavailable"
                        and resume_executor is None
                        and _batch_owner_busy(auto_db)
                    ):
                        stop_reason = "batch_owner_busy"
                        halt_tick = True
                        break
                    _logger.warning(
                        "Skipping unresumable unfinished run %s (resume_status=%s)",
                        u_run_id,
                        resume_status,
                    )
                    blocked_unfinished_subjects.update(resumed_subjects)
                    continue

                usage_raw = receipt.get("usage")
                usage_dict: dict[str, Any] = (
                    usage_raw if isinstance(usage_raw, dict) else {}
                )
                reused_only_noop = (
                    bool(batch_items)
                    and all(bool(item.get("reused", False)) for item in batch_items)
                    and usage_dict.get("summary_batch") is None
                )
                if reused_only_noop:
                    attempted_this_tick.update(resumed_subjects)
                    continue

                budget_checked_dirty = True
                attempted_this_tick.update(resumed_subjects)
                for item in batch_items:
                    if bool(item.get("reused", False)):
                        continue
                    state = str(item.get("state") or "")
                    if state in counts:
                        counts[state] += 1
                batches_out.append(
                    _compact_batch_record(u_run_id, receipt, resumed=True)
                )

                if daily_exceeded:
                    stop_reason = "daily_summary_budget_exceeded"
                    halt_tick = True
                    break

                if batch_items and all(
                    item.get("state") in {STATE_FAILED, STATE_UNCERTAIN}
                    for item in batch_items
                ):
                    summary_batch_meta = usage_dict.get("summary_batch")
                    summary_batch_err = (
                        summary_batch_meta.get("error")
                        if isinstance(summary_batch_meta, dict)
                        else None
                    )
                    if _is_preparation_poison_code(summary_batch_err):
                        _logger.warning(
                            "Quarantining failing resumed run %s (error=%s); continuing to remaining work",
                            u_run_id,
                            summary_batch_err,
                        )
                        blocked_unfinished_subjects.update(resumed_subjects)
                        continue
                    stop_reason = "batch_failed"
                    halt_tick = True
                    break

            # Phase 2: process fresh unsummarized candidates with remaining tick budget.
            while not halt_tick and len(batches_out) < eff_max_batches:
                if budget_checked_dirty:
                    last_spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
                    budget_checked_dirty = False
                if daily_cap is not None and daily_cap - last_spent_today <= 0:
                    stop_reason = "daily_summary_budget_exceeded"
                    break

                remaining_tick_seconds = eff_tick_seconds - (monotonic_fn() - started_mono)
                if not batches_out:
                    if remaining_tick_seconds <= 0:
                        stop_reason = "tick_time_budget_reached"
                        break
                elif (
                    remaining_tick_seconds <= 0
                    or remaining_tick_seconds < settings.min_batch_remaining_seconds
                ):
                    stop_reason = "tick_time_budget_reached"
                    break

                batch_rows = [
                    row
                    for row in ranked
                    if str(row["document_id"]) not in cooled_down
                    and str(row["document_id"]) not in attempted_this_tick
                    and str(row["document_id"]) not in blocked_unfinished_subjects
                ][:eff_batch_size]
                if not batch_rows:
                    stop_reason = "queue_empty"
                    break

                if read_executor is None and _batch_owner_busy(auto_db):
                    stop_reason = "batch_owner_busy"
                    break

                source_refs = tuple(
                    SourceRefValue.from_dict(
                        {
                            "schema_version": "2.0",
                            "document_id": str(row["document_id"]),
                            "source_id": str(row["primary_source_id"]),
                            "content_sha256": str(row["content_sha256"]),
                            "byte_size": int(row["byte_size"]),
                            "mime_type": str(row["mime_type"]),
                        }
                    )
                    for row in batch_rows
                )
                def _dispatch_refs(
                    refs: tuple[SourceRefValue, ...], max_sec: float
                ) -> tuple[str, dict[str, Any]]:
                    b_now = now_fn()
                    b_run_id = (
                        f"bg-sum-{b_now.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"
                    )
                    b_request = IncrementalReadRequest(
                        run_id=b_run_id,
                        reading_level=READING_LEVEL_SUMMARY,
                        sources=refs,
                        limits=ReadLimits(
                            max_sources=len(refs),
                            max_seconds=float(max_sec),
                        ),
                    )
                    if read_executor is not None:
                        return b_run_id, read_executor(b_request)
                    assert receipts is not None

                    def _summary_runner(
                        *,
                        _max_seconds: float = float(b_request.limits.max_seconds),
                        **kwargs: Any,
                    ) -> dict[str, Any]:
                        return owner.run(
                            args_ns,
                            resolved_config,
                            _max_seconds,
                            auto_db,
                            **kwargs,
                        )

                    return b_run_id, receipts.read(
                        b_request,
                        summary_runner=_summary_runner,
                        new_summary_configured=True,
                    )

                effective_batch_seconds = min(
                    settings.batch_max_seconds, remaining_tick_seconds
                )
                run_id, receipt = _dispatch_refs(source_refs, effective_batch_seconds)
                batch_items, lock_contended, daily_exceeded = _receipt_items_and_flags(
                    receipt
                )
                if lock_contended:
                    stop_reason = "batch_owner_busy"
                    break

                budget_checked_dirty = True
                for ref in source_refs:
                    attempted_this_tick.add(ref.document_id)

                if len(source_refs) > 1 and _is_preparation_batch_abort(
                    receipt, batch_items
                ):
                    # One unreadable/unsupported document aborted batch preparation
                    # before any model call. Bisect so healthy siblings still succeed
                    # and only the poison singleton(s) enter failure cooldown.
                    mid = len(source_refs) // 2
                    pending_slices: list[tuple[SourceRefValue, ...]] = [
                        source_refs[:mid],
                        source_refs[mid:],
                    ]
                    slice_outcomes: list[dict[str, Any]] = []
                    aborted_early = False
                    while pending_slices:
                        sub_refs = pending_slices.pop(0)
                        if daily_cap is not None:
                            last_spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
                            if daily_cap - last_spent_today <= 0:
                                stop_reason = "daily_summary_budget_exceeded"
                                aborted_early = True
                                break
                        rem_sec = eff_tick_seconds - (monotonic_fn() - started_mono)
                        if rem_sec <= 0:
                            stop_reason = "tick_time_budget_reached"
                            aborted_early = True
                            break
                        sub_run_id, sub_receipt = _dispatch_refs(
                            sub_refs, min(settings.batch_max_seconds, rem_sec)
                        )
                        sub_items, sub_lock, sub_daily = _receipt_items_and_flags(
                            sub_receipt
                        )
                        if sub_lock:
                            stop_reason = "batch_owner_busy"
                            aborted_early = True
                            break
                        if len(sub_refs) > 1 and _is_preparation_batch_abort(
                            sub_receipt, sub_items
                        ):
                            sub_mid = len(sub_refs) // 2
                            pending_slices[0:0] = [sub_refs[:sub_mid], sub_refs[sub_mid:]]
                            continue
                        for item in sub_items:
                            state = str(item.get("state") or "")
                            if state in counts:
                                counts[state] += 1
                            slice_outcomes.append(item)
                        batches_out.append(_compact_batch_record(sub_run_id, sub_receipt))
                        if sub_daily:
                            stop_reason = "daily_summary_budget_exceeded"
                            aborted_early = True
                            break
                    if aborted_early:
                        break
                    if slice_outcomes and all(
                        item.get("state") in {STATE_FAILED, STATE_UNCERTAIN}
                        for item in slice_outcomes
                    ):
                        stop_reason = "batch_failed"
                        break
                    continue

                for item in batch_items:
                    state = str(item.get("state") or "")
                    if state in counts:
                        counts[state] += 1
                batches_out.append(_compact_batch_record(run_id, receipt))

                if daily_exceeded:
                    stop_reason = "daily_summary_budget_exceeded"
                    break

                if batch_items and all(
                    item.get("state") in {STATE_FAILED, STATE_UNCERTAIN}
                    for item in batch_items
                ):
                    stop_reason = "batch_failed"
                    break
        finally:
            if catalog is not None:
                catalog.close()

        finished_utc = now_fn()
        if batches_out:
            final_spent = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
            with ReadOnlyCatalogReader(catalog_config.database_path) as post_reader:
                remaining_rows = post_reader.candidate_reads.unsummarized_core_filings(
                    document_kinds=settings.document_kinds,
                    mime_types=settings.mime_types,
                    limit=settings.candidate_scan_limit,
                )
            in_tick_prep_failures = _extract_singleton_prep_failures(
                batches_out, fallback_ts=_utc_iso(finished_utc)
            )
            post_failed = [
                *NarrativeRunStore.read_failed_narrative_jobs(auto_db),
                *historical_prep_failures,
                *in_tick_prep_failures,
            ]
            post_cooled = cooled_down_subjects(
                post_failed,
                now_utc=finished_utc,
                failure_cooldown_days=settings.failure_cooldown_days,
                transient_cooldown_hours=settings.transient_cooldown_hours,
                max_terminal_failures=settings.max_terminal_failures,
            )
            remaining_ids = {str(row["document_id"]) for row in remaining_rows}
            remaining_count = len(remaining_rows)
            cooled_count = len(post_cooled & remaining_ids)
        else:
            final_spent = last_spent_today
            remaining_count = len(raw_candidates)
            cooled_count = len(cooled_down & unsummarized_ids)

        if not batches_out and stop_reason in {
            "daily_summary_budget_exceeded",
            "queue_empty",
            "tick_time_budget_reached",
            "batch_owner_busy",
        }:
            tick_status = stop_reason
        elif (
            stop_reason == "batch_failed"
            and counts[STATE_SUMMARIZED] == 0
            and counts[STATE_SKIPPED] == 0
        ):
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
            "batches_executed": len(batches_out),
            "counts": counts,
            "daily_spent_micro_usd": final_spent,
            "daily_cap_micro_usd": daily_cap,
            "daily_spent_usd": _format_micro_usd(final_spent),
            "daily_cap_usd": daily_cap_usd,
            "unsummarized_remaining": remaining_count,
            "cooled_down_count": cooled_count,
            "batches": batches_out,
        }
        if tick_status != "batch_owner_busy":
            _persist_tick_observability(catalog_config.catalog_dir, payload)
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
        spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
        daily_cap = settings.daily_cap_micro_usd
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
            "daily_cap_usd": _format_micro_usd(daily_cap) if daily_cap is not None else None,
            "batches": [],
        }


def read_background_summary_status(
    *,
    config_path: Path,
    summary_config_path: Path,
    automation_db: Path | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Pure read-only status summary for the decoupled background summary worker."""
    resolved_config = config_path.resolve(strict=True)
    resolved_summary_cfg = summary_config_path.resolve(strict=True)
    project_root = resolved_config.parents[1]
    catalog_config = load_catalog_config(resolved_config, project_root=project_root)
    auto_db = (automation_db or (catalog_config.catalog_dir / "automation.sqlite3")).resolve()
    _, settings = load_background_summary_config(resolved_summary_cfg)
    observed = now_fn()

    spent_today = NarrativeRunStore.read_daily_charged_micro_usd(auto_db)
    daily_cap = settings.daily_cap_micro_usd
    unfinished_runs = NarrativeRunStore.read_unfinished_runs(
        auto_db, run_id_prefix="bg-sum-"
    )
    runs_dir = catalog_config.catalog_dir / "reading-runs"

    unsummarized_rows: list[dict[str, Any]] = []
    visible_unfinished_ids: list[str] = []
    if catalog_config.database_path.exists():
        with ReadOnlyCatalogReader(catalog_config.database_path) as reader:
            unsummarized_rows = reader.candidate_reads.unsummarized_core_filings(
                document_kinds=settings.document_kinds,
                mime_types=settings.mime_types,
                limit=settings.candidate_scan_limit,
            )
            for run_info in unfinished_runs:
                u_run_id = str(run_info["run_id"])
                saved_req = _load_resumable_read_request(runs_dir, u_run_id)
                if saved_req is not None:
                    source_triples = tuple(
                        (ref.document_id, ref.source_id, ref.content_sha256)
                        for ref in saved_req.sources
                    )
                    if reader.candidate_reads.all_sources_have_visible_narrative_bundle(
                        source_triples
                    ):
                        continue
                visible_unfinished_ids.append(u_run_id)
    else:
        visible_unfinished_ids = [str(r["run_id"]) for r in unfinished_runs]

    by_kind: dict[str, int] = {}
    for row in unsummarized_rows:
        kind = str(row.get("document_kind") or "unknown")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    unsummarized_ids = {str(row["document_id"]) for row in unsummarized_rows}

    failed_jobs = [
        *NarrativeRunStore.read_failed_narrative_jobs(auto_db),
        *_read_preparation_failure_rows(
            catalog_config.catalog_dir / "background-summary-runs.jsonl"
        ),
    ]
    cooled_down = cooled_down_subjects(
        failed_jobs,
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
        "daily_cap_usd": _format_micro_usd(daily_cap) if daily_cap is not None else None,
        "unsummarized_total": len(unsummarized_rows),
        "unsummarized_by_kind": by_kind,
        "cooled_down_count": len(cooled_down & unsummarized_ids),
        "unfinished_run_ids": visible_unfinished_ids,
        "last_tick": last_tick,
    }


def _xml_node(
    parent: xml_et.Element,
    name: str,
    text: str | None = None,
    **attributes: str,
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
    if sibling.is_file():
        return sibling
    return abs_path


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
    boundary = start_boundary or (
        datetime.now().replace(microsecond=0) + timedelta(minutes=1)
    ).isoformat()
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

    settings = _xml_node(task, "Settings")
    for field_name, field_value in (
        ("MultipleInstancesPolicy", "IgnoreNew"),
        ("DisallowStartIfOnBatteries", "false"),
        ("StopIfGoingOnBatteries", "false"),
        ("StartWhenAvailable", "true"),
        ("RunOnlyIfIdle", "false"),
        ("ExecutionTimeLimit", "PT30M"),
        ("Enabled", "true"),
    ):
        _xml_node(settings, field_name, field_value)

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
    sid = _current_windows_user_sid()
    definition = render_windows_task_xml(
        script_path=script_path,
        config_path=config_path,
        summary_config_path=summary_config_path,
        llm_config_path=llm_config_path,
        python_executable=python_executable,
        task_name=task_name,
        interval_minutes=interval_minutes,
        working_directory=working_directory,
        user_id=sid,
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
    return {
        "installed": True,
        "task_name": task_name,
        "interval_minutes": interval_minutes,
    }


def uninstall_windows_task(
    *, task_name: str = DEFAULT_WINDOWS_TASK_NAME
) -> dict[str, Any]:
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
