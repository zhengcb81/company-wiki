"""Deterministic unit tests for decoupled background LLM summary worker."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as xml_et

import pytest
import yaml

from company_wiki.automation import background_summary as bg_mod
from company_wiki.automation import narrative_generation as generation_mod
from company_wiki.automation import supervisor as supervisor_mod
from company_wiki.automation.background_summary import (
    BACKGROUND_SUMMARY_REPORT_SCHEMA,
    BACKGROUND_SUMMARY_STATUS_SCHEMA,
    DEFAULT_WINDOWS_TASK_NAME,
    cooled_down_subjects,
    load_background_summary_config,
    rank_unsummarized_candidates,
    read_background_summary_status,
    render_windows_task_xml,
    run_background_summary_tick,
)
from company_wiki.automation.models import (
    Event,
    Job,
    JobStatus,
    RiskClass,
    make_job_key,
)
from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
from company_wiki.automation.narrative_run_store import NarrativeRunStore
from company_wiki.automation.scheduled_summary import _build_summary_request
from company_wiki.automation.store import AutomationStore
from company_wiki.file_mutex import os_file_mutex
from company_wiki.narrative_subject import NarrativeSubject
from company_wiki.source_catalog.incremental_read import (
    IncrementalReadRequest,
    STATE_DEFERRED,
    STATE_FAILED,
    STATE_SKIPPED,
    STATE_SUMMARIZED,
)
from company_wiki.source_catalog.official_json_projection import build_source_projection
from company_wiki.source_catalog.official_json_structure import parse_json_structure
from company_wiki.source_catalog.reader import ReadOnlyCatalogReader
from company_wiki.source_catalog.store import CatalogStore
from company_wiki.source_contract import source_id_for_sha256


REPO_ROOT = Path(__file__).resolve().parents[2]
TASK_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}

SHA_1 = "1" * 64
SHA_2 = "2" * 64
SHA_3 = "3" * 64
SHA_4 = "4" * 64
SHA_5 = "5" * 64
SHA_6 = "6" * 64


def _official_subject() -> NarrativeSubject:
    data = json.dumps(
        {
            "ok": True,
            "result": {
                "page": 1,
                "page_size": 1,
                "page_count": 1,
                "item_total": 1,
                "items": [
                    {
                        "ref": 1,
                        "org_id": 1,
                        "org_name": "Acme",
                        "q": "Expansion?",
                        "a": "Expanding capacity.",
                        "answered": True,
                        "created_at": "2026-10-01 10:00:00",
                        "updated_at": "2026-10-01 10:00:00",
                    }
                ],
            },
        }
    ).encode("utf-8")
    pages = [(hashlib.sha256(data).hexdigest(), len(data), parse_json_structure(data))]
    return NarrativeSubject.from_projection(
        build_source_projection(
            parent_pages=pages,
            layout_id="official-flat-list",
            issuer={"provider_company_id": 1},
            as_of_date="2026-10-08",
        )
    )


def _seed_catalog_doc(
    store: CatalogStore,
    *,
    doc_id: str,
    sha: str,
    title: str,
    document_kind: str,
    mime_type: str = "application/pdf",
    published_date: str | None = "2026-04-01",
    last_seen_at: str = "2026-04-02T00:00:00Z",
    source_status: str = "active",
    location_status: str | None = "active",
    bundle_status: str | None = None,
) -> None:
    source_id = source_id_for_sha256(sha)
    with store.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO roots (root_id, path, kind, priority) "
            "VALUES ('root-1', 'raw', 'directory', 1)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO sources "
            "(source_id, content_sha256, byte_size, mime_type, first_seen_at) "
            "VALUES (?, ?, 1024, ?, ?)",
            (source_id, sha, mime_type, last_seen_at),
        )
        conn.execute(
            "INSERT INTO documents "
            "(document_id, primary_source_id, title, source_type, document_kind, "
            " published_date, source_status, metadata_priority, metadata_json, "
            " first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, 'file', ?, ?, ?, 10, '{}', ?, ?)",
            (
                doc_id,
                source_id,
                title,
                document_kind,
                published_date,
                source_status,
                last_seen_at,
                last_seen_at,
            ),
        )
        if location_status is not None:
            conn.execute(
                "INSERT INTO locations "
                "(location_id, document_id, root_id, relative_path, absolute_path, "
                " source_id, role, location_status, observed_size, observed_mtime_ns, "
                " last_seen_run, metadata_json) "
                "VALUES (?, ?, 'root-1', ?, ?, ?, 'original_primary', ?, 1024, 1, 'scan-1', '{}')",
                (
                    f"loc-{doc_id}",
                    doc_id,
                    f"{doc_id}.pdf",
                    f"raw/{doc_id}.pdf",
                    source_id,
                    location_status,
                ),
            )
        if bundle_status is not None:
            conn.execute(
                "INSERT INTO narrative_artifact_versions "
                "(artifact_version_id, work_key, effect_id, document_id, source_id, "
                " source_sha256, artifact_role, object_key, content_sha256, byte_size, "
                " producer_name, producer_version, policy_sha256, selection_status, "
                " quality_status, metadata_json, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'narrative_bundle', ?, ?, 256, "
                " 'test', '1.0.0', ?, 'selected', 'verified', '{}', ?, ?)",
                (
                    f"ver-{doc_id}",
                    f"wk-{doc_id}",
                    f"eff-{doc_id}",
                    doc_id,
                    source_id,
                    sha,
                    f"objects/{doc_id}.json",
                    sha,
                    sha,
                    bundle_status,
                    last_seen_at,
                ),
            )


def _setup_worker_env(
    tmp_path: Path,
    *,
    docs: list[dict[str, Any]],
    worker_overrides: dict[str, Any] | None = None,
    daily_max_cost_usd: str = "2.00",
) -> tuple[Path, Path, Path, Path, Path]:
    project_root = tmp_path / "proj"
    cfg_dir = project_root / "config"
    cfg_dir.mkdir(parents=True)
    raw_dir = project_root / "raw"
    raw_dir.mkdir()
    catalog_dir = project_root / ".source_catalog"
    catalog_dir.mkdir()

    catalog_yaml = cfg_dir / "source_catalog.yaml"
    catalog_yaml.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.0",
                "catalog_dir": ".source_catalog",
                "roots": [
                    {
                        "root_id": "root-1",
                        "path": "raw",
                        "kind": "directory",
                        "priority": 1,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    store = CatalogStore(catalog_dir / "catalog.sqlite3")
    for spec in docs:
        _seed_catalog_doc(store, **spec)

    worker_cfg: dict[str, Any] = {
        "document_kinds": [
            "annual_report",
            "prospectus",
            "semi_annual_report",
            "quarterly_report",
        ],
        "mime_types": [
            "application/pdf",
            "text/html",
            "application/xhtml+xml",
            "text/plain",
        ],
        "batch_size": 2,
        "max_batches_per_tick": 3,
        "tick_seconds": 600,
        "min_batch_remaining_seconds": 180,
        "candidate_scan_limit": 8000,
        "failure_cooldown_days": 7,
        "transient_cooldown_hours": 6,
        "max_terminal_failures": 2,
    }
    if worker_overrides:
        worker_cfg.update(worker_overrides)

    summary_cfg = cfg_dir / "background_summary.json"
    summary_cfg.write_text(
        json.dumps(
            {
                "profile": "P4M4",
                "selector_version": "0.9.0",
                "reading_model_projection": "reading-model-input/7",
                "max_seconds": 360,
                "max_tokens": 600_000,
                "max_cost_usd": "0.80",
                "daily_max_cost_usd": daily_max_cost_usd,
                "model": {
                    "timeout_seconds": 180,
                    "max_request_bytes": 524288,
                    "max_response_bytes": 262144,
                },
                "pricing": {
                    "version": "flash-default/2026-12",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
                "worker": worker_cfg,
            }
        ),
        encoding="utf-8",
    )

    llm_yaml = project_root / "config.yaml"
    llm_yaml.write_text(
        yaml.safe_dump({"llm": {"provider": "minimax", "max_tokens": 8192}}),
        encoding="utf-8",
    )
    auto_db = catalog_dir / "automation.sqlite3"
    return catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir


# --------------------------------------------------------------------------- #
# 1. P4M4 Concurrency Profile & Repo Config Validation
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_p4m4_profile_slots_batch_request_and_generation(tmp_path: Path) -> None:
    slots = supervisor_mod.profile_slots("P4M4")
    assert slots == (
        supervisor_mod.WorkerSlot("compute", 1),
        supervisor_mod.WorkerSlot("compute", 2),
        supervisor_mod.WorkerSlot("compute", 3),
        supervisor_mod.WorkerSlot("compute", 4),
        supervisor_mod.WorkerSlot("model", 1),
        supervisor_mod.WorkerSlot("model", 2),
        supervisor_mod.WorkerSlot("model", 3),
        supervisor_mod.WorkerSlot("model", 4),
    )
    assert [s.worker_id for s in slots] == [
        "compute-1",
        "compute-2",
        "compute-3",
        "compute-4",
        "model-1",
        "model-2",
        "model-3",
        "model-4",
    ]
    # Existing profiles remain unchanged.
    assert len(supervisor_mod.profile_slots("P1")) == 1
    assert len(supervisor_mod.profile_slots("P2")) == 2
    assert len(supervisor_mod.profile_slots("P4")) == 4
    assert len(supervisor_mod.profile_slots("P2M2")) == 4

    cfg = supervisor_mod.SupervisorConfig(
        db_path=tmp_path / "auto.sqlite3",
        log_dir=tmp_path / "logs",
        profile="P4M4",
        runtime_factory_path="mod:factory",
        runtime_options_json="{}",
        compute_job_types=("source.narrative_select", "source.narrative_verify"),
        model_job_types=("source.narrative_summarize",),
    )
    assert cfg.profile == "P4M4"

    raw_req = {
        "schema_version": "narrative-batch-request/1",
        "run_id": "p4m4-run",
        "sources": [
            {
                "schema_version": "2.0",
                "document_id": "doc-1",
                "source_id": source_id_for_sha256(SHA_1),
                "content_sha256": SHA_1,
                "byte_size": 1024,
                "mime_type": "application/pdf",
            }
        ],
        "profile": "P4M4",
        "max_seconds": 360,
        "max_tokens": 600_000,
        "max_cost_usd": "0.80",
        "model": {
            "model_id": "MiniMax-M3.1-Flash",
            "endpoint": "https://api.minimaxi.com/v1/chat/completions",
            "api_key_env": "MINIMAX_API_KEY",
        },
        "pricing": {
            "version": "minimax-m3.1-flash/2026-12",
            "input_micro_usd_per_million_tokens": 300_000,
            "output_micro_usd_per_million_tokens": 1_200_000,
        },
    }
    req = NarrativeBatchRequest.from_dict(raw_req)
    assert req.profile == "P4M4"
    assert NarrativeBatchRequest.from_dict(req.to_dict()).input_hash == req.input_hash

    manifest = generation_mod.projection_generation_manifest(
        req,
        _official_subject(),
        language="en",
        execution_versions={
            "selector": "0.8.0",
            "adapter": "openai-compatible-http/1",
            "prompt": "reading-projection/1.0.0",
        },
        bundle_producer="1.0.0",
        narrative_adapter_version="1.0.0",
    )
    assert manifest["profile"] == "P4M4"

    with pytest.raises(ValueError, match="P4M4"):
        NarrativeBatchRequest.from_dict({**raw_req, "profile": "P8M8"})


@pytest.mark.unit
def test_versioned_background_summary_json_is_valid_and_consumable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-placeholder")
    config_file = REPO_ROOT / "config" / "background_summary.json"
    raw, settings = load_background_summary_config(config_file)
    assert raw["profile"] == "P2M2"
    assert raw["pricing_by_provider"]["minimax"]["input_micro_usd_per_million_tokens"] == 0
    assert raw["pricing_by_provider"]["glm"]["input_micro_usd_per_million_tokens"] == 0
    assert raw["selector_version"] == "0.9.0"
    assert raw["reading_model_projection"] == "reading-model-input/7"
    assert raw["max_seconds"] == 540
    assert raw["max_tokens"] == 3_000_000
    assert settings.daily_cap_micro_usd == 2_000_000
    assert settings.batch_size == 12
    assert settings.max_batches_per_tick == 6
    assert settings.tick_seconds == 900.0
    assert settings.min_batch_remaining_seconds == 0.0
    assert settings.failure_cooldown_days == 1
    assert settings.transient_cooldown_hours == 0
    assert raw["fallback_on_resume"] is True
    assert set(raw["pricing_by_provider"]) == {"minimax", "glm", "mimo"}

    args = argparse.Namespace(
        llm_config=REPO_ROOT / "config.yaml",
        llm_provider="minimax",
        summary_batch_config=config_file,
        allow_local_model_http=False,
    )
    req_dict = _build_summary_request(
        args,
        600,
        "cfg-check-run",
        [
            {
                "schema_version": "2.0",
                "document_id": "doc-cfg",
                "source_id": source_id_for_sha256(SHA_1),
                "content_sha256": SHA_1,
                "byte_size": 512,
                "mime_type": "application/pdf",
            }
        ],
    )
    req = NarrativeBatchRequest.from_dict(req_dict)
    assert req.profile == "P2M2"
    assert req.selector_version == "0.9.0"
    assert req.reading_model_projection == "reading-model-input/7"
    assert req.max_tokens == 3_000_000
    assert req.max_micro_usd == 800_000


# --------------------------------------------------------------------------- #
# 2. Storage-Owner Query: CatalogCandidateReads.unsummarized_core_filings
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_unsummarized_core_filings_filters_retired_missing_mime_and_visible_bundles(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "catalog.sqlite3"
    store = CatalogStore(db_path)
    # Included: active, active location, matching MIME, no bundle.
    _seed_catalog_doc(
        store,
        doc_id="doc-keep-nobundle",
        sha=SHA_1,
        title="2025年年度报告",
        document_kind="annual_report",
        mime_type="application/pdf",
    )
    # Included: active, active location, only a RETIRED bundle exists.
    _seed_catalog_doc(
        store,
        doc_id="doc-keep-retired-bundle",
        sha=SHA_2,
        title="2025年半年度报告",
        document_kind="semi_annual_report",
        mime_type="text/html",
        bundle_status="retired",
    )
    # Excluded: retired document.
    _seed_catalog_doc(
        store,
        doc_id="doc-skip-retired-doc",
        sha=SHA_3,
        title="Retired AR",
        document_kind="annual_report",
        source_status="retired",
    )
    # Excluded: missing location (no active location).
    _seed_catalog_doc(
        store,
        doc_id="doc-skip-missing-loc",
        sha=SHA_4,
        title="Missing File AR",
        document_kind="annual_report",
        location_status="missing",
    )
    # Excluded: non-matching MIME (application/json).
    _seed_catalog_doc(
        store,
        doc_id="doc-skip-json-mime",
        sha=SHA_5,
        title="JSON Filing",
        document_kind="annual_report",
        mime_type="application/json",
    )
    # Excluded: already has a VISIBLE narrative_bundle.
    _seed_catalog_doc(
        store,
        doc_id="doc-skip-visible-bundle",
        sha=SHA_6,
        title="Already Summarized AR",
        document_kind="annual_report",
        bundle_status="visible",
    )

    with ReadOnlyCatalogReader(db_path) as reader:
        rows = reader.candidate_reads.unsummarized_core_filings(
            document_kinds=("annual_report", "semi_annual_report"),
            mime_types=("application/pdf", "text/html"),
            limit=50,
        )
        assert {r["document_id"] for r in rows} == {
            "doc-keep-nobundle",
            "doc-keep-retired-bundle",
        }
        with pytest.raises(ValueError, match="document_kinds"):
            reader.candidate_reads.unsummarized_core_filings(
                document_kinds=(), mime_types=("application/pdf",), limit=10
            )
        with pytest.raises(ValueError, match="mime_types"):
            reader.candidate_reads.unsummarized_core_filings(
                document_kinds=("annual_report",), mime_types=(), limit=10
            )
        with pytest.raises(ValueError, match="limit"):
            reader.candidate_reads.unsummarized_core_filings(
                document_kinds=("annual_report",), mime_types=("application/pdf",), limit=0
            )


# --------------------------------------------------------------------------- #
# 3. Priority Ranking & Failure Cooldown
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_rank_unsummarized_candidates_orders_year_kind_and_tiebreakers() -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        # Old 2024 annual report
        {
            "document_id": "d-2024-ar",
            "document_kind": "annual_report",
            "published_date": "2024-04-30",
            "title": "2023年年度报告",
            "last_seen_at": "2026-01-01T00:00:00Z",
        },
        # 2025 from Chinese title (no published_date)
        {
            "document_id": "d-2025-title-cn",
            "document_kind": "annual_report",
            "published_date": None,
            "title": "2025年年度报告",
            "last_seen_at": "2026-03-01T00:00:00Z",
        },
        # 2026 from compact mdb-YYYYMMDD title (no published_date)
        {
            "document_id": "d-2026-mdb",
            "document_kind": "semi_annual_report",
            "published_date": None,
            "title": "mdb-20260131",
            "last_seen_at": "2026-02-01T00:00:00Z",
        },
        # Undated prospectus promoted to current year (2026), kind rank 1 (ahead of semi_annual=2)
        {
            "document_id": "d-2026-prospectus-undated",
            "document_kind": "prospectus",
            "published_date": None,
            "title": "招股说明书(申报稿)",
            "last_seen_at": "2026-01-15T00:00:00Z",
        },
        # Two 2026 annual reports to verify published_date DESC, last_seen_at DESC, document_id ASC
        {
            "document_id": "d-2026-ar-b",
            "document_kind": "annual_report",
            "published_date": "2026-04-10",
            "title": "AR B",
            "last_seen_at": "2026-04-11T00:00:00Z",
        },
        {
            "document_id": "d-2026-ar-a",
            "document_kind": "annual_report",
            "published_date": "2026-04-10",
            "title": "AR A",
            "last_seen_at": "2026-04-11T00:00:00Z",
        },
        {
            "document_id": "d-2026-ar-newer-pub",
            "document_kind": "annual_report",
            "published_date": "2026-04-20",
            "title": "AR Newer",
            "last_seen_at": "2026-04-20T00:00:00Z",
        },
        # 2026 quarterly report (kind rank 3)
        {
            "document_id": "d-2026-q1",
            "document_kind": "quarterly_report",
            "published_date": "2026-04-28",
            "title": "2026 Q1",
            "last_seen_at": "2026-04-29T00:00:00Z",
        },
    ]

    ranked = rank_unsummarized_candidates(rows, now_utc=now)
    assert [r["document_id"] for r in ranked] == [
        "d-2026-ar-newer-pub",
        "d-2026-ar-a",
        "d-2026-ar-b",
        "d-2026-prospectus-undated",
        "d-2026-mdb",
        "d-2026-q1",
        "d-2025-title-cn",
        "d-2024-ar",
    ]


@pytest.mark.unit
def test_cooled_down_subjects_handles_hard_transient_and_fallback_folding(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    def iso(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    failed_jobs = [
        # 1. Hard failure within 7d -> cooled down.
        {
            "subject_id": "sub-hard-recent",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=3)),
            "last_error_code": "PARSER_INCOMPLETE",
            "run_id": "bg-sum-1",
        },
        # 2. Single hard failure older than 7d across primary + fb1 + fb2 -> folds into 1 logical run -> eligible!
        {
            "subject_id": "sub-hard-folded-old",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=10)),
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-old-a",
        },
        {
            "subject_id": "sub-hard-folded-old",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=10)),
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-old-a-fb1-glm",
        },
        {
            "subject_id": "sub-hard-folded-old",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=10)),
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-old-a-fb2-mimo",
        },
        # 3. Hard failure across 2 distinct logical runs even if >7d old -> permanently excluded (>= max_terminal_failures=2).
        {
            "subject_id": "sub-hard-perm-ban",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=20)),
            "last_error_code": "PARSER_INCOMPLETE",
            "run_id": "bg-sum-old-1",
        },
        {
            "subject_id": "sub-hard-perm-ban",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(days=12)),
            "last_error_code": "PARSER_INCOMPLETE",
            "run_id": "bg-sum-old-2",
        },
        # 4. Transient failure within 6h -> cooled down.
        {
            "subject_id": "sub-transient-recent",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=2)),
            "last_error_code": "MODEL_RATE_LIMIT",
            "run_id": "bg-sum-t1",
        },
        # 5. Many transient failures older than 6h -> NEVER permanently banned -> eligible!
        {
            "subject_id": "sub-transient-expired",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=24)),
            "last_error_code": "MODEL_TIMEOUT",
            "run_id": "bg-sum-t-old-1",
        },
        {
            "subject_id": "sub-transient-expired",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=12)),
            "last_error_code": "MODEL_RATE_LIMIT",
            "run_id": "bg-sum-t-old-2",
        },
        {
            "subject_id": "sub-transient-expired",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=7)),
            "last_error_code": "MODEL_HTTP_INCOMPLETE",
            "run_id": "bg-sum-t-old-3",
        },
    ]

    excluded = cooled_down_subjects(
        failed_jobs,
        now_utc=now,
        failure_cooldown_days=7,
        transient_cooldown_hours=6,
        max_terminal_failures=2,
    )
    assert excluded == {
        "sub-hard-recent",
        "sub-hard-perm-ban",
        "sub-transient-recent",
    }

    # Verify NarrativeRunStore.read_failed_narrative_jobs returns [] on absent DB and reads real dead_letter rows.
    missing_db = tmp_path / "absent.sqlite3"
    assert NarrativeRunStore.read_failed_narrative_jobs(missing_db) == []
    assert not missing_db.exists()

    db_path = tmp_path / "auto.sqlite3"
    auto = AutomationStore(db_path)
    ts = "2026-12-15T10:00:00Z"
    ev = Event("ev-1", "source.revision_registered", "source_revision", "doc-dead", SHA_1, "{}", "p", ts, ts)
    auto.put_event(ev)
    job = Job(
        job_id="job-dead",
        job_key=make_job_key("source.narrative_summarize", "source_revision", "doc-dead", SHA_1, "p", "1.0.0"),
        job_type="source.narrative_summarize",
        subject_type="source_revision",
        subject_id="doc-dead",
        input_hash=SHA_1,
        policy_version="p",
        handler_version="1.0.0",
        risk_class=RiskClass.LOW,
        status=JobStatus.DEAD_LETTER,
        priority=10,
        not_before=ts,
        max_attempts=1,
        created_from_event_id=ev.event_id,
        created_at=ts,
        updated_at=ts,
        last_error_code="PARSER_INCOMPLETE",
        last_error_detail=None,
    )
    auto.put_job(job)
    NarrativeRunStore(db_path).create_run(
        run_id="bg-sum-real-1",
        input_hash=SHA_1,
        job_ids=(job.job_id,),
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_micro_usd_per_million_tokens=300_000,
        output_micro_usd_per_million_tokens=1_200_000,
        max_tokens=100_000,
        max_micro_usd=1_000_000,
        max_output_bytes=1_000_000,
        created_at=ts,
    )
    rows = NarrativeRunStore.read_failed_narrative_jobs(db_path)
    assert rows == [
        {
            "subject_id": "doc-dead",
            "status": "dead_letter",
            "updated_at": ts,
            "last_error_code": "PARSER_INCOMPLETE",
            "run_id": "bg-sum-real-1",
        }
    ]


# --------------------------------------------------------------------------- #
# 4. Single-Tick Runner Behaviors
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_tick_returns_already_running_when_lock_held_without_clobbering_status(
    tmp_path: Path,
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[{"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR", "document_kind": "annual_report"}],
    )
    status_path = catalog_dir / "background-summary-status.json"
    sentinel = json.dumps({"sentinel": "keep-untouched"})
    status_path.write_text(sentinel, encoding="utf-8")

    with os_file_mutex(catalog_dir / "bg-summary-tick.lock", timeout_seconds=0.1):
        result = run_background_summary_tick(
            config_path=catalog_yaml,
            summary_config_path=summary_cfg,
            llm_config_path=llm_yaml,
            automation_db=auto_db,
        )

    assert result["status"] == "already_running"
    assert result["batches_executed"] == 0
    assert status_path.read_text(encoding="utf-8") == sentinel
    assert not (catalog_dir / "background-summary-runs.jsonl").exists()


@pytest.mark.unit
def test_tick_pre_batch_daily_budget_hard_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[{"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR", "document_kind": "annual_report"}],
    )
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: 2_000_000),
    )
    executed: list[IncrementalReadRequest] = []
    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=lambda req: executed.append(req) or {},
    )
    assert result["status"] == "daily_summary_budget_exceeded"
    assert result["stop_reason"] == "daily_summary_budget_exceeded"
    assert result["batches_executed"] == 0
    assert executed == []
    assert (catalog_dir / "background-summary-status.json").is_file()


@pytest.mark.unit
def test_tick_mid_tick_daily_budget_stop_after_batch_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report"},
            {"doc_id": "doc-3", "sha": SHA_3, "title": "2026 AR 3", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 3},
    )
    spent_state = {"micro": 1_500_000}
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: spent_state["micro"]),
    )

    executed: list[str] = []

    def fake_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        doc_id = req.sources[0].document_id
        executed.append(doc_id)
        spent_state["micro"] = 2_000_000  # Exhaust daily budget during batch 1.
        return {
            "items": [
                {
                    "source_ref": req.sources[0].to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
            ],
            "usage": {"cost_usd": "0.500000", "tokens": 5000, "model_requests": 1},
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fake_exec,
    )
    assert executed == ["doc-1"]
    assert result["batches_executed"] == 1
    assert result["stop_reason"] == "daily_summary_budget_exceeded"
    assert result["status"] == "completed"
    assert result["counts"][STATE_SUMMARIZED] == 1


@pytest.mark.unit
def test_tick_tail_time_guard_yields_cleanly_after_batch_1(tmp_path: Path) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report"},
        ],
        worker_overrides={
            "batch_size": 1,
            "max_batches_per_tick": 3,
            "tick_seconds": 600,
            "min_batch_remaining_seconds": 180,
        },
    )
    clock = {"t": 1000.0}

    def fake_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        # Simulate batch 1 taking 450s -> only 150s left (< 180s min_batch_remaining_seconds).
        clock["t"] += 450.0
        return {
            "items": [
                {
                    "source_ref": req.sources[0].to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
            ],
            "usage": {"cost_usd": "0.100000", "tokens": 1000, "model_requests": 1},
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fake_exec,
        monotonic_fn=lambda: clock["t"],
    )
    assert result["batches_executed"] == 1
    assert result["stop_reason"] == "tick_time_budget_reached"
    assert result["status"] == "completed"


@pytest.mark.unit
def test_tick_dry_run_selects_prioritized_candidates_without_running_or_writing(
    tmp_path: Path,
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {
                "doc_id": "doc-2024",
                "sha": SHA_1,
                "title": "2024 AR",
                "document_kind": "annual_report",
                "published_date": "2024-04-01",
            },
            {
                "doc_id": "doc-2026-ar",
                "sha": SHA_2,
                "title": "2026 AR",
                "document_kind": "annual_report",
                "published_date": "2026-04-01",
            },
            {
                "doc_id": "doc-2026-prosp",
                "sha": SHA_3,
                "title": "招股说明书",
                "document_kind": "prospectus",
                "published_date": None,
            },
        ],
        worker_overrides={"batch_size": 2},
    )
    called = False

    def fail_if_called(_req: IncrementalReadRequest) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        dry_run=True,
        read_executor=fail_if_called,
        now_fn=lambda: datetime(2026, 12, 15, 0, 0, 0, tzinfo=timezone.utc),
    )
    assert called is False
    assert result["status"] == "dry_run"
    assert result["batches_executed"] == 0
    assert result["selected_document_ids"] == ["doc-2026-ar", "doc-2026-prosp"]
    assert not (catalog_dir / "background-summary-status.json").exists()
    assert not (catalog_dir / "background-summary-runs.jsonl").exists()
    assert not (catalog_dir / "bg-summary-tick.lock").exists()


@pytest.mark.unit
def test_tick_happy_path_multi_batch_persists_pathless_secret_free_observability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINIMAX_API_KEY", "test-secret-must-never-leak-into-receipts")
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-04"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-03"},
            {"doc_id": "doc-3", "sha": SHA_3, "title": "2026 AR 3", "document_kind": "annual_report", "published_date": "2026-04-02"},
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 4},
    )

    batches_seen: list[list[str]] = []

    def fake_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        ids = [src.document_id for src in req.sources]
        batches_seen.append(ids)
        return {
            "items": [
                {
                    "source_ref": src.to_dict(),
                    "state": STATE_SUMMARIZED if src.document_id != "doc-3" else STATE_SKIPPED,
                    "reused": False,
                    "reason_codes": [],
                }
                for src in req.sources
            ],
            "usage": {"cost_usd": "0.050000", "tokens": 2500, "model_requests": len(ids)},
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fake_exec,
    )
    assert batches_seen == [["doc-1", "doc-2"], ["doc-3"]]
    assert result["schema_version"] == BACKGROUND_SUMMARY_STATUS_SCHEMA
    assert result["status"] == "completed"
    assert result["stop_reason"] == "queue_empty"
    assert result["batches_executed"] == 2
    assert result["counts"][STATE_SUMMARIZED] == 2
    assert result["counts"][STATE_SKIPPED] == 1

    status_file = catalog_dir / "background-summary-status.json"
    runs_file = catalog_dir / "background-summary-runs.jsonl"
    status_text = status_file.read_text(encoding="utf-8")
    runs_lines = runs_file.read_text(encoding="utf-8").splitlines()
    assert len(runs_lines) == 1
    assert json.loads(status_text) == result
    assert json.loads(runs_lines[0]) == result

    # Zero secrets and zero absolute local paths in persisted observability files.
    combined = status_text + "\n" + runs_lines[0]
    assert "test-secret-must-never-leak-into-receipts" not in combined
    assert str(tmp_path) not in combined
    assert str(catalog_dir) not in combined

    # Read-only status report returns live queue counts + last_tick.
    report = read_background_summary_status(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        automation_db=auto_db,
    )
    assert report["schema_version"] == BACKGROUND_SUMMARY_REPORT_SCHEMA
    assert report["unsummarized_total"] == 3
    assert report["unsummarized_by_kind"] == {"annual_report": 3}
    assert report["last_tick"]["tick_id"] == result["tick_id"]


@pytest.mark.unit
def test_tick_short_circuits_on_all_failed_batch(tmp_path: Path) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 4},
    )
    executed: list[str] = []

    def fail_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        executed.append(req.sources[0].document_id)
        return {
            "items": [
                {
                    "source_ref": req.sources[0].to_dict(),
                    "state": STATE_FAILED,
                    "reused": False,
                    "reason_codes": ["MODEL_RATE_LIMIT"],
                }
            ],
            "usage": {"cost_usd": "0", "tokens": 0, "model_requests": 0},
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fail_exec,
    )
    assert executed == ["doc-1"]
    assert result["batches_executed"] == 1
    assert result["stop_reason"] == "batch_failed"
    assert result["status"] == "batch_failed"
    assert result["counts"][STATE_FAILED] == 1


@pytest.mark.unit
def test_tick_handles_deferred_daily_budget_from_receipt_body(tmp_path: Path) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 3},
    )
    executed: list[str] = []

    def deferred_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        executed.append(req.sources[0].document_id)
        return {
            "items": [
                {
                    "source_ref": req.sources[0].to_dict(),
                    "state": STATE_DEFERRED,
                    "reused": False,
                    "reason_codes": ["daily_summary_budget_exceeded"],
                }
            ],
            "usage": {
                "cost_usd": "0",
                "tokens": 0,
                "model_requests": 0,
                "summary_batch": {
                    "status": "deferred",
                    "error": "daily_summary_budget_exceeded",
                },
            },
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=deferred_exec,
    )
    assert executed == ["doc-1"]
    assert result["stop_reason"] == "daily_summary_budget_exceeded"
    assert result["counts"][STATE_DEFERRED] == 1


# --------------------------------------------------------------------------- #
# 5. Windows Task Scheduler XML Rendering
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_render_windows_task_xml_uses_pythonw_triggers_settings_and_escaping(
    tmp_path: Path,
) -> None:
    py_dir = tmp_path / "py & bin"
    py_dir.mkdir()
    py_exe = py_dir / "python.exe"
    pyw_exe = py_dir / "pythonw.exe"
    py_exe.write_bytes(b"")
    pyw_exe.write_bytes(b"")

    repo_dir = tmp_path / "repo & workspace"
    (repo_dir / "scripts").mkdir(parents=True)
    (repo_dir / "config").mkdir(parents=True)
    script_path = repo_dir / "scripts" / "background_summary_worker.py"
    cfg_path = repo_dir / "config" / "source_catalog.yaml"
    sum_cfg_path = repo_dir / "config" / "background_summary.json"
    llm_cfg_path = repo_dir / "config.yaml"

    xml_text = render_windows_task_xml(
        script_path=script_path,
        config_path=cfg_path,
        summary_config_path=sum_cfg_path,
        llm_config_path=llm_cfg_path,
        python_executable=py_exe,
        task_name=DEFAULT_WINDOWS_TASK_NAME,
        interval_minutes=15,
        working_directory=repo_dir,
        start_boundary="2026-12-15T00:05:00",
        user_id="S-1-5-21-123456",
    )

    assert xml_text.startswith('<?xml version="1.0" encoding="UTF-16"?>\n')
    assert "&amp;" in xml_text  # Properly XML-escaped ampersand in paths.
    root = xml_et.fromstring(xml_text)
    assert root.attrib["version"] == "1.3"
    assert root.findtext("t:RegistrationInfo/t:URI", namespaces=TASK_NS) == DEFAULT_WINDOWS_TASK_NAME
    assert root.findtext("t:Triggers/t:LogonTrigger/t:Delay", namespaces=TASK_NS) == "PT2M"
    assert root.findtext("t:Triggers/t:LogonTrigger/t:Enabled", namespaces=TASK_NS) == "true"
    assert (
        root.findtext("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", namespaces=TASK_NS)
        == "PT15M"
    )
    assert (
        root.findtext(
            "t:Triggers/t:TimeTrigger/t:Repetition/t:StopAtDurationEnd", namespaces=TASK_NS
        )
        == "false"
    )
    assert (
        root.findtext("t:Triggers/t:TimeTrigger/t:StartBoundary", namespaces=TASK_NS)
        == "2026-12-15T00:05:00"
    )
    assert root.findtext("t:Principals/t:Principal/t:LogonType", namespaces=TASK_NS) == "InteractiveToken"
    assert root.findtext("t:Principals/t:Principal/t:RunLevel", namespaces=TASK_NS) == "LeastPrivilege"
    assert root.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=TASK_NS) == "IgnoreNew"
    assert root.findtext("t:Settings/t:DisallowStartIfOnBatteries", namespaces=TASK_NS) == "false"
    assert root.findtext("t:Settings/t:StopIfGoingOnBatteries", namespaces=TASK_NS) == "false"
    assert root.findtext("t:Settings/t:StartWhenAvailable", namespaces=TASK_NS) == "true"
    assert root.findtext("t:Settings/t:RunOnlyIfIdle", namespaces=TASK_NS) == "false"
    assert root.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=TASK_NS) == "PT30M"
    assert root.findtext("t:Actions/t:Exec/t:Command", namespaces=TASK_NS) == str(pyw_exe.resolve())
    args_text = root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=TASK_NS) or ""
    assert "-B -X utf8" in args_text
    assert " tick " in args_text
    assert "--summary-config" in args_text
    assert "--llm-config" in args_text

    # When pythonw.exe does not exist beside python.exe, falls back cleanly to python.exe.
    pyw_exe.unlink()
    fallback_xml = render_windows_task_xml(
        script_path=script_path,
        config_path=cfg_path,
        summary_config_path=sum_cfg_path,
        llm_config_path=llm_cfg_path,
        python_executable=py_exe,
        interval_minutes=15,
        working_directory=repo_dir,
        start_boundary="2026-12-15T00:05:00",
    )
    fallback_root = xml_et.fromstring(fallback_xml)
    assert fallback_root.findtext("t:Actions/t:Exec/t:Command", namespaces=TASK_NS) == str(
        py_exe.resolve()
    )


@pytest.mark.unit
def test_cli_tick_dry_run_status_and_print_xml_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import background_summary_worker as cli_mod

    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[{"doc_id": "doc-cli-1", "sha": SHA_1, "title": "2026 AR", "document_kind": "annual_report"}],
    )

    rc_dry = cli_mod.main(
        [
            "tick",
            "--config",
            str(catalog_yaml),
            "--summary-config",
            str(summary_cfg),
            "--llm-config",
            str(llm_yaml),
            "--automation-db",
            str(auto_db),
            "--dry-run",
        ]
    )
    assert rc_dry == 0
    dry_payload = json.loads(capsys.readouterr().out)
    assert dry_payload["status"] == "dry_run"
    assert dry_payload["selected_document_ids"] == ["doc-cli-1"]

    rc_status = cli_mod.main(
        [
            "status",
            "--config",
            str(catalog_yaml),
            "--summary-config",
            str(summary_cfg),
            "--automation-db",
            str(auto_db),
        ]
    )
    assert rc_status == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["schema_version"] == BACKGROUND_SUMMARY_REPORT_SCHEMA
    assert status_payload["unsummarized_total"] == 1

    rc_xml = cli_mod.main(
        [
            "install-windows-task",
            "--config",
            str(catalog_yaml),
            "--summary-config",
            str(summary_cfg),
            "--llm-config",
            str(llm_yaml),
            "--interval-minutes",
            "15",
            "--print-xml-only",
        ]
    )
    assert rc_xml == 0
    xml_out = capsys.readouterr().out
    assert xml_out.startswith('<?xml version="1.0" encoding="UTF-16"?>')
    assert "PT15M" in xml_out
    assert bg_mod.BACKGROUND_SUMMARY_STATUS_SCHEMA == "cwp-bg-summary-status/1"


@pytest.mark.unit
def test_tick_default_canonical_composition_wires_receipts_and_summary_owner(
    tmp_path: Path,
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {
                "doc_id": "doc-wire-1",
                "sha": SHA_1,
                "title": "2026 AR Wire",
                "document_kind": "annual_report",
            }
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 1},
    )

    owner_calls: list[dict[str, Any]] = []

    class StubSummaryOwner:
        def exists(self, _db: Path, _run_id: str) -> bool:
            return False

        def usage(self, _db: Path, _run_id: str) -> dict[str, Any]:
            return {
                "model_requests": 1,
                "model_attempts": 1,
                "tokens": 1234,
                "estimated_micro_usd": 5000,
                "cost_usd": "0.005000",
                "cost_state": "settled",
                "unknown_reservations": 0,
                "unsettled_reservations": 0,
            }

        def matches_existing(self, _db: Path, _run_id: str, _exec: object) -> bool:
            return False

        def run(
            self,
            args: Any,
            config_path: Path,
            max_seconds: float,
            automation_db: Path,
            *,
            run_id: str,
            sources: list[dict[str, Any]],
            saved_execution: Any,
            on_admitted: Any,
            resume_existing: bool = False,
        ) -> dict[str, Any]:
            owner_calls.append(
                {
                    "summary_batch_config": args.summary_batch_config,
                    "llm_config": args.llm_config,
                    "run_id": run_id,
                    "sources": sources,
                    "max_seconds": max_seconds,
                    "saved_execution": saved_execution,
                    "resume_existing": resume_existing,
                }
            )
            on_admitted({"request": {"run_id": run_id}, "work_dir": "w", "native_run": {}, "execution_sha256": SHA_1})
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": "doc-wire-1",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-wire-1",
                            "content_sha256": SHA_2,
                            "byte_size": 321,
                        },
                        "errors": [],
                    }
                ],
                "budget": {"tokens": 1234, "estimated_micro_usd": 5000},
            }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        summary_owner=StubSummaryOwner(),
    )
    assert len(owner_calls) == 1
    assert owner_calls[0]["summary_batch_config"] == summary_cfg.resolve()
    assert owner_calls[0]["llm_config"] == llm_yaml.resolve()
    assert owner_calls[0]["run_id"].startswith("bg-sum-")
    assert owner_calls[0]["saved_execution"] is None
    assert owner_calls[0]["resume_existing"] is False
    assert result["status"] == "completed"
    assert result["counts"][STATE_SUMMARIZED] == 1
    assert result["batches"][0]["tokens"] == 1234
    assert result["batches"][0]["cost_usd"] == "0.005000"
    assert (catalog_dir / "reading-runs").is_dir()


# --------------------------------------------------------------------------- #
# 6. Round 1 Audit Regression Tests (P0-1, P1-1, P1-2, P2-2, P2-3, P2-4)
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_unsummarized_core_filings_query_plan_avoids_idx_locations_status(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "plan.sqlite3"
    store = CatalogStore(db_path)
    _seed_catalog_doc(
        store,
        doc_id="doc-plan-1",
        sha=SHA_1,
        title="2026 AR",
        document_kind="annual_report",
    )

    with ReadOnlyCatalogReader(db_path) as reader:
        # Confirm both indexes exist on the production schema.
        index_names = {
            row["name"]
            for row in reader.fetchall(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='locations'"
            )
        }
        assert "idx_locations_status" in index_names
        assert "idx_locations_source" in index_names

        captured: list[tuple[str, tuple[Any, ...]]] = []
        orig_fetchall = reader._session.fetchall

        def spy_fetchall(sql: str, params: Any = ()) -> Any:
            captured.append((sql, tuple(params)))
            return orig_fetchall(sql, params)

        reader._session.fetchall = spy_fetchall  # type: ignore[method-assign]
        rows = reader.candidate_reads.unsummarized_core_filings(
            document_kinds=("annual_report", "prospectus"),
            mime_types=("application/pdf",),
            limit=10,
        )
        assert len(rows) == 1
        assert len(captured) == 1
        sql, params = captured[0]
        plan_rows = orig_fetchall("EXPLAIN QUERY PLAN " + sql, params)
        plan_text = "\n".join(str(row["detail"]) for row in plan_rows)
        assert "idx_locations_status" not in plan_text
        assert (
            "idx_locations_source" in plan_text or "idx_locations_document" in plan_text
        ), plan_text


@pytest.mark.unit
def test_unsummarized_core_filings_kind_priority_keeps_undated_core_ahead_of_quarterly(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "order.sqlite3"
    store = CatalogStore(db_path)
    _seed_catalog_doc(
        store,
        doc_id="doc-dated-q1",
        sha=SHA_1,
        title="2026 Q1",
        document_kind="quarterly_report",
        published_date="2026-04-28",
        last_seen_at="2026-04-29T00:00:00Z",
    )
    _seed_catalog_doc(
        store,
        doc_id="doc-undated-ar",
        sha=SHA_2,
        title="2025年年度报告",
        document_kind="annual_report",
        published_date=None,
        last_seen_at="2026-01-01T00:00:00Z",
    )
    _seed_catalog_doc(
        store,
        doc_id="doc-undated-prosp",
        sha=SHA_3,
        title="招股说明书",
        document_kind="prospectus",
        published_date=None,
        last_seen_at="2026-01-02T00:00:00Z",
    )

    with ReadOnlyCatalogReader(db_path) as reader:
        rows = reader.candidate_reads.unsummarized_core_filings(
            document_kinds=(
                "annual_report",
                "prospectus",
                "semi_annual_report",
                "quarterly_report",
            ),
            mime_types=("application/pdf",),
            limit=2,
        )
    assert [r["document_id"] for r in rows] == ["doc-undated-ar", "doc-undated-prosp"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "error_code",
    ["MODEL_BUDGET_DENIED", "MODEL_ADMISSION_UNAVAILABLE", "LEASE_LOST"],
)
def test_budget_admission_and_lease_errors_are_transient_and_never_permanently_banned(
    error_code: str,
) -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    def iso(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 5 distinct logical runs older than transient_cooldown_hours (6h) -> MUST be eligible!
    expired_jobs = [
        {
            "subject_id": "doc-healthy",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=7 + idx)),
            "last_error_code": error_code,
            "run_id": f"bg-sum-run-{idx}",
        }
        for idx in range(5)
    ]
    assert (
        cooled_down_subjects(
            expired_jobs,
            now_utc=now,
            failure_cooldown_days=7,
            transient_cooldown_hours=6,
            max_terminal_failures=2,
        )
        == set()
    )

    # Recent occurrence within transient_cooldown_hours -> briefly cooled down.
    recent_jobs = [
        *expired_jobs,
        {
            "subject_id": "doc-healthy",
            "status": "dead_letter",
            "updated_at": iso(now - timedelta(hours=2)),
            "last_error_code": error_code,
            "run_id": "bg-sum-run-recent",
        },
    ]
    assert cooled_down_subjects(
        recent_jobs,
        now_utc=now,
        failure_cooldown_days=7,
        transient_cooldown_hours=6,
        max_terminal_failures=2,
    ) == {"doc-healthy"}


@pytest.mark.unit
def test_hyphenated_fallback_provider_names_fold_into_single_logical_run() -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    jobs = [
        {
            "subject_id": "doc-hyphen",
            "status": "dead_letter",
            "updated_at": old_ts,
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-h1",
        },
        {
            "subject_id": "doc-hyphen",
            "status": "dead_letter",
            "updated_at": old_ts,
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-h1-fb1-z-ai-glm",
        },
        {
            "subject_id": "doc-hyphen",
            "status": "dead_letter",
            "updated_at": old_ts,
            "last_error_code": "SUMMARY_INVALID",
            "run_id": "bg-sum-h1-fb2-xiaomi-mimo-v2",
        },
    ]
    # All 3 fold into 1 logical run (< max_terminal_failures=2) and >7d old -> eligible!
    assert (
        cooled_down_subjects(
            jobs,
            now_utc=now,
            failure_cooldown_days=7,
            transient_cooldown_hours=6,
            max_terminal_failures=2,
        )
        == set()
    )


@pytest.mark.unit
def test_batch_owner_lock_pre_probe_and_mid_receipt_overlap_are_clean_exits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import background_summary_worker as cli_mod

    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 2},
    )
    status_path = catalog_dir / "background-summary-status.json"
    runs_path = catalog_dir / "background-summary-runs.jsonl"
    sentinel = json.dumps({"sentinel": "preserve-on-busy"})
    status_path.write_text(sentinel, encoding="utf-8")

    # Case 1: Pre-batch batch-owner.lock held -> batch_owner_busy, exit 0, no status clobber!
    owner_lock = auto_db.with_name(auto_db.name + ".batch-owner.lock")
    with os_file_mutex(owner_lock, timeout_seconds=0.1):
        rc = cli_mod.main(
            [
                "tick",
                "--config",
                str(catalog_yaml),
                "--summary-config",
                str(summary_cfg),
                "--llm-config",
                str(llm_yaml),
                "--automation-db",
                str(auto_db),
            ]
        )
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["status"] == "batch_owner_busy"
    assert out["stop_reason"] == "batch_owner_busy"
    assert out["batches_executed"] == 0
    assert status_path.read_text(encoding="utf-8") == sentinel
    assert not runs_path.exists()

    # Case 2: Mid-receipt summary_batch_FileMutexLockedError on batch 0 -> batch_owner_busy, no clobber!
    def busy_first_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        return {
            "items": [
                {
                    "source_ref": req.sources[0].to_dict(),
                    "state": "uncertain",
                    "reused": False,
                    "reason_codes": ["summary_batch_FileMutexLockedError"],
                }
            ],
            "usage": {
                "cost_usd": "0",
                "tokens": 0,
                "model_requests": 0,
                "summary_batch": {
                    "status": "failed",
                    "error": "summary_batch_FileMutexLockedError",
                },
            },
        }

    res_busy0 = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=busy_first_exec,
    )
    assert res_busy0["status"] == "batch_owner_busy"
    assert res_busy0["stop_reason"] == "batch_owner_busy"
    assert res_busy0["batches_executed"] == 0
    assert status_path.read_text(encoding="utf-8") == sentinel
    assert not runs_path.exists()

    # Case 3: Batch 0 succeeds, batch 1 hits FileMutexLockedError -> completed with stop_reason=batch_owner_busy!
    call_no = {"n": 0}

    def ok_then_busy_exec(req: IncrementalReadRequest) -> dict[str, Any]:
        call_no["n"] += 1
        if call_no["n"] == 1:
            return {
                "items": [
                    {
                        "source_ref": req.sources[0].to_dict(),
                        "state": STATE_SUMMARIZED,
                        "reused": False,
                        "reason_codes": [],
                    }
                ],
                "usage": {"cost_usd": "0.020000", "tokens": 500, "model_requests": 1},
            }
        return busy_first_exec(req)

    res_partial = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=ok_then_busy_exec,
    )
    assert res_partial["status"] == "completed"
    assert res_partial["stop_reason"] == "batch_owner_busy"
    assert res_partial["batches_executed"] == 1
    assert res_partial["counts"][STATE_SUMMARIZED] == 1
    assert json.loads(status_path.read_text(encoding="utf-8")) == res_partial
    assert len(runs_path.read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.unit
def test_resolve_windows_launcher_preserves_venv_dir_without_dereferencing_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    venv_scripts = tmp_path / "venv" / "Scripts"
    base_dir = tmp_path / "base_python"
    venv_scripts.mkdir(parents=True)
    base_dir.mkdir(parents=True)

    venv_py = venv_scripts / "python.exe"
    venv_pyw = venv_scripts / "pythonw.exe"
    base_py = base_dir / "python.exe"
    base_pyw = base_dir / "pythonw.exe"
    base_py.write_bytes(b"")
    base_pyw.write_bytes(b"")
    venv_pyw.write_bytes(b"")
    venv_py.write_bytes(b"")

    # Simulate symlink resolution where Path.resolve() would escape to base_dir.
    orig_resolve = Path.resolve

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == venv_py:
            return base_py
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    launcher = bg_mod._resolve_windows_launcher(venv_py)
    assert launcher == venv_pyw
    assert launcher.parent == venv_scripts

    # Without sibling pythonw.exe in venv, stays on venv python.exe (does NOT jump to base pythonw.exe).
    venv_pyw.unlink()
    launcher_no_pyw = bg_mod._resolve_windows_launcher(venv_py)
    assert launcher_no_pyw == venv_py


@pytest.mark.unit
def test_zero_batch_tick_skips_redundant_post_loop_db_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[{"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR", "document_kind": "annual_report"}],
    )
    query_counts = {"daily": 0, "failed": 0, "filings": 0}

    orig_daily = NarrativeRunStore.read_daily_charged_micro_usd
    orig_failed = NarrativeRunStore.read_failed_narrative_jobs
    from company_wiki.catalog_storage.candidate_reads import CatalogCandidateReads

    orig_filings = CatalogCandidateReads.unsummarized_core_filings

    def spy_daily(cls: Any, db: Path, day: str | None = None) -> int:
        query_counts["daily"] += 1
        return 2_000_000  # Exhaust daily cap immediately so 0 batches execute.

    def spy_failed(cls: Any, db: Path) -> list[dict[str, Any]]:
        query_counts["failed"] += 1
        return orig_failed(db)

    def spy_filings(self: Any, **kwargs: Any) -> list[dict[str, Any]]:
        query_counts["filings"] += 1
        return orig_filings(self, **kwargs)

    monkeypatch.setattr(NarrativeRunStore, "read_daily_charged_micro_usd", classmethod(spy_daily))
    monkeypatch.setattr(NarrativeRunStore, "read_failed_narrative_jobs", classmethod(spy_failed))
    monkeypatch.setattr(CatalogCandidateReads, "unsummarized_core_filings", spy_filings)
    assert orig_daily is not None

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
    )
    assert result["status"] == "daily_summary_budget_exceeded"
    assert result["batches_executed"] == 0
    assert query_counts == {"daily": 1, "failed": 1, "filings": 1}


# --------------------------------------------------------------------------- #
# 7. WAL Lock Storm Fix & Auto-Resume Unfinished bg-sum-* Runs
# --------------------------------------------------------------------------- #
def _seed_narrative_run_with_jobs(
    db_path: Path,
    *,
    run_id: str,
    jobs_spec: list[tuple[str, str, JobStatus]],
    created_at: str = "2026-12-16T10:00:00Z",
    input_hash: str = SHA_1,
) -> None:
    auto = AutomationStore(db_path)
    job_ids: list[str] = []
    for idx, (job_id, subject_id, status) in enumerate(jobs_spec):
        ev_id = f"ev-{run_id}-{idx}"
        auto.put_event(
            Event(
                ev_id,
                "source.revision_registered",
                "source_revision",
                subject_id,
                input_hash,
                "{}",
                "p",
                created_at,
                created_at,
            )
        )
        job = Job(
            job_id=job_id,
            job_key=make_job_key(
                "source.narrative_select",
                "source_revision",
                subject_id,
                input_hash,
                f"p-{run_id}-{idx}",
                "1.0.0",
            ),
            job_type="source.narrative_select",
            subject_type="source_revision",
            subject_id=subject_id,
            input_hash=input_hash,
            policy_version=f"p-{run_id}-{idx}",
            handler_version="1.0.0",
            risk_class=RiskClass.LOW,
            status=status,
            priority=10,
            not_before=created_at,
            max_attempts=1,
            created_from_event_id=ev_id,
            created_at=created_at,
            updated_at=created_at,
            last_error_code=None,
            last_error_detail=None,
        )
        auto.put_job(job)
        job_ids.append(job_id)
    NarrativeRunStore(db_path).create_run(
        run_id=run_id,
        input_hash=input_hash,
        job_ids=tuple(job_ids),
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_micro_usd_per_million_tokens=300_000,
        output_micro_usd_per_million_tokens=1_200_000,
        max_tokens=100_000,
        max_micro_usd=1_000_000,
        max_output_bytes=1_000_000,
        created_at=created_at,
    )


def _write_saved_reading_run_receipt(
    runs_dir: Path,
    *,
    run_id: str,
    auto_db: Path,
    docs: list[tuple[str, str]],
    include_execution: bool = True,
) -> IncrementalReadRequest:
    from company_wiki.source_catalog.incremental_read import (
        READING_LEVEL_SUMMARY,
        ReadLimits,
    )
    from company_wiki.source_catalog.narrative_contracts import SourceRefValue

    refs = tuple(
        SourceRefValue.from_dict(
            {
                "schema_version": "2.0",
                "document_id": doc_id,
                "source_id": source_id_for_sha256(sha),
                "content_sha256": sha,
                "byte_size": 1024,
                "mime_type": "application/pdf",
            }
        )
        for doc_id, sha in docs
    )
    request = IncrementalReadRequest(
        run_id=run_id,
        reading_level=READING_LEVEL_SUMMARY,
        sources=refs,
        limits=ReadLimits(max_sources=len(refs), max_seconds=360.0),
    )
    runs_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()
    receipt_path = runs_dir / f"{digest}.json"
    lock_path = runs_dir / f"{digest}.lock"
    record: dict[str, Any] = {
        "request": request.to_dict(),
        "automation_db": str(auto_db.resolve()),
    }
    if include_execution:
        record["summary_execution"] = {
            "request": {"run_id": run_id},
            "work_dir": str((runs_dir.parent / "reading-run-work" / digest[:16]).resolve()),
            "native_run": {},
            "execution_sha256": SHA_1,
        }
    receipt_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    lock_path.write_bytes(b"")
    return request


@pytest.mark.unit
def test_automation_database_30s_timeout_and_skips_redundant_wal_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    from company_wiki.catalog_storage import automation_database

    assert automation_database._CONNECT_TIMEOUT_S == 30.0

    db_path = tmp_path / "auto-wal.sqlite3"
    default_store = AutomationStore(db_path)
    assert default_store._timeout == 30.0
    custom_store = AutomationStore(db_path, timeout_seconds=7.5, migrate=False)
    assert custom_store._timeout == 7.5

    # Track SQL statements executed by open_automation_writable_connection on a fresh DB vs WAL DB.
    fresh_db = tmp_path / "fresh.sqlite3"
    executed_by_open: list[list[str]] = []
    real_connect = sqlite3.connect

    def traced_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn = real_connect(*args, **kwargs)
        log: list[str] = []
        executed_by_open.append(log)
        conn.set_trace_callback(log.append)
        return conn

    monkeypatch.setattr(automation_database.sqlite3, "connect", traced_connect)

    # First open on fresh non-WAL database MUST switch journal_mode to WAL and set 30s busy_timeout.
    first_conn = automation_database.open_automation_writable_connection(fresh_db)
    try:
        assert first_conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert 20_000 <= first_conn.execute("PRAGMA busy_timeout").fetchone()[0] <= 30_000
    finally:
        first_conn.close()
    assert any("journal_mode = WAL" in stmt for stmt in executed_by_open[0])

    # Second open on already-WAL database MUST NOT re-issue PRAGMA journal_mode = WAL.
    second_conn = automation_database.open_automation_writable_connection(fresh_db, create=False)
    try:
        assert second_conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert 20_000 <= second_conn.execute("PRAGMA busy_timeout").fetchone()[0] <= 30_000
    finally:
        second_conn.close()
    assert any("PRAGMA journal_mode" in stmt for stmt in executed_by_open[1])
    assert not any("journal_mode = WAL" in stmt for stmt in executed_by_open[1])

    # Read-only connection uses 30s default busy_timeout.
    ro_conn = automation_database.open_automation_readonly_connection(fresh_db)
    try:
        assert ro_conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30_000
    finally:
        ro_conn.close()


@pytest.mark.unit
def test_read_unfinished_runs_filters_prefix_terminal_statuses_and_absent_db(
    tmp_path: Path,
) -> None:
    missing_db = tmp_path / "absent-auto.sqlite3"
    assert NarrativeRunStore.read_unfinished_runs(missing_db) == []
    assert not missing_db.exists()

    db_path = tmp_path / "auto-unfinished.sqlite3"
    # 1. Older unfinished bg-sum-* run (running + planned) -> included first, sorted subject_ids.
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T010000Z-aaaa1111",
        jobs_spec=[
            ("j-1b", "doc-b", JobStatus.RUNNING),
            ("j-1a", "doc-a", JobStatus.PLANNED),
        ],
        created_at="2026-12-16T01:00:00Z",
        input_hash=SHA_1,
    )
    # 2. Newer unfinished bg-sum-* run (succeeded + ready) -> included second.
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T020000Z-bbbb2222",
        jobs_spec=[
            ("j-2c", "doc-c", JobStatus.SUCCEEDED),
            ("j-2d", "doc-d", JobStatus.READY),
        ],
        created_at="2026-12-16T02:00:00Z",
        input_hash=SHA_2,
    )
    # 3. All-terminal bg-sum-* run (succeeded/dead_letter/blocked_human/cancelled) -> excluded!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T003000Z-cccc3333",
        jobs_spec=[
            ("j-3a", "doc-term-1", JobStatus.SUCCEEDED),
            ("j-3b", "doc-term-2", JobStatus.DEAD_LETTER),
            ("j-3c", "doc-term-3", JobStatus.BLOCKED_HUMAN),
            ("j-3d", "doc-term-4", JobStatus.CANCELLED),
        ],
        created_at="2026-12-16T00:30:00Z",
        input_hash=SHA_3,
    )
    # 4. Non-matching prefix & uppercase prefix -> excluded!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="sr-read-20261216T010000Z-dddd4444",
        jobs_spec=[("j-4a", "doc-sr", JobStatus.RUNNING)],
        created_at="2026-12-16T00:40:00Z",
        input_hash=SHA_4,
    )
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="BG-SUM-20261216T010000Z-eeee5555",
        jobs_spec=[("j-5a", "doc-upper", JobStatus.RUNNING)],
        created_at="2026-12-16T00:50:00Z",
        input_hash=SHA_5,
    )

    found = NarrativeRunStore.read_unfinished_runs(db_path)
    assert [row["run_id"] for row in found] == [
        "bg-sum-20261216T010000Z-aaaa1111",
        "bg-sum-20261216T020000Z-bbbb2222",
    ]
    assert found[0]["subject_ids"] == ("doc-a", "doc-b")
    assert found[1]["subject_ids"] == ("doc-c", "doc-d")
    assert NarrativeRunStore(db_path).unfinished_runs() == found


@pytest.mark.unit
def test_tick_auto_resumes_interrupted_run_before_fresh_candidates_and_surfaces_status(
    tmp_path: Path,
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-10"},
            {"doc_id": "doc-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-09"},
            {"doc_id": "doc-3", "sha": SHA_3, "title": "2026 AR 3", "document_kind": "annual_report", "published_date": "2026-04-08"},
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 3},
    )
    interrupted_run_id = "bg-sum-20261216T191854Z-3fed641b"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=interrupted_run_id,
        jobs_spec=[
            ("job-int-1", "doc-1", JobStatus.RUNNING),
            ("job-int-2", "doc-2", JobStatus.PLANNED),
        ],
        created_at="2026-12-16T19:18:54Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=interrupted_run_id,
        auto_db=auto_db,
        docs=[("doc-1", SHA_1), ("doc-2", SHA_2)],
        include_execution=True,
    )

    # Read-only status surfaces the interrupted run immediately.
    status_before = read_background_summary_status(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        automation_db=auto_db,
    )
    assert status_before["unfinished_run_ids"] == [interrupted_run_id]

    # Dry-run reports pending_resume_run_ids without executing or picking resumed docs as fresh.
    dry_res = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        dry_run=True,
    )
    assert dry_res["stop_reason"] == "dry_run"
    assert dry_res["pending_resume_run_ids"] == [interrupted_run_id]
    assert dry_res["selected_document_ids"] == ["doc-3"]

    # Real canonical composition (no read_executor/resume_executor) resumes first, then runs fresh batch.
    owner_calls: list[dict[str, Any]] = []

    class StubResumeOwner:
        def exists(self, _db: Path, run_id: str) -> bool:
            return run_id == interrupted_run_id

        def usage(self, _db: Path, _run_id: str) -> dict[str, Any]:
            return {
                "model_requests": 1,
                "model_attempts": 1,
                "tokens": 1000,
                "estimated_micro_usd": 4000,
                "cost_usd": "0.004000",
                "cost_state": "settled",
                "unknown_reservations": 0,
                "unsettled_reservations": 0,
            }

        def matches_existing(self, _db: Path, run_id: str, execution: object) -> bool:
            return run_id == interrupted_run_id and isinstance(execution, dict)

        def run(
            self,
            args: Any,
            config_path: Path,
            max_seconds: float,
            automation_db: Path,
            *,
            run_id: str,
            sources: list[dict[str, Any]],
            saved_execution: Any,
            on_admitted: Any,
            resume_existing: bool = False,
        ) -> dict[str, Any]:
            owner_calls.append(
                {
                    "run_id": run_id,
                    "doc_ids": [src["document_id"] for src in sources],
                    "resume_existing": resume_existing,
                    "has_saved_execution": saved_execution is not None,
                }
            )
            if not resume_existing:
                on_admitted(
                    {
                        "request": {"run_id": run_id},
                        "work_dir": "w",
                        "native_run": {},
                        "execution_sha256": SHA_3,
                    }
                )
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": src["document_id"],
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": f"art-{src['document_id']}",
                            "content_sha256": src["content_sha256"],
                            "byte_size": 256,
                        },
                        "errors": [],
                    }
                    for src in sources
                ],
                "budget": {"tokens": 1000, "estimated_micro_usd": 4000},
            }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        summary_owner=StubResumeOwner(),
    )
    assert len(owner_calls) == 2
    assert owner_calls[0] == {
        "run_id": interrupted_run_id,
        "doc_ids": ["doc-1", "doc-2"],
        "resume_existing": True,
        "has_saved_execution": True,
    }
    assert owner_calls[1]["run_id"].startswith("bg-sum-")
    assert owner_calls[1]["run_id"] != interrupted_run_id
    assert owner_calls[1]["doc_ids"] == ["doc-3"]
    assert owner_calls[1]["resume_existing"] is False
    assert owner_calls[1]["has_saved_execution"] is False

    assert result["status"] == "completed"
    assert result["batches_executed"] == 2
    assert result["counts"][STATE_SUMMARIZED] == 3
    assert result["batches"][0]["run_id"] == interrupted_run_id
    assert result["batches"][0]["resumed"] is True
    assert "resumed" not in result["batches"][1]


@pytest.mark.unit
def test_tick_skips_unresumable_and_fallback_unfinished_runs_without_deadlocking(
    tmp_path: Path,
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-no-file", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-10"},
            {"doc_id": "doc-fb-stuck", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-09"},
            {"doc_id": "doc-bad-ledger", "sha": SHA_3, "title": "2026 AR 3", "document_kind": "annual_report", "published_date": "2026-04-08"},
            {"doc_id": "doc-healthy", "sha": SHA_4, "title": "2026 AR 4", "document_kind": "annual_report", "published_date": "2026-04-07"},
        ],
        worker_overrides={"batch_size": 4, "max_batches_per_tick": 2},
    )
    # 1. Unfinished run with NO reading-runs file.
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id="bg-sum-20261216T010000Z-nofile01",
        jobs_spec=[("j-nofile", "doc-no-file", JobStatus.RUNNING)],
        created_at="2026-12-16T01:00:00Z",
        input_hash=SHA_1,
    )
    # 2. Unfinished fallback sub-run (-fb1-glm) -> never directly resumable.
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id="bg-sum-20261216T010500Z-parent01-fb1-glm",
        jobs_spec=[("j-fb", "doc-fb-stuck", JobStatus.RUNNING)],
        created_at="2026-12-16T01:05:00Z",
        input_hash=SHA_2,
    )
    # 3. Unfinished run WITH a reading-runs file whose resume returns ledger_unavailable.
    bad_ledger_run_id = "bg-sum-20261216T011000Z-badled01"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=bad_ledger_run_id,
        jobs_spec=[("j-bad", "doc-bad-ledger", JobStatus.RUNNING)],
        created_at="2026-12-16T01:10:00Z",
        input_hash=SHA_3,
    )
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=bad_ledger_run_id,
        auto_db=auto_db,
        docs=[("doc-bad-ledger", SHA_3)],
        include_execution=True,
    )

    resumed_attempted: list[str] = []
    fresh_executed: list[list[str]] = []

    def fake_resume(req: IncrementalReadRequest) -> dict[str, Any]:
        resumed_attempted.append(req.run_id)
        return {
            "run_id": req.run_id,
            "resume_status": "ledger_unavailable",
            "items": [],
            "usage": {"cost_usd": "0", "tokens": 0, "model_requests": 0},
        }

    def fake_fresh(req: IncrementalReadRequest) -> dict[str, Any]:
        ids = [src.document_id for src in req.sources]
        fresh_executed.append(ids)
        return {
            "items": [
                {
                    "source_ref": src.to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
                for src in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 500, "model_requests": len(ids)},
        }

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        resume_executor=fake_resume,
        read_executor=fake_fresh,
    )
    assert resumed_attempted == [bad_ledger_run_id]
    assert fresh_executed == [["doc-healthy"]]
    assert result["status"] == "completed"
    assert result["batches_executed"] == 1
    assert result["counts"][STATE_SUMMARIZED] == 1


@pytest.mark.unit
def test_tick_daily_budget_blocks_auto_resume_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report"},
        ],
    )
    interrupted_run_id = "bg-sum-20261216T191854Z-capstop1"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=interrupted_run_id,
        jobs_spec=[("j-cap-1", "doc-1", JobStatus.RUNNING)],
        created_at="2026-12-16T19:18:54Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=interrupted_run_id,
        auto_db=auto_db,
        docs=[("doc-1", SHA_1)],
        include_execution=True,
    )
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: 2_000_000),
    )

    resume_calls: list[str] = []
    fresh_calls: list[str] = []
    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        resume_executor=lambda req: resume_calls.append(req.run_id) or {},
        read_executor=lambda req: fresh_calls.append(req.run_id) or {},
    )
    assert resume_calls == []
    assert fresh_calls == []
    assert result["status"] == "daily_summary_budget_exceeded"
    assert result["stop_reason"] == "daily_summary_budget_exceeded"
    assert result["batches_executed"] == 0


@pytest.mark.unit
def test_cooled_down_count_excludes_already_summarized_documents(tmp_path: Path) -> None:
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    recent_ts = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            # Already summarized via fallback (visible bundle) despite earlier dead_letter on primary!
            {
                "doc_id": "doc-already-summarized",
                "sha": SHA_1,
                "title": "2026 AR Summarized",
                "document_kind": "annual_report",
                "bundle_status": "visible",
            },
            # Still unsummarized and cooled down.
            {
                "doc_id": "doc-unsummarized-cooled",
                "sha": SHA_2,
                "title": "2026 AR Failed",
                "document_kind": "annual_report",
            },
            # Still unsummarized and healthy.
            {
                "doc_id": "doc-unsummarized-healthy",
                "sha": SHA_3,
                "title": "2026 AR Healthy",
                "document_kind": "annual_report",
            },
        ],
    )
    auto = AutomationStore(auto_db)
    for idx, (doc_id, sha) in enumerate(
        [("doc-already-summarized", SHA_1), ("doc-unsummarized-cooled", SHA_2)]
    ):
        ev = Event(
            f"ev-cd-{idx}",
            "source.revision_registered",
            "source_revision",
            doc_id,
            sha,
            "{}",
            "p",
            recent_ts,
            recent_ts,
        )
        auto.put_event(ev)
        auto.put_job(
            Job(
                job_id=f"job-cd-{idx}",
                job_key=make_job_key(
                    "source.narrative_summarize",
                    "source_revision",
                    doc_id,
                    sha,
                    "p",
                    "1.0.0",
                ),
                job_type="source.narrative_summarize",
                subject_type="source_revision",
                subject_id=doc_id,
                input_hash=sha,
                policy_version="p",
                handler_version="1.0.0",
                risk_class=RiskClass.LOW,
                status=JobStatus.DEAD_LETTER,
                priority=10,
                not_before=recent_ts,
                max_attempts=1,
                created_from_event_id=ev.event_id,
                created_at=recent_ts,
                updated_at=recent_ts,
                last_error_code="PARSER_INCOMPLETE",
                last_error_detail=None,
            )
        )

    status_report = read_background_summary_status(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        automation_db=auto_db,
        now_fn=lambda: now,
    )
    assert status_report["unsummarized_total"] == 2
    assert status_report["cooled_down_count"] == 1

    dry_res = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        dry_run=True,
        now_fn=lambda: now,
    )
    assert dry_res["cooled_down_count"] == 1
    assert dry_res["selected_document_ids"] == ["doc-unsummarized-healthy"]

    tick_res = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        now_fn=lambda: now,
        read_executor=lambda req: {
            "items": [
                {
                    "source_ref": src.to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
                for src in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 200, "model_requests": 1},
        },
    )
    assert tick_res["cooled_down_count"] == 1


@pytest.mark.unit
def test_settle_finished_attempt_reservations_uses_read_first_fast_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from company_wiki.automation.narrative_run_binding import RunScopeError
    from company_wiki.automation.unit_of_work import UnitOfWork

    t0 = "2026-12-16T10:00:00Z"
    t1 = "2026-12-16T10:01:00Z"
    t2 = "2026-12-16T10:20:00Z"
    t3 = "2026-12-16T10:21:00Z"
    db_path = tmp_path / "fastpath-settle.sqlite3"
    auto = AutomationStore(db_path)
    ev = Event("ev-s1", "source.revision_registered", "source_revision", "doc-s1", SHA_1, "{}", "p", t0, t0)
    auto.put_event(ev)
    job = Job(
        job_id="job-sum-1",
        job_key=make_job_key("source.narrative_summarize", "source_revision", "doc-s1", SHA_1, "p", "1.0.0"),
        job_type="source.narrative_summarize",
        subject_type="source_revision",
        subject_id="doc-s1",
        input_hash=SHA_1,
        policy_version="p",
        handler_version="1.0.0",
        risk_class=RiskClass.LOW,
        status=JobStatus.READY,
        priority=10,
        not_before=t0,
        max_attempts=2,
        created_from_event_id=ev.event_id,
        created_at=t0,
        updated_at=t0,
        last_error_code=None,
        last_error_detail=None,
    )
    auto.put_job(job)
    runs = NarrativeRunStore(db_path)
    runs.create_run(
        run_id="bg-sum-fp-1",
        input_hash=SHA_1,
        job_ids=(job.job_id,),
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_micro_usd_per_million_tokens=300_000,
        output_micro_usd_per_million_tokens=1_200_000,
        max_tokens=100_000,
        max_micro_usd=1_000_000,
        max_output_bytes=1_000_000,
        created_at=t0,
    )

    # 1. Idle run (no reserved-finished attempts) performs ZERO write transactions.
    orig_write = UnitOfWork.write
    write_calls = 0

    def forbid_write(self: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal write_calls
        write_calls += 1
        raise AssertionError("UnitOfWork.write must not be called when nothing to settle")

    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    assert runs.settle_finished_attempt_reservations(run_id="bg-sum-fp-1", settled_at=t1) == ()
    assert write_calls == 0

    # 2. Missing run still raises RunScopeError with ZERO write transactions.
    with pytest.raises(RunScopeError):
        runs.settle_finished_attempt_reservations(run_id="bg-sum-nonexistent", settled_at=t1)
    assert write_calls == 0

    # 3. Real reserved-finished attempt DOES trigger write and settles cleanly.
    monkeypatch.setattr(UnitOfWork, "write", orig_write)
    initial_gen = auto.read_runtime_gate().control_generation
    gate = runs.activate_run("bg-sum-fp-1", expected_generation=initial_gen, updated_at=t1)
    claimed = auto.claim_next_ready(
        worker_id="model-1",
        attempt_id="attempt-fp-1",
        lease_token="lease-fp-1",
        now=t1,
        lease_until="2026-12-16T10:10:00Z",
        expected_generation=gate.control_generation,
        allowed_job_ids=(job.job_id,),
    )
    assert claimed is not None
    runs.reserve_model_attempt(
        run_id="bg-sum-fp-1",
        job_id=job.job_id,
        attempt_id=claimed.attempt.attempt_id,
        lease_token="lease-fp-1",
        runtime_generation=gate.control_generation,
        request_sha256=SHA_2,
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_tokens_bound=100,
        max_output_tokens=50,
        output_bytes_bound=100,
        now=t1,
    )
    # Still active (not finished) -> ZERO writes!
    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    assert runs.settle_finished_attempt_reservations(run_id="bg-sum-fp-1", settled_at=t1) == ()
    assert write_calls == 0

    # Reap expired attempt so attempt is finished with reserved reservation -> settles via write!
    monkeypatch.setattr(UnitOfWork, "write", orig_write)
    runs.activate_run("bg-sum-fp-1", expected_generation=gate.control_generation, updated_at=t2)
    assert auto.reap_expired_attempts(now=t2, allowed_job_ids=(job.job_id,)) == ("attempt-fp-1",)
    assert runs.settle_finished_attempt_reservations(run_id="bg-sum-fp-1", settled_at=t3) == (
        "attempt-fp-1",
    )
    # After settlement, subsequent poll performs ZERO writes again.
    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    assert runs.settle_finished_attempt_reservations(run_id="bg-sum-fp-1", settled_at=t3) == ()
    assert write_calls == 0


@pytest.mark.unit
def test_claim_next_outbox_uses_read_first_fast_path_and_preserves_gate_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from company_wiki.automation import models as auto_models
    from company_wiki.automation.store_errors import (
        RuntimeGateClosedError,
        RuntimeGenerationError,
    )
    from company_wiki.automation.unit_of_work import UnitOfWork

    t0 = "2026-12-16T10:00:00Z"
    t1 = "2026-12-16T10:01:00Z"
    t2 = "2026-12-16T10:05:00Z"
    db_path = tmp_path / "fastpath-outbox.sqlite3"
    store = AutomationStore(db_path)

    orig_write = UnitOfWork.write
    write_calls = 0

    def forbid_write(self: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal write_calls
        write_calls += 1
        raise AssertionError("UnitOfWork.write must not be called on idle outbox poll")

    # 1. Gate PAUSED -> raises RuntimeGateClosedError with ZERO writes.
    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    with pytest.raises(RuntimeGateClosedError):
        store.claim_next_outbox(
            worker_id="proj-1",
            lease_token="tok-1",
            now=t1,
            lease_until=t2,
            expected_generation=0,
        )
    assert write_calls == 0

    # Enable gate (gen=1).
    monkeypatch.setattr(UnitOfWork, "write", orig_write)
    gen = store.set_runtime_gate(
        auto_models.RuntimeState.ENABLED, updated_at=t0
    ).control_generation

    # 2. Wrong generation -> raises RuntimeGenerationError with ZERO writes.
    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    with pytest.raises(RuntimeGenerationError):
        store.claim_next_outbox(
            worker_id="proj-1",
            lease_token="tok-1",
            now=t1,
            lease_until=t2,
            expected_generation=gen + 99,
        )
    assert write_calls == 0

    # 3. Gate enabled & matching gen, NO claimable outbox -> returns None with ZERO writes.
    assert (
        store.claim_next_outbox(
            worker_id="proj-1",
            lease_token="tok-1",
            now=t1,
            lease_until=t2,
            expected_generation=gen,
        )
        is None
    )
    assert write_calls == 0

    # 4. When a claimable outbox entry exists, claim_next_outbox acquires write txn and claims it.
    monkeypatch.setattr(UnitOfWork, "write", orig_write)
    ev = Event("ev-o1", "source.revision_registered", "source_revision", "doc-o1", SHA_1, "{}", "p", t0, t0)
    store.put_event(ev)
    job = Job(
        job_id="job-ver-1",
        job_key=make_job_key("source.narrative_verify", "source", "doc-o1", SHA_1, "p", "1.0.0"),
        job_type="source.narrative_verify",
        subject_type="source",
        subject_id="doc-o1",
        input_hash=SHA_1,
        policy_version="p",
        handler_version="1.0.0",
        risk_class=RiskClass.LOW,
        status=JobStatus.READY,
        priority=10,
        not_before=t0,
        max_attempts=2,
        created_from_event_id=ev.event_id,
        created_at=t0,
        updated_at=t0,
        last_error_code=None,
        last_error_detail=None,
    )
    store.put_job(job)
    claimed = store.claim_next_ready(
        worker_id="compute-1",
        attempt_id="att-ver-1",
        lease_token="lease-ver-1",
        now=t0,
        lease_until=t2,
        expected_generation=gen,
        allowed_job_ids=(job.job_id,),
    )
    assert claimed is not None
    effect = auto_models.Effect(
        effect_id="eff-ver-1",
        effect_key=auto_models.make_effect_key("narrative_bundle.publish", "urn:test:o1", SHA_2, "2.0"),
        job_id=job.job_id,
        effect_type="narrative_bundle.publish",
        target="urn:test:o1",
        before_hash=None,
        intended_after_hash=SHA_2,
        actual_after_hash=None,
        status=auto_models.EffectStatus.PENDING,
        created_at=t0,
        verified_at=None,
    )
    store.finish_attempt(
        attempt_id=claimed.attempt.attempt_id,
        lease_token=claimed.attempt.lease_token,
        runtime_generation=gen,
        finished_at=t1,
        result=auto_models.HandlerResult(
            outcome=auto_models.HandlerOutcome.SUCCEEDED,
            result={"ok": True},
            artifacts=(),
            effects=(effect,),
            metrics=auto_models.HandlerMetrics(tokens=0, cost_usd=0.0, duration_ms=1),
            error=None,
        ),
        outbox_not_before=t1,
    )

    lease = store.claim_next_outbox(
        worker_id="proj-1",
        lease_token="tok-claim-1",
        now=t1,
        lease_until=t2,
        expected_generation=gen,
        allowed_effect_types=("narrative_bundle.publish",),
        allowed_job_ids=(job.job_id,),
    )
    assert lease is not None
    assert lease.effect_id == "eff-ver-1"

    # 5. Once leased (no more claimable outbox), next poll performs ZERO writes again!
    monkeypatch.setattr(UnitOfWork, "write", forbid_write)
    assert (
        store.claim_next_outbox(
            worker_id="proj-1",
            lease_token="tok-claim-2",
            now=t1,
            lease_until=t2,
            expected_generation=gen,
            allowed_effect_types=("narrative_bundle.publish",),
            allowed_job_ids=(job.job_id,),
        )
        is None
    )
    assert write_calls == 0


# --------------------------------------------------------------------------- #
# 8. Round 1 Audit Regression Tests (P0-1, P1-1, P1-2, P2-1)
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_read_unfinished_runs_excludes_quiescent_blocked_and_includes_non_idle_blocked(
    tmp_path: Path,
) -> None:
    from company_wiki.automation import models as auto_models

    t0 = "2026-12-16T01:00:00Z"
    t1 = "2026-12-16T01:05:00Z"
    db_path = tmp_path / "blocked-runs.sqlite3"

    # 1. Quiescent blocked run (only planned/ready jobs, no active work) -> EXCLUDED!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T010000Z-blkquiet",
        jobs_spec=[
            ("j-bq-1", "doc-bq-1", JobStatus.PLANNED),
            ("j-bq-2", "doc-bq-2", JobStatus.READY),
        ],
        created_at=t0,
        input_hash=SHA_1,
    )
    runs = NarrativeRunStore(db_path)
    runs.block_run("bg-sum-20261216T010000Z-blkquiet", error_code="MODEL_BUDGET_DENIED", updated_at=t1)

    # 2. Non-idle blocked run with a running job -> INCLUDED!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T010100Z-blkrun01",
        jobs_spec=[("j-br-1", "doc-br-1", JobStatus.RUNNING)],
        created_at="2026-12-16T01:01:00Z",
        input_hash=SHA_2,
    )
    runs.block_run("bg-sum-20261216T010100Z-blkrun01", error_code="MODEL_BUDGET_DENIED", updated_at=t1)

    # 3. Non-idle blocked run with an unfinished attempt (finished_at IS NULL) -> INCLUDED!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T010200Z-blkatt01",
        jobs_spec=[("j-ba-1", "doc-ba-1", JobStatus.READY)],
        created_at="2026-12-16T01:02:00Z",
        input_hash=SHA_3,
    )
    auto = AutomationStore(db_path)
    gen = auto.set_runtime_gate(auto_models.RuntimeState.ENABLED, updated_at=t0).control_generation
    claimed = auto.claim_next_ready(
        worker_id="w-1",
        attempt_id="att-ba-1",
        lease_token="tok-ba-1",
        now="2026-12-16T01:02:00Z",
        lease_until="2026-12-16T01:10:00Z",
        expected_generation=gen,
        allowed_job_ids=("j-ba-1",),
    )
    assert claimed is not None
    # Force job status back to READY while leaving the attempt unfinished to isolate the attempts predicate.
    conn = auto._unit_of_work.open_writer()
    try:
        conn.execute("UPDATE jobs SET status='ready' WHERE job_id='j-ba-1'")
        conn.commit()
    finally:
        conn.close()
    runs.block_run("bg-sum-20261216T010200Z-blkatt01", error_code="MODEL_BUDGET_DENIED", updated_at=t1)

    # 4. Non-idle blocked run with an unfinalized pending effect -> INCLUDED!
    _seed_narrative_run_with_jobs(
        db_path,
        run_id="bg-sum-20261216T010300Z-blkeff01",
        jobs_spec=[("j-be-1", "doc-be-1", JobStatus.PLANNED)],
        created_at="2026-12-16T01:03:00Z",
        input_hash=SHA_4,
    )
    auto.put_effect(
        auto_models.Effect(
            effect_id="eff-be-1",
            effect_key=auto_models.make_effect_key("narrative_bundle.publish", "urn:test:be1", SHA_4, "2.0"),
            job_id="j-be-1",
            effect_type="narrative_bundle.publish",
            target="urn:test:be1",
            before_hash=None,
            intended_after_hash=SHA_4,
            actual_after_hash=None,
            status=auto_models.EffectStatus.PENDING,
            created_at=t0,
            verified_at=None,
        )
    )
    runs.block_run("bg-sum-20261216T010300Z-blkeff01", error_code="MODEL_BUDGET_DENIED", updated_at=t1)

    found = NarrativeRunStore.read_unfinished_runs(db_path)
    assert [row["run_id"] for row in found] == [
        "bg-sum-20261216T010100Z-blkrun01",
        "bg-sum-20261216T010200Z-blkatt01",
        "bg-sum-20261216T010300Z-blkeff01",
    ]

    # End-to-end tick: quiescent blocked run does NOT trigger Phase 1 resume; Phase 2 runs cleanly!
    catalog_yaml, summary_cfg, llm_yaml, tick_db, catalog_dir = _setup_worker_env(
        tmp_path / "tick_quiescent",
        docs=[
            {"doc_id": "doc-bq-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-10"},
            {"doc_id": "doc-fresh-1", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-09"},
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 1},
    )
    quiescent_id = "bg-sum-20261216T010000Z-quietrun"
    _seed_narrative_run_with_jobs(
        tick_db,
        run_id=quiescent_id,
        jobs_spec=[("j-q-1", "doc-bq-1", JobStatus.PLANNED)],
        created_at=t0,
        input_hash=SHA_1,
    )
    NarrativeRunStore(tick_db).block_run(quiescent_id, error_code="MODEL_BUDGET_DENIED", updated_at=t1)
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=quiescent_id,
        auto_db=tick_db,
        docs=[("doc-bq-1", SHA_1)],
        include_execution=True,
    )
    resumed: list[str] = []
    fresh: list[list[str]] = []
    res = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=tick_db,
        resume_executor=lambda req: resumed.append(req.run_id) or {},
        read_executor=lambda req: fresh.append([s.document_id for s in req.sources]) or {
            "items": [
                {"source_ref": s.to_dict(), "state": STATE_SUMMARIZED, "reused": False, "reason_codes": []}
                for s in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 500, "model_requests": len(req.sources)},
        },
    )
    assert resumed == []
    assert fresh == [["doc-bq-1", "doc-fresh-1"]]
    assert res["status"] == "completed"
    assert res["batches_executed"] == 1


@pytest.mark.unit
def test_tick_and_status_skip_already_visibly_summarized_unfinished_run_and_reused_noop(
    tmp_path: Path,
) -> None:
    # Part A: Open unfinished run whose docs ALREADY have visible narrative_bundles in catalog.sqlite3.
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path / "already_visible",
        docs=[
            {
                "doc_id": "doc-vis-1",
                "sha": SHA_1,
                "title": "2026 AR Vis 1",
                "document_kind": "annual_report",
                "bundle_status": "visible",
            },
            {
                "doc_id": "doc-vis-2",
                "sha": SHA_2,
                "title": "2026 AR Vis 2",
                "document_kind": "annual_report",
                "bundle_status": "visible",
            },
            {
                "doc_id": "doc-fresh-3",
                "sha": SHA_3,
                "title": "2026 AR Fresh 3",
                "document_kind": "annual_report",
            },
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 1},
    )
    superseded_run_id = "bg-sum-20261216T020000Z-supersed"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=superseded_run_id,
        jobs_spec=[
            ("j-vis-1", "doc-vis-1", JobStatus.RUNNING),
            ("j-vis-2", "doc-vis-2", JobStatus.PLANNED),
        ],
        created_at="2026-12-16T02:00:00Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=superseded_run_id,
        auto_db=auto_db,
        docs=[("doc-vis-1", SHA_1), ("doc-vis-2", SHA_2)],
        include_execution=True,
    )

    status_report = read_background_summary_status(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        automation_db=auto_db,
    )
    assert status_report["unfinished_run_ids"] == []

    dry_res = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        dry_run=True,
    )
    assert dry_res["pending_resume_run_ids"] == []
    assert dry_res["selected_document_ids"] == ["doc-fresh-3"]

    resumed_a: list[str] = []
    fresh_a: list[list[str]] = []
    tick_a = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        resume_executor=lambda req: resumed_a.append(req.run_id) or {},
        read_executor=lambda req: fresh_a.append([s.document_id for s in req.sources]) or {
            "items": [
                {"source_ref": s.to_dict(), "state": STATE_SUMMARIZED, "reused": False, "reason_codes": []}
                for s in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 400, "model_requests": 1},
        },
    )
    assert resumed_a == []
    assert fresh_a == [["doc-fresh-3"]]
    assert tick_a["batches_executed"] == 1
    assert tick_a["counts"][STATE_SUMMARIZED] == 1

    # Part B: Belt-and-suspenders reused-only no-op (all reused=True, usage.summary_batch is None)
    # must NOT inflate counts["summarized"] or consume the max_batches_per_tick slot!
    cat_b, sum_b, llm_b, db_b, dir_b = _setup_worker_env(
        tmp_path / "reused_noop",
        docs=[
            {"doc_id": "doc-race-1", "sha": SHA_1, "title": "2026 AR Race", "document_kind": "annual_report"},
            {"doc_id": "doc-fresh-b", "sha": SHA_2, "title": "2026 AR Fresh B", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 1},
    )
    race_run_id = "bg-sum-20261216T020500Z-racenoop"
    _seed_narrative_run_with_jobs(
        db_b,
        run_id=race_run_id,
        jobs_spec=[("j-race-1", "doc-race-1", JobStatus.RUNNING)],
        created_at="2026-12-16T02:05:00Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        dir_b / "reading-runs",
        run_id=race_run_id,
        auto_db=db_b,
        docs=[("doc-race-1", SHA_1)],
        include_execution=True,
    )

    fresh_b: list[list[str]] = []
    tick_b = run_background_summary_tick(
        config_path=cat_b,
        summary_config_path=sum_b,
        llm_config_path=llm_b,
        automation_db=db_b,
        resume_executor=lambda req: {
            "run_id": req.run_id,
            "resume_status": "resumed",
            "items": [
                {"source_ref": s.to_dict(), "state": STATE_SUMMARIZED, "reused": True, "reason_codes": []}
                for s in req.sources
            ],
            "usage": {"cost_usd": "0", "tokens": 0, "model_requests": 0},
        },
        read_executor=lambda req: fresh_b.append([s.document_id for s in req.sources]) or {
            "items": [
                {"source_ref": s.to_dict(), "state": STATE_SUMMARIZED, "reused": False, "reason_codes": []}
                for s in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 300, "model_requests": 1},
        },
    )
    assert fresh_b == [["doc-fresh-b"]]
    assert tick_b["batches_executed"] == 1
    assert tick_b["counts"][STATE_SUMMARIZED] == 1


@pytest.mark.unit
def test_wall_seconds_caps_run_batch_deadline_and_scheduled_summary_forwards_max_seconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import contextmanager

    from company_wiki.automation import narrative_batch as batch_mod
    from company_wiki.automation import scheduled_summary as scheduled_mod

    # 1. Helper validation & clamping.
    assert batch_mod._resolve_wall_seconds(360, None) == 360.0
    assert batch_mod._resolve_wall_seconds(360, 45) == 45.0
    assert batch_mod._resolve_wall_seconds(360, 600) == 360.0
    for bad in (0, -5, True, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="wall_seconds"):
            batch_mod._resolve_wall_seconds(360, bad)  # type: ignore[arg-type]

    # 2. run_batch_with_ports caps runtime deadline without mutating frozen request/input_hash.
    req = NarrativeBatchRequest.from_dict(
        {
            "schema_version": "narrative-batch-request/1",
            "run_id": "bg-sum-wall-cap-1",
            "sources": [
                {
                    "schema_version": "2.0",
                    "document_id": "doc-wall",
                    "source_id": source_id_for_sha256(SHA_1),
                    "content_sha256": SHA_1,
                    "byte_size": 1024,
                    "mime_type": "application/pdf",
                }
            ],
            "profile": "P4M4",
            "max_seconds": 360,
            "max_tokens": 100_000,
            "max_cost_usd": "0.80",
            "model": {
                "model_id": "MiniMax-M3.1-Flash",
                "endpoint": "https://api.minimaxi.com/v1/chat/completions",
                "api_key_env": "MINIMAX_API_KEY",
            },
            "pricing": {
                "version": "minimax-m3.1-flash/2026-12",
                "input_micro_usd_per_million_tokens": 300_000,
                "output_micro_usd_per_million_tokens": 1_200_000,
            },
        }
    )
    orig_hash = req.input_hash
    db_path = tmp_path / "auto.sqlite3"
    work_dir = tmp_path / "work"
    cfg_path = tmp_path / "config" / "source_catalog.yaml"
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text("schema_version: '1.0'\n", encoding="utf-8")

    captured_deadlines: list[float] = []
    monkeypatch.setattr(batch_mod.time, "monotonic", lambda: 1000.0)

    class _StopEarly(RuntimeError):
        pass

    @contextmanager
    def spy_open_ports(*, project_root: Path, catalog_config_path: Path, deadline: float):
        captured_deadlines.append(deadline)
        raise _StopEarly("captured")
        yield  # pragma: no cover

    with pytest.raises(_StopEarly):
        batch_mod.run_batch_with_ports(
            req,
            project_root=tmp_path,
            catalog_config_path=cfg_path,
            db_path=db_path,
            work_dir=work_dir,
            open_ports=spy_open_ports,  # type: ignore[arg-type]
            wall_seconds=42.5,
        )
    assert captured_deadlines == [1042.5]
    assert req.max_seconds == 360
    assert req.input_hash == orig_hash

    # 3. ConfiguredReadingSummaries.run forwards caller max_seconds as wall_seconds on resume_existing.
    forwarded: list[dict[str, Any]] = []

    def spy_run_batch(batch: NarrativeBatchRequest, **kwargs: Any) -> dict[str, Any]:
        forwarded.append(
            {
                "batch_max_seconds": batch.max_seconds,
                "batch_input_hash": batch.input_hash,
                "wall_seconds": kwargs.get("wall_seconds"),
            }
        )
        return {"schema_version": "narrative-batch-result/1", "run_id": batch.run_id, "status": "completed", "documents": []}

    monkeypatch.setattr(scheduled_mod, "run_batch", spy_run_batch)
    owner = scheduled_mod.ConfiguredReadingSummaries()
    saved_execution = {
        "request": req.to_dict(),
        "work_dir": str(work_dir),
        "native_run": {},
        "execution_sha256": SHA_1,
    }
    owner.run(
        argparse.Namespace(),
        cfg_path,
        42.5,
        db_path,
        run_id=req.run_id,
        sources=[req.sources[0].to_dict()],
        saved_execution=saved_execution,
        on_admitted=lambda _plan: None,
        resume_existing=True,
    )
    assert forwarded == [
        {
            "batch_max_seconds": 360,
            "batch_input_hash": orig_hash,
            "wall_seconds": 42.5,
        }
    ]


@pytest.mark.unit
def test_tick_mid_resume_ledger_unavailable_with_busy_lock_yields_batch_owner_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-int-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-10"},
            {"doc_id": "doc-fresh-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-09"},
        ],
        worker_overrides={"batch_size": 2, "max_batches_per_tick": 2},
    )
    status_path = catalog_dir / "background-summary-status.json"
    runs_path = catalog_dir / "background-summary-runs.jsonl"
    sentinel = json.dumps({"sentinel": "keep-on-mid-resume-busy"})
    status_path.write_text(sentinel, encoding="utf-8")

    interrupted_run_id = "bg-sum-20261216T030000Z-midbusy1"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=interrupted_run_id,
        jobs_spec=[("j-mb-1", "doc-int-1", JobStatus.RUNNING)],
        created_at="2026-12-16T03:00:00Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        catalog_dir / "reading-runs",
        run_id=interrupted_run_id,
        auto_db=auto_db,
        docs=[("doc-int-1", SHA_1)],
        include_execution=True,
    )

    # Simulate another process acquiring batch-owner.lock right AFTER pre-resume probe
    # so resume_existing returns ledger_unavailable and post-check sees _batch_owner_busy == True.
    probe_results = iter([False, True])
    monkeypatch.setattr(bg_mod, "_batch_owner_busy", lambda _db: next(probe_results))

    owner_run_calls: list[str] = []

    class BusyRaceOwner:
        def exists(self, _db: Path, _run_id: str) -> bool:
            return True

        def usage(self, _db: Path, _run_id: str) -> dict[str, Any]:
            return {
                "model_requests": 0,
                "model_attempts": 0,
                "tokens": 0,
                "estimated_micro_usd": 0,
                "cost_usd": "0",
                "cost_state": "settled",
                "unknown_reservations": 0,
                "unsettled_reservations": 0,
            }

        def matches_existing(self, _db: Path, _run_id: str, _exec: object) -> bool:
            # Forces IncrementalRunReceipts.resume_existing to return ledger_unavailable.
            return False

        def run(self, *_args: Any, **kwargs: Any) -> dict[str, Any]:
            owner_run_calls.append(str(kwargs.get("run_id")))
            return {}

    result = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        summary_owner=BusyRaceOwner(),
    )
    assert owner_run_calls == []
    assert result["status"] == "batch_owner_busy"
    assert result["stop_reason"] == "batch_owner_busy"
    assert result["batches_executed"] == 0
    assert status_path.read_text(encoding="utf-8") == sentinel
    assert not runs_path.exists()


@pytest.mark.unit
def test_tick_bisects_preparation_poison_batch_and_cools_down_poison_singleton_across_ticks(
    tmp_path: Path,
) -> None:
    docs = [
        {"doc_id": "doc-ok-1", "sha": SHA_1, "title": "2026 AR 1", "document_kind": "annual_report", "published_date": "2026-04-10"},
        {"doc_id": "doc-poison-2", "sha": SHA_2, "title": "2026 AR 2", "document_kind": "annual_report", "published_date": "2026-04-09"},
        {"doc_id": "doc-ok-3", "sha": SHA_3, "title": "2026 AR 3", "document_kind": "annual_report", "published_date": "2026-04-08"},
        {"doc_id": "doc-ok-4", "sha": SHA_4, "title": "2026 AR 4", "document_kind": "annual_report", "published_date": "2026-04-07"},
    ]
    catalog_yaml, summary_cfg, llm_yaml, auto_db, catalog_dir = _setup_worker_env(
        tmp_path,
        docs=docs,
        worker_overrides={"batch_size": 4, "max_batches_per_tick": 6},
    )
    store = CatalogStore(catalog_dir / "catalog.sqlite3")
    t0 = datetime(2026, 12, 18, 20, 0, 0, tzinfo=timezone.utc)

    dispatched: list[list[str]] = []

    def fake_executor(req: IncrementalReadRequest) -> dict[str, Any]:
        ids = [s.document_id for s in req.sources]
        dispatched.append(ids)
        if "doc-poison-2" in ids:
            return {
                "items": [
                    {
                        "source_ref": s.to_dict(),
                        "state": bg_mod.STATE_UNCERTAIN,
                        "reused": False,
                        "reason_codes": ["summary_batch_NarrativeLanguageError"],
                    }
                    for s in req.sources
                ],
                "usage": {
                    "cost_usd": "0",
                    "tokens": 0,
                    "model_requests": 0,
                    "summary_batch": {"error": "summary_batch_NarrativeLanguageError"},
                },
            }
        # Mark healthy siblings visible so tick 2 sees them as summarized.
        with store.transaction() as conn:
            for s in req.sources:
                conn.execute(
                    "INSERT INTO narrative_artifact_versions "
                    "(artifact_version_id, work_key, effect_id, document_id, source_id, "
                    " source_sha256, artifact_role, object_key, content_sha256, byte_size, "
                    " producer_name, producer_version, policy_sha256, selection_status, "
                    " quality_status, metadata_json, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'narrative_bundle', ?, ?, 256, "
                    " 'test', '1.0.0', ?, 'selected', 'verified', '{}', 'visible', ?)",
                    (
                        f"ver-{s.document_id}",
                        f"wk-{s.document_id}",
                        f"eff-{s.document_id}",
                        s.document_id,
                        s.source_id,
                        s.content_sha256,
                        f"objects/{s.document_id}.json",
                        s.content_sha256,
                        s.content_sha256,
                        "2026-12-18T20:01:00Z",
                    ),
                )
        return {
            "items": [
                {
                    "source_ref": s.to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
                for s in req.sources
            ],
            "usage": {"cost_usd": "0.010000", "tokens": 500, "model_requests": len(req.sources)},
        }

    tick1 = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fake_executor,
        now_fn=lambda: t0,
    )
    # All 3 healthy siblings summarized; only doc-poison-2 isolated as singleton failure.
    assert tick1["counts"][STATE_SUMMARIZED] == 3
    assert tick1["counts"][bg_mod.STATE_UNCERTAIN] == 1
    assert tick1["cooled_down_count"] == 1
    assert tick1["unsummarized_remaining"] == 1
    assert ["doc-poison-2"] in dispatched

    # Status report also sees doc-poison-2 cooled down from background-summary-runs.jsonl.
    status = read_background_summary_status(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        automation_db=auto_db,
        now_fn=lambda: t0 + timedelta(minutes=10),
    )
    assert status["unsummarized_total"] == 1
    assert status["cooled_down_count"] == 1

    # Tick 2 (10 min later) must skip doc-poison-2 cleanly (queue_empty) instead of looping!
    dispatched.clear()
    tick2 = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        read_executor=fake_executor,
        now_fn=lambda: t0 + timedelta(minutes=10),
    )
    assert dispatched == []
    assert tick2["status"] == "queue_empty"
    assert tick2["batches_executed"] == 0
    assert tick2["cooled_down_count"] == 1


@pytest.mark.unit
def test_phase1_resumed_value_error_quarantines_instead_of_starving_phase2(
    tmp_path: Path,
) -> None:
    """A structural summary_batch_ValueError on an old resumed run must not halt Phase 2 fresh docs."""
    catalog_yaml, summary_cfg, llm_yaml, auto_db, _ = _setup_worker_env(
        tmp_path,
        docs=[
            {"doc_id": "doc-stuck-1", "sha": SHA_1, "title": "2026 AR Stuck", "document_kind": "annual_report"},
            {"doc_id": "doc-fresh-2", "sha": SHA_2, "title": "2026 AR Fresh", "document_kind": "annual_report"},
        ],
        worker_overrides={"batch_size": 1, "max_batches_per_tick": 3},
    )
    stuck_run_id = "bg-sum-20261218T210000Z-deadbeef"
    _seed_narrative_run_with_jobs(
        auto_db,
        run_id=stuck_run_id,
        jobs_spec=[("j-stuck-1", "doc-stuck-1", JobStatus.RUNNING)],
        created_at="2026-12-18T21:00:00Z",
        input_hash=SHA_1,
    )
    _write_saved_reading_run_receipt(
        auto_db.parent / "reading-runs",
        run_id=stuck_run_id,
        auto_db=auto_db,
        docs=[("doc-stuck-1", SHA_1)],
        include_execution=True,
    )

    fresh_dispatched: list[list[str]] = []

    def failing_resume(req: IncrementalReadRequest) -> dict[str, Any]:
        return {
            "run_id": req.run_id,
            "resume_status": "resumed",
            "items": [
                {
                    "source_ref": s.to_dict(),
                    "state": bg_mod.STATE_UNCERTAIN,
                    "reused": False,
                    "reason_codes": ["summary_batch_ValueError"],
                }
                for s in req.sources
            ],
            "usage": {
                "cost_usd": "0",
                "tokens": 0,
                "model_requests": 0,
                "summary_batch": {"status": "failed", "error": "summary_batch_ValueError"},
            },
        }

    def healthy_fresh(req: IncrementalReadRequest) -> dict[str, Any]:
        fresh_dispatched.append([s.document_id for s in req.sources])
        return {
            "items": [
                {
                    "source_ref": s.to_dict(),
                    "state": STATE_SUMMARIZED,
                    "reused": False,
                    "reason_codes": [],
                }
                for s in req.sources
            ],
            "usage": {"cost_usd": "0", "tokens": 400, "model_requests": 1},
        }

    tick = run_background_summary_tick(
        config_path=catalog_yaml,
        summary_config_path=summary_cfg,
        llm_config_path=llm_yaml,
        automation_db=auto_db,
        resume_executor=failing_resume,
        read_executor=healthy_fresh,
    )
    assert fresh_dispatched == [["doc-fresh-2"]]
    assert tick["counts"][STATE_SUMMARIZED] == 1
    assert tick["counts"][bg_mod.STATE_UNCERTAIN] == 1
    assert tick["stop_reason"] != "batch_failed"
