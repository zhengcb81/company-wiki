"""Physical rollover durability (R01..R05) and B-04 real subprocess contracts (S6 v2.0.0)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from company_wiki.diagnostic_logging import RotatingJsonlWriter
from tools.anti_trick_gate_spec.compliance_rollover import assert_rollover_durability
from tools.anti_trick_gate_spec.fixtures import (
    LocalLoopbackStub,
    assert_no_new_console_windows,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
_WINDOWLESS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_R04_WORKER_SNIPPET = """
import os, sys
from pathlib import Path
from company_wiki.diagnostic_logging import RotatingJsonlWriter

log_path = Path(sys.argv[1])
events = int(sys.argv[2])
max_bytes = int(sys.argv[3])
backup_count = int(sys.argv[4])
worker_idx = int(sys.argv[5])

writer = RotatingJsonlWriter(
    log_path,
    max_bytes=max_bytes,
    backup_count=backup_count,
    mutex_timeout_seconds=10.0,
)
pid = os.getpid()
for seq in range(events):
    ok = writer.write({
        "pid": pid,
        "worker": worker_idx,
        "seq": seq,
        "pad": "p" * 160,
    })
    if not ok:
        sys.stderr.write(f"write failed worker={worker_idx} seq={seq}\\n")
        raise SystemExit(2)
