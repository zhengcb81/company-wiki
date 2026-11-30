"""SR-CWP: the public discover-incremental / read-incremental CLI entries.

Discovery runs a real child-process adapter through the production
``json_command_v1`` wire; reading composes the configured batch entry with a
loopback model for the summary tier.  No production configuration, no paid
API.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from support.narrative_batch_fixtures import KEY, loopback_model_server as loopback_model_server
from support.sr_cwp_fixtures import sr_cwp_readable_catalog as sr_cwp_readable_catalog

from company_wiki.source_catalog.security_identity import SecurityMasterStore, SecurityRecord


REPO = Path(__file__).resolve().parents[2]
ADAPTER_CLI = REPO / "tests" / "support" / "sr_cwp_adapter_cli.py"


def _invoke(command, state, request, extra_args=(), *, package_only=False):
    entrypoint = ["-m", "company_wiki.source_catalog.cli"]
    if package_only:
        entrypoint = ["-c", """
import sys
sys.modules.update(config=None, common=None)
sys.modules["company_wiki.source_catalog.incremental_cli"] = None
initial_path = sys.path.copy()
from company_wiki.source_catalog.cli import main
status = main()
assert sys.path == initial_path, "package CLI changed its import path"
raise SystemExit(status)
"""]
    return subprocess.run(
        [sys.executable, "-B", *entrypoint, command,
         "--config", str(state.config_path),
         "--acquisition-config", str(state.root / "config" / "acquisition.json"),
         *extra_args],
        input=json.dumps(request, ensure_ascii=False),
        capture_output=True, text=True, encoding="utf-8", timeout=180,
        env=dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONUTF8="1"),
        cwd=str(state.root),
    )


def _write_acquisition_config(root: Path) -> Path:
    """A fixture acquisition config driving the local child-process adapter."""
    command = [sys.executable, "-B", str(ADAPTER_CLI),
               "--name", "fixture-provider", "--version", "1.0.0"]
    config = {
        "schema_version": "1.1",
        "staging_root": str(root / "staging"),
        "timeout_seconds": 60,
        "adapters": {
            "cn": {"name": "fixture-provider", "version": "1.0.0",
                   "interface": "json_command_v1", "project_root": str(root),
                   "config_root": None, "command": command,
                   "supports_acquisition_budget": True},
            "hk": {"name": "fixture-provider", "version": "1.0.0",
                   "interface": "dayu_sdk_bounded_v1", "project_root": str(root),
                   "config_root": None, "command": command,
                   "supports_acquisition_budget": True},
            "us": {"name": "fixture-provider", "version": "1.0.0",
                   "interface": "dayu_sdk_bounded_v1", "project_root": str(root),
                   "config_root": None, "command": command,
                   "supports_acquisition_budget": True},
        },
    }
    path = root / "config" / "acquisition.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def test_discovery_via_the_public_cli_returns_the_wire_receipt(sr_cwp_readable_catalog):
    """FF's request passes the real CWP and provider subprocess boundaries."""
    state = sr_cwp_readable_catalog
    _write_acquisition_config(state.root)
    url = "https://provider.invalid/fixture-securities"
    SecurityMasterStore(state.catalog.config.catalog_dir / "security_master").write_market(
        "CN", [SecurityRecord(
            canonical_name="Acme", market="CN", exchange="SSE", ticker="600001",
            security_id="600001", aliases=(), active=True, source_name="fixture",
            source_url=url, source_record_id="600001", identifiers={},
        )], retrieved_at="2026-05-30T00:00:00Z", sources=(url,),
    )
    request = {
        "schema_version": "cwp-incremental-discovery-request/1",
        "request_id": "cli-discovery-1",
        "identity": {"entity_id": "issuer-acme", "listing_id": "listing-acme-cn",
                     "market": "CN", "ticker": "600001", "exchange": "SSE"},
        "source_market": "CN",
        "document_kinds": ["annual_report"],
        "since_date": "2026-04-01", "as_of_date": "2026-05-31",
        "cursor": None,
        "limits": {"max_bytes": 8 * 1024 * 1024, "timeout_seconds": 45,
                   "max_cost_usd": "0.00", "max_requests": 6},
    }
    process = _invoke("discover-incremental", state, request, ("--request-stdin",))
    assert process.returncode == 0, process.stderr
    receipt = json.loads(process.stdout)
    assert receipt["schema_version"] == "cwp-incremental-discovery/1"
    assert receipt["scope"]["identity"] == request["identity"]
    assert receipt["coverage"] == "complete"
    assert receipt["next_cursor"] is None
    ids = [c["provider_document_id"] for c in receipt["candidates"]]
    assert ids == ["annual-report.pdf", "annual-report-revised.pdf"]
    # The registered original carries its exact reuse ref; the revised
    # accession stays missing locally.
    registered, revised = receipt["candidates"]
    assert registered["source_ref"]["content_sha256"] == (
        state.refs["annual-report.pdf"].content_sha256
    )
    assert registered["revision_id"] == registered["source_ref"]["content_sha256"]
    assert revised["source_ref"] is None and "revision_id" not in revised
    assert "https://provider.invalid" not in json.dumps(receipt)
    assert "usage" in receipt and "candidates" in receipt["usage"]


