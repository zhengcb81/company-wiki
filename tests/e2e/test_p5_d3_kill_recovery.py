"""D3: force-kill a running CLI, recover cold, and register nothing twice.

The victim is blocked inside a catalogue operation because a second real process
holds the operation lock, so the kill lands while the command is genuinely
in flight.  After the kill the recovery run must converge on exactly the same
catalogue as an uninterrupted run: one source and one document per original, no
duplicate location, and no paid or unknown external attempt at all.
"""

from __future__ import annotations

import csv
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    SOURCE_CATALOG,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    process_exited,
    run_module,
    seed_company_documents,
    source_refs_from_index,
    terminate_process_tree,
    wait_until,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]

HOLDER = Path(__file__).resolve().parent / "fixtures" / "p5_lock_holder.py"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DOCUMENTS = {
    "annual-report-2025.md": "# ACME 2025 annual report\n\nRevenue was 123 million CNY.\n",
    "board-notice.md": "# ACME board notice\n\nThe annual general meeting is on 20 March 2026.\n",
    "shareholder-letter.md": "# ACME shareholder letter\n\nWe returned 40 million CNY to shareholders.\n",
}


def _project(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", DOCUMENTS)
    return project, project / "config" / "source_catalog.yaml", p5_environment(tmp_path / "env")


def _spawn(argv: list[str], cwd: Path, environment: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-B", *argv],
        cwd=str(cwd),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW,
        start_new_session=os.name != "nt",
    )


def _scan_report(config: Path, project: Path, environment: dict[str, str]) -> dict[str, object]:
    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 0, decode(done.stderr)
    return json_stdout(done)


def test_a_killed_operation_recovers_cold_and_never_duplicates(tmp_path: Path) -> None:
    project, config, environment = _project(tmp_path)
    catalog = project / ".source_catalog"
    ready = tmp_path / "holder.ready"

    holder = _spawn(
        [str(HOLDER), str(catalog), "45", str(ready)], tmp_path, environment
    )
    try:
        assert wait_until(ready.exists, timeout=45), "the lock holder never became ready"

        victim = _spawn(
            ["-m", SOURCE_CATALOG, "--config", str(config), "scan"],
            project,
            environment,
        )
        try:
            # The victim is inside the operation and blocked on the lock.
            time.sleep(1.5)
            assert victim.poll() is None, "the scan exited before it could be killed"
            terminate_process_tree(victim.pid)
            victim.wait(timeout=60)
        finally:
            if victim.poll() is None:
                victim.kill()
                victim.wait(timeout=30)

        assert process_exited(victim.pid), "the killed process must not survive"
        assert wait_until(lambda: process_exited(victim.pid), timeout=30)
    finally:
        terminate_process_tree(holder.pid)
        holder.wait(timeout=60)

    assert process_exited(holder.pid)

    recovered = _scan_report(config, project, environment)
    assert recovered["errors"] == 0, recovered["error_details"]
    assert recovered["locations_missing"] == 0

    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    assert status.returncode == 0, decode(status.stderr)
    counts = json_stdout(status)
    assert counts["documents"] == len(DOCUMENTS)
    assert counts["sources"] == len(DOCUMENTS)
    assert counts["active_locations"] == len(DOCUMENTS)

    attempts = catalog / "index" / "acquisition_attempts.csv"
    if attempts.is_file():
        with attempts.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        assert len(rows) <= 1, "no paid or unknown external attempt may be recorded"


def test_a_second_scan_reuses_every_registered_original(tmp_path: Path) -> None:
    project, config, environment = _project(tmp_path)

    first = _scan_report(config, project, environment)
    assert first["files_hashed"] == len(DOCUMENTS)
    assert first["files_reused"] == 0

    second = _scan_report(config, project, environment)
    assert second["errors"] == 0, second["error_details"]
    assert second["files_hashed"] == 0, second
    assert second["files_reused"] == len(DOCUMENTS), second
    assert second["files_seen"] == len(DOCUMENTS)

    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    counts = json_stdout(status)
    assert counts["documents"] == len(DOCUMENTS)
    assert counts["sources"] == len(DOCUMENTS)

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == len(DOCUMENTS)
    assert len({ref["document_id"] for ref in refs}) == len(DOCUMENTS)
    assert len({ref["source_id"] for ref in refs}) == len(DOCUMENTS)


def test_a_partial_registration_converges_without_duplication(tmp_path: Path) -> None:
    project, config, environment = _project(tmp_path)

    partial = run_module(
        SOURCE_CATALOG,
        ["--config", str(config), "register", "--root-id", "company_raw", "--relative-path", "ACME/board-notice.md"],
        cwd=project,
        environment=environment,
    )
    assert partial.returncode == 0, decode(partial.stderr)
    assert json_stdout(partial)["files_hashed"] == 1

    converged = _scan_report(config, project, environment)
    assert converged["errors"] == 0, converged["error_details"]
    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    counts = json_stdout(status)
    assert counts["documents"] == len(DOCUMENTS)
    assert counts["sources"] == len(DOCUMENTS)

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len({ref["source_id"] for ref in refs}) == len(refs) == len(DOCUMENTS)
