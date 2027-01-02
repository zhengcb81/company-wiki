"""Read-only multi-window background LLM telemetry and stuck-health diagnostics.

Reads strictly in read-only mode from ``.source_catalog/automation.sqlite3``,
``.source_catalog/source_catalog.sqlite3`` (via ``ReadOnlyCatalogReader``),
``.source_catalog/background-summary-status.json``, and non-secret model config.
Emits zero host paths and zero credentials.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.reader import ReadOnlyCatalogReader

from .model_switches import is_provider_disabled
from .summary_store import SummaryLedger

__all__ = [
    "BACKGROUND_LLM_TELEMETRY_SCHEMA",
    "read_background_llm_telemetry",
]

BACKGROUND_LLM_TELEMETRY_SCHEMA = "cwp-bg-llm-telemetry/1"

_WINDOW_DAYS: dict[str, int] = {
    "today": 1,
    "7d": 7,
    "30d": 30,
}
_STALE_IN_FLIGHT_SECONDS = 900.0   # 15 minutes in reserved/running -> stuck
_STALE_HEARTBEAT_SECONDS = 3600.0  # 60 minutes without a tick while backlog exists -> warning


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: Any) -> datetime | None:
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


def _micro_to_usd(micro_usd: int) -> float:
    return round(max(0, int(micro_usd)) / 1_000_000.0, 6)


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _load_configured_providers(
    project_root: Path,
    raw_summary_cfg: dict[str, Any],
    *,
    switches_path: Path | None,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Read non-secret configured providers & model IDs from config/models.yaml + pricing_by_provider."""
    import yaml

    models_yaml = project_root / "config" / "models.yaml"
    models_map: dict[str, str] = {}
    if models_yaml.is_file():
        try:
            loaded = yaml.safe_load(models_yaml.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("providers"), dict):
                for prov, spec in loaded["providers"].items():
                    if isinstance(prov, str) and isinstance(spec, dict) and isinstance(spec.get("model"), str):
                        models_map[prov.strip().lower()] = spec["model"].strip()
        except (OSError, yaml.YAMLError):
            pass

    pricing_providers = raw_summary_cfg.get("pricing_by_provider")
    ordered_names: list[str] = []
    if isinstance(pricing_providers, dict):
        for name in pricing_providers:
            if isinstance(name, str) and name.strip():
                norm = name.strip().lower()
                if norm not in ordered_names:
                    ordered_names.append(norm)
    if not ordered_names:
        ordered_names = ["minimax", "glm", "mimo"]

    result: list[dict[str, Any]] = []
    for prov in ordered_names:
        result.append({
            "provider": prov,
            "model_id": models_map.get(prov, prov),
            "disabled": is_provider_disabled(
                prov, worker="company_wiki", switches_path=switches_path, now=now_utc
            ),
        })
    return result