def test_read_level_local_via_the_public_entry_is_zero_model(sr_cwp_readable_catalog):
    """The composed read entry returns the same receipt as the service."""
    state = sr_cwp_readable_catalog
    ref = state.refs["call-transcript.txt"]
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "cli-read-1", "reading_level": "local",
        "sources": [ref.to_dict()], "limits": None,
    }
    process = _invoke("read-incremental", state, request)
    assert process.returncode == 0, process.stderr
    receipt = json.loads(process.stdout)
    assert receipt["schema_version"] == "cwp-incremental-read/1"
    assert receipt["run_id"] == "cli-read-1"
    item, = receipt["items"]
    assert item["state"] == "read"
    assert receipt["usage"]["model_requests"] == 0
    assert item["result_ref"]["source_ref"]["content_sha256"] == ref.content_sha256


def test_read_entry_second_call_reuses_and_reports_it(sr_cwp_readable_catalog):
    """Re-running the same request reuses the persisted product."""
    state = sr_cwp_readable_catalog
    ref = state.refs["call-transcript.txt"]
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "cli-read-2", "reading_level": "local",
        "sources": [ref.to_dict()], "limits": None,
    }
    first = _invoke("read-incremental", state, request)
    assert first.returncode == 0, first.stderr
    first_item, = json.loads(first.stdout)["items"]
    assert first_item["reused"] is False

    second = _invoke("read-incremental", state, request)
    assert second.returncode == 0, second.stderr
    second_item, = json.loads(second.stdout)["items"]
    assert second_item["reused"] is True
    assert second_item["result_ref"] == first_item["result_ref"]


def test_scheduler_reads_back_the_frozen_run_and_product(sr_cwp_readable_catalog):
    state = sr_cwp_readable_catalog
    ref = state.refs["call-transcript.txt"]
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "scheduled-local-1", "reading_level": "local",
        "sources": [ref.to_dict()], "limits": {"timeout_seconds": 45},
    }
    first = _invoke("read-incremental", state, request, ["--request-stdin"])
    assert first.returncode == 0, first.stderr
    item, = json.loads(first.stdout)["items"]
    status = _invoke("read-incremental-status", state, {
        "schema_version": "cwp-incremental-read-status-request/1",
        "run_id": request["run_id"],
    })
    assert status.returncode == 0, status.stderr
    recovered = json.loads(status.stdout)
    assert recovered["run_id"] == request["run_id"]
    assert recovered["usage"]["model_requests"] == 0
    assert recovered["items"][0]["result_ref"] == item["result_ref"]
    legacy = subprocess.run(
        [sys.executable, "-B", "-m", "company_wiki.source_catalog.incremental_cli",
         "--config", str(state.config_path)],
        input=json.dumps({"schema_version": "cwp-incremental-read-status-request/1",
                          "run_id": request["run_id"]}),
        capture_output=True, text=True, encoding="utf-8", timeout=20,
        env=dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONUTF8="1"),
        cwd=state.root,
    )
    assert legacy.returncode == 0, legacy.stderr
    assert json.loads(legacy.stdout) == recovered
    result = _invoke("read-incremental-result", state, {
        "schema_version": "cwp-incremental-read-result-request/1",
        "result_ref": item["result_ref"],
    })
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["evidence_spans"]
    request["sources"] = [state.refs["annual-report.pdf"].to_dict()]
    assert _invoke("read-incremental", state, request).returncode != 0


