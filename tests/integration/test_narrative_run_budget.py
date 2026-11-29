"""Two real model processes cannot overspend; a killed caller keeps its hold."""

from __future__ import annotations

import multiprocessing
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest


_SOCKET_CONNECT = socket.socket.connect
_SOCKET_CREATE_CONNECTION = socket.create_connection


def _reserve_in_child(
    database,
    job_id,
    attempt_id,
    lease_token,
    generation,
    barrier,
    queue,
    wait_event=None,
):
    from company_wiki.automation.narrative_run_store import (
        NarrativeRunStore,
        RunBudgetExceededError,
    )

    store = NarrativeRunStore(Path(database))
    if barrier is not None:
        barrier.wait(timeout=15)
    try:
        receipt = store.reserve_model_attempt(
            run_id="run-one",
            job_id=job_id,
            attempt_id=attempt_id,
            lease_token=lease_token,
            runtime_generation=generation,
            request_sha256="a" * 64,
            model_id="model-one",
            prompt_version="prompt-1",
            pricing_version="price-1",
            input_tokens_bound=100,
            max_output_tokens=50,
            output_bytes_bound=100,
            now="2026-10-03T10:01:00Z",
        )
    except RunBudgetExceededError:
        queue.put(("denied", attempt_id))
    else:
        queue.put(("admitted" if receipt.may_send_http else "replayed", attempt_id))
        if wait_event is not None:
            wait_event.wait(30)


def _stop(children, queue):
    for child in children:
        if child.is_alive():
            child.terminate()
        child.join(timeout=5)
        assert not child.is_alive(), "budget test leaked a child process"
    queue.close()
    queue.join_thread()


def test_two_processes_compete_for_one_atomic_reservation(tmp_path):
    from unit.test_narrative_run_store import setup_run, claim

    _, auto, budget, generation, a, b = setup_run(
        tmp_path, max_tokens=150, max_micro_usd=90, max_output_bytes=100
    )
    works = (claim(auto, generation, a), claim(auto, generation, b))
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    queue = context.Queue()
    children = [
        context.Process(
            target=_reserve_in_child,
            args=(
                str(auto.db_path),
                work.job.job_id,
                work.attempt.attempt_id,
                work.attempt.lease_token,
                generation,
                barrier,
                queue,
            ),
        )
        for work in works
    ]
    try:
        for child in children:
            child.start()
        outcomes = [queue.get(timeout=25), queue.get(timeout=25)]
        for child in children:
            child.join(timeout=5)
            assert child.exitcode == 0
    finally:
        _stop(children, queue)
    assert sorted(value[0] for value in outcomes) == ["admitted", "denied"]
    assert len(budget.reservations_for_run("run-one")) == 1
    receipt = budget.budget_snapshot("run-one")
    assert (
        receipt.charged_tokens,
        receipt.charged_micro_usd,
        receipt.charged_output_bytes,
    ) == (150, 90, 100)


def test_killed_caller_and_expired_lease_never_release_its_reservation(tmp_path):
    from unit.test_narrative_run_store import setup_run, claim, reserve

    module, auto, budget, generation, a, b = setup_run(
        tmp_path, max_tokens=150, max_micro_usd=90, max_output_bytes=100
    )
    work = claim(auto, generation, a)
    other = auto.claim_next_ready(
        worker_id="other-worker",
        attempt_id="attempt-other",
        lease_token="lease-other",
        now="2026-10-03T10:01:00Z",
        lease_until="2026-10-03T10:09:00Z",
        expected_generation=generation,
        allowed_job_ids=(b.job_id,),
    )
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    hold = context.Event()
    child = context.Process(
        target=_reserve_in_child,
        args=(
            str(auto.db_path),
            a.job_id,
            work.attempt.attempt_id,
            work.attempt.lease_token,
            generation,
            None,
            queue,
            hold,
        ),
    )
    try:
        child.start()
        assert queue.get(timeout=25)[0] == "admitted"
        child.terminate()
        child.join(timeout=5)
    finally:
        _stop([child], queue)
    auto.reap_expired_attempts(now="2026-10-03T10:03:00Z", allowed_job_ids=(a.job_id,))
    reopened = module.NarrativeRunStore(auto.db_path)
    assert reopened.budget_snapshot("run-one").charged_tokens == 150
    with pytest.raises(module.RunBudgetExceededError):
        reserve(reopened, other, now="2026-10-03T10:03:00Z")
    assert reopened.reservations_for_run("run-one")[0].usage_status == "reserved"

