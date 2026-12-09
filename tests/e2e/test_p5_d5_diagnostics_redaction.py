"""D5: diagnostics and side-channel failures never change the business result.

A log root that cannot exist must not change the exit code, the stdout protocol
or the catalogue effect.  The redaction contract is re-verified in a child
process against the frozen 32-credential corpus, and no credential material that
the environment carries may appear on either stream.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    SOURCE_CATALOG,
    SOURCE_QUERY,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    run_module,
    seed_company_documents,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]

PROBE = Path(__file__).resolve().parent / "fixtures" / "p5_redaction_probe.py"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SCAN_KEYS = frozenset(
    {
        "dry_run", "error_details", "errors", "files_excluded", "files_hashed",
        "files_reused", "files_seen", "known_quarantined", "locations_active",
        "locations_missing", "new_errors", "policy_excluded", "run_id", "strategy",
    }
)


def _project(tmp_path: Path) -> tuple[Path, Path, Path]:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", {"note.md": "# ACME notice\n\nBody text.\n"})
    return project, project / "config" / "source_catalog.yaml", tmp_path / "env"


def test_an_impossible_log_root_does_not_change_the_business_result(tmp_path: Path) -> None:
    project, config, _ = _project(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory\n", encoding="utf-8", newline="\n")
    unreachable = blocker / "state"
    environment = p5_environment(
        tmp_path / "env", extra={"LOCALAPPDATA": str(unreachable), "XDG_STATE_HOME": str(unreachable)}
    )
    assert not unreachable.exists()

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 0, decode(done.stderr)
    report = json_stdout(done)
    assert set(report) == SCAN_KEYS, sorted(set(report) ^ SCAN_KEYS)
    assert report["errors"] == 0
    assert report["files_hashed"] == 1
    assert "Traceback" not in decode(done.stderr)
    assert (project / ".source_catalog" / "catalog.sqlite3").is_file()

    # On a CLI whose stderr is not machine-JSON-only (``source-query``), an
    # unreachable log root must still succeed on stdout AND emit a bounded
    # non-empty diagnostic warning on stderr rather than failing silently.
    query_req = json.dumps(
        {
            "schema_version": "1.0",
            "entity": "ticker:ACME",
            "document_kind": "annual_report",
            "as_of_date": "2026-12-31",
        }
    ).encode("utf-8")
    queried = run_module(
        SOURCE_QUERY,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=query_req,
    )
    assert queried.returncode == 0, decode(queried.stderr)
    assert json_stdout(queried)["schema_version"] == "2.0"
    warn_text = decode(queried.stderr)
    assert "Traceback" not in warn_text
    warn_lines = [line.strip() for line in warn_text.splitlines() if line.strip()]
    assert len(warn_lines) == 1, f"expected 1 diagnostic warning on stderr, got: {warn_text!r}"
    assert "diagnostic could not be retained" in warn_lines[0].lower(), warn_lines[0]

    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    assert status.returncode == 0, decode(status.stderr)
    assert json_stdout(status)["documents"] == 1


def test_a_broken_log_root_still_reports_a_real_configuration_failure(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    config = write_catalog_config(project, [], raw_text="schema_version: [unclosed\n")
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory\n", encoding="utf-8", newline="\n")
    unreachable = blocker / "state"
    environment = p5_environment(
        tmp_path / "env", extra={"LOCALAPPDATA": str(unreachable), "XDG_STATE_HOME": str(unreachable)}
    )

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 1, decode(done.stderr)
    assert done.stdout.strip() == b""
    text = decode(done.stderr)
    assert "Traceback" not in text
    for line in text.splitlines():
        if line.strip():
            json.loads(line)


def test_the_frozen_credential_corpus_is_fully_redacted_in_the_shipped_package(tmp_path: Path) -> None:
    environment = p5_environment(tmp_path / "env")
    done = subprocess.run(
        [sys.executable, "-B", str(PROBE)],
        cwd=str(Path(__file__).resolve().parents[2]),
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=180,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    assert done.returncode == 0, decode(done.stderr)[-1500:]
    report = json.loads(decode(done.stdout).strip())
    assert report["total_vectors"] == 32, report
    assert report["passed_vectors"] == 32, report
    assert report["leaked_vectors"] == [], report
    assert report["total_benign"] == 4, report
    assert report["passed_benign"] == 4, report
    assert report["passed"] is True, report


def test_environment_credentials_never_reach_stdout_or_stderr(tmp_path: Path) -> None:
    from tools.anti_trick_gate_spec.compliance_redaction import REDACTION_VECTORS

    markers = {}
    for index, vector in enumerate(REDACTION_VECTORS, start=1):
        markers[f"CWP_P5_CREDENTIAL_{index:02d}"] = vector.sample
    forbidden = [needle for vector in REDACTION_VECTORS for needle in vector.forbidden_substrings]
    assert len(forbidden) >= 32

    project, config, _ = _project(tmp_path)
    environment = p5_environment(tmp_path / "env", extra=markers)

    good = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert good.returncode == 0, decode(good.stderr)

    bad_config = tmp_path / "bad" / "config" / "source_catalog.yaml"
    bad_config.parent.mkdir(parents=True)
    bad_config.write_text("schema_version: [unclosed\n", encoding="utf-8", newline="\n")
    bad = run_module(SOURCE_CATALOG, ["--config", str(bad_config), "scan"], cwd=project, environment=environment)
    assert bad.returncode == 1, decode(bad.stderr)

    combined = decode(good.stdout) + decode(good.stderr) + decode(bad.stdout) + decode(bad.stderr)
    state_root = tmp_path / "env" / "state"
    log_files = [
        path
        for path in state_root.rglob("*")
        if path.is_file() and not path.name.endswith(".lock")
    ]
    assert log_files, f"expected rotating/diagnostic log files under {state_root}"
    for log_path in log_files:
        combined += "\n" + log_path.read_text(encoding="utf-8", errors="replace")

    leaked = [needle for needle in forbidden if needle in combined]
    assert leaked == [], leaked