def read_background_llm_telemetry(
    *,
    config_path: Path,
    summary_config_path: Path,
    window: str = "today",
    automation_db: Path | None = None,
    switches_path: Path | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Pure read-only multi-window telemetry and stuck diagnosis for company-wiki background LLM."""
    from .background_summary import cooled_down_subjects, load_background_summary_config

    norm_window = window if window in _WINDOW_DAYS else "today"
    window_days = _WINDOW_DAYS[norm_window]

    resolved_config = config_path.resolve(strict=True)
    resolved_summary_cfg = summary_config_path.resolve(strict=True)
    project_root = resolved_config.parents[1]
    catalog_config = load_catalog_config(resolved_config, project_root=project_root)
    auto_db = (automation_db or (catalog_config.catalog_dir / "automation.sqlite3")).resolve()
    raw_cfg, settings = load_background_summary_config(resolved_summary_cfg)
    observed = now_fn().astimezone(timezone.utc)

    today_start_dt = observed.replace(hour=0, minute=0, second=0, microsecond=0)
    window_start_dt = today_start_dt - timedelta(days=window_days - 1)
    window_start_iso = _utc_iso(window_start_dt)
    recent_1h_iso = _utc_iso(observed - timedelta(hours=1))

    # Build ordered list of UTC dates in window so chart has zero gaps.
    date_keys = [
        (window_start_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range(window_days)
    ]
    daily_map: dict[str, dict[str, Any]] = {
        day: {
            "date": day,
            "docs_succeeded": 0,
            "docs_skipped": 0,
            "docs_failed": 0,
            "llm_calls": 0,
            "llm_succeeded": 0,
            "llm_failed": 0,
            "rate_limited": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "provider_calls": {},
        }
        for day in date_keys
    }

    # Unsummarized backlog from source_catalog.sqlite3
    unsummarized_rows: list[dict[str, Any]] = []
    if catalog_config.database_path.is_file():
        try:
            with ReadOnlyCatalogReader(catalog_config.database_path) as reader:
                unsummarized_rows = reader.candidate_reads.unsummarized_core_filings(
                    document_kinds=settings.document_kinds,
                    mime_types=settings.mime_types,
                    limit=settings.candidate_scan_limit,
                )
        except sqlite3.Error:
            unsummarized_rows = []
    unsummarized_by_kind: dict[str, int] = {}
    for row in unsummarized_rows:
        kind = str(row.get("document_kind") or "unknown")
        unsummarized_by_kind[kind] = unsummarized_by_kind.get(kind, 0) + 1
    unsummarized_ids = {str(row["document_id"]) for row in unsummarized_rows}
    cooled_down = cooled_down_subjects(
        SummaryLedger.read_failed_documents(auto_db),
        now_utc=observed,
        failure_cooldown_days=settings.failure_cooldown_days,
        transient_cooldown_hours=settings.transient_cooldown_hours,
        max_terminal_failures=settings.max_terminal_failures,
    )
    cooled_down_remaining = len(cooled_down & unsummarized_ids)
    eligible_remaining = max(0, len(unsummarized_rows) - cooled_down_remaining)

    # Read last tick snapshot (sanitized: no host paths)
    last_tick: dict[str, Any] | None = None
    status_file = catalog_config.catalog_dir / "background-summary-status.json"
    if status_file.is_file():
        try:
            loaded = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                last_tick = {
                    "tick_id": loaded.get("tick_id"),
                    "started_at": loaded.get("started_at"),
                    "finished_at": loaded.get("finished_at"),
                    "status": loaded.get("status"),
                    "stop_reason": loaded.get("stop_reason"),
                    "batches_executed": loaded.get("batches_executed", 0),
                    "counts": loaded.get("counts") if isinstance(loaded.get("counts"), dict) else {},
                    "unsummarized_remaining": loaded.get("unsummarized_remaining"),
                    "cooled_down_count": loaded.get("cooled_down_count"),
                }
        except (OSError, ValueError):
            last_tick = None

    # Default accumulators
    today_spent_micro = SummaryLedger.read_daily_charged_micro_usd(auto_db, now=observed)
    daily_cap_micro = settings.daily_cap_micro_usd

    doc_window_counts = {"succeeded": 0, "skipped": 0, "failed": 0, "uncertain": 0, "running": 0}
    all_time_succeeded = 0
    all_time_failed = 0
    in_flight_llm_count = 0
    in_flight_doc_count = 0
    oldest_in_flight_dt: datetime | None = None
    last_db_activity_dt: datetime | None = None

    llm_totals = {
        "total_calls": 0,
        "succeeded": 0,
        "failed": 0,
        "unknown": 0,
        "in_flight": 0,
        "rate_limited": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "charged_micro_usd": 0,
        "reserved_micro_usd": 0,
    }
    models_out: list[dict[str, Any]] = []
    error_breakdown: list[dict[str, Any]] = []
    recent_items: list[dict[str, Any]] = []
    recent_1h_calls = 0
    recent_1h_failures = 0

    if auto_db.is_file():
        conn = _connect_ro(auto_db)
        try:
            tables = {
                str(r[0])
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "summary_ledger" in tables:
                # All-time totals + live running docs
                for r in conn.execute(
                    "SELECT status, COUNT(*) AS cnt FROM summary_ledger GROUP BY status"
                ).fetchall():
                    st = str(r["status"] or "")
                    cnt = int(r["cnt"] or 0)
                    if st == "succeeded":
                        all_time_succeeded = cnt
                    elif st == "failed":
                        all_time_failed = cnt
                    elif st == "running":
                        in_flight_doc_count = cnt

                row_oldest_doc = conn.execute(
                    "SELECT MIN(updated_at) AS oldest_ts FROM summary_ledger WHERE status = 'running'"
                ).fetchone()
                if row_oldest_doc and row_oldest_doc["oldest_ts"]:
                    dt = _parse_iso(row_oldest_doc["oldest_ts"])
                    if dt is not None and (oldest_in_flight_dt is None or dt < oldest_in_flight_dt):
                        oldest_in_flight_dt = dt

                row_last_doc = conn.execute(
                    "SELECT MAX(updated_at) AS latest_ts FROM summary_ledger"
                ).fetchone()
                if row_last_doc and row_last_doc["latest_ts"]:
                    dt = _parse_iso(row_last_doc["latest_ts"])
                    if dt is not None and (last_db_activity_dt is None or dt > last_db_activity_dt):
                        last_db_activity_dt = dt

                # Window document counts & daily series
                for r in conn.execute(
                    """
                    SELECT SUBSTR(updated_at, 1, 10) AS day, status, COUNT(*) AS cnt
                    FROM summary_ledger
                    WHERE updated_at >= ?
                    GROUP BY day, status
                    """,
                    (window_start_iso,),
                ).fetchall():
                    st = str(r["status"] or "")
                    cnt = int(r["cnt"] or 0)
                    day = str(r["day"] or "")
                    if st in doc_window_counts:
                        doc_window_counts[st] += cnt
                    if day in daily_map:
                        if st == "succeeded":
                            daily_map[day]["docs_succeeded"] += cnt
                        elif st == "skipped":
                            daily_map[day]["docs_skipped"] += cnt
                        elif st in {"failed", "uncertain"}:
                            daily_map[day]["docs_failed"] += cnt

                # Recent processed documents
                for r in conn.execute(
                    """
                    SELECT document_id, status, error_code, failure_count, updated_at
                    FROM summary_ledger
                    ORDER BY updated_at DESC
                    LIMIT 15
                    """
                ).fetchall():
                    recent_items.append({
                        "document_id": str(r["document_id"] or ""),
                        "status": str(r["status"] or ""),
                        "error_code": str(r["error_code"]) if r["error_code"] else None,
                        "failure_count": int(r["failure_count"] or 0),
                        "updated_at": str(r["updated_at"] or ""),
                    })

            if "llm_usage_log" in tables:
                row_inf = conn.execute(
                    "SELECT COUNT(*) AS cnt, MIN(created_at) AS oldest_ts FROM llm_usage_log WHERE status = 'reserved'"
                ).fetchone()
                if row_inf:
                    in_flight_llm_count = int(row_inf["cnt"] or 0)
                    if row_inf["oldest_ts"]:
                        dt = _parse_iso(row_inf["oldest_ts"])
                        if dt is not None and (oldest_in_flight_dt is None or dt < oldest_in_flight_dt):
                            oldest_in_flight_dt = dt

                row_last_llm = conn.execute(
                    "SELECT MAX(COALESCE(settled_at, created_at)) AS latest_ts FROM llm_usage_log"
                ).fetchone()
                if row_last_llm and row_last_llm["latest_ts"]:
                    dt = _parse_iso(row_last_llm["latest_ts"])
                    if dt is not None and (last_db_activity_dt is None or dt > last_db_activity_dt):
                        last_db_activity_dt = dt

                # Recent 1h failure rate check for degraded health
                row_1h = conn.execute(
                    """
                    SELECT COUNT(*) AS total,
                           SUM(CASE WHEN status IN ('failed', 'unknown') THEN 1 ELSE 0 END) AS bad
                    FROM llm_usage_log
                    WHERE created_at >= ?
                    """,
                    (recent_1h_iso,),
                ).fetchone()
                if row_1h:
                    recent_1h_calls = int(row_1h["total"] or 0)
                    recent_1h_failures = int(row_1h["bad"] or 0)

                # Per-provider / model breakdown in window
                for r in conn.execute(
                    """
                    SELECT
                        provider,
                        model_id,
                        COUNT(*) AS calls,
                        SUM(CASE WHEN status = 'settled' THEN 1 ELSE 0 END) AS succeeded,
                        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                        SUM(CASE WHEN status = 'unknown' THEN 1 ELSE 0 END) AS unknown,
                        SUM(CASE WHEN status = 'reserved' THEN 1 ELSE 0 END) AS in_flight,
                        SUM(CASE WHEN error_code = 'MODEL_RATE_LIMIT' THEN 1 ELSE 0 END) AS rate_limited,
                        COALESCE(SUM(input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(CASE WHEN status = 'settled' THEN charged_micro_usd ELSE 0 END), 0) AS charged_micro,
                        COALESCE(SUM(CASE WHEN status IN ('reserved', 'unknown') THEN reserved_micro_usd ELSE 0 END), 0) AS reserved_micro,
                        AVG(
                            CASE
                                WHEN status = 'settled' AND settled_at IS NOT NULL
                                THEN (julianday(settled_at) - julianday(created_at)) * 86400.0
                            END
                        ) AS avg_latency_s,
                        MAX(created_at) AS last_called_at
                    FROM llm_usage_log
                    WHERE created_at >= ?
                    GROUP BY provider, model_id
                    ORDER BY calls DESC, provider ASC, model_id ASC
                    """,
                    (window_start_iso,),
                ).fetchall():
                    prov = str(r["provider"] or "").lower()
                    mod = str(r["model_id"] or "")
                    calls = int(r["calls"] or 0)
                    succ = int(r["succeeded"] or 0)
                    fail = int(r["failed"] or 0)
                    unk = int(r["unknown"] or 0)
                    inf = int(r["in_flight"] or 0)
                    rl = int(r["rate_limited"] or 0)
                    in_tok = int(r["input_tokens"] or 0)
                    out_tok = int(r["output_tokens"] or 0)
                    charged_m = int(r["charged_micro"] or 0)
                    reserved_m = int(r["reserved_micro"] or 0)
                    avg_lat = r["avg_latency_s"]

                    llm_totals["total_calls"] += calls
                    llm_totals["succeeded"] += succ
                    llm_totals["failed"] += fail
                    llm_totals["unknown"] += unk
                    llm_totals["in_flight"] += inf
                    llm_totals["rate_limited"] += rl
                    llm_totals["input_tokens"] += in_tok
                    llm_totals["output_tokens"] += out_tok
                    llm_totals["total_tokens"] += in_tok + out_tok
                    llm_totals["charged_micro_usd"] += charged_m
                    llm_totals["reserved_micro_usd"] += reserved_m

                    models_out.append({
                        "provider": prov,
                        "model_id": mod,
                        "calls": calls,
                        "succeeded": succ,
                        "failed": fail,
                        "rate_limited": rl,
                        "unknown": unk,
                        "in_flight": inf,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "total_tokens": in_tok + out_tok,
                        "cost_usd": _micro_to_usd(charged_m),
                        "avg_latency_seconds": (
                            round(float(avg_lat), 1)
                            if isinstance(avg_lat, (int, float)) and avg_lat >= 0
                            else None
                        ),
                        "last_called_at": str(r["last_called_at"]) if r["last_called_at"] else None,
                        "disabled_by_user": is_provider_disabled(
                            prov, worker="company_wiki", switches_path=switches_path, now=observed
                        ),
                    })

                # Daily LLM series in window
                for r in conn.execute(
                    """
                    SELECT
                        SUBSTR(created_at, 1, 10) AS day,
                        provider,
                        COUNT(*) AS calls,
                        SUM(CASE WHEN status = 'settled' THEN 1 ELSE 0 END) AS succeeded,
                        SUM(CASE WHEN status IN ('failed', 'unknown') THEN 1 ELSE 0 END) AS failed,
                        SUM(CASE WHEN error_code = 'MODEL_RATE_LIMIT' THEN 1 ELSE 0 END) AS rate_limited,
                        COALESCE(SUM(input_tokens + output_tokens), 0) AS tokens,
                        COALESCE(SUM(CASE WHEN status = 'settled' THEN charged_micro_usd ELSE 0 END), 0) AS charged_micro
                    FROM llm_usage_log
                    WHERE created_at >= ?
                    GROUP BY day, provider
                    ORDER BY day ASC
                    """,
                    (window_start_iso,),
                ).fetchall():
                    day = str(r["day"] or "")
                    if day not in daily_map:
                        continue
                    prov = str(r["provider"] or "").lower()
                    entry = daily_map[day]
                    calls = int(r["calls"] or 0)
                    entry["llm_calls"] += calls
                    entry["llm_succeeded"] += int(r["succeeded"] or 0)
                    entry["llm_failed"] += int(r["failed"] or 0)
                    entry["rate_limited"] += int(r["rate_limited"] or 0)
                    entry["total_tokens"] += int(r["tokens"] or 0)
                    entry["cost_usd"] = round(entry["cost_usd"] + _micro_to_usd(int(r["charged_micro"] or 0)), 6)
                    if prov:
                        entry["provider_calls"][prov] = entry["provider_calls"].get(prov, 0) + calls

                # Top error codes in window
                for r in conn.execute(
                    """
                    SELECT error_code, COUNT(*) AS cnt, MAX(COALESCE(settled_at, created_at)) AS last_seen_at
                    FROM llm_usage_log
                    WHERE created_at >= ? AND error_code IS NOT NULL AND error_code != ''
                    GROUP BY error_code
                    ORDER BY cnt DESC, error_code ASC
                    LIMIT 10
                    """,
                    (window_start_iso,),
                ).fetchall():
                    error_breakdown.append({
                        "error_code": str(r["error_code"]),
                        "count": int(r["cnt"] or 0),
                        "last_seen_at": str(r["last_seen_at"]) if r["last_seen_at"] else None,
                    })
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    configured_providers = _load_configured_providers(
        project_root, raw_cfg, switches_path=switches_path, now_utc=observed
    )
    all_providers_disabled = bool(configured_providers) and all(
        bool(p["disabled"]) for p in configured_providers
    )

    # Compute stuck / health diagnostics
    last_tick_dt = (
        _parse_iso(last_tick.get("finished_at") or last_tick.get("started_at"))
        if last_tick
        else None
    )
    last_tick_age_s = (
        max(0.0, (observed - last_tick_dt).total_seconds())
        if last_tick_dt is not None
        else None
    )
    last_activity_candidates = [dt for dt in (last_db_activity_dt, last_tick_dt) if dt is not None]
    last_activity_dt = max(last_activity_candidates) if last_activity_candidates else None
    seconds_since_last = (
        max(0.0, (observed - last_activity_dt).total_seconds())
        if last_activity_dt is not None
        else None
    )
    oldest_in_flight_s = (
        max(0.0, (observed - oldest_in_flight_dt).total_seconds())
        if oldest_in_flight_dt is not None
        else None
    )

    reasons: list[str] = []
    reason_codes: list[str] = []
    stuck = False

    if oldest_in_flight_s is not None and oldest_in_flight_s >= _STALE_IN_FLIGHT_SECONDS:
        stuck = True
        reason_codes.append("in_flight_stale")
        reasons.append(
            f"存在未结算/运行中任务持续超过 {int(oldest_in_flight_s // 60)} 分钟（阈值 15 分钟），可能发生进程卡死或中断。"
        )

    if all_providers_disabled:
        reason_codes.append("all_models_disabled_by_user")
        reasons.append("所有文档处理模型均已由用户开关临时关闭，后台摘要已暂停。")
    elif daily_cap_micro - today_spent_micro <= 0:
        reason_codes.append("daily_budget_cap_reached")
        reasons.append("今日已达到 $2.00 预算硬顶，等待 UTC 次日重置。")
    elif eligible_remaining > 0 and (seconds_since_last is None or seconds_since_last >= _STALE_HEARTBEAT_SECONDS):
        reason_codes.append("heartbeat_stale")
        age_hint = f"{int(seconds_since_last // 60)} 分钟前" if seconds_since_last is not None else "尚无记录"
        reasons.append(
            f"尚有 {eligible_remaining} 份待处理文档，但最近一次后台活动为 {age_hint}（超过 60 分钟），请检查计划任务状态。"
        )

    if recent_1h_calls >= 5 and (recent_1h_failures / recent_1h_calls) > 0.5:
        reason_codes.append("high_error_rate")
        pct = int(round(100.0 * recent_1h_failures / recent_1h_calls))
        reasons.append(f"近 1 小时调用失败/未知率偏高（{recent_1h_failures}/{recent_1h_calls}，{pct}%）。")

    if stuck:
        worker_state = "stuck"
        health_status = "stuck"
    elif all_providers_disabled:
        worker_state = "paused_by_user"
        health_status = "paused"
    elif daily_cap_micro - today_spent_micro <= 0:
        worker_state = "budget_capped"
        health_status = "warning"
    elif in_flight_llm_count > 0 or in_flight_doc_count > 0:
        worker_state = "running"
        health_status = "warning" if reason_codes else "healthy"
    elif reason_codes:
        worker_state = "degraded"
        health_status = "warning"
    else:
        worker_state = "idle"
        health_status = "healthy"

    return {
        "schema_version": BACKGROUND_LLM_TELEMETRY_SCHEMA,
        "observed_at": _utc_iso(observed),
        "window": norm_window,
        "window_days": window_days,
        "window_start_utc": window_start_iso,
        "worker_state": worker_state,
        "health": {
            "status": health_status,
            "stuck": stuck,
            "reasons": reasons,
            "reason_codes": reason_codes,
            "in_flight_llm_count": in_flight_llm_count,
            "in_flight_doc_count": in_flight_doc_count,
            "oldest_in_flight_seconds": round(oldest_in_flight_s, 1) if oldest_in_flight_s is not None else None,
            "last_activity_at": _utc_iso(last_activity_dt) if last_activity_dt is not None else None,
            "seconds_since_last_activity": round(seconds_since_last, 1) if seconds_since_last is not None else None,
            "last_tick_age_seconds": round(last_tick_age_s, 1) if last_tick_age_s is not None else None,
        },
        "budget": {
            "today_spent_usd": _micro_to_usd(today_spent_micro),
            "daily_cap_usd": _micro_to_usd(daily_cap_micro),
            "window_spent_usd": _micro_to_usd(llm_totals["charged_micro_usd"]),
            "window_reserved_usd": _micro_to_usd(llm_totals["reserved_micro_usd"]),
        },
        "documents": {
            "window_succeeded": doc_window_counts["succeeded"],
            "window_skipped": doc_window_counts["skipped"],
            "window_failed": doc_window_counts["failed"],
            "window_uncertain": doc_window_counts["uncertain"],
            "window_running": doc_window_counts["running"],
            "window_total_processed": doc_window_counts["succeeded"] + doc_window_counts["skipped"],
            "all_time_succeeded": all_time_succeeded,
            "all_time_failed": all_time_failed,
            "unsummarized_remaining": len(unsummarized_rows),
            "cooled_down_count": cooled_down_remaining,
            "eligible_remaining": eligible_remaining,
            "unsummarized_by_kind": unsummarized_by_kind,
        },
        "llm_summary": {
            "total_calls": llm_totals["total_calls"],
            "succeeded": llm_totals["succeeded"],
            "failed": llm_totals["failed"],
            "unknown": llm_totals["unknown"],
            "in_flight": llm_totals["in_flight"],
            "rate_limited": llm_totals["rate_limited"],
            "input_tokens": llm_totals["input_tokens"],
            "output_tokens": llm_totals["output_tokens"],
            "total_tokens": llm_totals["total_tokens"],
            "cost_usd": _micro_to_usd(llm_totals["charged_micro_usd"]),
        },
        "models": models_out,
        "configured_providers": configured_providers,
        "daily_series": [daily_map[day] for day in date_keys],
        "error_breakdown": error_breakdown,
        "recent_items": recent_items,
        "last_tick": last_tick,
    }