@pytest.mark.parametrize("sent_first", [True, False], ids=["unknown-charge", "known-unsent"])
def test_legacy_attempt_recovery_does_not_repeat_an_unconfirmed_http_request(
    tmp_path, monkeypatch, sent_first
):
    from company_wiki.automation.execution_context import JobExecutionContext
    from company_wiki.automation.models import HandlerOutcome
    from company_wiki.automation.narrative_http_model import NarrativeHTTPModel
    from company_wiki.automation.narrative_model import NarrativeModelRequest
    from company_wiki.automation.narrative_model_caller import (
        BudgetedNarrativeCaller,
        NarrativeBudgetCallError,
    )
    from unit.test_narrative_run_store import T1, T9, _retry_claim, claim, setup_run

    module, auto, budget, generation, job, _ = setup_run(
        tmp_path, max_tokens=5000, max_micro_usd=2000, max_output_bytes=100
    )
    first = claim(auto, generation, job)
    bodies = []

    class TimedProvider(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    secret_name = "CWP_LEGACY_LOOPBACK_TEST_KEY"
    if sent_first:
        monkeypatch.setenv(secret_name, "loopback-test-fixture")
    else:
        monkeypatch.delenv(secret_name, raising=False)
    request = NarrativeModelRequest("prompt-1", "Summarize the fixture", "{}", "a" * 64)
    with ThreadingHTTPServer(("127.0.0.1", 0), TimedProvider) as server:
        def allow_test_provider(sock, address):
            assert address == server.server_address
            return _SOCKET_CONNECT(sock, address)

        def connect_to_test_provider(address, *args, **kwargs):
            assert address == server.server_address
            return _SOCKET_CREATE_CONNECTION(address, *args, **kwargs)

        monkeypatch.setattr(socket.socket, "connect", allow_test_provider)
        monkeypatch.setattr(socket, "create_connection", connect_to_test_provider)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            model = NarrativeHTTPModel(
                model_id="model-one",
                endpoint=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                api_key_env=secret_name,
                max_output_tokens=20,
                timeout_seconds=5,
                allow_local_http=True,
            )

            def generate(store, work, now):
                snapshot = auto.read_execution_snapshot(work, now=now)
                context = JobExecutionContext(
                    job=snapshot.job,
                    attempt=snapshot.attempt,
                    event=snapshot.event,
                    payload={},
                    dependency_results={},
                    source_revision=None,
                    _checkpoint=lambda: None,
                )
                caller = BudgetedNarrativeCaller(
                    store=store, run_id="run-one", model=model,
                    final_output_bytes_bound=100, clock=lambda: now,
                )
                return caller.generate(context, request)

            with pytest.raises(NarrativeBudgetCallError) as original:
                generate(budget, first, T1)
            assert original.value.code == (
                "MODEL_HTTP_SERVER_ERROR" if sent_first else "MODEL_CREDENTIALS_INVALID"
            )
            assert len(bodies) == int(sent_first)
            replacement = _retry_claim(auto, generation, job, "replacement-legacy")
            assert replacement.job.job_id == first.job.job_id
            assert replacement.attempt.attempt_id != first.attempt.attempt_id
            monkeypatch.setenv(secret_name, "loopback-test-fixture")
            reopened = module.NarrativeRunStore(auto.db_path)
            before = reopened.model_attempts_for_job(run_id="run-one", job_id=job.job_id)

            with pytest.raises(NarrativeBudgetCallError) as resumed:
                generate(reopened, replacement, T9)
            assert len(bodies) == 1, "The replacement retried an already sent request"
            after = reopened.model_attempts_for_job(run_id="run-one", job_id=job.job_id)
            if sent_first:
                assert resumed.value.code == "MODEL_PAID_RESPONSE_UNAVAILABLE"
                assert resumed.value.outcome is HandlerOutcome.TERMINAL_FAILURE
                assert after == before and len(after) == 1
                assert after[0].usage_status == "unknown"
                assert reopened.budget_snapshot("run-one").charged_tokens == after[0].charged_tokens
            else:
                assert resumed.value.code == "MODEL_HTTP_SERVER_ERROR"
                assert len(after) == 2
                assert after[0] == before[0] and after[0].usage_status == "known"
                assert after[0].charged_tokens == 0 and after[1].usage_status == "unknown"
        finally:
            server.shutdown()
            thread.join(timeout=5)
            assert not thread.is_alive()
