"""Tests for Wave 3A 2-table SummaryLedger, inline 3-tier pipeline, and single-lock worker."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from company_wiki.automation.background_summary import (
    DEFAULT_WINDOWS_TASK_NAME,
    cooled_down_subjects,
    read_background_summary_status,
    render_windows_task_xml,
    run_background_summary_tick,
)
from company_wiki.automation.narrative_batch_request import NarrativeBatchItem, NarrativeBatchRequest
from company_wiki.automation.narrative_model import (
    ModelRateLimitError,
    ModelTimeoutError,
    NarrativeModelRequest,
    NarrativeModelResponse,
)
from company_wiki.automation.narrative_transport import NarrativeTransportReader
from company_wiki.automation.narrative_transport_contracts import (
    NARRATIVE_READ_REQUEST_SCHEMA,
    NarrativeReadRequest,
)
from company_wiki.automation.summary_pipeline import (
    ModelTierSpec,
    SummaryItemOutcome,
    run_summary_batch,
)
from company_wiki.automation.summary_store import (
    DAILY_HARD_CAP_MICRO_USD,
    SummaryBudgetExceededError,
    SummaryLedger,
)
from company_wiki.file_mutex import os_file_mutex
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.narrative_contracts import SourceRefValue
from company_wiki.source_catalog.source_reader import SourceVersionReader


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_catalog_fixture(tmp_path: Path) -> tuple[Path, Path, SourceRefValue]:
    project_root = tmp_path / "proj"
    companies_dir = project_root / "companies" / "Acme" / "raw" / "financial_reports" / "annual"
    companies_dir.mkdir(parents=True)
    catalog_dir = project_root / ".catalog"
    catalog_dir.mkdir(parents=True)

    html_body = (
        "<!doctype html><html><head><meta charset='utf-8'><title>Acme 2025 Annual Report</title></head>"
        "<body><h1>Business Overview</h1>"
        "<p>Acme Corp expanded wafer foundry capacity to 120,000 wafers per month in Q4 2025 "
        "and began volume shipments of its 28nm automotive microcontroller platform to European OEM customers.</p>"
        "<p>Management plans to invest USD 450 million in the new Southeast Asia packaging plant in 2026 "
        "to support overseas automotive and industrial power module demand.</p>"
        "</body></html>"
    ).encode("utf-8")
    digest = hashlib.sha256(html_body).hexdigest()
    filing_path = companies_dir / "acme_2025_annual_report.html"
    filing_path.write_bytes(html_body)
    filing_path.with_name(filing_path.name + ".source.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "canonical_entity_id": "ent-acme",
                "display_name": "Acme",
                "market": "US",
                "security_id": "ACME",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "period_end": "2025-12-31",
                "filing_date": "2026-02-20",
                "provider": "fixture",
                "provider_document_id": "acme_2025_annual_report.html",
                "content_sha256": digest,
                "source_url": "https://fixtures.invalid/sources/acme-2025",
                "source_title": "Acme 2025 Annual Report",
                "language": "en",
                "retrieved_at": "2026-02-21T00:00:00Z",
                "collector_name": "test_fixture",
                "collector_version": "1.0.0",
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    cfg_dir = project_root / "config"
    cfg_dir.mkdir(parents=True)
    cfg_path = cfg_dir / "source_catalog.yaml"
    cfg_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "catalog_dir": ".catalog",
                "roots": [
                    {
                        "root_id": "company_raw",
                        "path": "companies",
                        "kind": "company_raw",
                        "priority": 10,
                        "adapter_id": "company_raw_v1",
                        "read_only": True,
                        "reusable_for_filing": True,
                    }
                ],
                "reusable_root_kinds": ["company_raw"],
            }
        ),
        encoding="utf-8",
    )

    config = load_catalog_config(cfg_path, project_root=project_root)
    catalog = SourceCatalog(config)
    try:
        catalog.scan()
        row = catalog.reader.fetchone(
            """SELECT d.document_id, d.primary_source_id AS source_id
                 FROM documents d JOIN sources s ON s.source_id=d.primary_source_id
                WHERE d.source_status='active' AND s.content_sha256=?""",
            (digest,),
        )
        assert row is not None
        reader = SourceVersionReader(catalog)
        sref = reader.query_ref(row["document_id"], row["source_id"], digest)
        ref = SourceRefValue(
            schema_version=sref.schema_version,
            document_id=sref.document_id,
            source_id=sref.source_id,
            content_sha256=sref.content_sha256,
            byte_size=sref.byte_size,
            mime_type=sref.mime_type,
        )
    finally:
        catalog.close()
    return project_root, cfg_path, ref


class _FakeModel:
    def __init__(self, handler):
        self._handler = handler
        self.calls: list[NarrativeModelRequest] = []

    def generate(self, request: NarrativeModelRequest) -> NarrativeModelResponse:
        self.calls.append(request)
        return self._handler(request)


def _ok_response(
    model_id: str,
    request: NarrativeModelRequest,
    *,
    text: str = "Acme expanded wafer capacity to 120,000 wafers/month and shipped 28nm automotive MCUs.",
    evidence_ids: list[str] | None = None,
    input_tokens: int = 1200,
    output_tokens: int = 300,
) -> NarrativeModelResponse:
    payload = {
        "claims": [
            {
                "claim_id": "c1",
                "text": text,
                "evidence_ids": evidence_ids or ["e1"],
                "claim_type": "company_statement",
                "modality": "actual",
            }
        ]
    }
    return NarrativeModelResponse(
        adapter_id="openai-compatible-http/1",
        model_id=model_id,
        prompt_version=request.prompt_version,
        response_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=42,
    )


def _tier(provider: str, model_id: str, model_obj: _FakeModel, *, in_price: int = 0, out_price: int = 0) -> ModelTierSpec:
    return ModelTierSpec(
        provider=provider,
        model_options={
            "model_id": model_id,
            "endpoint": "https://example.invalid/v1/chat/completions",
            "api_key_env": "TEST_API_KEY",
            "max_output_tokens": 2400,
        },
        pricing_version=f"{provider}-test/1",
        input_micro_usd_per_million_tokens=in_price,
        output_micro_usd_per_million_tokens=out_price,
        model_override=model_obj,
    )


# ---------------------------------------------------------------------------
# 1. SummaryLedger: 2 tables, $2.00/day hard cap, crash recovery
# ---------------------------------------------------------------------------
def test_summary_ledger_has_exactly_two_tables_and_enforces_daily_cap(tmp_path: Path) -> None:
    db_path = tmp_path / "automation.sqlite3"
    ledger = SummaryLedger(db_path)

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    assert tables == {"summary_ledger", "llm_usage_log"}

    now = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc)
    # Reserve $1.50 and settle at $1.50
    res1 = ledger.reserve_usage(
        run_id="r1",
        document_id="doc-1",
        provider="mimo",
        model_id="mimo-v2.6-flash",
        estimated_micro_usd=1_500_000,
        now=now,
    )
    ledger.settle_usage(res1.usage_id, status="settled", input_tokens=500, output_tokens=200, charged_micro_usd=1_500_000, now=now)
    assert ledger.daily_charged_micro_usd(now=now) == 1_500_000

    # Even if caller passes a larger daily cap ($5.00), hard cap ($2.00) still blocks $0.60!
    with pytest.raises(SummaryBudgetExceededError) as exc_info:
        ledger.reserve_usage(
            run_id="r1",
            document_id="doc-2",
            provider="mimo",
            model_id="mimo-v2.6-flash",
            estimated_micro_usd=600_000,
            daily_cap_micro_usd=5_000_000,
            now=now,
        )
    assert exc_info.value.code == "daily_summary_budget_exceeded"
    assert DAILY_HARD_CAP_MICRO_USD == 2_000_000

    # Next UTC day resets daily spend cleanly.
    tomorrow = now + timedelta(days=1)
    res2 = ledger.reserve_usage(
        run_id="r2",
        document_id="doc-2",
        provider="mimo",
        model_id="mimo-v2.6-flash",
        estimated_micro_usd=600_000,
        now=tomorrow,
    )
    assert res2.reserved_micro_usd == 600_000


def test_summary_ledger_crash_recovery_preserves_unknown_cost_against_cap(tmp_path: Path) -> None:
    db_path = tmp_path / "automation.sqlite3"
    ledger = SummaryLedger(db_path)
    now = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)

    # Simulate in-flight reservation whose process crashed before settlement.
    ledger.reserve_usage(
        run_id="r-crash",
        document_id="doc-crash",
        provider="mimo",
        model_id="mimo-v2.6-flash",
        estimated_micro_usd=1_800_000,
        now=now,
    )
    recovered = ledger.recover_stale_reservations(now=now)
    assert recovered == 1

    snap = ledger.run_snapshot("r-crash")
    assert snap.unknown_reservations == 1
    assert snap.unsettled_reservations == 0
    assert snap.reserved_micro_usd == 1_800_000
    assert snap.to_usage_dict()["cost_state"] == "unknown"

    # Unknown $1.80 still counts against $2.00/day hard ceiling.
    with pytest.raises(SummaryBudgetExceededError):
        ledger.reserve_usage(
            run_id="r-next",
            document_id="doc-2",
            provider="mimo",
            model_id="mimo-v2.6-flash",
            estimated_micro_usd=300_000,
            now=now,
        )


def test_summary_ledger_tracks_rate_limit_streak(tmp_path: Path) -> None:
    db_path = tmp_path / "automation.sqlite3"
    ledger = SummaryLedger(db_path)
    now = datetime(2026, 12, 22, 14, 0, 0, tzinfo=timezone.utc)

    for idx in range(3):
        r = ledger.reserve_usage(
            run_id="rl",
            document_id=f"d{idx}",
            provider="minimax",
            model_id="MiniMax-M3.1-Flash",
            estimated_micro_usd=0,
            now=now + timedelta(seconds=idx),
        )
        ledger.settle_usage(r.usage_id, status="failed", error_code="MODEL_RATE_LIMIT", now=now + timedelta(seconds=idx))

    assert "MiniMax-M3.1-Flash" in SummaryLedger.recently_rate_limited_models(db_path, now=now + timedelta(seconds=10))
    # Cooldown window expires cleanly after 5 minutes so healthy models re-probe automatically.
    assert "MiniMax-M3.1-Flash" not in SummaryLedger.recently_rate_limited_models(db_path, now=now + timedelta(seconds=310))

    # Concurrent success started earlier but settled AFTER a same-second 429 burst must clear the streak.
    r_ok = ledger.reserve_usage(
        run_id="rl-conc",
        document_id="d_ok",
        provider="glm",
        model_id="glm-5.3-flash",
        estimated_micro_usd=0,
        now=now + timedelta(seconds=1),
    )
    for idx in range(3):
        r_rl = ledger.reserve_usage(
            run_id="rl-conc",
            document_id=f"d_rl_{idx}",
            provider="glm",
            model_id="glm-5.3-flash",
            estimated_micro_usd=0,
            now=now + timedelta(seconds=2),
        )
        ledger.settle_usage(
            r_rl.usage_id,
            status="failed",
            error_code="MODEL_RATE_LIMIT",
            now=now + timedelta(seconds=2),
        )
    ledger.settle_usage(
        r_ok.usage_id,
        status="settled",
        input_tokens=4000,
        output_tokens=1200,
        charged_micro_usd=0,
        now=now + timedelta(seconds=10),
    )
    assert "glm-5.3-flash" not in SummaryLedger.recently_rate_limited_models(
        db_path, now=now + timedelta(seconds=12)
    )


# ---------------------------------------------------------------------------
# 2. Inline 3-tier fallback + ArtifactStore -> NarrativeTransportReader E2E
# ---------------------------------------------------------------------------
def test_inline_three_tier_fallback_publishes_transport_readable_bundle(tmp_path: Path) -> None:
    project_root, cfg_path, ref = _make_catalog_fixture(tmp_path)
    db_path = project_root / ".catalog" / "automation.sqlite3"

    tier1_model = _FakeModel(lambda req: (_ for _ in ()).throw(ModelRateLimitError("429")))
    tier2_model = _FakeModel(lambda req: (_ for _ in ()).throw(ModelTimeoutError("timeout")))
    tier3_model = _FakeModel(lambda req: _ok_response("mimo-v2.6-flash", req))

    tiers = [
        _tier("minimax", "MiniMax-M3.1-Flash", tier1_model, in_price=0, out_price=0),
        _tier("glm", "glm-5.3-flash", tier2_model, in_price=0, out_price=0),
        _tier("mimo", "mimo-v2.6-flash", tier3_model, in_price=150_000, out_price=600_000),
    ]
    batch_req = NarrativeBatchRequest.from_dict(
        {
            "schema_version": "narrative-batch-request/1",
            "run_id": "run-3tier-001",
            "sources": [ref.to_dict()],
            "profile": "P1",
            "max_seconds": 60,
            "max_tokens": 50_000,
            "max_cost_usd": "1.00",
            "model": {
                "model_id": "MiniMax-M3.1-Flash",
                "endpoint": "https://example.invalid/v1/chat/completions",
                "api_key_env": "TEST_API_KEY",
            },
            "pricing": {
                "version": "test/1",
                "input_micro_usd_per_million_tokens": 0,
                "output_micro_usd_per_million_tokens": 0,
            },
        }
    )

    receipt = run_summary_batch(
        batch_req,
        project_root=project_root,
        catalog_config_path=cfg_path,
        db_path=db_path,
        tiers=tiers,
        isolate_pdf=False,
    )
    assert receipt["schema_version"] == "narrative-batch-result/1"
    assert receipt["status"] == "completed"
    assert len(receipt["documents"]) == 1
    doc_entry = receipt["documents"][0]
    assert doc_entry["status"] == "completed"
    assert doc_entry["artifact_ref"] is not None
    assert len(tier1_model.calls) == 1
    assert len(tier2_model.calls) == 1
    assert len(tier3_model.calls) == 1
    assert receipt["budget"]["tokens"] == 1500
    assert receipt["budget"]["unknown_reservations"] == 1  # tier2 timeout tracked conservatively

    # Downstream transport read (exact path RF / Dashboard / StockWiki / AUDIT use!)
    config = load_catalog_config(cfg_path, project_root=project_root)
    catalog = SourceCatalog(config)
    try:
        artifacts = catalog.open_narrative_artifact_reader()
        try:
            transport = NarrativeTransportReader(artifacts, SourceVersionReader(catalog))
            narrative_ref = transport.reference(ref)
            read_req = NarrativeReadRequest.from_dict(
                {
                    "schema_version": NARRATIVE_READ_REQUEST_SCHEMA,
                    "narrative_ref": narrative_ref.to_dict(),
                    "as_of_date": None,
                    "expected_source": {
                        "canonical_entity_id": None,
                        "market": None,
                        "security_id": None,
                        "document_kind": None,
                        "fiscal_year": None,
                        "fiscal_period": None,
                    },
                }
            )
            result = transport.read(read_req)
            bundle = json.loads(result.data.decode("utf-8"))
            assert bundle["schema_version"] == "narrative-bundle/2.0"
            assert bundle["summary"]["status"] == "completed"
            assert bundle["summary"]["model"]["model_id"] == "mimo-v2.6-flash"
            assert len(bundle["summary"]["draft"]["claims"]) == 1
        finally:
            artifacts.close()
    finally:
        catalog.close()

    # Second run reuses visible bundle with ZERO model calls!
    tier4_model = _FakeModel(lambda req: (_ for _ in ()).throw(AssertionError("should reuse at $0")))
    receipt2 = run_summary_batch(
        batch_req,
        project_root=project_root,
        catalog_config_path=cfg_path,
        db_path=db_path,
        tiers=[_tier("minimax", "MiniMax-M3.1-Flash", tier4_model)],
        isolate_pdf=False,
    )
    assert receipt2["status"] == "completed"
    assert len(tier4_model.calls) == 0


def test_r7_different_output_language_does_not_veto_paid_summary(tmp_path: Path) -> None:
    project_root, cfg_path, ref = _make_catalog_fixture(tmp_path)
    db_path = project_root / ".catalog" / "automation.sqlite3"

    # English source, Chinese summary prose -> R7 logs diagnostic warning, still publishes!
    zh_model = _FakeModel(
        lambda req: _ok_response(
            "mimo-v2.6-flash",
            req,
            text="公司于2025年第四季度将晶圆产能扩大至每月12万片，并向欧洲车企量产交付28纳米车规级微控制器芯片。",
        )
    )
    batch_req = NarrativeBatchRequest.from_dict(
        {
            "schema_version": "narrative-batch-request/1",
            "run_id": "run-r7-lang",
            "sources": [ref.to_dict()],
            "profile": "P1",
            "max_seconds": 60,
            "max_tokens": 50_000,
            "max_cost_usd": "1.00",
            "model": {
                "model_id": "mimo-v2.6-flash",
                "endpoint": "https://example.invalid/v1/chat/completions",
                "api_key_env": "TEST_API_KEY",
            },
            "pricing": {
                "version": "test/1",
                "input_micro_usd_per_million_tokens": 0,
                "output_micro_usd_per_million_tokens": 0,
            },
        }
    )
    receipt = run_summary_batch(
        batch_req,
        project_root=project_root,
        catalog_config_path=cfg_path,
        db_path=db_path,
        tiers=[_tier("mimo", "mimo-v2.6-flash", zh_model)],
        isolate_pdf=False,
    )
    assert receipt["status"] == "completed"
    assert receipt["documents"][0]["artifact_ref"] is not None


# ---------------------------------------------------------------------------
# 3. Single-lock background worker & Windows Task XML
# ---------------------------------------------------------------------------
def test_background_summary_single_lock_and_status(tmp_path: Path) -> None:
    project_root, cfg_path, ref = _make_catalog_fixture(tmp_path)
    summary_cfg = project_root / "config" / "background_summary.json"
    summary_cfg.write_text(
        json.dumps(
            {
                "max_seconds": 120,
                "daily_max_cost_usd": "2.00",
                "worker": {
                    "document_kinds": ["annual_report", "other"],
                    "mime_types": ["text/html", "application/pdf"],
                    "batch_size": 4,
                    "max_batches_per_tick": 1,
                    "tick_seconds": 60,
                },
            }
        ),
        encoding="utf-8",
    )
    llm_cfg = project_root / "config.yaml"
    llm_cfg.write_text("llm:\n  provider: minimax\n", encoding="utf-8")

    # Holding the single tick lock forces already_running cleanly.
    lock_path = project_root / ".catalog" / "bg-summary-tick.lock"
    with os_file_mutex(lock_path, timeout_seconds=0.1):
        res = run_background_summary_tick(
            config_path=cfg_path,
            summary_config_path=summary_cfg,
            llm_config_path=llm_cfg,
        )
    assert res["status"] == "already_running"

    # Dry run reports queue status without acquiring lock or calling LLM.
    dry = run_background_summary_tick(
        config_path=cfg_path,
        summary_config_path=summary_cfg,
        llm_config_path=llm_cfg,
        dry_run=True,
    )
    assert dry["status"] == "dry_run"

    # Execute tick with injected item_executor.
    executed: list[str] = []

    def fake_exec(item: NarrativeBatchItem) -> SummaryItemOutcome:
        executed.append(item.item_key)
        return SummaryItemOutcome(item.item_key, item.kind, "completed", {"artifact_version_id": "v1"}, ())

    tick = run_background_summary_tick(
        config_path=cfg_path,
        summary_config_path=summary_cfg,
        llm_config_path=llm_cfg,
        tiers_override=[],
        item_executor=fake_exec,
    )
    assert tick["status"] in {"completed", "queue_empty"}

    status = read_background_summary_status(
        config_path=cfg_path,
        summary_config_path=summary_cfg,
    )
    assert status["schema_version"] == "cwp-bg-summary-status-report/1"
    assert status["daily_cap_micro_usd"] == DAILY_HARD_CAP_MICRO_USD

    xml = render_windows_task_xml(
        script_path=project_root / "scripts" / "background_summary_worker.py",
        config_path=cfg_path,
        summary_config_path=summary_cfg,
        llm_config_path=llm_cfg,
        python_executable=Path("C:/Python312/python.exe"),
        task_name=DEFAULT_WINDOWS_TASK_NAME,
    )
    assert "CompanyWiki-BackgroundSummary-Worker" in xml
    assert "PT15M" in xml


def test_cooled_down_subjects_handles_terminal_and_transient() -> None:
    now = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        {"subject_id": "doc-hard", "last_error_code": "PARSER_INCOMPLETE", "failure_count": 2, "is_transient": 0, "updated_at": "2026-10-01T00:00:00Z"},
        {"subject_id": "doc-recent-trans", "last_error_code": "MODEL_RATE_LIMIT", "failure_count": 0, "is_transient": 1, "updated_at": "2026-12-22T11:30:00Z"},
        {"subject_id": "doc-old-trans", "last_error_code": "MODEL_RATE_LIMIT", "failure_count": 0, "is_transient": 1, "updated_at": "2026-12-21T00:00:00Z"},
    ]
    cooled = cooled_down_subjects(rows, now_utc=now, failure_cooldown_days=7, transient_cooldown_hours=6, max_terminal_failures=2)
    assert "doc-hard" in cooled
    assert "doc-recent-trans" in cooled
    assert "doc-old-trans" not in cooled


def test_parse_worker_emits_strict_utf8_even_under_gbk_text_stdout(monkeypatch) -> None:
    """Regression: Windows cp936 stdout must never emit GBK bytes or raise UnicodeEncodeError."""
    import io
    from company_wiki.automation import parse_worker

    raw_buf = io.BytesIO()
    gbk_stdout = io.TextIOWrapper(raw_buf, encoding="gbk", errors="strict")
    monkeypatch.setattr(parse_worker.sys, "stdout", gbk_stdout)

    payload = {"status": "ok", "title": "溢多利 2019年年度报告", "latin_ext": "TÜV 认证"}
    parse_worker._write_json_stdout(payload)

    decoded = json.loads(raw_buf.getvalue().decode("utf-8", errors="strict"))
    assert decoded == payload


def test_select_pdf_subprocess_sets_utf8_flags_and_env(monkeypatch, tmp_path: Path) -> None:
    """Regression: PDF parse subprocess must pass -X utf8 and PYTHONUTF8=1 on Windows."""
    import subprocess
    from company_wiki.automation import parse_worker
    from company_wiki.automation.narrative_contracts import SourceMetadataValue

    captured: dict[str, object] = {}

    def fake_run_json_process(command, *, input, cwd, env, timeout_seconds):
        captured["command"] = list(command)
        captured["env"] = dict(env)
        return subprocess.CompletedProcess(
            command,
            2,
            stdout=json.dumps({"status": "error", "error_code": "PARSER_INCOMPLETE", "detail": "stub"}),
            stderr="",
        )

    monkeypatch.setattr(parse_worker, "run_json_process", fake_run_json_process)
    ref = SourceRefValue(
        schema_version="2.0",
        document_id="urn:company-wiki:document:sha256:" + "a" * 64,
        source_id="urn:company-wiki:source:sha256:" + "a" * 64,
        content_sha256="a" * 64,
        byte_size=1234,
        mime_type="application/pdf",
    )
    meta = SourceMetadataValue.from_dict(
        {
            "source_class": "filing",
            "title": "溢多利 2019年年度报告",
            "document_kind": "annual_report",
            "language": "zh",
        }
    )
    with pytest.raises(parse_worker.ParseWorkerError):
        parse_worker._select_pdf_subprocess(
            catalog_config_path=tmp_path / "source_catalog.yaml",
            project_root=tmp_path,
            source_ref=ref,
            expected_read_policy_sha256="b" * 64,
            source_metadata=meta,
            selector_version=None,
            timeout_seconds=30.0,
        )

    cmd = captured["command"]
    env = captured["env"]
    assert isinstance(cmd, list) and "-X" in cmd and "utf8" in cmd
    assert isinstance(env, dict) and env.get("PYTHONUTF8") == "1"
    assert env.get("PYTHONIOENCODING") == "utf-8"


def test_background_summary_parallel_workers_and_provider_schedule(tmp_path: Path) -> None:
    """Verify worker.provider_schedule promotes scheduled tiers per slot while keeping fallbacks."""
    from company_wiki.automation.background_summary import (
        _tiers_for_slot,
        load_background_summary_config,
    )

    cfg_path = tmp_path / "bg.json"
    cfg_path.write_text(
        json.dumps(
            {
                "max_seconds": 300,
                "daily_max_cost_usd": "2.00",
                "worker": {
                    "batch_size": 6,
                    "max_batches_per_tick": 4,
                    "parallel_workers": 3,
                    "provider_schedule": ["glm", "glm", "minimax"],
                    "tick_seconds": 120,
                },
            }
        ),
        encoding="utf-8",
    )
    _, settings = load_background_summary_config(cfg_path)
    assert settings.parallel_workers == 3
    assert settings.provider_schedule == ("glm", "glm", "minimax")

    tiers = [
        ModelTierSpec("glm", {"model_id": "glm-5.3-flash"}, "v1", 0, 0),
        ModelTierSpec("minimax", {"model_id": "MiniMax-M3.1-Flash"}, "v1", 0, 0),
        ModelTierSpec("mimo", {"model_id": "mimo-v2.6-flash"}, "v1", 150000, 600000),
    ]
    assert [t.provider for t in _tiers_for_slot(tiers, 0, settings.provider_schedule)] == ["glm", "minimax", "mimo"]
    assert [t.provider for t in _tiers_for_slot(tiers, 1, settings.provider_schedule)] == ["glm", "minimax", "mimo"]
    assert [t.provider for t in _tiers_for_slot(tiers, 2, settings.provider_schedule)] == ["minimax", "glm", "mimo"]
    assert [t.provider for t in _tiers_for_slot(tiers, 0, ())] == ["glm", "minimax", "mimo"]
