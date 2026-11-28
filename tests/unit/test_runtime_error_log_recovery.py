"""Native owner diagnostics survive a blocked observation destination."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def _native(args, work, state, *, run=None, attempt=None):
    src = Path(__file__).resolve().parents[2] / "src"
    env = {key: value for key, value in os.environ.items() if key.upper() in {
        "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    }}
    env.update(LOCALAPPDATA=str(state), XDG_STATE_HOME=str(state), PYTHONPATH=str(src), PYTHONUTF8="1")
    if run is not None:
        env.update(RESEARCH_FEEDBACK_RUN_ID=run, RESEARCH_FEEDBACK_ATTEMPT_ID=attempt)
    return subprocess.run(
        [sys.executable, "-B", *args], cwd=work, env=env, capture_output=True,
        stdin=subprocess.DEVNULL, timeout=25, check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


@pytest.mark.parametrize("timeline_survives", (True, False))
def test_native_error_log_recovers_original_failure_without_observation_store(tmp_path, timeline_survives):
    state = tmp_path / "state"
    owner = state / "company-wiki"
    logs = owner / "logs"
    logs.mkdir(parents=True)
    observations = owner / "observations"
    observations.write_bytes(b"blocked test observation path")
    timeline = logs / "runtime_events.log"
    if not timeline_survives:
        timeline.mkdir()

    attempt = "original-attempt"
    run = "retained-native-failure"
    head = _native([
        "-m", "company_wiki.source_catalog.source_reader_cli", "--config", str(tmp_path / "absent.json"),
        "--document-id", "document", "--source-id", "source", "--content-sha256", "a" * 64,
    ], tmp_path, state, run=run, attempt=attempt)
    assert (head.returncode, head.stdout) == (2, b"")
    assert json.loads(head.stderr)["reason"] == "reader_unavailable"
    original_errors = (logs / "runtime_errors.log").read_bytes()
    assert b"operation outcome " in original_errors
    assert run.encode() in original_errors and b"FileNotFoundError" in original_errors

    def cold(run_id, attempt_id):
        result = _native(["-m", "company_wiki.runtime_trace", "--run-id", run_id,
                          "--attempt-id", attempt_id], tmp_path, state)
        assert (result.returncode, result.stderr) == (0, b"")
        return json.loads(result.stdout)

    trace = cold(run, attempt)
    assert trace["status"] == "available"
    assert bool(trace["events"]) is timeline_survives
    details, = trace["diagnostics"]
    assert (details["run_id"], details["attempt_id"], details["reason"]) == (run, attempt, "reader_unavailable")
    assert any(error["type"] == "FileNotFoundError" for error in details["exceptions"])
    assert not cold(run, "other-attempt")["diagnostics"]
    assert not cold("other-run", attempt)["diagnostics"]
    assert (logs / "runtime_errors.log").read_bytes() == original_errors
    assert observations.read_bytes() == b"blocked test observation path"



def test_error_log_preserves_caller_alias_when_timeline_is_lost(tmp_path):
    state = tmp_path / "state"
    owner = state / "company-wiki"
    logs = owner / "logs"
    logs.mkdir(parents=True)
    (owner / "observations").write_bytes(b"blocked test observation path")
    (logs / "runtime_events.log").mkdir()
    code = """
from pathlib import Path
from company_wiki import runtime_feedback

@runtime_feedback.command("fixture-owner")
def main():
    try:
        Path("absent.json").read_bytes()
    except FileNotFoundError as error:
        runtime_feedback.record("load-config", "failed", run="native-job", attempt="native-attempt",
                                reason="missing_config", error=error)
    return 2

raise SystemExit(main())
"""
    executed = _native(["-c", code], tmp_path, state, run="caller-run", attempt="caller-attempt")
    assert (executed.returncode, executed.stdout, executed.stderr) == (2, b"", b"")
    for run, attempt in (("caller-run", "caller-attempt"), ("native-job", "native-attempt")):
        cold = _native(["-m", "company_wiki.runtime_trace", "--run-id", run, "--attempt-id", attempt],
                       tmp_path, state)
        assert (cold.returncode, cold.stderr) == (0, b"")
        trace = json.loads(cold.stdout)
        assert trace["status"] == "available" and trace["events"] == []
        details, = trace["diagnostics"]
        assert (details["run_id"], details["attempt_id"], details["reason"]) == (
            "native-job", "native-attempt", "missing_config",
        )
        assert "invocation_run_id" not in details and "invocation_attempt_id" not in details
