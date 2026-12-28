"""Physical rollover durability (R01..R05) and B-04 real subprocess contracts (S6 v2.0.0)."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any

import pytest

from company_wiki.diagnostic_logging import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MUTEX_TIMEOUT_SECONDS,
    _warn_once,
    _write_payload_to_path,
    append_diagnostic,
)
from company_wiki.diagnostic_redaction import redact_text
from company_wiki.file_mutex import win32_filesystem_path
from company_wiki.source_contract import (
    EvidenceCoordinates,
    EvidenceSpan,
    ParseStatus,
    SourceManifest,
    SourceType,
)
from support.rollover_durability import assert_rollover_durability
from support.process_fixtures import assert_no_new_console_windows

REPO_ROOT = Path(__file__).resolve().parents[2]
_WINDOWLESS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _redact_json_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(k): _redact_json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_json_value(item) for item in value]
    return value


class _DiagnosticJsonlWriter:
    """Thin JSONL adapter over diagnostic_logging._write_payload_to_path for R01..R05."""

    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        backup_count: int = 10,
        mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
    ) -> None:
        self.path = win32_filesystem_path(Path(path))
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.mutex_timeout_seconds = max(float(mutex_timeout_seconds), 2.0)
        self._lock = threading.Lock()
        self._warned: set[tuple[str, str]] = set()

    def _warn_error(self, stage: str, exc: BaseException) -> None:
        error_name = type(exc).__name__
        _warn_once(
            self._warned,
            self._lock,
            (stage, error_name),
            f"company-wiki local diagnostic could not be written ({stage}: {error_name})",
        )

    def write(self, record: Mapping[str, Any]) -> bool:
        sanitized = _redact_json_value(record)
        payload = (json.dumps(sanitized, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")
        ok, exc = _write_payload_to_path(
            self.path,
            payload,
            max_bytes=self.max_bytes,
            backup_count=self.backup_count,
            mutex_timeout_seconds=self.mutex_timeout_seconds,
            on_permanent_rollover_error=lambda err: self._warn_error("rollover", err),
        )
        if ok:
            return True
        if exc is not None:
            self._warn_error("write", exc)
        return False


_R04_WORKER_SNIPPET = """
import json, os, sys
from pathlib import Path
from company_wiki.diagnostic_logging import _write_payload_to_path

log_path = Path(sys.argv[1])
events = int(sys.argv[2])
max_bytes = int(sys.argv[3])
backup_count = int(sys.argv[4])
worker_idx = int(sys.argv[5])

pid = os.getpid()
for seq in range(events):
    payload = (
        json.dumps(
            {"pid": pid, "worker": worker_idx, "seq": seq, "pad": "p" * 160},
            ensure_ascii=True,
            sort_keys=True,
        )
        + "\\n"
    ).encode("utf-8")
    ok, _exc = _write_payload_to_path(
        log_path,
        payload,
        max_bytes=max_bytes,
        backup_count=backup_count,
        mutex_timeout_seconds=10.0,
    )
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


