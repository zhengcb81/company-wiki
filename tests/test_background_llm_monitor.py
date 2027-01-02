"""Tests for background LLM model switches and multi-window telemetry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import pytest

from company_wiki.automation.background_telemetry import (
    BACKGROUND_LLM_TELEMETRY_SCHEMA,
    read_background_llm_telemetry,
)
from company_wiki.automation.model_switches import (
    SWITCHES_ENV_VAR,
    SWITCHES_SCHEMA_VERSION,
    is_provider_disabled,
    read_model_switches,
)
from company_wiki.automation.summary_pipeline import ModelTierSpec, _invoke_model_with_fallback
from company_wiki.automation.summary_store import SummaryLedger


def _write_switches(path: Path, providers: dict[str, Any]) -> None:
    payload = {
        "schema_version": SWITCHES_SCHEMA_VERSION,
        "updated_at": "2027-01-02T12:00:00Z",
        "providers": providers,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_model_switches_missing_and_corrupt_default_enabled(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    assert is_provider_disabled("glm", worker="company_wiki", switches_path=missing) is False
    assert read_model_switches(switches_path=missing) == {}

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert is_provider_disabled("glm", worker="company_wiki", switches_path=corrupt) is False


def test_model_switches_scopes_and_auto_reenable(tmp_path: Path) -> None:
    switches_file = tmp_path / "switches.json"
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    _write_switches(
        switches_file,
        {
            "glm": {
                "disabled": True,
                "scopes": ["all"],
                "reason": "coding session",
                "auto_reenable_at": "2027-01-02T14:00:00Z",
            },
            "minimax": {
                "disabled": True,
                "scopes": ["invest_quick_scan"],
                "reason": "iqs only",
            },
            "mimo": {
                "disabled": True,
                "scopes": ["all"],
                "auto_reenable_at": "2027-01-02T11:00:00Z",  # expired
            },
        },
    )

    assert is_provider_disabled("glm", worker="company_wiki", switches_path=switches_file, now=now) is True
    assert is_provider_disabled("glm", worker="invest_quick_scan", switches_path=switches_file, now=now) is True
    # After auto_reenable_at passes, glm becomes enabled automatically
    later = now + timedelta(hours=3)
    assert is_provider_disabled("glm", worker="company_wiki", switches_path=switches_file, now=later) is False

    # minimax only disabled for invest_quick_scan, NOT company_wiki
    assert is_provider_disabled("minimax", worker="invest_quick_scan", switches_path=switches_file, now=now) is True
    assert is_provider_disabled("minimax", worker="company_wiki", switches_path=switches_file, now=now) is False

    # mimo expired -> enabled
    assert is_provider_disabled("mimo", worker="company_wiki", switches_path=switches_file, now=now) is False


def test_invoke_model_with_fallback_skips_disabled_all_returns_sentinel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    switches_file = tmp_path / "switches.json"
    _write_switches(
        switches_file,
        {
            "minimax": {"disabled": True, "scopes": ["company_wiki"]},
            "glm": {"disabled": True, "scopes": ["all"]},
        },
    )
    monkeypatch.setenv(SWITCHES_ENV_VAR, str(switches_file))

    ledger = SummaryLedger(tmp_path / "automation.sqlite3")
    tiers = [
        ModelTierSpec(
            provider="minimax",
            model_options={"model_id": "MiniMax-M3.1-Flash"},
            pricing_version="v1",
            input_micro_usd_per_million_tokens=0,
            output_micro_usd_per_million_tokens=0,
        ),
        ModelTierSpec(
            provider="glm",
            model_options={"model_id": "glm-5.3-flash"},
            pricing_version="v1",
            input_micro_usd_per_million_tokens=0,
            output_micro_usd_per_million_tokens=0,
        ),
    ]

    # Should return MODELS_DISABLED_BY_USER immediately before touching NarrativeModelRequest
    # (we still pass a minimal duck-typed object to ensure no HTTP call is attempted).
    summary, err = _invoke_model_with_fallback(
        selected=None,  # type: ignore[arg-type]
        run_id="run-1",
        document_id="doc-1",
        tiers=tiers,
        ledger=ledger,
        daily_cap_micro_usd=2_000_000,
        run_cap_micro_usd=None,
        run_cap_tokens=None,
        deadline=None,
    )
    assert summary is None
    assert err == "MODELS_DISABLED_BY_USER"


def test_read_background_llm_telemetry_windows_and_stuck_detection(tmp_path: Path) -> None:
    project_root = tmp_path / "repo"
    cfg_dir = project_root / "config"
    cat_dir = project_root / ".source_catalog"
    cfg_dir.mkdir(parents=True)
    cat_dir.mkdir(parents=True)

    (project_root / "companies").mkdir(parents=True)
    catalog_cfg = cfg_dir / "source_catalog.yaml"
    catalog_cfg.write_text(
        json.dumps({
            "schema_version": "1.0",
            "catalog_dir": ".source_catalog",
            "roots": [
                {
                    "root_id": "company_raw",
                    "kind": "company_raw",
                    "path": str(project_root / "companies"),
                    "priority": 10,
                }
            ],
        }),
        encoding="utf-8",
    )
    summary_cfg = cfg_dir / "background_summary.json"
    summary_cfg.write_text(
        json.dumps({
            "daily_max_cost_usd": "2.00",
            "pricing_by_provider": {
                "minimax": {"version": "v1", "input_micro_usd_per_million_tokens": 0, "output_micro_usd_per_million_tokens": 0},
                "glm": {"version": "v1", "input_micro_usd_per_million_tokens": 0, "output_micro_usd_per_million_tokens": 0},
            },
            "worker": {
                "document_kinds": ["annual_report"],
                "mime_types": ["application/pdf"],
                "batch_size": 4,
                "max_batches_per_tick": 4,
                "tick_seconds": 600,
                "min_batch_remaining_seconds": 0,
                "candidate_scan_limit": 100,
                "failure_cooldown_days": 1,
                "transient_cooldown_hours": 1,
                "max_terminal_failures": 2,
            },
        }),
        encoding="utf-8",
    )
    (cfg_dir / "models.yaml").write_text(
        "providers:\n  minimax:\n    model: MiniMax-M3.1-Flash\n  glm:\n    model: glm-5.3-flash\n",
        encoding="utf-8",
    )

    auto_db = cat_dir / "automation.sqlite3"
    ledger = SummaryLedger(auto_db)
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    three_days_ago = now - timedelta(days=3)

    # Seed one doc 3 days ago + one doc today
    ledger.upsert_status(
        work_key="wk-old",
        run_id="r-old",
        document_id="doc-old",
        source_id="src-old",
        source_sha256="a" * 64,
        status="succeeded",
        now=three_days_ago,
    )
    res_old = ledger.reserve_usage(
        run_id="r-old",
        document_id="doc-old",
        provider="glm",
        model_id="glm-5.3-flash",
        estimated_micro_usd=0,
        now=three_days_ago,
    )
    ledger.settle_usage(
        res_old.usage_id,
        status="settled",
        input_tokens=1000,
        output_tokens=200,
        charged_micro_usd=0,
        now=three_days_ago + timedelta(seconds=10),
    )

    ledger.upsert_status(
        work_key="wk-today",
        run_id="r-today",
        document_id="doc-today",
        source_id="src-today",
        source_sha256="b" * 64,
        status="succeeded",
        now=now - timedelta(minutes=5),
    )
    res_today = ledger.reserve_usage(
        run_id="r-today",
        document_id="doc-today",
        provider="minimax",
        model_id="MiniMax-M3.1-Flash",
        estimated_micro_usd=0,
        now=now - timedelta(minutes=5),
    )
    ledger.settle_usage(
        res_today.usage_id,
        status="settled",
        input_tokens=2000,
        output_tokens=500,
        charged_micro_usd=0,
        now=now - timedelta(minutes=4, seconds=50),
    )

    switches_file = tmp_path / "switches.json"
    snap_today = read_background_llm_telemetry(
        config_path=catalog_cfg,
        summary_config_path=summary_cfg,
        window="today",
        automation_db=auto_db,
        switches_path=switches_file,
        now_fn=lambda: now,
    )
    assert snap_today["schema_version"] == BACKGROUND_LLM_TELEMETRY_SCHEMA
    assert snap_today["documents"]["window_succeeded"] == 1
    assert snap_today["documents"]["all_time_succeeded"] == 2
    assert snap_today["llm_summary"]["total_calls"] == 1
    assert snap_today["llm_summary"]["total_tokens"] == 2500
    assert snap_today["health"]["stuck"] is False
    assert snap_today["worker_state"] == "idle"
    assert len(snap_today["daily_series"]) == 1

    snap_7d = read_background_llm_telemetry(
        config_path=catalog_cfg,
        summary_config_path=summary_cfg,
        window="7d",
        automation_db=auto_db,
        switches_path=switches_file,
        now_fn=lambda: now,
    )
    assert snap_7d["documents"]["window_succeeded"] == 2
    assert snap_7d["llm_summary"]["total_calls"] == 2
    assert snap_7d["llm_summary"]["total_tokens"] == 3700
    assert len(snap_7d["daily_series"]) == 7

    # Simulate a stuck reservation started 25 minutes ago -> must flag stuck=True
    ledger.reserve_usage(
        run_id="r-stuck",
        document_id="doc-stuck",
        provider="minimax",
        model_id="MiniMax-M3.1-Flash",
        estimated_micro_usd=0,
        now=now - timedelta(minutes=25),
    )
    snap_stuck = read_background_llm_telemetry(
        config_path=catalog_cfg,
        summary_config_path=summary_cfg,
        window="today",
        automation_db=auto_db,
        switches_path=switches_file,
        now_fn=lambda: now,
    )
    assert snap_stuck["health"]["stuck"] is True
    assert snap_stuck["worker_state"] == "stuck"
    assert "in_flight_stale" in snap_stuck["health"]["reason_codes"]


def test_active_long_running_tick_does_not_false_alarm_heartbeat_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = tmp_path / "repo"
    cfg_dir = project_root / "config"
    cat_dir = project_root / ".source_catalog"
    cfg_dir.mkdir(parents=True)
    cat_dir.mkdir(parents=True)
    (project_root / "companies").mkdir(parents=True)

    catalog_cfg = cfg_dir / "source_catalog.yaml"
    catalog_cfg.write_text(
        json.dumps({
            "schema_version": "1.0",
            "catalog_dir": ".source_catalog",
            "roots": [
                {
                    "root_id": "company_raw",
                    "kind": "company_raw",
                    "path": str(project_root / "companies"),
                    "priority": 10,
                }
            ],
        }),
        encoding="utf-8",
    )
    summary_cfg = cfg_dir / "background_summary.json"
    summary_cfg.write_text(
        json.dumps({
            "daily_max_cost_usd": "2.00",
            "pricing_by_provider": {
                "minimax": {"version": "v1", "input_micro_usd_per_million_tokens": 0, "output_micro_usd_per_million_tokens": 0},
            },
            "worker": {
                "document_kinds": ["annual_report"],
                "mime_types": ["application/pdf"],
                "batch_size": 4,
                "max_batches_per_tick": 4,
                "tick_seconds": 600,
                "min_batch_remaining_seconds": 0,
                "candidate_scan_limit": 100,
                "failure_cooldown_days": 1,
                "transient_cooldown_hours": 1,
                "max_terminal_failures": 2,
            },
        }),
        encoding="utf-8",
    )
    now = datetime(2027, 1, 2, 18, 0, 0, tzinfo=timezone.utc)
    # Previous finished tick is 5 hours old, while a long-running tick is actively writing DB rows seconds ago.
    (cat_dir / "background-summary-status.json").write_text(
        json.dumps({
            "tick_id": "old-tick",
            "started_at": "2027-01-02T12:15:00Z",
            "finished_at": "2027-01-02T12:17:00Z",
            "status": "completed",
            "stop_reason": "queue_empty",
        }),
        encoding="utf-8",
    )
    auto_db = cat_dir / "automation.sqlite3"
    ledger = SummaryLedger(auto_db)
    ledger.upsert_status(
        work_key="wk-live",
        run_id="r-live",
        document_id="doc-live",
        source_id="src-live",
        source_sha256="c" * 64,
        status="running",
        now=now - timedelta(seconds=8),
    )

    # Create a dummy catalog db and mock ReadOnlyCatalogReader to report remaining eligible backlog.
    (cat_dir / "catalog.sqlite3").write_bytes(b"")

    class _FakeReader:
        def __init__(self, _path: Path) -> None:
            self.candidate_reads = self

        def __enter__(self) -> _FakeReader:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def unsummarized_core_filings(self, **_kwargs: object) -> list[dict[str, str]]:
            return [{"document_id": "doc-pending-1", "document_kind": "annual_report"}]

    monkeypatch.setattr("company_wiki.automation.background_telemetry.ReadOnlyCatalogReader", _FakeReader)

    snap = read_background_llm_telemetry(
        config_path=catalog_cfg,
        summary_config_path=summary_cfg,
        window="today",
        automation_db=auto_db,
        switches_path=tmp_path / "switches.json",
        now_fn=lambda: now,
    )
    assert snap["worker_state"] == "running"
    assert snap["health"]["status"] == "healthy"
    assert "heartbeat_stale" not in snap["health"]["reason_codes"]

    # If DB activity also goes stale (>60 min), heartbeat_stale must still trigger.
    snap_later = read_background_llm_telemetry(
        config_path=catalog_cfg,
        summary_config_path=summary_cfg,
        window="today",
        automation_db=auto_db,
        switches_path=tmp_path / "switches.json",
        now_fn=lambda: now + timedelta(minutes=90),
    )
    assert "heartbeat_stale" in snap_later["health"]["reason_codes"]