def _persisted_local_product(state):
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "readonly-product-source", "reading_level": "local",
        "sources": [state.refs["call-transcript.txt"].to_dict()],
        "limits": {"timeout_seconds": 45},
    }
    completed = _invoke("read-incremental", state, request, ["--request-stdin"])
    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(completed.stdout)
    item, = receipt["items"]
    assert receipt["usage"]["model_requests"] == 0
    return {"schema_version": "cwp-incremental-read-result-request/1", "result_ref": item["result_ref"]}


def test_result_only_cli_does_not_initialize_the_missing_catalog(sr_cwp_readable_catalog):
    from types import SimpleNamespace

    state = sr_cwp_readable_catalog
    request = _persisted_local_product(state)
    missing_catalog = state.root / "absent-catalog"
    different_config = state.config_path.with_name("missing-result-catalog.json")
    payload = json.loads(state.config_path.read_text(encoding="utf-8"))
    payload["catalog_dir"] = missing_catalog.name
    different_config.write_text(json.dumps(payload), encoding="utf-8")
    absent = SimpleNamespace(root=state.root, config_path=different_config)
    assert not missing_catalog.exists()

    result = _invoke("read-incremental-result", absent, request, ["--request-stdin"])

    assert result.returncode == 2, (result.stdout, result.stderr)
    assert json.loads(result.stderr)["error_type"] == "NarrativeArtifactNotVisibleError"
    assert json.loads(result.stderr)["error"] == "the exact read result is not visible"
    assert json.loads(result.stdout)["error"]["code"] == "incremental_request_failed"
    assert not missing_catalog.exists()


def test_result_only_cli_reads_the_existing_older_catalog_without_migrating_it(sr_cwp_readable_catalog):
    from contextlib import closing
    import sqlite3

    state = sr_cwp_readable_catalog
    request = _persisted_local_product(state)
    ref = request["result_ref"]
    database = state.catalog.config.database_path
    with closing(sqlite3.connect(database)) as writer, writer:
        writer.execute("UPDATE catalog_meta SET value='1.4.0' WHERE key='schema_version'")
    original = state.root / "companies/Acme/raw/call-transcript.txt"
    original_bytes = original.read_bytes()
    database_bytes = database.read_bytes()
    journal_bytes = {
        path: path.read_bytes() for path in database.parent.glob(database.name + "-wal")
    }

    result = _invoke("read-incremental-result", state, request, ["--request-stdin"])

    assert result.returncode == 0, (result.stdout, result.stderr)
    readback = json.loads(result.stdout)
    assert readback["schema_version"] == "cwp-read-result/1"
    assert readback["result_ref"] == ref
    assert readback["model_requests"] == 0
    assert readback["evidence_spans"]
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
        assert reader.execute("SELECT value FROM catalog_meta WHERE key='schema_version'").fetchone()[0] == "1.4.0"
    assert original.read_bytes() == original_bytes
    assert database.read_bytes() == database_bytes
    assert {path: path.read_bytes() for path in database.parent.glob(database.name + "-wal")} == journal_bytes