"""


def _child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("RESEARCH_FEEDBACK_OUT", None)
    env.pop("RESEARCH_FEEDBACK_DIR", None)
    src = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src}{os.pathsep}{existing}" if existing else src
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["COMPANY_WIKI_NETWORK"] = "blocked"
    if extra:
        env.update(extra)
    return env


def _write_valid_source_export_inputs(work_dir: Path) -> tuple[Path, Path]:
    content = b"Revenue grew 12 percent year over year."
    digest = hashlib.sha256(content).hexdigest()
    source_id = f"source:sha256:{digest}"
    manifest = {
        "schema_version": "1.0",
        "source_id": source_id,
        "source_type": "filing",
        "source_uri": "https://issuer.example/annual-report.pdf",
        "title": "FY2025 Annual Report",
        "content_sha256": digest,
        "byte_size": len(content),
        "mime_type": "text/plain",
        "collected_at": "2026-01-15T00:00:00Z",
        "published_at": "2026-01-15T00:00:00Z",
        "entity_hints": ["Example Corp"],
        "parser_name": "plain_text",
        "parser_version": "1.0.0",
        "extraction_quality": "verified",
    }
    span = {
        "schema_version": "1.0",
        "span_id": "span:example:1",
        "source_id": source_id,
        "source_sha256": digest,
        "locator": "page:1#p1",
        "locator_type": "page_paragraph",
        "quote_text": "Revenue grew 12 percent year over year.",
        "quote_sha256": digest,
        "parser_name": "plain_text",
        "parser_version": "1.0.0",
        "extraction_quality": "verified",
    }
    manifests_path = work_dir / "manifests.jsonl"
    spans_path = work_dir / "spans.jsonl"
    manifests_path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    spans_path.write_text(json.dumps(span) + "\n", encoding="utf-8")
    return manifests_path, spans_path


def test_rollover_durability_r01_to_r05(tmp_path: Path):
    manifests_path, spans_path = _write_valid_source_export_inputs(tmp_path)
    missing_path = tmp_path / "does_not_exist_manifests.jsonl"

    def _writer_factory(log_path: Path, max_bytes: int):
        writer = RotatingJsonlWriter(
            log_path,
            max_bytes=max_bytes,
            backup_count=32,
            mutex_timeout_seconds=5.0,
        )
        return writer.write

    def _worker_cmd_factory(worker_idx: int, log_dir: Path, events_per_worker: int):
        cmd = [
            sys.executable,
            "-B",
            "-c",
            _R04_WORKER_SNIPPET,
            str(log_dir / "runtime.jsonl"),
            str(events_per_worker),
            "4096",
            "64",
            str(worker_idx),
        ]
        return cmd, _child_env()

    r05_success_cmd = [
        sys.executable,
        "-B",
        "-m",
        "company_wiki.source_contract.cli",
        "--export-id",
        "export-r05-ok",
        "--exported-at",
        "2026-01-15T00:00:00Z",
        "--manifests",
        str(manifests_path),
        "--spans",
        str(spans_path),
    ]
    r05_failure_cmd = [
        sys.executable,
        "-B",
        "-m",
        "company_wiki.source_contract.cli",
        "--export-id",
        "export-r05-fail",
        "--exported-at",
        "2026-01-15T00:00:00Z",
        "--manifests",
        str(missing_path),
        "--spans",
        str(spans_path),
    ]
    fallback_env_var = "LOCALAPPDATA" if os.name == "nt" else "XDG_STATE_HOME"

    report = assert_rollover_durability(
        writer_factory=_writer_factory,
        worker_cmd_factory=_worker_cmd_factory,
        r05_success_cmd=r05_success_cmd,
        r05_failure_cmd=r05_failure_cmd,
        r05_primary_env_var="RESEARCH_FEEDBACK_DIR",
        r05_fallback_env_var=fallback_env_var,
        r05_base_env=_child_env(),
        r05_cwd=REPO_ROOT,
        r05_stderr_mode="human",
        work_dir=tmp_path / "rollover_suite",
        max_bytes=2048,
        workers=2,
        events_per_worker=200,
        min_rotations=5,
    )
    assert report["passed"] is True
    assert set(report["scenarios"].keys()) == {"R01", "R02", "R03", "R04", "R05"}


def _prepare_official_cli_lake(root: Path) -> Path:
    (root / "companies").mkdir(parents=True, exist_ok=True)
    cfg = root / "config" / "catalog.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "catalog_dir": "catalog",
                "roots": [{"root_id": "company_raw", "path": "companies", "kind": "company_raw"}],
            }
        ),
        encoding="utf-8",
    )
    return cfg


def _capture_request_payload(url: str) -> dict[str, object]:
    return {
        "schema_version": "official-source-capture-request/1",
        "request_id": "b04-loopback-capture",
        "source": {
            "entity": "Loopback Corp",
            "market": "HK",
            "security_id": "01234",
            "document_kind": "investor_relations",
            "title": "Loopback Capture Check",
            "publisher": "Issuer",
            "source_url": url,
            "published_date": "2026-09-30",
            "language": "en",
            "provider_document_id": "b04-loopback-doc-1",
        },
        "mime_type": "text/html",
        "max_bytes": 1048576,
        "max_seconds": 10,
        "max_cost_usd": "0",
    }


@pytest.mark.parametrize("fault_mode", [None, "drop_after_headers", "truncated_content_length"])
def test_b04_real_official_source_cli_with_local_loopback_stub(tmp_path: Path, fault_mode: str | None):
    """B-04(a): Real CWP official_source_cli subprocess against LocalLoopbackStub + zero console windows."""
    html_body = b"<html><body><p>Issuer annual revenue disclosure via loopback stub.</p></body></html>"
    cfg = _prepare_official_cli_lake(tmp_path / "lake")
    state_root = tmp_path / "state"
    state_root.mkdir()
    secret_pass = "synthLoopbackSecret987654"

    with LocalLoopbackStub(
        fault_mode=fault_mode,
        response_body=html_body,
        status_code=200,
        content_type="text/html; charset=utf-8",
    ) as stub:
        url = (
            f"{stub.base_url}/disclosure.html?api_key={secret_pass}"
            if fault_mode is not None
            else f"{stub.base_url}/disclosure.html"
        )
        req_path = tmp_path / "capture_request.json"
        req_path.write_text(json.dumps(_capture_request_payload(url)), encoding="utf-8")

        env = _child_env(
            {
                "LOCALAPPDATA": str(state_root),
                "XDG_STATE_HOME": str(state_root),
                "RESEARCH_FEEDBACK_DIR": str(state_root / "observations"),
            }
        )
        # Allow loopback HTTP explicitly (no external network is contacted).
        env.pop("COMPANY_WIKI_NETWORK", None)

        def _run_cli() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-B",
                    "-m",
                    "company_wiki.source_catalog.official_source_cli",
                    "--operation",
                    "capture",
                    "--config",
                    str(cfg),
                    "--request",
                    str(req_path),
                ],
                cwd=str(tmp_path / "lake"),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=_WINDOWLESS,
            )

        window_report = assert_no_new_console_windows(_run_cli)
        assert window_report["new_visible_windows"] == 0
        if sys.platform == "win32":
            assert window_report["checked"] is True
        proc = window_report["result"]
        assert isinstance(proc, subprocess.CompletedProcess)
        assert stub.request_count >= 1

        if fault_mode is None:
            assert proc.returncode == 0, proc.stderr
            receipt = json.loads(proc.stdout)
            assert receipt["source_ref"]["content_sha256"] == hashlib.sha256(html_body).hexdigest()
            assert str(tmp_path) not in proc.stdout
        else:
            assert proc.returncode != 0
            assert proc.stdout == ""
            err_payload = json.loads(proc.stderr)
            assert err_payload["status"] == "failed"
            assert secret_pass not in proc.stderr
            # Verify no diagnostic artifact on disk leaked the credential
            for artifact in state_root.rglob("*"):
                if artifact.is_file():
                    assert secret_pass.encode("utf-8") not in artifact.read_bytes()