def _write_valid_source_export_inputs(work_dir: Path) -> tuple[Path, Path, Path]:
    lake_root = work_dir / "export_lake"
    raw_file = lake_root / "raw" / "r05_sample.md"
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    text = "Revenue grew 12 percent year over year."
    raw_file.write_text(text, encoding="utf-8")

    manifest = SourceManifest.from_file(
        root=lake_root,
        file_path=raw_file,
        entity_ids=("example-corp",),
        source_type=SourceType.ORIGINAL_NEWS,
        published_date="2026-01-15",
        retrieved_at="2026-01-15T00:00:00Z",
        collector_name="rollover-r05-fixture",
        collector_version="1.0.0",
        mime_type="text/markdown",
    )
    span = EvidenceSpan.create(
        source_id=manifest.source_id,
        coordinates=EvidenceCoordinates(
            page_number=None,
            paragraph_index=0,
            table_index=None,
            row_index=None,
            column_index=None,
            char_start=0,
            char_end=len(text),
        ),
        raw_text=text,
        structured_value=None,
        parser_name="markdown-parser",
        parser_version="1.0.0",
        parse_status=ParseStatus.PARSED,
        quality_flags=(),
    )
    manifests_path = work_dir / "manifests.jsonl"
    spans_path = work_dir / "spans.jsonl"
    manifests_path.write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    spans_path.write_text(
        json.dumps(span.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return lake_root, manifests_path, spans_path


def test_rollover_durability_r01_to_r05(tmp_path: Path):
    lake_root, manifests_path, spans_path = _write_valid_source_export_inputs(tmp_path)
    missing_path = tmp_path / "does_not_exist_manifests.jsonl"

    def _writer_factory(log_path: Path, max_bytes: int):
        writer = _DiagnosticJsonlWriter(
            log_path,
            max_bytes=max_bytes,
            backup_count=32,
            mutex_timeout_seconds=5.0,
        )
        return writer.write

    def _worker_cmd_factory(worker_idx: int, log_dir: Path, events_per_worker: int):
        worker_py = getattr(sys, "_base_executable", None) or sys.executable
        cmd = [
            worker_py,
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
        "export",
        "--root",
        str(lake_root),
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
        "export",
        "--root",
        str(lake_root),
        "--manifests",
        str(missing_path),
        "--spans",
        str(spans_path),
    ]
    fallback_env_var = "LOCALAPPDATA" if os.name == "nt" else "XDG_STATE_HOME"

    observed_bundles: list[dict[str, object]] = []

    def _validate_r05_stdout(stdout: str) -> None:
        stripped = stdout.strip()
        if not stripped:
            return
        parsed = json.loads(stripped)
        assert isinstance(parsed, dict) and "bundle_sha256" in parsed and parsed.get("manifests")
        observed_bundles.append(parsed)

    report = assert_rollover_durability(
        writer_factory=_writer_factory,
        worker_cmd_factory=_worker_cmd_factory,
        r05_success_cmd=r05_success_cmd,
        r05_failure_cmd=r05_failure_cmd,
        r05_primary_env_var="RESEARCH_FEEDBACK_DIR",
        r05_fallback_env_var=fallback_env_var,
        r05_base_env=_child_env(),
        r05_cwd=REPO_ROOT,
        r05_stdout_validator=_validate_r05_stdout,
        r05_stderr_mode="human",
        work_dir=tmp_path / "rollover_suite",
        max_bytes=2048,
        workers=2,
        events_per_worker=200,
        min_rotations=5,
    )
    assert report["passed"] is True
    assert set(report["scenarios"].keys()) == {"R01", "R02", "R03", "R04", "R05"}
    r05 = report["scenarios"]["R05"]
    assert r05["success_exit_code"] == 0
    assert r05["failure_exit_code"] == 2
    assert len(observed_bundles) == 1


def test_append_diagnostic_rotates_and_redacts_secrets(tmp_path: Path) -> None:
    """Public append_diagnostic rotates across backups and redacts embedded credentials."""
    log_path = tmp_path / "diag.log"
    secret = "sk-" + "SynthRolloverSecret9876543210"
    for idx in range(12):
        ok = append_diagnostic(
            log_path,
            f"event={idx} api_key={secret} payload={'x' * 200}",
            max_bytes=512,
            backup_count=3,
        )
        assert ok is True
    archived = sorted(p.name for p in tmp_path.glob("diag.log.*") if not p.name.endswith(".lock"))
    assert archived, "append_diagnostic should produce rotated backup files"
    for candidate in (log_path, *(tmp_path / name for name in archived)):
        raw = candidate.read_bytes()
        assert secret.encode("utf-8") not in raw


@pytest.mark.parametrize("inject_failure", [False, True])
def test_b04_real_cli_subprocess_windowless_and_redacts_secrets(
    tmp_path: Path, inject_failure: bool
) -> None:
    """B-04: Real active CWP CLI subprocess launches with zero console windows and zero secret leaks."""
    lake_root, manifests_path, spans_path = _write_valid_source_export_inputs(tmp_path / "lake")
    state_root = tmp_path / "state"
    state_root.mkdir()
    secret_pass = "sk-" + "SynthSubprocessSecret9876543210"

    target_manifests = (
        tmp_path / f"{secret_pass}.jsonl" if inject_failure else manifests_path
    )
    env = _child_env(
        {
            "LOCALAPPDATA": str(state_root),
            "XDG_STATE_HOME": str(state_root),
            "RESEARCH_FEEDBACK_DIR": str(state_root / "observations"),
        }
    )

    def _run_cli() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                "-m",
                "company_wiki.source_contract.cli",
                "export",
                "--root",
                str(lake_root),
                "--manifests",
                str(target_manifests),
                "--spans",
                str(spans_path),
            ],
            cwd=str(REPO_ROOT),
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

    if not inject_failure:
        assert proc.returncode == 0, proc.stderr
        bundle = json.loads(proc.stdout)
        assert bundle["manifests"][0]["content_sha256"] == hashlib.sha256(
            b"Revenue grew 12 percent year over year."
        ).hexdigest()
        assert str(tmp_path) not in proc.stdout
    else:
        assert proc.returncode == 2
        assert proc.stdout == ""
        assert secret_pass not in proc.stderr
        for artifact in state_root.rglob("*"):
            if artifact.is_file():
                assert secret_pass.encode("utf-8") not in artifact.read_bytes()
