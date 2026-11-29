"""Hard-killed formal coordinators leave recoverable work and charged uncertainty."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace

import pytest

from company_wiki._file_mutex import os_file_mutex
from company_wiki.automation.migrations import inspect_schema
from company_wiki.automation.models import RuntimeState
from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
from company_wiki.automation.narrative_run_store import NarrativeRunStore
from company_wiki.automation.policy import PolicyConfig
from company_wiki.automation.registry import create_default_registry
from company_wiki.automation.scheduler import AutomationScheduler
from company_wiki.automation.store import AutomationStore

from support.narrative_batch_fixtures import (
    KEY,
    KEY_ENV,
    T0,
    assert_originals_and_foreign_jobs_untouched,
    foreign_ready_jobs,
    freeze_historical_auto,
    isolated_batch_directory,
    prepare_source_catalog,
)


def _wait_until(predicate, *, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    pytest.fail("Observed process/ledger condition did not become true before timeout")


def _child_pids(parent_pid):
    """Read actual OS ancestry, without replacing the production runtime factory."""
    if os.name != "nt":
        return [
            pid
            for pid, parent, _state, _started in _posix_process_table()
            if parent == parent_pid
        ]
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    assert snapshot and snapshot != ctypes.c_void_p(-1).value
    entry = ProcessEntry()
    entry.dwSize = ctypes.sizeof(entry)
    found = []
    try:
        present = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while present:
            if entry.th32ParentProcessID == parent_pid:
                found.append(int(entry.th32ProcessID))
            present = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        return found
    finally:
        kernel.CloseHandle(snapshot)


def _posix_process_table():
    result = subprocess.run(
        ["ps", "-eo", "pid=,ppid=,stat=,lstart="],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail("Cannot inspect private test process ancestry")
    processes = []
    for line in result.stdout.splitlines():
        fields = line.strip().split(maxsplit=3)
        if len(fields) == 4:
            processes.append((int(fields[0]), int(fields[1]), fields[2], fields[3]))
    return processes


class _ObservedProcess:
    """Keep Windows handles or POSIX creation identity so PID reuse is harmless."""

    def __init__(self, pid):
        self.pid = pid
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self.kernel.OpenProcess.argtypes = (
                wintypes.DWORD,
                wintypes.BOOL,
                wintypes.DWORD,
            )
            self.kernel.OpenProcess.restype = wintypes.HANDLE
            self.kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            self.kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
            self.kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            self.handle = self.kernel.OpenProcess(
                0x00100000 | 0x1000 | 0x0001, False, pid
            )
            assert self.handle, "Cannot observe a private test child process"
        else:
            self.started = self._posix_state()[1]

    def _posix_state(self):
        for pid, _parent, state, started in _posix_process_table():
            if pid == self.pid:
                return state, started
        return None, None

    def exited(self):
        if os.name == "nt":
            return self.kernel.WaitForSingleObject(self.handle, 0) == 0
        state, started = self._posix_state()
        return state in {None, "Z", "X"} or started != self.started

    def close(self):
        try:
            if not self.exited():
                if os.name == "nt":
                    self.kernel.TerminateProcess(self.handle, 91)
                else:
                    os.kill(self.pid, signal.SIGKILL)
                _wait_until(self.exited, timeout=5)
        finally:
            if os.name == "nt":
                self.kernel.CloseHandle(self.handle)


@pytest.fixture
def interrupted_model_server(monkeypatch, hermetic_runtime):
    """Withhold the first response until the caller has actually been killed."""
    state = SimpleNamespace(
        requests=[], errors=[], first_received=Event(), release_first=Event(), fail_first_http=False, block_at=1
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                assert self.path == "/v1/chat/completions"
                assert self.headers["Authorization"] == f"Bearer {KEY}"
                body = self.rfile.read(int(self.headers["Content-Length"]))
                assert KEY.encode() not in body
                request = json.loads(body)
                assert [message["role"] for message in request["messages"]] == [
                    "system",
                    "user",
                ]
                data = json.loads(request["messages"][1]["content"])
                from support.narrative_model_request_fixture import response_draft

                assert "No translation" in request["messages"][0]["content"]
                draft = response_draft(data)
                assert draft is not None
                assert draft.get("draft", {}).get("language", data["source"]["language"]) == "en"
                state.requests.append(data)
                if len(state.requests) == state.block_at:
                    state.first_received.set()
                    assert state.release_first.wait(timeout=30)
                    if state.fail_first_http:
                        self.send_response(503)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                reply = json.dumps(
                    {
                        "model": "stub-model",
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(draft, ensure_ascii=False)
                                },
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 73, "completion_tokens": 19},
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(200)
            except Exception as exc:
                state.errors.append(type(exc).__name__)
                reply = b'{"error":"invalid local test request"}'
                self.send_response(500)
            try:
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # This is the intentionally killed caller, not a fabricated
                # successful model response or permission to refund its cost.
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = False
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01))
    thread.start()
    monkeypatch.setenv(KEY_ENV, KEY)
    state.endpoint = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    try:
        yield state
    finally:
        state.release_first.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


def _command(state, endpoint, *, selector_version=None):
    ref, _language, _kind = next(iter(state.indexed.values()))
    request = NarrativeBatchRequest.from_dict(
        {
            "schema_version": "narrative-batch-request/1",
            "run_id": "parent-kill",
            **({"selector_version": selector_version} if selector_version else {}),
            "sources": [
                {
                    "schema_version": ref.schema_version,
                    "document_id": ref.document_id,
                    "source_id": ref.source_id,
                    "content_sha256": ref.content_sha256,
                    "byte_size": ref.byte_size,
                    "mime_type": ref.mime_type,
                }
            ],
            "profile": "P2",
            "max_seconds": 30,
            "max_tokens": 200_000,
            "max_cost_usd": "2",
            "model": {
                "model_id": "stub-model",
                "endpoint": endpoint,
                "api_key_env": KEY_ENV,
                "max_output_tokens": 400,
                "timeout_seconds": 30,
                "allow_local_http": True,
            },
            "pricing": {
                "version": "fixture-price/1",
                "input_micro_usd_per_million_tokens": 1_000_000,
                "output_micro_usd_per_million_tokens": 2_000_000,
            },
        }
    )
    request_path = state.root / "request.json"
    request_path.write_text(json.dumps(request.to_dict()), encoding="utf-8")
    assert KEY not in request_path.read_text(encoding="utf-8")
    env = dict(os.environ)
    env.update(
        PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        PYTHON_DOTENV_DISABLED="1",
        RESEARCH_FEEDBACK_OUT=str(state.root / "feedback" / "intake.jsonl"),
        RESEARCH_FEEDBACK_RUN_ID="batch-recovery-native",
    )
    return [
        sys.executable,
        "-m",
        "company_wiki.automation.narrative_batch_cli",
        "--project-root",
        str(state.root),
        "--catalog-config",
        str(state.config_path),
        "--automation-db",
        str(state.store.db_path),
        "--work-dir",
        str(state.root / "run-work"),
        "--request",
        str(request_path),
    ], env


def _fresh_database_command(state, command, *, run_id, refresh=False):
    request_path = state.root / f"{run_id}.json"
    intent = json.loads((state.root / "request.json").read_text(encoding="utf-8"))
    intent["run_id"] = run_id
    if refresh:
        intent["refresh"] = True
    request_path.write_text(json.dumps(intent), encoding="utf-8")
    fresh_command = list(command)
    fresh_paths = {
        "--request": request_path,
        "--automation-db": state.root / f"{run_id}.db",
        "--work-dir": state.root / f"work-{run_id}",
    }
    for option, path in fresh_paths.items():
        fresh_command[fresh_command.index(option) + 1] = str(path)
    return fresh_command


def _upgraded_environment(root, env):
    from company_wiki.implementation_identity import code_sha256
    from integration.test_narrative_paid_equivalence import bootstrap

    runtime = Path(__file__).resolve().parents[2] / "src/company_wiki/automation/narrative_model_runtime.py"
    launch, request_marks, loaded = bootstrap(root, "upgraded-recovery", runtime, change=True)
    changed = {**env, "PYTHONPATH": str(launch) + os.pathsep + env["PYTHONPATH"]}
    return changed, request_marks, loaded, code_sha256(runtime, universal_newlines=True)


def _assert_no_upgraded_call(proof):
    if proof is None:
        return
    _env, request_marks, loaded, original_sha256 = proof
    assert json.loads(loaded.read_text(encoding="utf-8"))["runtime_sha256"] != original_sha256
    assert not request_marks.exists()


@pytest.mark.parametrize("implementation_changed", [False, True], ids=["same", "upgraded"])
def test_killed_coordinator_recovers_the_original_unconfirmed_request_without_resend(
    tmp_path_factory,
    interrupted_model_server,
    implementation_changed,
):
    with isolated_batch_directory(tmp_path_factory) as root:
        state = prepare_source_catalog(root, one_source=True)
        coordinator = None
        children = []
        try:
            state.store = AutomationStore(root / "automation.db")
            state.store.set_runtime_gate(RuntimeState.ENABLED, updated_at=T0)
            scheduler = AutomationScheduler(
                state.store,
                create_default_registry(),
                PolicyConfig(allow_llm=True, allow_network=True),
            )
            state.outside = foreign_ready_jobs(state, state.store, scheduler)
            state.store.set_runtime_gate(RuntimeState.PAUSED, updated_at=T0)
            originals = {
                path: path.read_bytes()
                for path in (root / "companies").rglob("*")
                if path.is_file()
            }
            originals[state.config_path] = state.config_path.read_bytes()
            command, env = _command(
                state, interrupted_model_server.endpoint,
                selector_version="0.9.0" if implementation_changed else None,
            )
            proof = _upgraded_environment(root, env) if implementation_changed else None
            coordinator = subprocess.Popen(
                command,
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert interrupted_model_server.first_received.wait(timeout=25), (
                "Formal CLI never reached the first HTTP POST"
            )
            assert coordinator.poll() is None
            runs = NarrativeRunStore(state.store.db_path)
            reserved = runs.reservations_for_run("parent-kill")
            assert len(reserved) == 1 and reserved[0].usage_status == "reserved"
            uncertain = reserved[0]
            assert (
                uncertain.usage_settled_at is None and uncertain.response_sha256 is None
            )
            initial_budget = runs.budget_snapshot("parent-kill")
            assert initial_budget.charged_tokens == uncertain.reserved_tokens > 0
            assert initial_budget.charged_micro_usd == uncertain.reserved_micro_usd > 0
            attempt = state.store.get_attempt(uncertain.attempt_id)
            assert attempt is not None and attempt.finished_at is None
            children = [_ObservedProcess(pid) for pid in _child_pids(coordinator.pid)]
            assert len(children) >= 2 and all(not child.exited() for child in children)
            coordinator.kill()
            coordinator.wait(timeout=5)
            _wait_until(lambda: all(child.exited() for child in children), timeout=8)
            cold = subprocess.run(
                [sys.executable, "-m", "company_wiki.runtime_trace", "--run-id", "batch-recovery-native"],
                cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
            )
            events = json.loads(cold.stdout)["events"]
            ready = {event["attempt_id"] for event in events
                     if event["operation"] == "worker-process" and event["step"] == "poll"
                     and event["status"] == "started"}
            interrupted = [event["attempt_id"] for event in events
                           if event["operation"] == "worker-process" and event["step"] == "exit"
                           and event["status"] == "interrupted"]
            assert len(ready) == 2 and sorted(ready) == sorted(interrupted)
            assert KEY.encode() not in cold.stdout + cold.stderr
            killed_stdout, killed_stderr = coordinator.communicate(timeout=5)
            assert (
                coordinator.returncode != 0
                and KEY.encode() not in killed_stdout + killed_stderr
            )
            # Acquire the actual OS mutex after death, rather than deleting a
            # lock file or forging an ownership receipt.
            with os_file_mutex(
                state.store.db_path.with_name("automation.db.batch-owner.lock"),
                timeout_seconds=0.2,
            ):
                pass
            assert runs.reservations_for_run("parent-kill") == reserved
            assert_originals_and_foreign_jobs_untouched(state, originals)
            # Another entrypoint with a fresh AUTO cannot bypass the origin's
            # actually sent, still-reserved attempt after its process disappeared.
            foreign_command = _fresh_database_command(state, command, run_id="other-after-kill")
            foreign = subprocess.run(
                foreign_command,
                cwd=root,
                env=proof[0] if proof else env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )
            refused = json.loads(foreign.stdout)
            assert (
                foreign.returncode == 2
                and refused["error"] == "BATCH_GENERATION_RECOVERY_REQUIRED"
            ), refused
            assert len(interrupted_model_server.requests) == 1
            assert runs.reservations_for_run("parent-kill") == reserved
            assert not (root / "other-after-kill.db").exists()
            _assert_no_upgraded_call(proof)
            from integration.test_narrative_generation_reuse import record_proof

            record_proof(
                "post-kill-other-db-refused",
                interrupted_model_server,
                refused,
                extra={
                    "new_auto_created": False,
                    "object_count_before_owner_recovery": len(
                        list(
                            (state.catalog.config.catalog_dir / "objects").rglob(
                                "*.json"
                            )
                        )
                    ),
                },
            )
            interrupted_model_server.release_first.set()
            resumed = subprocess.run(
                command,
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=45,
            )
            assert KEY not in resumed.stdout + resumed.stderr
            assert resumed.stdout.strip(), resumed.stderr
            result = json.loads(resumed.stdout)
            assert (
                result["schema_version"] == "narrative-batch-result/1"
                and result["run_id"] == "parent-kill"
            )
            assert result["status"] == "failed", result
            assert resumed.returncode == 2
            assert interrupted_model_server.errors == []
            assert len(interrupted_model_server.requests) == 1
            document, = result["documents"]
            assert document["document_id"] == next(iter(state.indexed))
            assert document["artifact_ref"] is None
            assert "MODEL_PAID_RESPONSE_UNAVAILABLE" in document["errors"]
            retained, = runs.reservations_for_run("parent-kill")
            completed_attempt = state.store.get_attempt(uncertain.attempt_id)
            assert completed_attempt is not None and completed_attempt.finished_at is not None
            assert retained.attempt_id == uncertain.attempt_id
            assert retained.usage_status == "unknown" and retained.usage_settled_at is not None
            assert retained.request_sha256 == uncertain.request_sha256
            assert retained.response_sha256 is None and retained.paid_response_json is None
            assert retained.charged_tokens == uncertain.reserved_tokens
            assert retained.charged_micro_usd == uncertain.reserved_micro_usd
            assert result["budget"] == {
                "tokens": initial_budget.charged_tokens,
                "estimated_micro_usd": initial_budget.charged_micro_usd,
                "unknown_reservations": 1,
                "unsettled_reservations": 0,
            }
            assert not list((state.catalog.config.catalog_dir / "objects").rglob("*.json"))
            record_proof(
                "post-kill-owner-original-charge-unknown",
                interrupted_model_server,
                result,
                extra={"attempt_id": retained.attempt_id, "receipt_recoverable": False},
            )

            # The original entrypoint remains readable after the recovery run.
            # Neither its cold read nor another implicit run may silently buy a
            # replacement for the unconfirmed request.
            cold_read = subprocess.run(
                command, cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
                timeout=15,
            )
            assert cold_read.returncode == resumed.returncode
            durable = json.loads(cold_read.stdout)
            assert durable["documents"] == result["documents"] and durable["budget"] == result["budget"]
            foreign_after_recovery = subprocess.run(
                foreign_command, cwd=root, env=proof[0] if proof else env,
                capture_output=True, text=True, encoding="utf-8", timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            refused_after_recovery = json.loads(foreign_after_recovery.stdout)
            assert len(interrupted_model_server.requests) == 1, refused_after_recovery
            assert refused_after_recovery["error"] == "BATCH_GENERATION_RECOVERY_REQUIRED"
            _assert_no_upgraded_call(proof)
            assert not (root / "other-after-kill.db").exists()
            assert runs.reservations_for_run("parent-kill") == (retained,)
            assert_originals_and_foreign_jobs_untouched(
                state, originals, output=resumed.stdout + resumed.stderr + cold_read.stderr
            )
            assert state.store.list_outbox_entries(status="pending") == ()
        finally:
            if coordinator is not None and coordinator.poll() is None:
                coordinator.kill()
                coordinator.wait(timeout=5)
            interrupted_model_server.release_first.set()
            for child in children:
                child.close()
            state.catalog.close()


@pytest.mark.parametrize("original_schema", [None, 5, 6, 7, 8], ids=["same", "v5", "v6", "v7", "v8"])
def test_terminal_unknown_charge_does_not_become_an_implicit_new_purchase(
    tmp_path_factory, interrupted_model_server, original_schema,
):
    implementation_changed = original_schema is not None
    historical = original_schema in {5, 6, 7}
    interrupted_model_server.fail_first_http = True
    interrupted_model_server.release_first.set()
    with isolated_batch_directory(tmp_path_factory) as root:
        state = prepare_source_catalog(root, one_source=True)
        try:
            state.store = AutomationStore(root / "automation.db")
            command, env = _command(
                state, interrupted_model_server.endpoint,
                selector_version="0.9.0" if implementation_changed else None,
            )
            proof = _upgraded_environment(root, env) if implementation_changed else None

            def invoke(arguments, active_env=env):
                process = subprocess.run(
                    arguments, cwd=root, env=active_env, capture_output=True, text=True,
                    encoding="utf-8", timeout=45,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                assert KEY not in process.stdout + process.stderr
                return process.returncode, json.loads(process.stdout)

            code, original = invoke(command)
            assert code == 2 and original["status"] == "failed", original
            assert len(interrupted_model_server.requests) == 1
            runs = NarrativeRunStore(state.store.db_path)
            reservation, = runs.reservations_for_run("parent-kill")
            assert reservation.usage_status == "unknown"
            assert reservation.usage_settled_at and reservation.output_settled_at
            assert reservation.response_sha256 is None and reservation.paid_response_json is None
            original_attempt = state.store.get_attempt(reservation.attempt_id)
            assert original_attempt is not None and original_attempt.result_json
            [original_pointer] = state.catalog.legacy_narrative_generation_directory().glob("*.json")
            pointer_bytes = original_pointer.read_bytes()
            if historical:
                original_structure, original_bytes = freeze_historical_auto(state.store.db_path, original_schema)

            implicit = _fresh_database_command(state, command, run_id="implicit-recovery")
            retry_code, retry = invoke(implicit, proof[0] if proof else env)
            assert len(interrupted_model_server.requests) == 1, retry
            assert retry_code == 2 and retry["error"] == "BATCH_GENERATION_RECOVERY_REQUIRED"
            assert not (root / "implicit-recovery.db").exists()
            assert original_pointer.read_bytes() == pointer_bytes
            if historical:
                assert state.store.db_path.read_bytes() == original_bytes
                assert inspect_schema(state.store.db_path) == original_structure
                trace_cli = subprocess.run(
                    [sys.executable, "-m", "company_wiki.runtime_trace", "--run-id", "parent-kill"],
                    cwd=root, env=env, capture_output=True, check=True, timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                trace = json.loads(trace_cli.stdout)
                assert trace["status"] == "available"
                assert any(row["step"] == "original-generation-owner-required"
                           and row["related_run_id"] == "parent-kill" for row in trace["events"])
                assert any(row.get("reason") == "BATCH_GENERATION_RECOVERY_REQUIRED"
                           for row in trace["diagnostics"])
            else:
                assert runs.reservations_for_run("parent-kill") == (reservation,)
            _assert_no_upgraded_call(proof)

            refresh = _fresh_database_command(state, command, run_id="explicit-fresh", refresh=True)
            refresh_code, fresh = invoke(refresh, proof[0] if proof else env)
            assert refresh_code == 0 and fresh["status"] == "completed", fresh
            assert len(interrupted_model_server.requests) == 2
            if historical:
                assert state.store.db_path.read_bytes() == original_bytes
                assert inspect_schema(state.store.db_path) == original_structure
            else:
                assert runs.reservations_for_run("parent-kill") == (reservation,)
            assert interrupted_model_server.errors == []
        finally:
            state.catalog.close()


def test_visible_publication_does_not_release_an_interrupted_new_refresh(
    tmp_path_factory, interrupted_model_server,
):
    interrupted_model_server.block_at = 2
    with isolated_batch_directory(tmp_path_factory) as root:
        state = prepare_source_catalog(root, one_source=True)
        coordinator = None
        children = []
        try:
            state.store = AutomationStore(root / "automation.db")
            command, env = _command(state, interrupted_model_server.endpoint)

            def invoke(arguments):
                process = subprocess.run(
                    arguments, cwd=root, env=env, capture_output=True, text=True,
                    encoding="utf-8", timeout=45,
                )
                assert KEY not in process.stdout + process.stderr
                return process.returncode, json.loads(process.stdout)

            code, published = invoke(command)
            assert code == 0 and published["status"] == "completed", published
            assert len(interrupted_model_server.requests) == 1

            interrupted = _fresh_database_command(state, command, run_id="stuck-refresh", refresh=True)
            coordinator = subprocess.Popen(
                interrupted, cwd=root, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert interrupted_model_server.first_received.wait(timeout=25)
            assert coordinator.poll() is None
            children = [_ObservedProcess(pid) for pid in _child_pids(coordinator.pid)]
            assert children
            coordinator.kill()
            coordinator.communicate(timeout=5)
            _wait_until(lambda: all(child.exited() for child in children), timeout=8)
            assert len(interrupted_model_server.requests) == 2

            pointer, = (state.catalog.config.catalog_dir / "narrative-generations").glob("*.json")
            recovery = pointer.read_bytes()
            assert json.loads(recovery)["run_id"] == "stuck-refresh"
            _, cached = invoke(_fresh_database_command(state, command, run_id="cold-visible"))
            artifact = published["documents"][0]["artifact_ref"]
            assert cached["status"] == "completed" and cached["documents"][0]["artifact_ref"] == artifact
            assert cached["budget"]["tokens"] == 0 and len(interrupted_model_server.requests) == 2
            interrupted_model_server.release_first.set()

            third = _fresh_database_command(state, command, run_id="second-refresh", refresh=True)
            code, refused = invoke(third)
            assert len(interrupted_model_server.requests) == 2, refused
            assert code == 2 and refused["error"] == "BATCH_GENERATION_RECOVERY_REQUIRED"
            assert pointer.read_bytes() == recovery
            assert not (root / "second-refresh.db").exists()
            assert interrupted_model_server.errors == []
        finally:
            if coordinator is not None and coordinator.poll() is None:
                coordinator.kill()
                coordinator.wait(timeout=5)
            interrupted_model_server.release_first.set()
            for child in children:
                child.close()
            state.catalog.close()
