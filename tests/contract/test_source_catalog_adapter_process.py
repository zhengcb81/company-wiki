"""Hermetic JSON process bridge contract for external downloader projects."""

from __future__ import annotations

import json
from pathlib import Path
import sys


_FAKE_ADAPTER = r"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument("action", choices=("discover", "fetch"))
parser.add_argument("--staging-dir")
args = parser.parse_args()
payload = json.loads(sys.stdin.read())
scratch_root = Path(os.environ["CWP_ADAPTER_SCRATCH_ROOT"])
(scratch_root / "tmp").mkdir()
scratch_log = os.environ.get("CWP_TEST_SCRATCH_LOG")
if scratch_log:
    Path(scratch_log).write_text(str(scratch_root), encoding="utf-8")
identity = {"name": "fake-json", "version": "1.0.0"}
if args.action == "discover":
    assert payload["security_id"] == "600000"
    response = {
        "schema_version": "1.0",
        "status": "ok",
        "adapter": identity,
        "candidates": [{
            "candidate_id": "fake:2025",
            "provider": "cninfo",
            "provider_document_id": "2025",
            "market": "CN",
            "entity": payload["security_id"],
            "title": "示例公司2025年年度报告",
            "source_url": "https://example.invalid/report.pdf",
            "document_kind": "annual_report",
            "form_type": "annual_report",
            "filing_date": "2026-03-20",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "language": "zh-CN",
            "amended": False,
            "transport_token": "opaque-value"
        }]
    }
else:
    raw = json.loads(payload["adapter_payload_json"])
    assert raw["transport_token"] == "opaque-value"
    path = Path(args.staging_dir) / "report.pdf"
    body = b"%PDF-1.7\njson bridge bytes"
    path.write_bytes(body)
    response = {
        "schema_version": "1.0",
        "status": "ok",
        "adapter": identity,
        "receipt": {
            "candidate_id": payload["candidate_id"],
            "provider": payload["provider"],
            "provider_document_id": payload["provider_document_id"],
            "source_url": payload["source_url"],
            "staged_path": str(path),
            "content_sha256": hashlib.sha256(body).hexdigest(),
            "byte_size": len(body),
            "mime_type": "application/pdf",
            "retrieved_at": "2026-07-18T12:00:00Z",
            "http_status": 200,
            "adapter_name": identity["name"],
            "adapter_version": identity["version"],
            "etag": None,
            "last_modified": None
        }
    }
sys.stdout.write(json.dumps(response, ensure_ascii=False))
"""


def test_json_command_adapter_preserves_opaque_candidate_and_stages(tmp_path: Path):
    from company_wiki.source_catalog import JsonCommandAdapter, SourceRequest

    project = tmp_path / "adapter"
    project.mkdir()
    script = project / "fake_adapter.py"
    script.write_text(_FAKE_ADAPTER, encoding="utf-8")
    adapter = JsonCommandAdapter(
        name="fake-json",
        version="1.0.0",
        command=(sys.executable, str(script)),
        project_root=project,
        timeout_seconds=30,
    )
    request = SourceRequest(
        entity="示例公司",
        security_id="600000",
        market="CN",
        document_kind="annual_report",
        fiscal_year=2025,
        as_of_date="2026-07-18",
        allow_download=True,
    )

    candidates = adapter.discover(request)
    receipt = adapter.fetch(candidates[0], tmp_path / "staging")

    assert len(candidates) == 1
    assert candidates[0].entity == "示例公司"
    raw = json.loads(candidates[0].adapter_payload_json or "{}")
    assert raw["entity"] == "600000"
    assert raw["transport_token"] == "opaque-value"
    assert Path(receipt.staged_path).is_file()
    assert receipt.adapter_name == adapter.name


def test_acquisition_config_builds_market_adapters_and_cli_is_read_only_by_default(
    tmp_path: Path,
):
    from company_wiki.source_catalog import load_acquisition_config
    from company_wiki.source_catalog.catalog_command import _parser

    project = tmp_path / "project"
    project.mkdir()
    for name in ("cn", "hk", "us"):
        (project / name).mkdir()
    config_path = project / "source_acquisition.yaml"
    config_path.write_text(
        """schema_version: \"1.1\"
