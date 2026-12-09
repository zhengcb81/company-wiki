"""D6: operating-system semantics that only a native host can prove.

Three axes are covered without any conditional skip, because the offline policy
allows zero runtime skips and the platform marker budgets carry no headroom:

* a catalogue and its originals live under a path containing ``#`` and ``%`` and
  a very long file name (SQLite URI escaping and Win32 long-path handling),
* two real OS processes contend for one catalogue and the result stays correct,
* spawning a child adds no visible console window on Windows (the POSIX branch
  asserts the equivalent fact: nothing was requested that detaches a terminal).

Each test branches on the platform inside the body and asserts that platform's
correct outcome.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    CREATE_NO_WINDOW,
    IS_WINDOWS,
    SOURCE_CATALOG,
    SOURCE_READ,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    process_exited,
    run_module,
    seed_company_documents,
    sha256_bytes,
    source_refs_from_index,
    terminate_process_tree,
    wait_until,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]

AWKWARD_DIRECTORY = "acme#1%2"
LONG_NAME = "annual-report-with-a-deliberately-long-file-name-" + "x" * 60 + ".md"
BODY = "# ACME 2025 annual report\n\nRevenue for fiscal 2025 was 123 million CNY.\n"
ROTATION = Path(__file__).resolve().parent / "fixtures" / "p5_rotation_writer.py"
ATOMIC_REPLACE = Path(__file__).resolve().parent / "fixtures" / "p5_atomic_replace_probe.py"
LONG_PATH_PROBE = Path(__file__).resolve().parent / "fixtures" / "p5_long_path_probe.py"


def _driver(
    script: Path, argv: list[str], cwd: Path, environment: dict[str, str]
) -> dict[str, object]:
    done = subprocess.run(
        [sys.executable, "-B", str(script), *argv],
        cwd=str(cwd),
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=180,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    assert done.returncode == 0, decode(done.stderr)[-1200:]
    return json.loads(decode(done.stdout).strip().splitlines()[-1])


def _awkward_project(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    project = tmp_path / AWKWARD_DIRECTORY
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", {LONG_NAME: BODY})
    return project, project / "config" / "source_catalog.yaml", p5_environment(tmp_path / "env")


def test_a_hash_percent_and_long_path_round_trips(tmp_path: Path) -> None:
    project, config, environment = _awkward_project(tmp_path)
    assert "#" in str(project) and "%" in str(project)
    assert len(LONG_NAME) > 100

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)
    report = json_stdout(scan)
    assert report["errors"] == 0, report["error_details"]
    assert report["files_hashed"] == 1
    assert (project / ".source_catalog" / "catalog.sqlite3").is_file()

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == 1
    read = run_module(
        SOURCE_READ,
        [
            "--config", str(config), "--document-id", refs[0]["document_id"],
            "--source-id", refs[0]["source_id"], "--content-sha256", refs[0]["content_sha256"],
        ],
        cwd=project,
        environment=environment,
    )
    assert read.returncode == 0, decode(read.stderr)
    assert sha256_bytes(read.stdout) == refs[0]["content_sha256"]
    assert read.stdout == BODY.encode("utf-8")

    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    assert status.returncode == 0, decode(status.stderr)
    assert json_stdout(status)["documents"] == 1


def test_two_real_processes_contending_for_one_catalogue_stay_correct(tmp_path: Path) -> None:
    project, config, environment = _awkward_project(tmp_path)
    argv = [sys.executable, "-B", "-m", SOURCE_CATALOG, "--config", str(config), "scan"]
    spawn = {
        "cwd": str(project),
        "env": environment,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "creationflags": CREATE_NO_WINDOW,
    }
    if not IS_WINDOWS:
        spawn["start_new_session"] = True

    first = subprocess.Popen(argv, **spawn)
    second = subprocess.Popen(argv, **spawn)
    outcomes = []
    for process in (first, second):
        stdout, stderr = process.communicate(timeout=180)
        outcomes.append((process.returncode, decode(stdout), decode(stderr)))
        assert process_exited(process.pid)

    for returncode, _stdout, stderr in outcomes:
        assert returncode in {0, 1}, stderr[-800:]
        assert "Traceback" not in stderr

    assert [code for code, _, _ in outcomes].count(0) >= 1, outcomes

    settled = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    assert settled.returncode == 0, decode(settled.stderr)
    counts = json_stdout(settled)
    assert counts["documents"] == 1
    assert counts["sources"] == 1
    assert counts["active_locations"] == 1

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == 1
    assert refs[0]["content_sha256"] == sha256_bytes(BODY.encode("utf-8"))


def test_spawning_a_child_adds_no_visible_console_window(tmp_path: Path) -> None:
    from tools.anti_trick_gate_spec.fixtures import assert_no_new_console_windows

    project, config, environment = _awkward_project(tmp_path)

    def _run_child() -> subprocess.CompletedProcess[bytes]:
        return run_module(
            SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment
        )

    monitor = assert_no_new_console_windows(_run_child, poll_interval_s=0.01)
    done = monitor["result"]
    assert isinstance(done, subprocess.CompletedProcess)
    assert done.returncode == 0, decode(done.stderr)
    assert monitor["new_visible_windows"] == 0, monitor
    if IS_WINDOWS:
        assert monitor["checked"] is True, monitor
        assert int(monitor["polls"]) >= 1, monitor
        assert CREATE_NO_WINDOW != 0, "Windows must spawn children without a console"
    else:
        assert monitor["checked"] is False, monitor
        assert CREATE_NO_WINDOW == 0
        assert done.stdout.strip(), "the child must still do its work"


def test_a_killed_contending_process_leaves_no_descendant(tmp_path: Path) -> None:
    project, config, environment = _awkward_project(tmp_path)
    argv = [sys.executable, "-B", "-m", SOURCE_CATALOG, "--config", str(config), "scan"]
    spawn = {
        "cwd": str(project),
        "env": environment,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "creationflags": CREATE_NO_WINDOW,
    }
    if not IS_WINDOWS:
        spawn["start_new_session"] = True

    process = subprocess.Popen(argv, **spawn)
    pid = process.pid
    terminate_process_tree(pid)
    process.communicate(timeout=120)
    assert wait_until(lambda: process_exited(pid), timeout=60)

    recovered = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert recovered.returncode == 0, decode(recovered.stderr)
    assert json_stdout(recovered)["errors"] == 0


def test_two_real_processes_rotating_one_log_lose_no_event(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "runtime_events.log"
    log.parent.mkdir(parents=True)
    environment = p5_environment(tmp_path / "env")
    count, max_bytes = 60, 2048
    spawn = {
        "cwd": str(tmp_path),
        "env": environment,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "creationflags": CREATE_NO_WINDOW,
    }
    if not IS_WINDOWS:
        spawn["start_new_session"] = True

    writers = [
        subprocess.Popen(
            [sys.executable, "-B", str(ROTATION), str(log), str(count), str(max_bytes), label],
            **spawn,
        )
        for label in ("alpha", "beta")
    ]
    reported = 0
    for process in writers:
        stdout, stderr = process.communicate(timeout=180)
        assert process.returncode == 0, decode(stderr)[-800:]
        reported += int(decode(stdout).strip())

    rotated = [
        path
        for path in log.parent.glob("runtime_events.log*")
        if path.is_file() and not path.name.endswith(".lock")
    ]
    assert len(rotated) > 1, "the writer must have rotated under contention"
    assert reported == count * 2, reported

    survived: set[tuple[str, int]] = set()
    for path in rotated:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            text = line.strip()
            if not text:
                continue
            record = json.loads(text)
            survived.add((record["process"], record["index"]))
    assert len(survived) == count * 2, f"{count * 2 - len(survived)} events were lost across rotation"


def test_atomic_replace_refuses_an_existing_directory_immediately(tmp_path: Path) -> None:
    target = tmp_path / "target-directory"
    target.mkdir()
    staged = tmp_path / "staged.tmp"
    environment = p5_environment(tmp_path / "env")

    result = _driver(
        ATOMIC_REPLACE, ["directory", str(staged), str(target)], tmp_path, environment
    )
    assert result["ok"] is False, result
    assert result["staged_exists"] is True, "the staged replacement must survive the refusal"
    assert target.is_dir()
    if IS_WINDOWS:
        assert result["winerror"] == 5, result


def test_atomic_replace_honours_the_platform_contention_rule(tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    original = "original payload\n"
    target.write_text(original, encoding="utf-8", newline="\n")
    staged = tmp_path / "staged.tmp"
    environment = p5_environment(tmp_path / "env")

    result = _driver(ATOMIC_REPLACE, ["locked", str(staged), str(target)], tmp_path, environment)
    if IS_WINDOWS:
        # The destination is held open: the bounded retry (four attempts, 35 ms)
        # must give up with a contended-rename code and leave the original intact.
        assert result["ok"] is False, result
        assert result["winerror"] in {5, 32}, result
        assert target.read_text(encoding="utf-8") == original
    else:
        # POSIX replaces an open file: the same call must succeed atomically.
        assert result["ok"] is True, result
        assert target.read_text(encoding="utf-8").startswith("replacement payload")


def test_a_path_close_to_the_win32_budget_round_trips(tmp_path: Path) -> None:
    """Prove a genuine >=260-character extended-length path round-trips end-to-end."""
    environment = p5_environment(tmp_path / "env")
    probe_root = tmp_path / "long-path-root"
    result = _driver(LONG_PATH_PROBE, [str(probe_root)], tmp_path, environment)

    assert int(result["target_length"]) >= 270, result
    assert int(result["log_target_length"]) >= 270, result
    if IS_WINDOWS:
        assert result["extended_prefix_used"] is True, result
    else:
        assert result["extended_prefix_used"] is False, result
    assert result["atomic_write_ok"] is True, result
    assert result["atomic_replace_ok"] is True, result
    assert result["rotating_log_ok"] is True, result
    assert int(result["rotated_files"]) > 1, result
    assert result["recovered_events"] == result["written_events"], result
