"""D3: force-kill an in-flight worker batch, recover cold, fence stale generations.

The victim is a real ``narrative_batch_cli`` coordinator (which spawns real worker
subprocesses) blocked mid-HTTP-request against a ``127.0.0.1:0``
``ThreadingHTTPServer`` double while holding an active SQLite lease and reserved
attempt.  After force-killing the coordinator mid-flight:

* zero orphan grandchildren survive,
* cold recovery on the same catalog and automation store settles the lease/outbox
  and preserves the original ``unknown`` (uncertain) reservation state,
* the loopback double sees zero duplicate requests (delta == 0), and
* a late/stale worker generation attempting to finish the old lease is fenced off
  from mutating recovered state.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from company_wiki.automation.narrative_run_store import NarrativeRunStore
from company_wiki.automation.store import AutomationStore
from support.p5_e2e_harness import (
    CREATE_NO_WINDOW,
    IS_WINDOWS,
    SOURCE_CATALOG,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    process_exited,
    run_module,
    seed_company_documents,
    snapshot_tree,
    source_refs_from_index,
    terminate_process_tree,
    wait_until,
    write_catalog_config,
)
from tools.anti_trick_gate_spec.fixtures import _win32_descendant_pids

pytestmark = [pytest.mark.e2e]

NARRATIVE_BATCH = "company_wiki.automation.narrative_batch_cli"
STALE_FINISH_PROBE = Path(__file__).resolve().parent / "fixtures" / "p5_stale_finish_probe.py"
STUB_KEY_ENV = "CWP_P5_STUB_MODEL_KEY"
STUB_KEY = "p5-d3-local-stub-key"

DOCUMENTS = {
    "annual-report-2025.html": (
        "<html><head><title>ACME 2025 annual report</title></head><body>"
        "<h1>ACME 2025 annual report</h1>"
        "<p>Revenue for fiscal 2025 was 123 million CNY, up 12 percent year on year.</p>"
        "<p>Gross margin improved to 41 percent on a richer product mix.</p>"
        "</body></html>\n"
    ),
    "board-notice.md": "# ACME board notice\n\nThe annual general meeting is on 20 March 2026.\n",
    "shareholder-letter.md": "# ACME shareholder letter\n\nWe returned 40 million CNY to shareholders.\n",
}


def _project(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", DOCUMENTS)
    return project, project / "config" / "source_catalog.yaml", p5_environment(tmp_path / "env")


def _scan_report(config: Path, project: Path, environment: dict[str, str]) -> dict[str, object]:
    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 0, decode(done.stderr)
    return json_stdout(done)


def _descendant_pids(root_pid: int) -> set[int]:
    if IS_WINDOWS:
        return _win32_descendant_pids(root_pid) - {root_pid}
    done = subprocess.run(
        ["ps", "-eo", "pid=,ppid="],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return set()
    children_by_parent: dict[int, set[int]] = {}
    for line in done.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children_by_parent.setdefault(int(parts[1]), set()).add(int(parts[0]))
    found: set[int] = set()
    frontier = [root_pid]
    while frontier:
        parent = frontier.pop()
        for child in children_by_parent.get(parent, ()):
            if child not in found:
                found.add(child)
                frontier.append(child)
    return found


def _start_blocking_model_server() -> tuple[ThreadingHTTPServer, threading.Thread, SimpleNamespace]:
    state = SimpleNamespace(
        requests=[],
        first_received=threading.Event(),
        release_first=threading.Event(),
    )

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return

        def do_POST(self) -> None:  # noqa: N802 - http.server contract
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            state.requests.append((self.path, len(body)))
            state.first_received.set()
            state.release_first.wait(timeout=30)
            reply = b'{"error": "caller killed mid-flight"}'
            try:
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    state.endpoint = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    return server, thread, state


def test_a_killed_operation_recovers_cold_and_never_duplicates(tmp_path: Path) -> None:
    project, config, base_env = _project(tmp_path)
    environment = dict(base_env, **{STUB_KEY_ENV: STUB_KEY})
    originals = snapshot_tree(project / "companies")

    scanned = _scan_report(config, project, environment)
    assert scanned["errors"] == 0, scanned["error_details"]
    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == len(DOCUMENTS)
    target_ref = next(ref for ref in refs if ref["mime_type"] == "text/html")

    server, thread, server_state = _start_blocking_model_server()
    automation_db = project / "automation.db"
    work_dir = project / "batch-work"
    request_path = project / "batch-request.json"
    request_payload = {
        "schema_version": "narrative-batch-request/1",
        "run_id": "p5-d3-midflight-kill",
        "sources": [target_ref],
        "profile": "P2",
        "max_seconds": 60,
        "max_tokens": 200_000,
        "max_cost_usd": "2",
        "model": {
            "model_id": "stub-model",
            "endpoint": server_state.endpoint,
            "api_key_env": STUB_KEY_ENV,
            "max_output_tokens": 400,
            "timeout_seconds": 30,
            "allow_local_http": True,
        },
        "pricing": {
            "version": "p5-d3-price/1",
            "input_micro_usd_per_million_tokens": 1_000_000,
            "output_micro_usd_per_million_tokens": 2_000_000,
        },
    }
    request_path.write_text(json.dumps(request_payload), encoding="utf-8", newline="\n")

    batch_argv = [
        "--project-root", str(project),
        "--catalog-config", str(config),
        "--automation-db", str(automation_db),
        "--work-dir", str(work_dir),
        "--request", str(request_path),
    ]

    victim = subprocess.Popen(
        [sys.executable, "-B", "-m", NARRATIVE_BATCH, *batch_argv],
        cwd=str(project),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW,
        start_new_session=os.name != "nt",
    )
    descendants: set[int] = set()
    try:
        assert server_state.first_received.wait(timeout=45), (
            f"batch worker never reached loopback HTTP double; rc={victim.poll()}"
        )
        assert victim.poll() is None, "coordinator must still be in flight while HTTP is blocked"
        assert len(server_state.requests) == 1

        # Verify active SQLite lease, in-flight attempt, and reserved usage before kill.
        runs = NarrativeRunStore(automation_db)
        reserved = runs.reservations_for_run("p5-d3-midflight-kill")
        assert len(reserved) == 1, reserved
        uncertain = reserved[0]
        assert uncertain.usage_status == "reserved"
        assert uncertain.usage_settled_at is None

        store = AutomationStore(automation_db)
        in_flight = store.get_attempt(uncertain.attempt_id)
        assert in_flight is not None and in_flight.finished_at is None
        assert in_flight.lease_token

        descendants = _descendant_pids(victim.pid)
        assert descendants, "coordinator must have spawned live worker child process(es)"

        # Force-kill coordinator + process tree mid-flight.
        terminate_process_tree(victim.pid)
        victim.wait(timeout=60)
    finally:
        if victim.poll() is None:
            terminate_process_tree(victim.pid)
            victim.wait(timeout=30)
        server_state.release_first.set()

    try:
        assert wait_until(lambda: process_exited(victim.pid), timeout=30)
        assert wait_until(
            lambda: all(process_exited(pid) for pid in descendants),
            timeout=30,
        ), f"orphan grandchild PIDs survived kill: {[p for p in descendants if not process_exited(p)]}"
        assert _descendant_pids(victim.pid) == set()

        requests_before_recovery = len(server_state.requests)
        assert requests_before_recovery == 1

        # Real cold recovery in a second process on the same catalog + automation store.
        recovered = run_module(NARRATIVE_BATCH, batch_argv, cwd=project, environment=environment)
        assert recovered.returncode == 2, decode(recovered.stderr)
        result = json_stdout(recovered)
        assert result["schema_version"] == "narrative-batch-result/1"
        assert result["run_id"] == "p5-d3-midflight-kill"
        assert result["status"] == "failed", result
        (document,) = result["documents"]
        assert "MODEL_PAID_RESPONSE_UNAVAILABLE" in document["errors"], document

        # Zero duplicate requests on loopback double (delta == 0).
        assert len(server_state.requests) - requests_before_recovery == 0

        # Lease/outbox recovery settled and original uncertain state preserved as unknown.
        settled_attempt = store.get_attempt(uncertain.attempt_id)
        assert settled_attempt is not None and settled_attempt.finished_at is not None
        assert store.list_outbox_entries(status="pending") == ()
        (retained,) = runs.reservations_for_run("p5-d3-midflight-kill")
        assert retained.attempt_id == uncertain.attempt_id
        assert retained.usage_status == "unknown"
        assert retained.usage_settled_at is not None
        assert result["budget"]["unknown_reservations"] == 1
        assert result["budget"]["unsettled_reservations"] == 0

        # A third cold read also sends 0 duplicate requests.
        cold_read = run_module(NARRATIVE_BATCH, batch_argv, cwd=project, environment=environment)
        assert cold_read.returncode == 2, decode(cold_read.stderr)
        assert len(server_state.requests) - requests_before_recovery == 0

        # A late/stale worker carrying the killed attempt's lease_token & generation is fenced off.
        stale = subprocess.run(
            [
                sys.executable,
                "-B",
                str(STALE_FINISH_PROBE),
                str(automation_db),
                in_flight.attempt_id,
                in_flight.lease_token,
                str(in_flight.runtime_generation),
                "2026-12-09T12:00:00Z",
            ],
            cwd=str(project),
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
            check=False,
            creationflags=CREATE_NO_WINDOW,
        )
        assert stale.returncode == 0, decode(stale.stderr)
        fence_report = json.loads(decode(stale.stdout).strip())
        assert fence_report["fenced"] is True, fence_report
        assert fence_report["error_type"] in {
            "LeaseLostError",
            "RuntimeGenerationError",
            "RuntimeGateClosedError",
        }, fence_report
        assert runs.reservations_for_run("p5-d3-midflight-kill") == (retained,)
        assert snapshot_tree(project / "companies") == originals
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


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