staging_root: \"${PROJECT_ROOT}/.source_catalog/staging\"
timeout_seconds: 30
adapters:
  cn: {name: cn-adapter, version: 1.0.0, interface: json_command_v1, project_root: \"${PROJECT_ROOT}/cn\", config_root: null, command: [\"${PYTHON_EXECUTABLE}\", \"-m\", \"cn.cli\"]}
  hk: {name: hk-adapter, version: 1.0.0, interface: dayu_cli_v1, project_root: \"${PROJECT_ROOT}/hk\", config_root: \"${PROJECT_ROOT}/hk\", command: [\"${PYTHON_EXECUTABLE}\", \"-m\", \"dayu.cli\"]}
  us: {name: us-adapter, version: 1.0.0, interface: dayu_cli_v1, project_root: \"${PROJECT_ROOT}/us\", config_root: \"${PROJECT_ROOT}/us\", command: [\"${PYTHON_EXECUTABLE}\", \"-m\", \"dayu.cli\"]}
""",
        encoding="utf-8",
    )

    config = load_acquisition_config(config_path, project_root=project)
    registry = config.build_registry()
    args = _parser().parse_args(
        [
            "ensure",
            "--entity",
            "示例公司",
            "--document-kind",
            "annual_report",
            "--as-of-date",
            "2026-07-18",
        ]
    )

    assert registry.cn.name == "cn-adapter"
    assert registry.cn.supports_acquisition_budget is False
    assert registry.hk.name == "hk-adapter"
    assert registry.us.name == "us-adapter"
    assert registry.hk.__class__.__name__ == "DayuCliDownloadAdapter"
    assert registry.us.__class__.__name__ == "DayuCliDownloadAdapter"
    assert config.staging_root == project / ".source_catalog" / "staging"
    assert args.allow_download is False
    assert registry.cn.scratch_parent == config.staging_root


def test_json_command_adapter_uses_owner_scratch_parent_for_child_runtime(tmp_path: Path, monkeypatch):
    from company_wiki.source_catalog import JsonCommandAdapter, SourceRequest

    project = tmp_path / "adapter"
    project.mkdir()
    script = project / "fake_adapter.py"
    script.write_text(_FAKE_ADAPTER, encoding="utf-8")
    scratch_parent = tmp_path / "cwp-owned-staging"
    scratch_log = tmp_path / "scratch-path.txt"
    monkeypatch.setenv("CWP_TEST_SCRATCH_LOG", str(scratch_log))
    adapter = JsonCommandAdapter(
        name="fake-json",
        version="1.0.0",
        command=(sys.executable, str(script)),
        project_root=project,
        timeout_seconds=30,
        scratch_parent=scratch_parent,
    )
    request = SourceRequest(
        entity="示例公司", security_id="600000", market="CN",
        document_kind="annual_report", fiscal_year=2025,
        as_of_date="2026-07-18", allow_download=True,
    )

    assert len(adapter.discover(request)) == 1

    child_scratch = Path(scratch_log.read_text(encoding="utf-8"))
    assert child_scratch.parent == scratch_parent
    assert list(scratch_parent.iterdir()) == []


def test_ensure_cli_requires_complete_budget_for_provider_access(monkeypatch):
    from types import SimpleNamespace

    from company_wiki.source_catalog import download_budget

    # Cross a binary exponent boundary so ordinary deadline addition rounds up.
    clock = SimpleNamespace(monotonic=lambda: 500.2)
    monkeypatch.setattr(download_budget, "time", clock)
    from company_wiki.source_catalog.catalog_command import (
        _acquisition_budget_from_args,
        _parser,
    )

    args = _parser().parse_args(
        [
            "ensure",
            "--entity",
            "示例公司",
            "--document-kind",
            "annual_report",
            "--as-of-date",
            "2026-07-18",
            "--allow-download",
            "--max-download-bytes",
            "1048576",
            "--max-download-seconds",
            "25",
            "--max-download-cost-usd",
            "0.00",
        ]
    )
    budget = _acquisition_budget_from_args(args, required=True)

    assert budget.max_response_bytes == 1_048_576
    assert budget.max_cost_usd == 0
    assert 0 < budget.remaining_seconds <= 25
    clock.monotonic = lambda: 525.2
    assert budget.remaining_seconds == 0


def test_ensure_cli_rejects_partial_or_missing_download_budgets():
    import pytest

    from company_wiki.source_catalog.catalog_command import (
        _acquisition_budget_from_args,
        _parser,
    )

    base = [
        "ensure",
        "--entity",
        "示例公司",
        "--document-kind",
        "annual_report",
        "--as-of-date",
        "2026-07-18",
    ]
    partial = _parser().parse_args(
        [*base, "--max-download-bytes", "1024"]
    )
    with pytest.raises(ValueError, match="supplied together"):
        _acquisition_budget_from_args(partial, required=False)

    missing = _parser().parse_args(base)
    with pytest.raises(ValueError, match="requires --max-download-bytes"):
        _acquisition_budget_from_args(missing, required=True)


def test_close_gap_cli_accepts_download_budget_flags():
    from company_wiki.source_catalog.catalog_command import _parser

    args = _parser().parse_args(
        [
            "close-gap",
            "--entity",
            "示例公司",
            "--binding-file",
            "binding.json",
            "--document-kind",
            "annual_report",
            "--as-of-date",
            "2026-07-18",
            "--max-download-bytes",
            "1024",
            "--max-download-seconds",
            "15",
            "--max-download-cost-usd",
            "0.00",
        ]
    )

    assert args.max_download_bytes == 1024
    assert args.max_download_seconds == 15
    assert args.max_download_cost_usd == "0.00"


# ---------------------------------------------------------------------------
# CW-2.27D / Phase 3 — AdapterProcessError typed error_code/retryable parsing
# Standardised 1.0 error-JSON shape emitted by adapter CLIs:
#   {"schema_version": "1.0", "status": "failed",
#    "adapter": {"name": ..., "version": ...},
#    "error": {"code": ..., "type": ..., "message": ..., "retryable": bool}}
# Legacy / unknown stderr must degrade safely to ``adapter_process_failed``.
# ---------------------------------------------------------------------------

_FAILED_ADAPTER_PREFIX = r"""
import json, sys
def _emit_error(code, retryable):
    payload = {
        "schema_version": "1.0",
        "status": "failed",
        "adapter": {"name": "stockinfo-cninfo", "version": "1.1.0"},
        "error": {
            "code": code,
            "type": "AdapterError",
            "message": "boom",
            "retryable": retryable,
        },
    }
    sys.stderr.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.exit(1)
_payload = json.loads(sys.stdin.read())
"""


_TYPED_ERROR_ADAPTER = (
    _FAILED_ADAPTER_PREFIX
    + r"""
_emit_error("upstream_unavailable", True)
"""
)


_NONJSON_ERROR_ADAPTER = r"""
import sys, json
sys.stderr.write("Traceback (most recent call last):\n  File ...\nRuntimeError: legacy error\n")
sys.exit(1)
"""


def _write_adapter(project: Path, name: str, source: str) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    script = project / name
    script.write_text(source, encoding="utf-8")
    return script


def test_adapter_process_error_exposes_typed_error_code_and_retryable(tmp_path: Path):
    from company_wiki.source_catalog import JsonCommandAdapter, SourceRequest

    project = tmp_path / "adapter"
    script = _write_adapter(project, "typed_error.py", _TYPED_ERROR_ADAPTER)
    adapter = JsonCommandAdapter(
        name="stockinfo-cninfo",
        version="1.1.0",
        command=(sys.executable, str(script)),
        project_root=project,
        timeout_seconds=30,
    )
    request = SourceRequest(
        entity="示例公司",
        security_id="002594",
        market="CN",
        document_kind="annual_report",
        fiscal_year=2024,
        as_of_date="2026-07-25",
        allow_download=True,
    )
    try:
        adapter.discover(request)
    except Exception as exc:
        captured = exc
    else:
        raise AssertionError("adapter.discover should have raised AdapterProcessError")

    from company_wiki.source_catalog.adapter_process import AdapterProcessError

    assert isinstance(captured, AdapterProcessError)
    assert captured.error_code == "upstream_unavailable"
    assert captured.retryable is True
    assert captured.adapter_version == "1.1.0"


def test_adapter_process_error_degrades_safely_for_legacy_nonjson_stderr(
    tmp_path: Path,
):
    from company_wiki.source_catalog import JsonCommandAdapter, SourceRequest
    from company_wiki.source_catalog.adapter_process import AdapterProcessError

    project = tmp_path / "adapter"
    script = _write_adapter(project, "legacy_error.py", _NONJSON_ERROR_ADAPTER)
    adapter = JsonCommandAdapter(
        name="stockinfo-cninfo",
        version="1.1.0",
        command=(sys.executable, str(script)),
        project_root=project,
        timeout_seconds=30,
    )
    request = SourceRequest(
        entity="示例公司",
        security_id="002594",
        market="CN",
        document_kind="annual_report",
        fiscal_year=2024,
        as_of_date="2026-07-25",
        allow_download=True,
    )

    try:
        adapter.discover(request)
    except AdapterProcessError as exc:
        assert exc.error_code == "adapter_process_failed"
        assert exc.retryable is None
        assert exc.adapter_version is None
    else:
        raise AssertionError("expected AdapterProcessError on legacy stderr")