def test_result_only_cli_keeps_the_unknown_catalog_version_refusal(sr_cwp_readable_catalog):
    from contextlib import closing
    import sqlite3

    state = sr_cwp_readable_catalog
    source = state.refs["call-transcript.txt"].to_dict()
    request = {
        "schema_version": "cwp-incremental-read-result-request/1",
        "result_ref": {
            "schema_version": "cwp-read-result-ref/1",
            "artifact_version_id": "absent-version", "artifact_sha256": "a" * 64,
            "byte_size": 1, "artifact_role": "narrative_read_result", "source_ref": source,
        },
    }
    database = state.catalog.config.database_path
    with closing(sqlite3.connect(database)) as writer, writer:
        writer.execute("UPDATE catalog_meta SET value='9.0.0' WHERE key='schema_version'")
    before = database.read_bytes()

    result = _invoke("read-incremental-result", state, request, ["--request-stdin"])

    assert result.returncode == 2, (result.stdout, result.stderr)
    failure = json.loads(result.stderr)
    assert failure["error_type"] == "ValueError"
    assert failure["error"] == "unsupported source catalog schema version: '9.0.0'"
    assert json.loads(result.stdout)["error"]["code"] == "incremental_request_failed"
    assert database.read_bytes() == before



def test_summary_level_generates_through_the_configured_batch_and_reuses(
    sr_cwp_readable_catalog, loopback_model_server, monkeypatch,
):
    """The canonical CLI runs summary and recovery without legacy entry points."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    state = sr_cwp_readable_catalog
    ref = state.refs["call-transcript.txt"]
    automation_db = state.root / "automation.db"
    work_dir = state.root / "reading-run-work"
    llm_config = state.root / "llm.yaml"
    endpoint = loopback_model_server.endpoint.removesuffix("/chat/completions")
    llm_config.write_text(
        "llm:\n  provider: deepseek\n  model: stub-model\n"
        f"  base_url: {endpoint}\n  max_tokens: 8192\n  temperature: 0.7\n",
        encoding="utf-8",
    )
    batch_config = state.root / "summary-batch.json"
    batch_config.write_text(json.dumps({
        "profile": "P2", "max_seconds": 120, "max_tokens": 200000,
        "max_cost_usd": "2",
        "pricing": {"version": "fixture-price/1",
                    "input_micro_usd_per_million_tokens": 1000000,
                    "output_micro_usd_per_million_tokens": 2000000},
    }), encoding="utf-8")
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "cli-summary-1", "reading_level": "summary",
        "sources": [ref.to_dict()], "limits": None,
    }
    first = _invoke(
        "read-incremental", state, request,
        package_only=True,
        extra_args=["--llm-config", str(llm_config),
                    "--allow-local-model-http",
                    "--summary-batch-config", str(batch_config),
                    "--automation-db", str(automation_db),
                    "--work-dir", str(work_dir)],
    )
    assert first.returncode == 0, first.stderr
    first_receipt = json.loads(first.stdout)
    first_item, = first_receipt["items"]
    assert first_item["state"] == "summarized"
    assert first_item["result_ref"]["artifact_role"] == "narrative_bundle"
    assert first_item["reused"] is False
    assert len(loopback_model_server.requests) == 1
    assert first_receipt["usage"]["model_requests"] == 1
    assert first_receipt["usage"]["tokens"] > 0

    second = _invoke(
        "read-incremental", state, request,
        package_only=True,
        extra_args=["--llm-config", str(llm_config),
                    "--allow-local-model-http",
                    "--summary-batch-config", str(batch_config),
                    "--automation-db", str(automation_db),
                    "--work-dir", str(work_dir)],
    )
    assert second.returncode == 0, second.stderr
    second_item, = json.loads(second.stdout)["items"]
    assert second_item["state"] == "summarized"
    assert second_item["reused"] is True
    assert second_item["result_ref"] == first_item["result_ref"]
    # The second read is bundle-first: no additional model request.
    assert len(loopback_model_server.requests) == 1
    status = _invoke("read-incremental-status", state, {
        "schema_version": "cwp-incremental-read-status-request/1",
        "run_id": request["run_id"],
    })
    assert status.returncode == 0, status.stderr
    recovered = json.loads(status.stdout)
    assert recovered["items"][0]["result_ref"] == first_item["result_ref"]
    assert recovered["usage"]["model_requests"] == 1
    assert recovered["usage"]["tokens"] == first_receipt["usage"]["tokens"]
    # Cached work needs no model configuration. Losing the original accounting
    # database must keep the recorded usage and mark reconciliation unknown.
    batch_config.unlink()
    llm_config.unlink()
    automation_db.rename(automation_db.with_suffix(".unavailable"))
    third = _invoke("read-incremental", state, request,
                    extra_args=["--automation-db", str(automation_db)])
    assert third.returncode == 0, third.stderr
    cached = json.loads(third.stdout)
    assert cached["items"][0]["result_ref"] == first_item["result_ref"]
    assert cached["usage"]["cost_state"] == "unknown"
    assert cached["usage"]["tokens"] == first_receipt["usage"]["tokens"]
    assert len(loopback_model_server.requests) == 1
    assert KEY not in first.stdout + first.stderr + second.stdout + second.stderr


def test_cli_rejects_an_unknown_request_schema(sr_cwp_readable_catalog):
    """The public entry refuses anything that is not its wire contract."""
    state = sr_cwp_readable_catalog
    acquisition = _write_acquisition_config(state.root)
    process = _invoke("discover-incremental", state, {"schema_version": "unknown/1"})
    assert process.returncode == 2
    assert "cwp-incremental-error/1" in process.stderr
    assert process.stdout.strip() == ""
    assert acquisition.exists()

def _recovery_request(request):
    return {"schema_version": "cwp-incremental-read-resume-request/1", "request": request}


def test_resume_existing_missing_run_leaves_no_receipt_or_automation(sr_cwp_readable_catalog):
    state = sr_cwp_readable_catalog
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "unseen-summary",
        "reading_level": "summary",
        "sources": [state.refs["call-transcript.txt"].to_dict()],
        "limits": None,
    }
    receipt_directory = state.catalog.config.catalog_dir / "reading-runs"
    ledger = state.root / "unseen-automation.sqlite"
    work = state.root / "unseen-work"
    result = _invoke(
        "read-incremental", state, _recovery_request(request),
        extra_args=["--request-stdin", "--automation-db", str(ledger), "--work-dir", str(work)],
    )
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert response["schema_version"] == "cwp-incremental-read/1"
    assert response["resume_status"] == "not_found"
    assert response["run_id"] == request["run_id"]
    assert response["items"] == []
    assert response["usage"]["model_requests"] == 0
    assert not receipt_directory.exists()
    assert not ledger.exists()
    assert not work.exists()

    # An old hand-copied receipt with no native lock must not acquire a new lock.
    import hashlib

    receipt_directory.mkdir()
    stem = hashlib.sha256(request["run_id"].encode("utf-8")).hexdigest()
    receipt = receipt_directory / (stem + ".json")
    receipt.write_text(json.dumps({"request": request}), encoding="utf-8")
    before = receipt.read_bytes()
    no_lock = _invoke(
        "read-incremental", state, _recovery_request(request),
        extra_args=["--request-stdin", "--automation-db", str(ledger)],
    )
    assert no_lock.returncode == 0, no_lock.stderr
    assert json.loads(no_lock.stdout)["resume_status"] == "not_found"
    assert list(receipt_directory.iterdir()) == [receipt]
    assert receipt.read_bytes() == before
    assert not ledger.exists()


def test_resume_existing_keeps_original_paid_run_and_rejects_a_replaced_ledger(
    sr_cwp_readable_catalog, loopback_model_server, monkeypatch,
):
    from shutil import copy2

    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    state = sr_cwp_readable_catalog
    ledger = state.root / "original-automation.sqlite"
    work = state.root / "original-work"
    config = state.root / "llm.yaml"
    endpoint = loopback_model_server.endpoint.removesuffix("/chat/completions")
    config.write_text(
        "llm:\n  provider: deepseek\n  model: stub-model\n"
        f"  base_url: {endpoint}\n  max_tokens: 8192\n  temperature: 0.7\n",
        encoding="utf-8",
    )
    batch = state.root / "batch.json"
    batch.write_text(json.dumps({
        "profile": "P2", "max_seconds": 120, "max_tokens": 200000,
        "max_cost_usd": "2",
        "pricing": {"version": "fixture-price/1",
                    "input_micro_usd_per_million_tokens": 1000000,
                    "output_micro_usd_per_million_tokens": 2000000},
    }), encoding="utf-8")
    request = {
        "schema_version": "cwp-incremental-read-request/1",
        "run_id": "recover-original-after-lost-reply",
        "reading_level": "summary",
        "sources": [state.refs["call-transcript.txt"].to_dict()],
        "limits": None,
    }
    configured = [
        "--request-stdin", "--llm-config", str(config), "--allow-local-model-http",
        "--summary-batch-config", str(batch),
        "--automation-db", str(ledger), "--work-dir", str(work),
    ]
    first = _invoke("read-incremental", state, request, configured)
    assert first.returncode == 0, first.stderr
    paid = json.loads(first.stdout)
    assert paid["items"][0]["state"] == "summarized"
    assert paid["usage"]["model_requests"] == 1
    assert len(loopback_model_server.requests) == 1

    # Simulate losing the first reply. The caller has only the request that was persisted.
    config.unlink()
    batch.unlink()
    arguments = ["--request-stdin", "--automation-db", str(ledger)]
    response = _invoke("read-incremental", state, _recovery_request(request), arguments)
    assert response.returncode == 0, response.stderr
    recovered = json.loads(response.stdout)
    assert recovered["resume_status"] == "resumed"
    assert recovered["items"][0]["result_ref"] == paid["items"][0]["result_ref"]
    assert recovered["usage"]["model_requests"] == 1
    assert recovered["usage"]["tokens"] == paid["usage"]["tokens"]

    receipt_directory = state.catalog.config.catalog_dir / "reading-runs"
    original_receipt, = receipt_directory.glob("*.json")
    receipt_bytes = original_receipt.read_bytes()
    changed = {**request, "sources": [state.refs["annual-report.pdf"].to_dict()]}
    mismatch = _invoke("read-incremental", state, _recovery_request(changed), arguments)
    assert mismatch.returncode == 0, mismatch.stderr
    assert json.loads(mismatch.stdout)["resume_status"] == "scope_mismatch"

    relocated = _invoke(
        "read-incremental", state, _recovery_request(request),
        ["--request-stdin", "--automation-db", str(state.root / "wrong-automation.sqlite")],
    )
    assert relocated.returncode == 0, relocated.stderr
    assert json.loads(relocated.stdout)["resume_status"] == "scope_mismatch"
    assert not (state.root / "wrong-automation.sqlite").exists()

    wrong_work_dir = state.root / "wrong-work-dir"
    changed_execution = json.loads(receipt_bytes)
    changed_execution["summary_execution"]["work_dir"] = str(wrong_work_dir)
    original_receipt.write_text(json.dumps(changed_execution), encoding="utf-8")
    tampered_bytes = original_receipt.read_bytes()
    tampered = _invoke("read-incremental", state, _recovery_request(request), arguments)
    assert tampered.returncode == 0, tampered.stderr
    assert json.loads(tampered.stdout)["resume_status"] == "ledger_unavailable"
    assert not wrong_work_dir.exists()
    assert original_receipt.read_bytes() == tampered_bytes
    original_receipt.write_bytes(receipt_bytes)

    # A copy has exactly the same logical rows and run ID, but is not the
    # ledger originally admitted at this path.
    archived_ledger = ledger.with_suffix(".original")
    ledger.rename(archived_ledger)
    copy2(archived_ledger, ledger)
    replacement_bytes = ledger.read_bytes()
    replaced = _invoke("read-incremental", state, _recovery_request(request), arguments)
    assert replaced.returncode == 0, replaced.stderr
    assert json.loads(replaced.stdout)["resume_status"] == "ledger_unavailable"
    assert ledger.read_bytes() == replacement_bytes
    assert original_receipt.read_bytes() == receipt_bytes
    assert len(loopback_model_server.requests) == 1
