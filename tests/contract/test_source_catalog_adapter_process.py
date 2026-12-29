"""Hermetic JSON process bridge contract for external downloader projects."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest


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
  hk: {name: hk-adapter, version: 1.0.0, interface: dayu_sdk_bounded_v1, supports_acquisition_budget: true, project_root: \"${PROJECT_ROOT}/hk\", config_root: null, command: [\"${PYTHON_EXECUTABLE}\", \"-m\", \"dayu.cli\"]}
  us: {name: us-adapter, version: 1.0.0, interface: dayu_sdk_bounded_v1, supports_acquisition_budget: true, project_root: \"${PROJECT_ROOT}/us\", config_root: null, command: [\"${PYTHON_EXECUTABLE}\", \"-m\", \"dayu.cli\"]}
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
    assert registry.hk.supports_acquisition_budget is True
    assert registry.us.supports_acquisition_budget is True
    assert registry.hk.__class__.__name__ == "JsonCommandAdapter"
    assert registry.us.__class__.__name__ == "JsonCommandAdapter"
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


def test_explicit_acquisition_deadline_never_exceeds_the_requested_interval(monkeypatch):
    from types import SimpleNamespace

    from company_wiki.source_catalog import download_budget

    # Cross a binary exponent boundary so ordinary deadline addition rounds up.
    clock = SimpleNamespace(monotonic=lambda: 500.2)
    monkeypatch.setattr(download_budget, "time", clock)
    requested = download_budget.AcquisitionLimits(1_048_576, 25, "0.00")
    budget = download_budget.AcquisitionLimits().start_budget(requested, default_seconds=60)

    assert budget.max_response_bytes == 1_048_576
    assert budget.max_cost_usd == 0
    assert 0 < budget.remaining_seconds <= 25
    clock.monotonic = lambda: 525.2
    assert budget.remaining_seconds == 0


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


def _sample_cn_request():
    from company_wiki.source_catalog import SourceRequest

    return SourceRequest(
        entity="示例公司",
        security_id="600000",
        market="CN",
        document_kind="annual_report",
        fiscal_year=2025,
        as_of_date="2026-07-18",
        allow_download=True,
    )


def _sample_cn_candidate_payload() -> dict[str, object]:
    return {
        "candidate_id": "fake:2025",
        "provider": "cninfo",
        "provider_document_id": "2025",
        "market": "CN",
        "entity": "600000",
        "title": "示例公司2025年年度报告",
        "source_url": "https://example.invalid/report.pdf",
        "document_kind": "annual_report",
        "form_type": "annual_report",
        "filing_date": "2026-03-20",
        "fiscal_year": 2025,
        "fiscal_period": "FY",
        "language": "zh-CN",
        "amended": False,
    }


def _stub_adapter(tmp_path: Path):
    from company_wiki.source_catalog import JsonCommandAdapter

    return JsonCommandAdapter(
        name="stockinfo-cninfo",
        version="1.1.0",
        command=(sys.executable, "-c", "pass"),
        project_root=tmp_path,
        timeout_seconds=30,
    )


def test_adapter_page_normalizes_structured_coverage_dict_complete(tmp_path: Path):
    adapter = _stub_adapter(tmp_path)
    response = {
        "candidates": [_sample_cn_candidate_payload()],
        "coverage": {
            "state": "ready",
            "complete": True,
            "coverage_partial": False,
            "coverage_reason": None,
        },
        "covered_from": "2026-01-01",
        "covered_to": "2026-07-18",
    }

    page = adapter._page(response, _sample_cn_request())

    assert page.coverage == "complete"
    assert page.reason_codes == ()
    assert len(page.candidates) == 1


def test_adapter_page_normalizes_structured_coverage_dict_partial_and_preserves_caller_reasons(
    tmp_path: Path,
):
    adapter = _stub_adapter(tmp_path)
    caller_reasons = ["provider_window_trimmed"]
    response = {
        "candidates": [],
        "coverage": {
            "state": "partial",
            "complete": False,
            "coverage_partial": True,
            "coverage_reason": "budget_exhausted",
        },
        "reason_codes": caller_reasons,
    }

    page = adapter._page(response, _sample_cn_request())

    assert page.coverage == "partial"
    assert page.reason_codes == ("provider_window_trimmed", "budget_exhausted")
    assert caller_reasons == ["provider_window_trimmed"]

    dedup_response = {
        "candidates": [],
        "coverage": {
            "state": "partial",
            "complete": False,
            "coverage_partial": True,
            "coverage_reason": "budget_exhausted",
        },
        "reason_codes": ["budget_exhausted"],
    }
    dedup_page = adapter._page(dedup_response, _sample_cn_request())
    assert dedup_page.coverage == "partial"
    assert dedup_page.reason_codes == ("budget_exhausted",)


@pytest.mark.parametrize(
    "raw_coverage",
    [
        ["bad"],
        None,
        42,
        "unexpected",
        {"complete": True, "coverage_partial": True},
        {"complete": True},
    ],
)
def test_adapter_page_degrades_unhashable_or_unknown_coverage_to_partial(
    tmp_path: Path, raw_coverage: object
):
    adapter = _stub_adapter(tmp_path)
    response = {
        "candidates": [],
        "coverage": raw_coverage,
    }

    page = adapter._page(response, _sample_cn_request())

    assert page.coverage == "partial"
    assert page.reason_codes == ()


@pytest.mark.parametrize("bad_reasons", ["not-a-list", [""], [123]])
def test_adapter_page_still_rejects_invalid_reason_codes_with_dict_coverage(
    tmp_path: Path, bad_reasons: object
):
    from company_wiki.source_catalog.adapter_process import AdapterProcessError

    adapter = _stub_adapter(tmp_path)
    response = {
        "candidates": [],
        "coverage": {
            "state": "partial",
            "complete": False,
            "coverage_partial": True,
            "coverage_reason": "budget_exhausted",
        },
        "reason_codes": bad_reasons,
    }

    with pytest.raises(AdapterProcessError, match="reason_codes"):
        adapter._page(response, _sample_cn_request())
