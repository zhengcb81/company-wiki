"""Deterministic unit tests for background LLM summary preprocessing upgrades."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from company_wiki.automation import narrative_batch_request as batch_request_mod
from company_wiki.automation import narrative_generation as generation_mod
from company_wiki.automation import scheduled_summary as scheduled_mod
from company_wiki.automation import supervisor as supervisor_mod
from company_wiki.automation.models import (
    Event,
    Job,
    JobStatus,
    RiskClass,
    RuntimeState,
    canonical_json_hash,
    make_job_key,
)
from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
from company_wiki.automation.narrative_http_model import model_options_from_config
from company_wiki.automation.narrative_model import (
    NarrativeModelRequest,
    NarrativeModelResponse,
)
from company_wiki.automation.narrative_model_caller import (
    BudgetedNarrativeCaller,
    _conservative_input_tokens_bound,
)
from company_wiki.automation.narrative_run_store import ModelUsage, NarrativeRunStore
from company_wiki.automation.scheduled_summary import (
    ConfiguredReadingSummaries,
    _DailySummaryBudgetExceeded,
    _build_summary_request,
)
from company_wiki.automation.store import AutomationStore
from company_wiki.narrative_subject import NarrativeSubject
from company_wiki.runtime_config import Config
from company_wiki.source_catalog.incremental_read import (
    INCREMENTAL_READ_REQUEST_SCHEMA,
    IncrementalReadRequest,
    IncrementalReadService,
    STATE_DEFERRED,
    STATE_FAILED,
    STATE_SUMMARIZED,
)
from company_wiki.source_catalog.incremental_run_receipt import IncrementalRunReceipts
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.official_json_projection import build_source_projection
from company_wiki.source_catalog.official_json_structure import parse_json_structure
from company_wiki.source_catalog.service import SourceCatalog
from company_wiki.source_contract import source_id_for_sha256


SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
REQ_SHA = hashlib.sha256(b"req").hexdigest()
RESP_SHA = hashlib.sha256(b"resp").hexdigest()


def _source_ref(doc_id: str, digest: str) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "document_id": doc_id,
        "source_id": source_id_for_sha256(digest),
        "content_sha256": digest,
        "byte_size": 256,
        "mime_type": "text/plain",
    }


def _batch_request_dict(profile: str = "P2") -> dict[str, Any]:
    return {
        "schema_version": "narrative-batch-request/1",
        "run_id": "upgrade-run-1",
        "sources": [_source_ref("doc-1", SHA_A)],
        "profile": profile,
        "max_seconds": 120,
        "max_tokens": 100_000,
        "max_cost_usd": "1.00",
        "model": {
            "model_id": "MiniMax-M3.1-Flash",
            "endpoint": "https://api.minimaxi.com/v1/chat/completions",
            "api_key_env": "MINIMAX_API_KEY",
        },
        "pricing": {
            "version": "test-rates/1",
            "input_micro_usd_per_million_tokens": 300_000,
            "output_micro_usd_per_million_tokens": 1_200_000,
        },
    }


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
                        "q": "Expansion plan?",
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


def _seed_summarize_job(
    auto: AutomationStore,
    name: str,
    *,
    ts: str,
) -> Job:
    input_hash = hashlib.sha256(name.encode("utf-8")).hexdigest()
    event = Event(
        f"event-{name}",
        "source.revision_registered",
        "source_revision",
        name,
        input_hash,
        "{}",
        "run-policy",
        ts,
        ts,
    )
    auto.put_event(event)
    job = Job(
        job_id=f"job-{name}",
        job_key=make_job_key(
            "source.narrative_summarize",
            "source_revision",
            name,
            input_hash,
            "run-policy",
            "1.0.0",
        ),
        job_type="source.narrative_summarize",
        subject_type="source_revision",
        subject_id=name,
        input_hash=input_hash,
        policy_version="run-policy",
        handler_version="1.0.0",
        risk_class=RiskClass.LOW,
        status=JobStatus.READY,
        priority=10,
        not_before=ts,
        max_attempts=3,
        created_from_event_id=event.event_id,
        created_at=ts,
        updated_at=ts,
        last_error_code=None,
        last_error_detail=None,
    )
    auto.put_job(job)
    return job


def _seed_reservation(
    auto: AutomationStore,
    store: NarrativeRunStore,
    generation: int,
    *,
    run_id: str,
    job_name: str,
    reserved_at: str,
    lease_until: str,
    input_tokens_bound: int = 1_000_000,
    max_output_tokens: int = 0,
    input_price: int = 1_000_000,
    output_price: int = 2_000_000,
    max_micro_usd: int = 5_000_000,
    settle_usage: ModelUsage | None = None,
    settle_unknown: bool = False,
) -> None:
    job = _seed_summarize_job(auto, job_name, ts=reserved_at)
    store.create_run(
        run_id=run_id,
        input_hash=hashlib.sha256(run_id.encode("utf-8")).hexdigest(),
        job_ids=(job.job_id,),
        model_id="MiniMax-M3.1-Flash",
        prompt_version="prompt-1",
        pricing_version="price-1",
        input_micro_usd_per_million_tokens=input_price,
        output_micro_usd_per_million_tokens=output_price,
        max_tokens=10_000_000,
        max_micro_usd=max_micro_usd,
        max_output_bytes=1_000_000,
        created_at=reserved_at,
    )
    claimed = auto.claim_next_ready(
        worker_id="model-1",
        attempt_id=f"attempt-{job_name}",
        lease_token=f"lease-{job_name}",
        now=reserved_at,
        lease_until=lease_until,
        expected_generation=generation,
        allowed_job_ids=(job.job_id,),
    )
    assert claimed is not None
    store.reserve_model_attempt(
        run_id=run_id,
        job_id=job.job_id,
        attempt_id=claimed.attempt.attempt_id,
        lease_token=claimed.attempt.lease_token,
        runtime_generation=claimed.attempt.runtime_generation,
        request_sha256=REQ_SHA,
        model_id="MiniMax-M3.1-Flash",
        prompt_version="prompt-1",
        pricing_version="price-1",
        input_tokens_bound=input_tokens_bound,
        max_output_tokens=max_output_tokens,
        output_bytes_bound=1024,
        now=reserved_at,
    )
    if settle_usage is not None:
        store.settle_model_usage(
            run_id=run_id,
            attempt_id=claimed.attempt.attempt_id,
            usage=settle_usage,
            response_sha256=RESP_SHA,
            error_code=None,
            settled_at=reserved_at,
        )
    elif settle_unknown:
        store.settle_model_usage(
            run_id=run_id,
            attempt_id=claimed.attempt.attempt_id,
            usage=None,
            response_sha256=None,
            error_code="MODEL_TIMEOUT",
            settled_at=reserved_at,
        )


def _write_three_tier_llm_yaml(path: Path) -> Path:
    raw = {
        "llm": {
            "provider": "minimax",
            "api_key": "test-yaml-secret-must-be-stripped",
            "max_tokens": 8192,
            "temperature": 1.0,
            "reasoning_split": True,
            "generation_policy": {
                "minimax": {"narrative": {"reasoning_effort": "low"}},
                "glm": {"narrative": {"thinking": "disabled"}},
                "mimo": {"narrative": {"thinking": "disabled"}},
            },
            "fallback": {
                "provider": "glm",
                "api_key": "test-yaml-fallback-secret-strip",
                "enabled": True,
                "usage_scope": "general",
            },
            "fallbacks": [
                {
                    "provider": "glm",
                    "api_key": "test-yaml-glm-secret-strip",
                    "enabled": True,
                    "usage_scope": "general",
                },
                {
                    "provider": "mimo",
                    "api_key": "test-yaml-mimo-secret-strip",
                    "enabled": True,
                    "usage_scope": "general",
                },
            ],
        },
        "search": ["deliberately-invalid-unconsumed-section"],
        "paths": {"wiki_root": str(path.parent / "nonexistent-wiki-root")},
    }
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def _make_args(
    *,
    llm_config: Path,
    batch_config: Path,
    work_dir: Path | None = None,
    llm_provider: str | None = None,
    allow_local_model_http: bool = False,
) -> argparse.Namespace:
    return argparse.Namespace(
        llm_config=llm_config,
        llm_provider=llm_provider,
        summary_batch_config=batch_config,
        work_dir=work_dir,
        allow_local_model_http=allow_local_model_http,
    )


# --------------------------------------------------------------------------- #
# 1. Additive Model Concurrency Profile P2M2
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_p2m2_profile_slots_and_supervisor_config(tmp_path: Path) -> None:
    slots = supervisor_mod.profile_slots("P2M2")
    assert slots == (
        supervisor_mod.WorkerSlot("compute", 1),
        supervisor_mod.WorkerSlot("compute", 2),
        supervisor_mod.WorkerSlot("model", 1),
        supervisor_mod.WorkerSlot("model", 2),
    )
    assert [slot.worker_id for slot in slots] == [
        "compute-1",
        "compute-2",
        "model-1",
        "model-2",
    ]
    # Existing profiles remain untouched.
    assert supervisor_mod.profile_slots("P1") == (supervisor_mod.WorkerSlot("mixed", 1),)
    assert supervisor_mod.profile_slots("P2") == (
        supervisor_mod.WorkerSlot("compute", 1),
        supervisor_mod.WorkerSlot("model", 1),
    )
    assert len(supervisor_mod.profile_slots("P4")) == 4

    cfg = supervisor_mod.SupervisorConfig(
        db_path=tmp_path / "auto.sqlite3",
        log_dir=tmp_path / "logs",
        profile="P2M2",
        runtime_factory_path="mod:factory",
        runtime_options_json="{}",
        compute_job_types=("source.narrative_select", "source.narrative_verify"),
        model_job_types=("source.narrative_summarize",),
    )
    assert cfg.profile == "P2M2"


@pytest.mark.unit
def test_p2m2_accepted_by_batch_request_and_projection_generation() -> None:
    req_p2 = NarrativeBatchRequest.from_dict(_batch_request_dict("P2"))
    req_p2m2 = NarrativeBatchRequest.from_dict(_batch_request_dict("P2M2"))
    assert req_p2m2.profile == "P2M2"
    assert req_p2m2.input_hash != req_p2.input_hash
    assert NarrativeBatchRequest.from_dict(req_p2m2.to_dict()).input_hash == req_p2m2.input_hash

    subj = _official_subject()
    manifest = generation_mod.projection_generation_manifest(
        req_p2m2,
        subj,
        language="en",
        execution_versions={
            "selector": "0.8.0",
            "adapter": "openai-compatible-http/1",
            "prompt": "reading-projection/1.0.0",
        },
        bundle_producer="1.0.0",
        narrative_adapter_version="1.0.0",
    )
    assert manifest["profile"] == "P2M2"

    with pytest.raises(ValueError, match="profile"):
        NarrativeBatchRequest.from_dict(_batch_request_dict("P3M3"))

    bad_req = SimpleNamespace(profile="P3M3", model_options=req_p2m2.model_options)
    with pytest.raises(ValueError, match="profile"):
        generation_mod.projection_generation_manifest(
            bad_req,
            subj,
            language="en",
            execution_versions={
                "selector": "0.8.0",
                "adapter": "openai-compatible-http/1",
                "prompt": "reading-projection/1.0.0",
            },
            bundle_producer="1.0.0",
            narrative_adapter_version="1.0.0",
        )


# --------------------------------------------------------------------------- #
# 2. Realistic Conservative Input Token Bound
# --------------------------------------------------------------------------- #
@pytest.mark.unit
@pytest.mark.parametrize("ascii_len", [0, 19, 256, 4096, 50_000])
def test_conservative_input_tokens_bound_preserves_ascii_exact_bound(ascii_len: int) -> None:
    body = b"a" * ascii_len
    assert _conservative_input_tokens_bound(body) == len(body) + 128


@pytest.mark.unit
def test_conservative_input_tokens_bound_cuts_chinese_utf8_over_reservation() -> None:
    chinese_text = "公司主营半导体设备研发与销售，订单持续增长。" * 500
    body = chinese_text.encode("utf-8")
    naive_bound = len(body) + 128
    bound = _conservative_input_tokens_bound(body)
    expected = int(len(chinese_text) * 1.2) + 512
    assert bound == expected
    # >2x reduction vs raw UTF-8 byte count while preserving generous headroom over char count.
    assert naive_bound > bound * 2
    assert bound > len(chinese_text)


@pytest.mark.unit
def test_budgeted_caller_passes_conservative_bound_for_chinese_body() -> None:
    recorded: list[int] = []
    chinese_body = ("营业收入同比增长百分之三十。" * 400).encode("utf-8")

    class StubLedger:
        def get_run(self, _run_id: str) -> Any:
            return SimpleNamespace(
                model_id="MiniMax-M3.1-Flash",
                prompt_version="1.1.0",
                pricing_version="rates/1",
                blocked=False,
            )

        def model_attempts_for_job(self, *, run_id: str, job_id: str) -> tuple[Any, ...]:
            return ()

        def reserve_model_attempt(self, **kwargs: Any) -> Any:
            recorded.append(kwargs["input_tokens_bound"])
            return SimpleNamespace(
                may_send_http=True,
                record=SimpleNamespace(charged_tokens=100, charged_micro_usd=50),
            )

        def settle_model_usage(self, **kwargs: Any) -> Any:
            usage = kwargs["usage"]
            return SimpleNamespace(charged_tokens=usage.total_tokens, charged_micro_usd=20)

    class StubModel:
        model_id = "MiniMax-M3.1-Flash"
        max_output_tokens = 2048

        def request_bytes(self, _req: NarrativeModelRequest) -> bytes:
            return chinese_body

        def generate(self, req: NarrativeModelRequest) -> NarrativeModelResponse:
            return NarrativeModelResponse(
                "openai-compatible-http/1",
                self.model_id,
                req.prompt_version,
                b"{}",
                3500,
                400,
                120,
            )

    caller = BudgetedNarrativeCaller(
        store=StubLedger(),  # type: ignore[arg-type]
        run_id="run-zh",
        model=StubModel(),  # type: ignore[arg-type]
        clock=lambda: "2026-12-15T10:00:00Z",
    )
    ctx = SimpleNamespace(
        job=SimpleNamespace(job_id="summary-zh"),
        attempt=SimpleNamespace(
            attempt_id="attempt-zh", lease_token="lease-zh", runtime_generation=1
        ),
        checkpoint=lambda: None,
    )
    req = NarrativeModelRequest("1.1.0", "instr", "{}", SHA_A)
    caller.generate(ctx, req)  # type: ignore[arg-type]
    assert recorded == [_conservative_input_tokens_bound(chinese_body)]
    assert recorded[0] < len(chinese_body) // 2


# --------------------------------------------------------------------------- #
# 3. Daily Hard USD Budget Cap + STATE_DEFERRED + Receipt Cleanliness
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_daily_charged_micro_usd_query_and_absent_db(tmp_path: Path) -> None:
    missing_db = tmp_path / "does-not-exist.sqlite3"
    assert NarrativeRunStore.read_daily_charged_micro_usd(missing_db) == 0
    assert not missing_db.exists()

    db_path = tmp_path / "automation.sqlite3"
    auto = AutomationStore(db_path)
    gen = auto.set_runtime_gate(
        RuntimeState.ENABLED, updated_at="2026-12-14T23:00:00Z"
    ).control_generation
    store = NarrativeRunStore(db_path)

    # Yesterday: excluded.
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run-prev",
        job_name="prev",
        reserved_at="2026-12-14T23:59:59Z",
        lease_until="2026-12-15T00:05:00Z",
        input_tokens_bound=500_000,
        settle_usage=ModelUsage(500_000, 0),
    )
    # Today known: actual estimated_micro_usd = 300_000 (reserved was 1_000_000).
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run-today-known",
        job_name="known",
        reserved_at="2026-12-15T00:00:00Z",
        lease_until="2026-12-15T00:10:00Z",
        input_tokens_bound=1_000_000,
        settle_usage=ModelUsage(300_000, 0),
    )
    # Today unknown: conservative reserved_micro_usd = 400_000.
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run-today-unknown",
        job_name="unknown",
        reserved_at="2026-12-15T12:00:00Z",
        lease_until="2026-12-15T12:10:00Z",
        input_tokens_bound=400_000,
        settle_unknown=True,
    )
    # Today still reserved: conservative reserved_micro_usd = 250_000.
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run-today-reserved",
        job_name="reserved",
        reserved_at="2026-12-15T23:59:59Z",
        lease_until="2026-12-16T00:10:00Z",
        input_tokens_bound=250_000,
    )
    # Tomorrow boundary: excluded (strictly `< next_dayT00:00:00Z`).
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run-next",
        job_name="next",
        reserved_at="2026-12-16T00:00:00Z",
        lease_until="2026-12-16T00:10:00Z",
        input_tokens_bound=700_000,
        settle_usage=ModelUsage(700_000, 0),
    )

    expected = 300_000 + 400_000 + 250_000
    assert store.daily_charged_micro_usd("2026-12-15") == expected
    assert NarrativeRunStore.read_daily_charged_micro_usd(db_path, "2026-12-15") == expected
    assert NarrativeRunStore.read_daily_charged_micro_usd(db_path, "2026-12-14") == 500_000
    assert NarrativeRunStore.read_daily_charged_micro_usd(db_path, "2026-12-16") == 700_000


@pytest.mark.unit
def test_scheduled_summary_clamps_and_enforces_daily_budget_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-key")
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.delenv("MIMO_API_KEY", raising=False)

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary_batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 200_000,
                "max_cost_usd": "1.20",
                "daily_max_cost_usd": "2.00",
                "pricing": {
                    "version": "test-minimax/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    db_path = tmp_path / "automation.sqlite3"
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work")
    sources = [_source_ref("doc-1", SHA_A)]

    captured: list[NarrativeBatchRequest] = []
    admitted_calls: list[dict[str, Any]] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **kwargs: Any) -> dict[str, Any]:
        captured.append(batch)
        if kwargs.get("on_admitted"):
            kwargs["on_admitted"]()
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "completed",
            "documents": [
                {
                    "document_id": "doc-1",
                    "status": "completed",
                    "artifact_ref": {
                        "artifact_version_id": "v1",
                        "content_sha256": SHA_B,
                        "byte_size": 128,
                    },
                    "errors": [],
                }
            ],
            "budget": {"tokens": 100, "estimated_micro_usd": 50_000},
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)

    # Case 1: $1.50 already spent today -> remaining $0.50 clamps batch $1.20 down to $0.50.
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: 1_500_000),
    )
    owner = ConfiguredReadingSummaries()
    owner.run(
        args,
        config_path,
        600,
        db_path,
        run_id="daily-clamp-1",
        sources=sources,
        saved_execution=None,
        on_admitted=admitted_calls.append,
    )
    assert len(captured) == 1
    assert captured[0].max_micro_usd == 500_000
    assert len(admitted_calls) == 1

    # Case 2: $2.00 already spent today -> raises _DailySummaryBudgetExceeded BEFORE admission/run_batch.
    captured.clear()
    admitted_calls.clear()
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: 2_000_000),
    )
    with pytest.raises(_DailySummaryBudgetExceeded) as caught:
        owner.run(
            args,
            config_path,
            600,
            db_path,
            run_id="daily-exceeded-2",
            sources=sources,
            saved_execution=None,
            on_admitted=admitted_calls.append,
        )
    assert caught.value.error_code == "daily_summary_budget_exceeded"
    assert caught.value.defer_items is True
    assert captured == []
    assert admitted_calls == []


@pytest.mark.unit
def test_incremental_read_and_receipts_defer_cleanly_on_daily_budget_exceeded(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "companies"
    raw_dir.mkdir()
    catalog_dir = tmp_path / "catalog"
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=catalog_dir,
            roots=(RootSpec("companies", raw_dir, "company_raw"),),
        )
    )
    try:
        service = IncrementalReadService(catalog=catalog)
        ref = _source_ref("doc-defer", SHA_A)
        request = IncrementalReadRequest.from_dict(
            {
                "schema_version": INCREMENTAL_READ_REQUEST_SCHEMA,
                "run_id": "deferred-daily-run",
                "reading_level": "summary",
                "sources": [ref],
                "limits": None,
            }
        )
        owner = ConfiguredReadingSummaries()
        receipts_dir = catalog_dir / "reading-runs"
        automation_db = tmp_path / "automation.sqlite3"
        receipts = IncrementalRunReceipts(
            service,
            directory=receipts_dir,
            automation_db=automation_db,
            summary_owner=owner,
        )

        def defer_runner(**_kwargs: Any) -> dict[str, Any]:
            raise _DailySummaryBudgetExceeded("daily_summary_budget_exceeded")

        response = receipts.read(
            request,
            summary_runner=defer_runner,
            new_summary_configured=True,
        )
        assert len(response["items"]) == 1
        item = response["items"][0]
        assert item["state"] == STATE_DEFERRED
        assert item["reason_codes"] == ["daily_summary_budget_exceeded"]
        assert item["result_ref"] is None
        assert response["usage"]["summary_batch"] == {
            "status": "deferred",
            "error": "daily_summary_budget_exceeded",
        }
        # No admission occurred, so cost_state stays "settled" (never stale "unknown").
        assert response["usage"]["cost_state"] == "settled"
        assert response["usage"]["model_requests"] == 0
        assert response["usage"]["cost_usd"] == "0"

        receipt_file = next(receipts_dir.glob("*.json"))
        saved = json.loads(receipt_file.read_text(encoding="utf-8"))
        assert "summary_execution" not in saved

        # Re-running the same run_id after daily reset is not blocked by any stale admission.
        def succeeding_runner(**kwargs: Any) -> dict[str, Any]:
            assert kwargs["saved_execution"] is None
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": request.run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": "doc-defer",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "v-after-reset",
                            "content_sha256": SHA_B,
                            "byte_size": 512,
                        },
                        "errors": [],
                    }
                ],
                "budget": {"tokens": 200, "estimated_micro_usd": 100},
            }

        retried = receipts.read(
            request,
            summary_runner=succeeding_runner,
            new_summary_configured=True,
        )
        assert retried["items"][0]["state"] == STATE_SUMMARIZED
        assert retried["items"][0]["result_ref"]["artifact_version_id"] == "v-after-reset"
    finally:
        catalog.close()


# --------------------------------------------------------------------------- #
# 4. 0.9.0 Selector & Projection Passthrough
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_build_summary_request_forwards_090_selector_projection_and_byte_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-key")
    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    sources = [_source_ref("doc-1", SHA_A)]

    # Omitted optional fields: backward-compatible dict shape.
    legacy_cfg = tmp_path / "legacy-batch.json"
    legacy_cfg.write_text(
        json.dumps(
            {
                "profile": "P2",
                "max_seconds": 300,
                "max_tokens": 200_000,
                "max_cost_usd": "2",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    legacy_raw = _build_summary_request(
        _make_args(llm_config=llm_cfg, batch_config=legacy_cfg),
        600,
        "legacy-run",
        sources,
    )
    for key in (
        "selector_version",
        "reading_model_projection",
        "max_final_bytes",
        "max_persistent_bytes",
        "max_scratch_bytes",
    ):
        assert key not in legacy_raw
    legacy_req = NarrativeBatchRequest.from_dict(legacy_raw)
    assert legacy_req.selector_version is None
    assert legacy_req.reading_model_projection is None

    # Present optional fields: 0.9.0 + reading-model-input/7 + byte limits + P2M2.
    upgraded_cfg = tmp_path / "upgraded-batch.json"
    upgraded_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 200_000,
                "max_cost_usd": "2",
                "selector_version": "0.9.0",
                "reading_model_projection": "reading-model-input/7",
                "max_final_bytes": 4_194_304,
                "max_persistent_bytes": 2 * 1024**3,
                "max_scratch_bytes": 4 * 1024**3,
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    upgraded_raw = _build_summary_request(
        _make_args(llm_config=llm_cfg, batch_config=upgraded_cfg),
        600,
        "upgraded-run",
        sources,
    )
    upgraded_req = NarrativeBatchRequest.from_dict(upgraded_raw)
    assert upgraded_req.profile == "P2M2"
    assert upgraded_req.selector_version == "0.9.0"
    assert upgraded_req.reading_model_projection == "reading-model-input/7"
    assert upgraded_req.max_final_bytes == 4_194_304
    assert upgraded_req.max_persistent_bytes == 2 * 1024**3
    assert upgraded_req.max_scratch_bytes == 4 * 1024**3


# --------------------------------------------------------------------------- #
# 5. Config.load_llm_chain & 3-Tier Scheduled Summary Fallback + Aggregated Usage
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_load_llm_chain_orders_providers_without_touching_search_or_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "config.yaml")
    chain = Config.load_llm_chain(llm_cfg)

    assert [item.provider for item in chain] == ["minimax", "glm", "mimo"]
    assert [item.model for item in chain] == [
        "MiniMax-M3.1-Flash",
        "glm-5.3-flash",
        "mimo-v2.6-flash",
    ]
    assert [item.api_key for item in chain] == [
        "test-env-minimax",
        "test-env-glm",
        "test-env-mimo",
    ]
    for item in chain:
        assert item.max_tokens == 8192
        assert item.temperature == 1.0
        assert item.reasoning_split is True

    # Provider-specific generation policies survive into model_options_from_config.
    opts_mm = model_options_from_config(chain[0])
    opts_glm = model_options_from_config(chain[1])
    opts_mimo = model_options_from_config(chain[2])
    assert opts_mm["reasoning_effort"] == "low"
    assert opts_mm["reasoning_split"] is True
    assert opts_mm["output_token_field"] == "max_completion_tokens"
    assert opts_glm["thinking"] == "disabled"
    assert opts_glm["output_token_field"] == "max_tokens"
    assert opts_mimo["thinking"] == "disabled"
    assert opts_mimo["output_token_field"] == "max_completion_tokens"

    # Explicit llm_provider returns only that single provider.
    single = Config.load_llm_chain(llm_cfg, llm_provider="glm")
    assert [item.provider for item in single] == ["glm"]
    assert single[0].model == "glm-5.3-flash"


@pytest.mark.unit
def test_load_llm_chain_skips_disabled_and_deduplicates_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    cfg_path = tmp_path / "llm.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "llm": {
                    "provider": "minimax",
                    "fallback": {"provider": "glm", "enabled": False, "usage_scope": "general"},
                    "fallbacks": [
                        {"provider": "glm", "enabled": False, "usage_scope": "general"},
                        {"provider": "mimo", "enabled": True, "usage_scope": "general"},
                        {"provider": "mimo", "enabled": True, "usage_scope": "general"},
                        {"provider": "minimax", "enabled": True, "usage_scope": "general"},
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    chain = Config.load_llm_chain(cfg_path)
    assert [item.provider for item in chain] == ["minimax", "mimo"]


@pytest.mark.unit
def test_three_tier_scheduled_summary_fallback_merges_receipts_and_skips_non_fallback_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 200_000,
                "max_cost_usd": "1.50",
                "daily_max_cost_usd": "2.00",
                "selector_version": "0.9.0",
                "reading_model_projection": "reading-model-input/7",
                "pricing": {
                    "version": "default-price/1",
                    "input_micro_usd_per_million_tokens": 500_000,
                    "output_micro_usd_per_million_tokens": 1_500_000,
                },
                "pricing_by_provider": {
                    "minimax": {
                        "version": "minimax-price/1",
                        "input_micro_usd_per_million_tokens": 300_000,
                        "output_micro_usd_per_million_tokens": 1_200_000,
                    },
                    "glm": {
                        "version": "glm-price/1",
                        "input_micro_usd_per_million_tokens": 200_000,
                        "output_micro_usd_per_million_tokens": 800_000,
                    },
                    # mimo deliberately omitted to verify fallback to default "pricing".
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    db_path = tmp_path / "automation.sqlite3"
    work_dir = tmp_path / "work"
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=work_dir)
    sources = [
        _source_ref("doc-rate-limit", SHA_A),
        _source_ref("doc-timeout-then-503", SHA_B),
        _source_ref("doc-parser-fail", SHA_C),
    ]

    calls: list[tuple[NarrativeBatchRequest, Path, Any]] = []
    admitted: list[dict[str, Any]] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **kwargs: Any) -> dict[str, Any]:
        calls.append((batch, kwargs["work_dir"], kwargs.get("on_admitted")))
        if kwargs.get("on_admitted") is not None:
            kwargs["on_admitted"]()
        doc_ids = [src.document_id for src in batch.sources]
        if batch.run_id == "sched-1":
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "failed",
                "documents": [
                    {
                        "document_id": "doc-rate-limit",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_RATE_LIMIT"],
                    },
                    {
                        "document_id": "doc-timeout-then-503",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_TIMEOUT"],
                    },
                    {
                        "document_id": "doc-parser-fail",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["PARSER_INCOMPLETE"],
                    },
                ],
                "budget": {
                    "tokens": 1000,
                    "estimated_micro_usd": 100_000,
                    "unknown_reservations": 2,
                    "unsettled_reservations": 0,
                },
            }
        if batch.run_id == "sched-1-fb1-glm":
            assert doc_ids == ["doc-rate-limit", "doc-timeout-then-503"]
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "partial",
                "documents": [
                    {
                        "document_id": "doc-rate-limit",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-glm-1",
                            "content_sha256": SHA_A,
                            "byte_size": 400,
                        },
                        "errors": [],
                    },
                    {
                        "document_id": "doc-timeout-then-503",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_HTTP_SERVER_ERROR"],
                    },
                ],
                "budget": {
                    "tokens": 800,
                    "estimated_micro_usd": 80_000,
                    "unknown_reservations": 1,
                    "unsettled_reservations": 0,
                },
            }
        if batch.run_id == "sched-1-fb2-mimo":
            assert doc_ids == ["doc-timeout-then-503"]
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": "doc-timeout-then-503",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-mimo-2",
                            "content_sha256": SHA_B,
                            "byte_size": 500,
                        },
                        "errors": [],
                    }
                ],
                "budget": {
                    "tokens": 600,
                    "estimated_micro_usd": 60_000,
                    "unknown_reservations": 0,
                    "unsettled_reservations": 0,
                },
            }
        raise AssertionError(f"unexpected run_id: {batch.run_id}")

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: 0),
    )

    owner = ConfiguredReadingSummaries()
    receipt = owner.run(
        args,
        config_path,
        600,
        db_path,
        run_id="sched-1",
        sources=sources,
        saved_execution=None,
        on_admitted=admitted.append,
    )

    assert [c[0].run_id for c in calls] == [
        "sched-1",
        "sched-1-fb1-glm",
        "sched-1-fb2-mimo",
    ]
    assert [c[0].model_options["model_id"] for c in calls] == [
        "MiniMax-M3.1-Flash",
        "glm-5.3-flash",
        "mimo-v2.6-flash",
    ]
    assert [c[0].pricing_version for c in calls] == [
        "minimax-price/1",
        "glm-price/1",
        "default-price/1",
    ]
    # Isolated work_dirs prevent storage-baseline collisions across sub-runs.
    assert len({c[1] for c in calls}) == 3
    # on_admitted is invoked ONLY once for the primary execution (execution_sha256 untouched).
    assert len(admitted) == 1
    assert calls[0][2] is not None
    assert calls[1][2] is None
    assert calls[2][2] is None
    expected_sha = canonical_json_hash(
        {"request": admitted[0]["request"], "work_dir": admitted[0]["work_dir"]}
    )
    assert admitted[0]["execution_sha256"] == expected_sha
    assert admitted[0]["request"]["run_id"] == "sched-1"

    # Merged receipt contains succeeded artifacts from GLM and MiMo, plus untouched PARSER_INCOMPLETE.
    assert receipt["run_id"] == "sched-1"
    assert receipt["status"] == "partial"
    by_doc = {doc["document_id"]: doc for doc in receipt["documents"]}
    assert by_doc["doc-rate-limit"]["artifact_ref"]["artifact_version_id"] == "art-glm-1"
    assert by_doc["doc-timeout-then-503"]["artifact_ref"]["artifact_version_id"] == "art-mimo-2"
    assert by_doc["doc-parser-fail"]["artifact_ref"] is None
    assert by_doc["doc-parser-fail"]["errors"] == ["PARSER_INCOMPLETE"]
    assert receipt["budget"]["tokens"] == 2400
    assert receipt["budget"]["estimated_micro_usd"] == 240_000


@pytest.mark.unit
@pytest.mark.parametrize(
    "error_code",
    ["PARSER_INCOMPLETE", "MODEL_REQUEST_TOO_LARGE", "SUMMARY_INVALID"],
)
def test_non_fallback_deterministic_errors_never_trigger_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error_code: str
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2",
                "max_seconds": 300,
                "max_tokens": 100_000,
                "max_cost_usd": "1.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")

    run_ids: list[str] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        run_ids.append(batch.run_id)
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "failed",
            "documents": [
                {
                    "document_id": "doc-1",
                    "status": "dead_letter",
                    "artifact_ref": None,
                    "errors": [error_code],
                }
            ],
            "budget": {"tokens": 0, "estimated_micro_usd": 0},
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)
    owner = ConfiguredReadingSummaries()
    owner.run(
        _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work"),
        config_path,
        300,
        tmp_path / "auto.sqlite3",
        run_id="no-fb-run",
        sources=[_source_ref("doc-1", SHA_A)],
        saved_execution=None,
        on_admitted=lambda _plan: None,
    )
    assert run_ids == ["no-fb-run"]


@pytest.mark.unit
def test_fallback_skips_when_wall_time_below_45s_or_resume_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2",
                "max_seconds": 40,
                "max_tokens": 100_000,
                "max_cost_usd": "1.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")

    run_ids: list[str] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        run_ids.append(batch.run_id)
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "failed",
            "documents": [
                {
                    "document_id": "doc-1",
                    "status": "dead_letter",
                    "artifact_ref": None,
                    "errors": ["MODEL_RATE_LIMIT"],
                }
            ],
            "budget": {"tokens": 0, "estimated_micro_usd": 0},
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)
    owner = ConfiguredReadingSummaries()
    # 1. Wall time < 45s -> fallback never starts.
    owner.run(
        _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work"),
        config_path,
        40,
        tmp_path / "auto.sqlite3",
        run_id="short-wall",
        sources=[_source_ref("doc-1", SHA_A)],
        saved_execution=None,
        on_admitted=lambda _plan: None,
    )
    assert run_ids == ["short-wall"]

    # 2. resume_existing=True / saved_execution is not None -> strictly resumes original without fallbacks.
    run_ids.clear()
    saved_req = NarrativeBatchRequest.from_dict(
        {**_batch_request_dict("P2"), "run_id": "resumed-run", "max_seconds": 300}
    ).to_dict()
    saved_exec = {
        "request": saved_req,
        "work_dir": str(tmp_path / "work"),
        "execution_sha256": canonical_json_hash(
            {"request": saved_req, "work_dir": str(tmp_path / "work")}
        ),
        "native_run": {},
    }
    owner.run(
        _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work"),
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="resumed-run",
        sources=[_source_ref("doc-1", SHA_A)],
        saved_execution=saved_exec,
        on_admitted=lambda _plan: None,
        resume_existing=True,
    )
    assert run_ids == ["resumed-run"]

    # 3. With fallback_on_resume=True in batch_config, resume_existing falls back to healthy tier.
    run_ids.clear()
    cfg_data = json.loads(batch_cfg.read_text(encoding="utf-8"))
    cfg_data["fallback_on_resume"] = True
    batch_cfg.write_text(json.dumps(cfg_data), encoding="utf-8")
    owner.run(
        _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work"),
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="resumed-run",
        sources=[_source_ref("doc-1", SHA_A)],
        saved_execution=saved_exec,
        on_admitted=lambda _plan: None,
        resume_existing=True,
    )
    assert run_ids[0] == "resumed-run"
    assert len(run_ids) >= 2 and any("-fb1-r" in rid for rid in run_ids[1:])


@pytest.mark.unit
def test_candidate_key_filtering_skips_missing_key_or_keeps_first_if_all_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 100_000,
                    "output_micro_usd_per_million_tokens": 200_000,
                }
            }
        ),
        encoding="utf-8",
    )
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg)
    raw_cfg = json.loads(batch_cfg.read_text(encoding="utf-8"))

    # Missing minimax key -> skips minimax, keeps [glm, mimo].
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.setenv("ZAI_API_KEY", "test-glm-only")
    monkeypatch.setenv("MIMO_API_KEY", "test-mimo-only")
    cands = scheduled_mod._resolve_candidate_providers(args, raw_cfg)
    assert [llm.provider for llm, _ in cands] == ["glm", "mimo"]

    # All keys empty -> keeps [minimax] so normal credential error surfaces.
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.delenv("MIMO_API_KEY", raising=False)
    cands_empty = scheduled_mod._resolve_candidate_providers(args, raw_cfg)
    assert [llm.provider for llm, _ in cands_empty] == ["minimax"]


@pytest.mark.unit
def test_usage_aggregates_primary_and_fallback_subruns_readonly(tmp_path: Path) -> None:
    db_path = tmp_path / "automation.sqlite3"
    auto = AutomationStore(db_path)
    today = datetime.now(timezone.utc).date().isoformat()
    t1 = f"{today}T08:00:00Z"
    t2 = f"{today}T08:30:00Z"
    gen = auto.set_runtime_gate(RuntimeState.ENABLED, updated_at=t1).control_generation
    store = NarrativeRunStore(db_path)

    # Primary run_agg_1: 1 unknown attempt (reserved 100_000 tokens -> 100_000 micro_usd).
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run_agg_1",
        job_name="agg-primary",
        reserved_at=t1,
        lease_until=t2,
        input_tokens_bound=100_000,
        settle_unknown=True,
    )
    # Fallback 1 run_agg_1-fb1-glm: 1 known request (20_000 in, 5_000 out -> 30_000 micro_usd).
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run_agg_1-fb1-glm",
        job_name="agg-fb1",
        reserved_at=t1,
        lease_until=t2,
        input_tokens_bound=100_000,
        settle_usage=ModelUsage(20_000, 5_000),
    )
    # Fallback 2 run_agg_1-fb2-mimo: 1 known request (10_000 in, 10_000 out -> 30_000 micro_usd).
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run_agg_1-fb2-mimo",
        job_name="agg-fb2",
        reserved_at=t1,
        lease_until=t2,
        input_tokens_bound=100_000,
        settle_usage=ModelUsage(10_000, 10_000),
    )
    # Unrelated runs that must NOT match LIKE wildcards or prefix collisions.
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="run_agg_10-fb1-glm",
        job_name="agg-unrelated-10",
        reserved_at=t1,
        lease_until=t2,
        input_tokens_bound=500_000,
        settle_usage=ModelUsage(500_000, 0),
    )
    _seed_reservation(
        auto,
        store,
        gen,
        run_id="runXaggX1-fb1-glm",
        job_name="agg-unrelated-wildcard",
        reserved_at=t1,
        lease_until=t2,
        input_tokens_bound=500_000,
        settle_usage=ModelUsage(500_000, 0),
    )

    before_bytes = db_path.read_bytes()
    usage = ConfiguredReadingSummaries().usage(db_path, "run_agg_1")
    assert usage is not None
    assert usage["model_requests"] == 2
    assert usage["model_attempts"] == 3
    assert usage["tokens"] == 100_000 + 25_000 + 20_000
    assert usage["estimated_micro_usd"] == 100_000 + 30_000 + 30_000
    assert usage["cost_usd"] == "0.160000"
    assert usage["unknown_reservations"] == 1
    assert usage["unsettled_reservations"] == 0
    assert usage["cost_state"] == "unknown"
    assert db_path.read_bytes() == before_bytes

    # Non-existent primary run returns None.
    assert ConfiguredReadingSummaries().usage(db_path, "missing-run") is None


@pytest.mark.unit
def test_merge_fallback_receipt_supports_items_and_documents_and_sets_completed() -> None:
    base = {
        "schema_version": "narrative-batch-result/2",
        "run_id": "items-run",
        "status": "failed",
        "items": [
            {
                "item_key": "doc-1",
                "kind": "raw",
                "status": "dead_letter",
                "artifact_ref": None,
                "errors": ["MODEL_TIMEOUT"],
            }
        ],
        "budget": {
            "tokens": 500,
            "estimated_micro_usd": 50_000,
            "unknown_reservations": 1,
            "unsettled_reservations": 0,
        },
    }
    fb = {
        "schema_version": "narrative-batch-result/2",
        "run_id": "items-run-fb1-glm",
        "status": "completed",
        "items": [
            {
                "item_key": "doc-1",
                "kind": "raw",
                "status": "completed",
                "artifact_ref": {
                    "artifact_version_id": "art-item-1",
                    "content_sha256": SHA_A,
                    "byte_size": 300,
                },
                "errors": [],
            }
        ],
        "budget": {
            "tokens": 300,
            "estimated_micro_usd": 20_000,
            "unknown_reservations": 0,
            "unsettled_reservations": 0,
        },
    }
    merged = scheduled_mod._merge_fallback_receipt(base, fb)
    assert merged["status"] == "completed"
    assert merged["items"][0]["artifact_ref"]["artifact_version_id"] == "art-item-1"
    assert merged["budget"]["tokens"] == 800
    assert merged["budget"]["estimated_micro_usd"] == 70_000


@pytest.mark.unit
def test_fallback_respects_daily_budget_clamping_and_stops_when_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 200_000,
                "max_cost_usd": "1.50",
                "daily_max_cost_usd": "2.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work")
    sources = [_source_ref("doc-1", SHA_A)]

    # Daily spent: $1.30 before primary -> primary gets $0.70;
    # after primary spends $0.40 ($1.70 total), fb1 gets clamped to $0.30;
    # after fb1 spends $0.30 ($2.00 total), fb2 is skipped cleanly!
    daily_readings = iter([1_300_000, 1_700_000, 2_000_000])
    monkeypatch.setattr(
        NarrativeRunStore,
        "read_daily_charged_micro_usd",
        classmethod(lambda cls, _db, _day=None: next(daily_readings)),
    )

    seen_caps: list[tuple[str, int]] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        seen_caps.append((batch.run_id, batch.max_micro_usd))
        spent = 400_000 if batch.run_id == "daily-fb-run" else 300_000
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "failed",
            "documents": [
                {
                    "document_id": "doc-1",
                    "status": "dead_letter",
                    "artifact_ref": None,
                    "errors": ["MODEL_RATE_LIMIT"],
                }
            ],
            "budget": {
                "tokens": 1000,
                "estimated_micro_usd": spent,
                "unknown_reservations": 1,
                "unsettled_reservations": 0,
            },
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)
    receipt = ConfiguredReadingSummaries().run(
        args,
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="daily-fb-run",
        sources=sources,
        saved_execution=None,
        on_admitted=lambda _plan: None,
    )
    assert seen_caps == [
        ("daily-fb-run", 700_000),
        ("daily-fb-run-fb1-glm", 300_000),
    ]
    assert receipt["run_id"] == "daily-fb-run"
    assert receipt["status"] == "failed"


@pytest.mark.unit
def test_load_llm_chain_never_reads_yaml_api_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    for env_name in ("MINIMAX_API_KEY", "ZAI_API_KEY", "MIMO_API_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "config.yaml")
    chain = Config.load_llm_chain(llm_cfg)
    assert [item.provider for item in chain] == ["minimax", "glm", "mimo"]
    assert [item.api_key for item in chain] == ["", "", ""]


@pytest.mark.unit
def test_resume_existing_recovers_proven_daily_budget_deferral_and_keeps_fail_closed_guards(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "companies"
    raw_dir.mkdir()
    catalog_dir = tmp_path / "catalog"
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=catalog_dir,
            roots=(RootSpec("companies", raw_dir, "company_raw"),),
        )
    )
    try:
        service = IncrementalReadService(catalog=catalog)
        ref = _source_ref("doc-day2-resume", SHA_A)
        request = IncrementalReadRequest.from_dict(
            {
                "schema_version": INCREMENTAL_READ_REQUEST_SCHEMA,
                "run_id": "day1-deferred-day2-resume",
                "reading_level": "summary",
                "sources": [ref],
                "limits": None,
            }
        )
        owner = ConfiguredReadingSummaries()
        receipts_dir = catalog_dir / "reading-runs"
        automation_db = tmp_path / "automation.sqlite3"
        receipts = IncrementalRunReceipts(
            service,
            directory=receipts_dir,
            automation_db=automation_db,
            summary_owner=owner,
        )

        # Day 1: deferred due to daily budget cap before admission.
        def defer_runner(**_kwargs: Any) -> dict[str, Any]:
            raise _DailySummaryBudgetExceeded("daily_summary_budget_exceeded")

        day1 = receipts.read(
            request,
            summary_runner=defer_runner,
            new_summary_configured=True,
        )
        assert day1["items"][0]["state"] == STATE_DEFERRED
        assert day1["usage"]["cost_state"] == "settled"

        # Guard 1: resume_existing WITHOUT new_summary_configured stays fail-closed.
        no_cfg = receipts.resume_existing(
            request,
            summary_runner=defer_runner,
            new_summary_configured=False,
        )
        assert no_cfg["resume_status"] == "ledger_unavailable"

        # Guard 2: if a run already exists in automation_db for run_id, stays fail-closed.
        auto = AutomationStore(automation_db)
        job = _seed_summarize_job(auto, "preexisting-day1", ts="2026-12-15T10:00:00Z")
        NarrativeRunStore(automation_db).create_run(
            run_id=request.run_id,
            input_hash=SHA_A,
            job_ids=(job.job_id,),
            model_id="MiniMax-M3.1-Flash",
            prompt_version="prompt-1",
            pricing_version="price-1",
            input_micro_usd_per_million_tokens=300_000,
            output_micro_usd_per_million_tokens=1_200_000,
            max_tokens=100_000,
            max_micro_usd=1_000_000,
            max_output_bytes=1_000_000,
            created_at="2026-12-15T10:00:00Z",
        )
        existing_db_refusal = receipts.resume_existing(
            request,
            summary_runner=defer_runner,
            new_summary_configured=True,
        )
        assert existing_db_refusal["resume_status"] == "ledger_unavailable"
        automation_db.unlink()

        # Guard 3: tampered non-deferred receipt stays fail-closed.
        receipt_file = next(receipts_dir.glob("*.json"))
        original_bytes = receipt_file.read_bytes()
        tampered = json.loads(original_bytes)
        tampered["receipt"]["usage"]["summary_batch"]["status"] = "failed"
        receipt_file.write_text(json.dumps(tampered), encoding="utf-8")
        assert (
            receipts.resume_existing(
                request,
                summary_runner=defer_runner,
                new_summary_configured=True,
            )["resume_status"]
            == "ledger_unavailable"
        )
        # Guard 4: tampered explicit summary_execution=None stays fail-closed.
        tampered_exec = json.loads(original_bytes)
        tampered_exec["summary_execution"] = None
        receipt_file.write_text(json.dumps(tampered_exec), encoding="utf-8")
        assert (
            receipts.resume_existing(
                request,
                summary_runner=defer_runner,
                new_summary_configured=True,
            )["resume_status"]
            == "ledger_unavailable"
        )
        receipt_file.write_bytes(original_bytes)

        # Day 2: resume_existing WITH new_summary_configured=True admits and executes cleanly!
        observed_kwargs: list[dict[str, Any]] = []

        def day2_runner(**kwargs: Any) -> dict[str, Any]:
            observed_kwargs.append(kwargs)
            kwargs["on_admitted"](
                {
                    "request": {"run_id": request.run_id},
                    "work_dir": str(tmp_path / "work"),
                    "native_run": {},
                    "execution_sha256": SHA_A,
                }
            )
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": request.run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": "doc-day2-resume",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-day2",
                            "content_sha256": SHA_B,
                            "byte_size": 300,
                        },
                        "errors": [],
                    }
                ],
                "budget": {"tokens": 250, "estimated_micro_usd": 120},
            }

        resumed = receipts.resume_existing(
            request,
            summary_runner=day2_runner,
            new_summary_configured=True,
        )
        assert resumed["resume_status"] == "resumed"
        assert resumed["items"][0]["state"] == STATE_SUMMARIZED
        assert resumed["items"][0]["result_ref"]["artifact_version_id"] == "art-day2"
        assert len(observed_kwargs) == 1
        assert observed_kwargs[0]["saved_execution"] is None
        assert "resume_existing" not in observed_kwargs[0]
        saved_after = json.loads(receipt_file.read_text(encoding="utf-8"))
        assert "summary_execution" in saved_after
    finally:
        catalog.close()


@pytest.mark.unit
def test_multi_batch_same_base_work_dir_avoids_storage_baseline_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.delenv("MIMO_API_KEY", raising=False)

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 100_000,
                "max_cost_usd": "1.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    shared_base_work_dir = tmp_path / "reading-run-work"
    args = _make_args(
        llm_config=llm_cfg,
        batch_config=batch_cfg,
        work_dir=shared_base_work_dir,
    )

    used_work_dirs: list[tuple[str, Path]] = []

    def baseline_enforcing_run_batch(
        batch: NarrativeBatchRequest, **kwargs: Any
    ) -> dict[str, Any]:
        work_dir: Path = kwargs["work_dir"]
        work_dir.mkdir(parents=True, exist_ok=True)
        baseline = work_dir / "storage-baseline.json"
        if baseline.exists():
            saved = json.loads(baseline.read_text(encoding="utf-8"))
            if saved.get("input_hash") != batch.input_hash:
                raise ValueError("BATCH_WORK_DIRECTORY_CONFLICT")
        else:
            baseline.write_text(
                json.dumps({"input_hash": batch.input_hash}),
                encoding="utf-8",
            )
        used_work_dirs.append((batch.run_id, work_dir))
        if kwargs.get("on_admitted"):
            kwargs["on_admitted"]()
        doc_id = batch.sources[0].document_id
        if "-fb1-" not in batch.run_id:
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "failed",
                "documents": [
                    {
                        "document_id": doc_id,
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_HTTP_INCOMPLETE"],
                    }
                ],
                "budget": {"tokens": 500, "estimated_micro_usd": 1_000},
            }
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "completed",
            "documents": [
                {
                    "document_id": doc_id,
                    "status": "completed",
                    "artifact_ref": {
                        "artifact_version_id": f"art-{batch.run_id}",
                        "content_sha256": SHA_A,
                        "byte_size": 200,
                    },
                    "errors": [],
                }
            ],
            "budget": {"tokens": 400, "estimated_micro_usd": 800},
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", baseline_enforcing_run_batch)
    owner = ConfiguredReadingSummaries()
    admitted_plans: list[dict[str, Any]] = []

    r1 = owner.run(
        args,
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="sr-read-batch1",
        sources=[_source_ref("doc-b1", SHA_A)],
        saved_execution=None,
        on_admitted=admitted_plans.append,
    )
    r2 = owner.run(
        args,
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="sr-read-batch2",
        sources=[_source_ref("doc-b2", SHA_B)],
        saved_execution=None,
        on_admitted=admitted_plans.append,
    )

    assert r1["status"] == "completed"
    assert r2["status"] == "completed"
    assert [rid for rid, _ in used_work_dirs] == [
        "sr-read-batch1",
        "sr-read-batch1-fb1-glm",
        "sr-read-batch2",
        "sr-read-batch2-fb1-glm",
    ]
    # Every run and fallback sub-run got its own deterministic subdir under shared_base_work_dir.
    dirs = [wd for _, wd in used_work_dirs]
    assert len(set(dirs)) == 4
    assert all(wd.parent == shared_base_work_dir.resolve() for wd in dirs)
    assert admitted_plans[0]["work_dir"] == str(dirs[0])
    assert admitted_plans[1]["work_dir"] == str(dirs[2])


@pytest.mark.unit
def test_fallback_exception_advances_to_next_provider_and_preserves_primary_successes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 100_000,
                "max_cost_usd": "1.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work")
    sources = [_source_ref("doc-ok", SHA_A), _source_ref("doc-fail", SHA_B)]

    # Case A: primary succeeds on doc-ok & fails on doc-fail, fb1 raises RuntimeError, fb2 recovers doc-fail.
    def run_fb1_raises_fb2_recovers(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        if batch.run_id == "exc-run-a":
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "partial",
                "documents": [
                    {
                        "document_id": "doc-ok",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-primary-ok",
                            "content_sha256": SHA_A,
                            "byte_size": 150,
                        },
                        "errors": [],
                    },
                    {
                        "document_id": "doc-fail",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_RATE_LIMIT"],
                    },
                ],
                "budget": {"tokens": 2000, "estimated_micro_usd": 500},
            }
        if batch.run_id == "exc-run-a-fb1-glm":
            raise RuntimeError("transient mutex lock in fallback 1")
        if batch.run_id == "exc-run-a-fb2-mimo":
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "completed",
                "documents": [
                    {
                        "document_id": "doc-fail",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-mimo-recovered",
                            "content_sha256": SHA_B,
                            "byte_size": 180,
                        },
                        "errors": [],
                    }
                ],
                "budget": {"tokens": 1500, "estimated_micro_usd": 400},
            }
        raise AssertionError(f"unexpected run_id {batch.run_id}")

    monkeypatch.setattr(scheduled_mod, "run_batch", run_fb1_raises_fb2_recovers)
    owner = ConfiguredReadingSummaries()
    rec_a = owner.run(
        args,
        config_path,
        600,
        tmp_path / "auto-a.sqlite3",
        run_id="exc-run-a",
        sources=sources,
        saved_execution=None,
        on_admitted=lambda _p: None,
    )
    assert rec_a["status"] == "completed"
    docs_a = {d["document_id"]: d for d in rec_a["documents"]}
    assert docs_a["doc-ok"]["artifact_ref"]["artifact_version_id"] == "art-primary-ok"
    assert docs_a["doc-fail"]["artifact_ref"]["artifact_version_id"] == "art-mimo-recovered"

    # Case B: BOTH fb1 and fb2 raise RuntimeError -> doc-ok's artifact_ref is STILL preserved!
    def run_all_fallbacks_raise(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        if batch.run_id == "exc-run-b":
            return {
                "schema_version": "narrative-batch-result/1",
                "run_id": batch.run_id,
                "status": "partial",
                "documents": [
                    {
                        "document_id": "doc-ok",
                        "status": "completed",
                        "artifact_ref": {
                            "artifact_version_id": "art-primary-preserved",
                            "content_sha256": SHA_A,
                            "byte_size": 150,
                        },
                        "errors": [],
                    },
                    {
                        "document_id": "doc-fail",
                        "status": "dead_letter",
                        "artifact_ref": None,
                        "errors": ["MODEL_TIMEOUT"],
                    },
                ],
                "budget": {"tokens": 2000, "estimated_micro_usd": 500},
            }
        raise RuntimeError(f"crash in {batch.run_id}")

    monkeypatch.setattr(scheduled_mod, "run_batch", run_all_fallbacks_raise)
    rec_b = owner.run(
        args,
        config_path,
        600,
        tmp_path / "auto-b.sqlite3",
        run_id="exc-run-b",
        sources=sources,
        saved_execution=None,
        on_admitted=lambda _p: None,
    )
    assert rec_b["status"] == "partial"
    docs_b = {d["document_id"]: d for d in rec_b["documents"]}
    assert docs_b["doc-ok"]["artifact_ref"]["artifact_version_id"] == "art-primary-preserved"
    assert docs_b["doc-fail"]["artifact_ref"] is None
    assert docs_b["doc-fail"]["errors"] == ["MODEL_TIMEOUT"]


@pytest.mark.unit
def test_incompatible_fallback_provider_is_skipped_while_invalid_primary_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-env-claude")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    batch_cfg = tmp_path / "summary-batch.json"
    raw_batch = {
        "pricing": {
            "version": "p/1",
            "input_micro_usd_per_million_tokens": 100_000,
            "output_micro_usd_per_million_tokens": 200_000,
        }
    }
    batch_cfg.write_text(json.dumps(raw_batch), encoding="utf-8")

    # Incompatible fallback (claude) is skipped cleanly; mimo remains.
    fallback_claude = tmp_path / "llm-fb-claude.yaml"
    fallback_claude.write_text(
        yaml.safe_dump(
            {
                "llm": {
                    "provider": "minimax",
                    "fallback": {"provider": "claude", "enabled": True, "usage_scope": "general"},
                    "fallbacks": [
                        {"provider": "claude", "enabled": True, "usage_scope": "general"},
                        {"provider": "mimo", "enabled": True, "usage_scope": "general"},
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    cands = scheduled_mod._resolve_candidate_providers(
        _make_args(llm_config=fallback_claude, batch_config=batch_cfg),
        raw_batch,
    )
    assert [llm.provider for llm, _ in cands] == ["minimax", "mimo"]

    # Incompatible PRIMARY (claude) still raises cleanly before running.
    primary_claude = tmp_path / "llm-primary-claude.yaml"
    primary_claude.write_text(
        yaml.safe_dump(
            {
                "llm": {
                    "provider": "claude",
                    "fallback": {"provider": "mimo", "enabled": True, "usage_scope": "general"},
                    "fallbacks": [
                        {"provider": "mimo", "enabled": True, "usage_scope": "general"},
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="OpenAI-compatible"):
        scheduled_mod._resolve_candidate_providers(
            _make_args(llm_config=primary_claude, batch_config=batch_cfg),
            raw_batch,
        )


@pytest.mark.unit
def test_read_fallback_run_ids_is_case_sensitive(tmp_path: Path) -> None:
    db_path = tmp_path / "case-sensitive.sqlite3"
    auto = AutomationStore(db_path)
    today = datetime.now(timezone.utc).date().isoformat()
    t1 = f"{today}T09:00:00Z"
    t2 = f"{today}T09:30:00Z"
    gen = auto.set_runtime_gate(RuntimeState.ENABLED, updated_at=t1).control_generation
    store = NarrativeRunStore(db_path)

    _seed_reservation(
        auto, store, gen, run_id="RunA", job_name="cs-primary",
        reserved_at=t1, lease_until=t2, input_tokens_bound=10_000,
        settle_usage=ModelUsage(10_000, 0),
    )
    _seed_reservation(
        auto, store, gen, run_id="RunA-fb1-glm", job_name="cs-match",
        reserved_at=t1, lease_until=t2, input_tokens_bound=20_000,
        settle_usage=ModelUsage(20_000, 0),
    )
    _seed_reservation(
        auto, store, gen, run_id="runa-fb1-glm", job_name="cs-lower-mismatch",
        reserved_at=t1, lease_until=t2, input_tokens_bound=50_000,
        settle_usage=ModelUsage(50_000, 0),
    )

    assert store.fallback_run_ids("RunA") == ("RunA-fb1-glm",)
    usage = ConfiguredReadingSummaries().usage(db_path, "RunA")
    assert usage is not None
    assert usage["tokens"] == 30_000
    assert usage["model_attempts"] == 2


@pytest.mark.unit
def test_fallback_decrements_max_tokens_and_stops_when_token_budget_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-env-minimax")
    monkeypatch.setenv("ZAI_API_KEY", "test-env-glm")
    monkeypatch.setenv("MIMO_API_KEY", "test-env-mimo")

    llm_cfg = _write_three_tier_llm_yaml(tmp_path / "llm.yaml")
    batch_cfg = tmp_path / "summary-batch.json"
    batch_cfg.write_text(
        json.dumps(
            {
                "profile": "P2M2",
                "max_seconds": 300,
                "max_tokens": 10_000,
                "max_cost_usd": "2.00",
                "pricing": {
                    "version": "p/1",
                    "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = tmp_path / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("", encoding="utf-8")
    args = _make_args(llm_config=llm_cfg, batch_config=batch_cfg, work_dir=tmp_path / "work")

    seen_token_caps: list[tuple[str, int]] = []

    def fake_run_batch(batch: NarrativeBatchRequest, **_kwargs: Any) -> dict[str, Any]:
        seen_token_caps.append((batch.run_id, batch.max_tokens))
        spent_tokens = 6_000 if batch.run_id == "tok-cap-run" else 4_000
        return {
            "schema_version": "narrative-batch-result/1",
            "run_id": batch.run_id,
            "status": "failed",
            "documents": [
                {
                    "document_id": "doc-1",
                    "status": "dead_letter",
                    "artifact_ref": None,
                    "errors": ["MODEL_HTTP_INCOMPLETE"],
                }
            ],
            "budget": {"tokens": spent_tokens, "estimated_micro_usd": 1_000},
        }

    monkeypatch.setattr(scheduled_mod, "run_batch", fake_run_batch)
    ConfiguredReadingSummaries().run(
        args,
        config_path,
        600,
        tmp_path / "auto.sqlite3",
        run_id="tok-cap-run",
        sources=[_source_ref("doc-1", SHA_A)],
        saved_execution=None,
        on_admitted=lambda _p: None,
    )
    # Primary gets 10_000 and spends 6_000 -> fb1 gets remaining 4_000 and spends 4_000 -> fb2 skipped (0 remaining)!
    assert seen_token_caps == [
        ("tok-cap-run", 10_000),
        ("tok-cap-run-fb1-glm", 4_000),
    ]


@pytest.mark.unit
def test_money_helper_and_batch_request_exports_remain_consistent() -> None:
    assert batch_request_mod._money("2.00") == 2_000_000
    assert scheduled_mod._format_micro_usd(2_000_000) == "2"
    assert scheduled_mod._format_micro_usd(1_500_000) == "1.5"
    assert scheduled_mod._format_micro_usd(1) == "0.000001"
    assert STATE_FAILED == "failed"
    assert "MODEL_HTTP_INCOMPLETE" in scheduled_mod._FALLBACK_ELIGIBLE_ERRORS


@pytest.mark.unit
def test_rate_limited_primary_provider_is_demoted_for_cooldown_window_and_restored_after_expiry(
    tmp_path: Path,
) -> None:
    from datetime import datetime, timedelta, timezone

    from company_wiki.automation.models import (
        Event,
        HandlerError,
        HandlerMetrics,
        HandlerOutcome,
        HandlerResult,
        Job,
        JobStatus,
        RiskClass,
        RuntimeState,
        make_job_key,
    )
    from company_wiki.automation.narrative_accounting_values import ModelUsage
    from company_wiki.automation.narrative_run_store import NarrativeRunStore
    from company_wiki.automation.store import AutomationStore

    t0 = datetime(2026, 12, 18, 20, 0, 0, tzinfo=timezone.utc)
    t0_iso = t0.strftime("%Y-%m-%dT%H:%M:%SZ")
    lease_end = (t0 + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    auto = AutomationStore(tmp_path / "auto.sqlite3")
    auto.put_event(Event("ev-rl", "source.revision_registered", "source_revision", "doc-rl", SHA_A, "{}", "p", t0_iso, t0_iso))
    auto.put_job(
        Job(
            "job-rl",
            make_job_key("source.narrative_summarize", "source_revision", "doc-rl", SHA_A, "p", "1"),
            "source.narrative_summarize",
            "source_revision",
            "doc-rl",
            SHA_A,
            "p",
            "1",
            RiskClass.LOW,
            JobStatus.READY,
            10,
            t0_iso,
            5,
            "ev-rl",
            t0_iso,
            t0_iso,
            None,
            None,
        )
    )
    gen = auto.set_runtime_gate(RuntimeState.ENABLED, updated_at=t0_iso).control_generation
    runs = NarrativeRunStore(auto.db_path)
    runs.create_run(
        run_id="run-rl-1",
        input_hash=SHA_A,
        job_ids=("job-rl",),
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_micro_usd_per_million_tokens=300_000,
        output_micro_usd_per_million_tokens=1_200_000,
        max_tokens=100_000,
        max_micro_usd=1_000_000,
        max_output_bytes=2 * 1024 * 1024,
        created_at=t0_iso,
    )

    # Record 3 consecutive MODEL_RATE_LIMIT reservations for MiniMax-M3.1-Flash.
    for idx in range(1, 4):
        ts = (t0 + timedelta(seconds=idx * 10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        claim = auto.claim_next_ready(
            worker_id="w1",
            attempt_id=f"att-{idx}",
            lease_token=f"lease-{idx}",
            now=ts,
            lease_until=lease_end,
            expected_generation=gen,
            allowed_job_ids=("job-rl",),
        )
        assert claim is not None
        runs.reserve_model_attempt(
            run_id="run-rl-1",
            job_id="job-rl",
            attempt_id=claim.attempt.attempt_id,
            lease_token=claim.attempt.lease_token,
            runtime_generation=gen,
            request_sha256=SHA_A,
            model_id="MiniMax-M3.1-Flash",
            prompt_version="p1",
            pricing_version="pr1",
            input_tokens_bound=100,
            max_output_tokens=100,
            output_bytes_bound=1024,
            now=ts,
        )
        runs.settle_model_usage(
            run_id="run-rl-1",
            attempt_id=claim.attempt.attempt_id,
            usage=ModelUsage(0, 0),
            response_sha256=None,
            error_code="MODEL_RATE_LIMIT",
            settled_at=ts,
        )
        auto.finish_attempt(
            attempt_id=claim.attempt.attempt_id,
            lease_token=claim.attempt.lease_token,
            runtime_generation=gen,
            finished_at=ts,
            result=HandlerResult(
                outcome=HandlerOutcome.RETRYABLE,
                result={},
                artifacts=(),
                effects=(),
                metrics=HandlerMetrics(0, 0.0, 0),
                error=HandlerError("MODEL_RATE_LIMIT", "MODEL_RATE_LIMIT"),
            ),
            retry_not_before=ts,
        )
        auto.promote_ready_jobs(now=ts, allowed_job_ids=("job-rl",))

    cands = [
        (SimpleNamespace(provider="minimax", model="MiniMax-M3.1-Flash"), {"v": 1}),
        (SimpleNamespace(provider="glm", model="glm-5.3-flash"), {"v": 2}),
        (SimpleNamespace(provider="mimo", model="mimo-v2.6-flash"), {"v": 3}),
    ]
    # 5 minutes after the 3 rate limits -> MiniMax demoted behind GLM and MiMo!
    reordered = scheduled_mod._reorder_rate_limited_candidates(
        cands, auto.db_path, now_utc=t0 + timedelta(minutes=5)
    )
    assert [c[0].provider for c in reordered] == ["glm", "mimo", "minimax"]

    # 65 minutes after (> 60 min cooldown) -> MiniMax automatically restored to #1!
    restored = scheduled_mod._reorder_rate_limited_candidates(
        cands, auto.db_path, now_utc=t0 + timedelta(minutes=65)
    )
    assert [c[0].provider for c in restored] == ["minimax", "glm", "mimo"]

    # Also verify a real subsequent success resets the trailing streak immediately!
    ts_ok = (t0 + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    claim_ok = auto.claim_next_ready(
        worker_id="w1",
        attempt_id="att-4",
        lease_token="lease-4",
        now=ts_ok,
        lease_until=lease_end,
        expected_generation=gen,
        allowed_job_ids=("job-rl",),
    )
    assert claim_ok is not None
    runs.reserve_model_attempt(
        run_id="run-rl-1",
        job_id="job-rl",
        attempt_id="att-4",
        lease_token="lease-4",
        runtime_generation=gen,
        request_sha256=SHA_A,
        model_id="MiniMax-M3.1-Flash",
        prompt_version="p1",
        pricing_version="pr1",
        input_tokens_bound=100,
        max_output_tokens=100,
        output_bytes_bound=1024,
        now=ts_ok,
    )
    runs.settle_model_usage(
        run_id="run-rl-1",
        attempt_id="att-4",
        usage=ModelUsage(120, 40),
        response_sha256=SHA_B,
        error_code=None,
        settled_at=ts_ok,
    )
    after_ok = scheduled_mod._reorder_rate_limited_candidates(
        cands, auto.db_path, now_utc=t0 + timedelta(minutes=5)
    )
    assert [c[0].provider for c in after_ok] == ["minimax", "glm", "mimo"]
