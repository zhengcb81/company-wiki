"""A model attempt has durable admission and accounting around one call."""

from types import SimpleNamespace
from dataclasses import replace

import pytest

from company_wiki.automation.models import HandlerOutcome
from company_wiki.automation.narrative_http_model import (
    ModelCredentialsError,
    ModelHTTPError,
    ModelOutputTruncatedError,
)
from company_wiki.automation.narrative_model import (
    ModelRateLimitError,
    ModelTimeoutError,
    NarrativeModelRequest,
    NarrativeModelResponse,
)
from company_wiki.automation.narrative_model_caller import NarrativeBudgetCallError


REQUEST = NarrativeModelRequest("1.1.0", "data only", "{}", "a" * 64)


class Ledger:
    def __init__(self):
        self.events = []
        self.may_send = True
        self.fail_reserve = False
        self.settlements = []
        self.fail_settle = False

    def get_run(self, run_id):
        return SimpleNamespace(
            model_id="model",
            prompt_version="1.1.0",
            pricing_version="rates/1",
            blocked=False,
        )

    def model_attempts_for_job(self, *, run_id, job_id):
        return ()

    def reserve_model_attempt(self, **arguments):
        self.events.append(("reserve", arguments))
        if self.fail_reserve:
            from company_wiki.automation.narrative_run_store import RunBudgetExceededError

            raise RunBudgetExceededError("test budget exhausted")
        return SimpleNamespace(
            may_send_http=self.may_send, record=self._record(100, 30)
        )

    def settle_model_usage(self, **arguments):
        if self.fail_settle:
            raise OSError("test SQLite unavailable")
        self.events.append(("settle", arguments))
        self.settlements.append(arguments)
        usage = arguments["usage"]
        return self._record(
            100 if usage is None else usage.total_tokens, 30 if usage is None else 12
        )

    def settle_output(self, **arguments):
        self.events.append(("output", arguments))

    def block_run(self, run_id, **arguments):
        self.events.append(("block", arguments))

    @staticmethod
    def _record(tokens, cost):
        return SimpleNamespace(charged_tokens=tokens, charged_micro_usd=cost)


class Model:
    model_id = "model"
    max_output_tokens = 20

    def __init__(self, ledger, *, error=None, actual_model="model"):
        self.ledger, self.error, self.actual_model = ledger, error, actual_model
        self.calls = 0

    def request_bytes(self, request):
        return b"exact-provider-body"

    def generate(self, request):
        self.calls += 1
        self.ledger.events.append(("http", {}))
        if self.error:
            raise self.error
        return NarrativeModelResponse(
            "http",
            self.actual_model,
            request.prompt_version,
            b"invalid draft JSON",
            50,
            10,
            18,
        )


def _context():
    return SimpleNamespace(
        job=SimpleNamespace(job_id="summary-1"),
        attempt=SimpleNamespace(
            attempt_id="attempt-1",
            lease_token="lease-1",
            runtime_generation=7,
        ),
        checkpoint=lambda: None,
    )


def _caller(ledger, model):
    from company_wiki.automation.narrative_model_caller import BudgetedNarrativeCaller

    return BudgetedNarrativeCaller(
        store=ledger, run_id="run-1", model=model, clock=lambda: "2026-10-03T16:00:00Z"
    )


def test_reserve_then_http_then_settle_even_when_draft_bytes_are_invalid():
    ledger = Ledger()
    model = Model(ledger)
    response, metrics = _caller(ledger, model).generate(_context(), REQUEST)
    assert [event for event, _ in ledger.events] == ["reserve", "http", "settle"]
    admission = ledger.events[0][1]
    assert (
        admission["attempt_id"] == "attempt-1" and admission["runtime_generation"] == 7
    )
    assert admission["input_tokens_bound"] == len(model.request_bytes(REQUEST)) + 128
    assert admission["max_output_tokens"] == 20
    assert (metrics.tokens, metrics.cost_usd, metrics.duration_ms) == (60, 0.000012, 18)
    assert response.response_bytes == b"invalid draft JSON"
    assert ledger.settlements[0]["response_sha256"] == response.response_sha256


def test_reservation_hash_binds_local_citation_mapping_even_for_identical_http_body():
    hashes = []
    for request in (REQUEST, replace(REQUEST, input_sha256="b" * 64)):
        ledger = Ledger()
        model = Model(ledger)
        _caller(ledger, model).generate(_context(), request)
        hashes.append(ledger.events[0][1]["request_sha256"])
    assert hashes[0] != hashes[1]


def test_malformed_response_still_settles_valid_usage_and_carries_static_diagnostic():
    from company_wiki.automation.narrative_http_model import ModelEnvelopeError

    ledger = Ledger()
    model = Model(ledger, error=ModelEnvelopeError("empty_content", input_tokens=50,
        output_tokens=10, duration_ms=18, http_status=200))
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    error = caught.value
    assert error.code == "MODEL_RESPONSE_INVALID"
    assert ledger.settlements[0]["usage"].total_tokens == 60
    assert (error.metrics.tokens, error.metrics.duration_ms) == (60, 18)
    assert error.http_status == 200 and error.response_stage == "empty_content"
    assert error.provider_code is None and model.calls == 1


def test_http_transport_failure_is_not_mislabeled_as_invalid_provider_response():
    from company_wiki.automation.narrative_model import ModelResponseError

    ledger = Ledger()
    model = Model(ledger, error=ModelResponseError("MODEL_HTTP_TRANSPORT"))
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)

    error = caught.value
    assert error.code == "MODEL_HTTP_TRANSPORT"
    assert error.outcome is HandlerOutcome.TERMINAL_FAILURE
    assert ledger.settlements[0]["usage"] is None
    assert ledger.settlements[0]["error_code"] == "MODEL_HTTP_TRANSPORT"
    assert error.metrics.tokens == 100
    assert model.calls == 1


@pytest.mark.parametrize("case", ["denied", "duplicate"])
def test_admission_failure_never_calls_model(case):
    ledger = Ledger()
    ledger.fail_reserve = case == "denied"
    ledger.may_send = case != "duplicate"
    model = Model(ledger)
    with pytest.raises(
        NarrativeBudgetCallError,
        match="MODEL_BUDGET_DENIED|MODEL_REQUEST_ALREADY_RESERVED",
    ):
        _caller(ledger, model).generate(_context(), REQUEST)
    assert model.calls == 0
    assert not ledger.settlements


def test_timeout_keeps_unknown_usage_and_does_not_erase_the_reservation():
    ledger = Ledger()
    model = Model(ledger, error=ModelTimeoutError("timeout"))
    with pytest.raises(NarrativeBudgetCallError, match="MODEL_TIMEOUT") as error:
        _caller(ledger, model).generate(_context(), REQUEST)
    assert ledger.settlements[0]["usage"] is None
    assert ledger.settlements[0]["error_code"] == "MODEL_TIMEOUT"
    assert error.value.metrics.tokens == 100
    assert model.calls == 1


def test_credentials_failure_is_known_zero_without_saving_error_text():
    ledger = Ledger()
    model = Model(ledger, error=ModelCredentialsError("MODEL_KEY_MISSING"))
    with pytest.raises(NarrativeBudgetCallError, match="MODEL_CREDENTIALS_INVALID"):
        _caller(ledger, model).generate(_context(), REQUEST)
    assert ledger.settlements[0]["usage"].total_tokens == 0
    assert (
        ledger.events[-1][0] == "output" and ledger.events[-1][1]["output_bytes"] == 0
    )


def test_provider_model_change_is_charged_before_blocking_future_calls():
    ledger = Ledger()
    model = Model(ledger, actual_model="unrequested-model")
    with pytest.raises(NarrativeBudgetCallError, match="MODEL_ID_CHANGED"):
        _caller(ledger, model).generate(_context(), REQUEST)
    assert [event for event, _ in ledger.events][-2:] == ["settle", "block"]


def test_truncated_reply_keeps_known_usage_and_only_static_error_metadata():
    ledger = Ledger()
    error = ModelOutputTruncatedError(
        model_id="model", input_tokens=9, output_tokens=20, duration_ms=13
    )
    model = Model(ledger, error=error)
    with pytest.raises(
        NarrativeBudgetCallError, match="MODEL_OUTPUT_TRUNCATED"
    ) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    assert ledger.settlements[0]["usage"].total_tokens == 29
    assert caught.value.metrics.duration_ms == 13
    assert ledger.settlements[0]["response_sha256"] is None


def test_settlement_storage_failure_retains_nonzero_reserved_metrics():
    ledger = Ledger()
    ledger.fail_settle = True
    model = Model(ledger)
    with pytest.raises(
        NarrativeBudgetCallError, match="MODEL_BUDGET_STORE_FAILURE"
    ) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    assert caught.value.metrics.tokens == 100
    assert caught.value.metrics.cost_usd == 0.000030
    assert model.calls == 1


def test_http_client_error_is_terminal_and_settles_unknown_at_the_reservation_bound():
    ledger = Ledger()
    model = Model(ledger, error=ModelHTTPError(400))
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    error = caught.value
    assert error.code == "MODEL_HTTP_CLIENT_ERROR"
    assert error.outcome is HandlerOutcome.TERMINAL_FAILURE
    assert type(error.http_status) is int and error.http_status == 400
    assert str(error) == "MODEL_HTTP_CLIENT_ERROR"
    assert ledger.settlements[0]["usage"] is None
    assert ledger.settlements[0]["error_code"] == "MODEL_HTTP_CLIENT_ERROR"
    assert ledger.settlements[0]["response_sha256"] is None
    assert (error.metrics.tokens, error.metrics.cost_usd) == (100, 0.000030)
    assert model.calls == 1


def test_http_server_error_is_retryable_and_keeps_unknown_usage_charged():
    ledger = Ledger()
    model = Model(ledger, error=ModelHTTPError(503))
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    error = caught.value
    assert error.code == "MODEL_HTTP_SERVER_ERROR"
    assert error.outcome is HandlerOutcome.RETRYABLE
    assert type(error.http_status) is int and error.http_status == 503
    assert ledger.settlements[0]["usage"] is None
    assert ledger.settlements[0]["error_code"] == "MODEL_HTTP_SERVER_ERROR"
    assert error.metrics.tokens == 100
    assert model.calls == 1


def test_rate_limit_settles_zero_known_usage_and_allows_clean_retry():
    ledger = Ledger()
    model = Model(ledger, error=ModelRateLimitError("MODEL_RATE_LIMIT"))
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    error = caught.value
    assert error.code == "MODEL_RATE_LIMIT"
    assert error.outcome is HandlerOutcome.RETRYABLE
    assert error.http_status is None
    assert ledger.settlements[0]["usage"].total_tokens == 0
    assert ledger.settlements[0]["error_code"] == "MODEL_RATE_LIMIT"
    assert error.metrics.tokens == 0
    assert model.calls == 1


def test_rate_limit_attempt_1_does_not_trigger_paid_response_unavailable_on_attempt_2(tmp_path):
    """Regression: HTTP 429 on attempt 1 must NOT turn attempt 2 into MODEL_PAID_RESPONSE_UNAVAILABLE."""
    from company_wiki.automation.models import (
        Event,
        HandlerError,
        HandlerMetrics,
        HandlerResult,
        Job,
        JobStatus,
        RiskClass,
        RuntimeState,
        make_job_key,
    )
    from company_wiki.automation.narrative_model_caller import BudgetedNarrativeCaller
    from company_wiki.automation.narrative_paid_response import PaidResponseArtifacts
    from company_wiki.automation.narrative_run_store import NarrativeRunStore
    from company_wiki.automation.store import AutomationStore
    from company_wiki.source_catalog.narrative_artifact_store import (
        LocalNarrativeObjectStore,
    )

    t0, t1, t2 = "2026-12-18T00:00:00Z", "2026-12-18T00:00:10Z", "2026-12-18T00:05:00Z"
    auto = AutomationStore(tmp_path / "auto.sqlite3")
    auto.put_event(
        Event("ev-429", "source.revision_registered", "source_revision", "item-429", "b" * 64, "{}", "p", t0, t0)
    )
    auto.put_job(
        Job(
            "summary-1",
            make_job_key("source.narrative_summarize", "source_revision", "item-429", "b" * 64, "p", "1"),
            "source.narrative_summarize",
            "source_revision",
            "item-429",
            "b" * 64,
            "p",
            "1",
            RiskClass.LOW,
            JobStatus.READY,
            10,
            t0,
            2,
            "ev-429",
            t0,
            t0,
            None,
            None,
        )
    )
    gen = auto.set_runtime_gate(RuntimeState.ENABLED, updated_at=t0).control_generation
    store = NarrativeRunStore(auto.db_path)
    store.create_run(
        run_id="run-429",
        input_hash="a" * 64,
        job_ids=("summary-1",),
        model_id="model",
        prompt_version="1.1.0",
        pricing_version="rates/1",
        input_micro_usd_per_million_tokens=300_000,
        output_micro_usd_per_million_tokens=1_200_000,
        max_tokens=100_000,
        max_micro_usd=1_000_000,
        max_output_bytes=2 * 1024 * 1024,
        created_at=t0,
    )
    paid = PaidResponseArtifacts(
        LocalNarrativeObjectStore(tmp_path / "paid"),
        max_response_bytes=65_536,
    )

    class TwoAttemptRateLimitModel:
        adapter_id = "test-http/1"
        model_id = "model"
        max_output_tokens = 20

        def __init__(self):
            self.calls = 0

        def request_bytes(self, request):
            return b"exact-provider-body"

        def generate(self, request, *, response_sink=None):
            self.calls += 1
            raise ModelRateLimitError("MODEL_RATE_LIMIT")

    model = TwoAttemptRateLimitModel()
    caller = BudgetedNarrativeCaller(
        store=store,
        run_id="run-429",
        model=model,
        paid_responses=paid,
        clock=lambda: t1,
    )

    # Attempt 1: hits HTTP 429 -> settles 0 tokens, RETRYABLE, never triggers _recover error on Attempt 2
    claim1 = auto.claim_next_ready(
        worker_id="w1",
        attempt_id="attempt-1",
        lease_token="lease-1",
        now=t1,
        lease_until=t2,
        expected_generation=gen,
        allowed_job_ids=("summary-1",),
    )
    assert claim1 is not None
    with pytest.raises(NarrativeBudgetCallError) as caught1:
        caller.generate(SimpleNamespace(job=claim1.job, attempt=claim1.attempt, checkpoint=lambda: None), REQUEST)
    assert caught1.value.code == "MODEL_RATE_LIMIT"
    assert caught1.value.outcome is HandlerOutcome.RETRYABLE
    assert caught1.value.metrics.tokens == 0
    assert caught1.value.metrics.cost_usd == 0.0

    # Complete Attempt 1 as retryable and claim Attempt 2 on the same job
    auto.finish_attempt(
        attempt_id=claim1.attempt.attempt_id,
        lease_token=claim1.attempt.lease_token,
        runtime_generation=gen,
        finished_at=t1,
        result=HandlerResult(
            outcome=HandlerOutcome.RETRYABLE,
            result={},
            artifacts=(),
            effects=(),
            metrics=HandlerMetrics(0, 0.0, 0),
            error=HandlerError("MODEL_RATE_LIMIT", "MODEL_RATE_LIMIT"),
        ),
        retry_not_before=t1,
    )
    auto.promote_ready_jobs(now=t1, allowed_job_ids=("summary-1",))
    claim2 = auto.claim_next_ready(
        worker_id="w1",
        attempt_id="attempt-2",
        lease_token="lease-2",
        now=t1,
        lease_until=t2,
        expected_generation=gen,
        allowed_job_ids=("summary-1",),
    )
    assert claim2 is not None
    with pytest.raises(NarrativeBudgetCallError) as caught2:
        caller.generate(SimpleNamespace(job=claim2.job, attempt=claim2.attempt, checkpoint=lambda: None), REQUEST)
    assert caught2.value.code == "MODEL_RATE_LIMIT"
    assert caught2.value.outcome is HandlerOutcome.RETRYABLE
    assert caught2.value.metrics.tokens == 0
    assert caught2.value.metrics.cost_usd == 0.0

    assert model.calls == 2
    snap = store.budget_snapshot("run-429")
    assert snap.charged_tokens == 0
    assert snap.charged_micro_usd == 0
    assert snap.unknown_reservations == 0


@pytest.mark.parametrize("failed", [False, True])
def test_reasoning_usage_survives_budget_caller_without_double_charge(failed):
    ledger = Ledger()
    model = Model(ledger)
    if failed:
        model.error = ModelOutputTruncatedError(
            model_id="model", input_tokens=50, output_tokens=10, duration_ms=18,
            reasoning_tokens=7,
        )
        with pytest.raises(NarrativeBudgetCallError) as caught:
            _caller(ledger, model).generate(_context(), REQUEST)
        metrics = caught.value.metrics
    else:
        response = NarrativeModelResponse("http", "model", REQUEST.prompt_version, b"{}",
                                          50, 10, 18, reasoning_tokens=7)
        model.generate = lambda request: response
        _, metrics = _caller(ledger, model).generate(_context(), REQUEST)
    assert ledger.settlements[0]["usage"].total_tokens == 60
    assert metrics.tokens == 60
    assert metrics.reasoning_tokens == 7
    assert metrics.usage_diagnostic is None


@pytest.mark.parametrize("error_type,expected,outcome", [
    ("budget", "MODEL_BUDGET_DENIED", HandlerOutcome.TERMINAL_FAILURE),
    ("binding", "MODEL_RUN_BINDING_CONFLICT", HandlerOutcome.TERMINAL_FAILURE),
    ("scope", "MODEL_RUN_SCOPE_MISMATCH", HandlerOutcome.TERMINAL_FAILURE),
    ("storage", "MODEL_ADMISSION_UNAVAILABLE", HandlerOutcome.RETRYABLE),
    ("invalid", "MODEL_ADMISSION_INVALID", HandlerOutcome.TERMINAL_FAILURE),
])
def test_actual_admission_error_is_not_mislabeled_as_budget_exhaustion(error_type, expected, outcome):
    from company_wiki.automation.narrative_run_store import RunBudgetExceededError, RunConflictError, RunScopeError
    error = {"budget": RunBudgetExceededError, "binding": RunConflictError, "scope": RunScopeError,
             "storage": OSError, "invalid": ValueError}[error_type]
    ledger = Ledger()
    def refuse(**arguments):
        raise error("sensitive diagnostic must not escape")
    ledger.reserve_model_attempt = refuse
    model = Model(ledger)
    with pytest.raises(NarrativeBudgetCallError) as caught:
        _caller(ledger, model).generate(_context(), REQUEST)
    assert caught.value.code == expected and caught.value.outcome == outcome
    assert model.calls == 0 and not ledger.settlements
    assert "sensitive" not in str(caught.value)

def test_budgeted_caller_reads_assigned_run_without_loading_concrete_stores(tmp_path):
    """Exercise the current run decision through only its caller-side dependencies."""
    import os
    from pathlib import Path
    import subprocess
    import sys

    program = r"""
from importlib.abc import MetaPathFinder
import sys
from types import SimpleNamespace

class RejectWriterImports(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {
            "company_wiki.automation.narrative_run_store",
            "company_wiki.automation.store",
        }:
            raise AssertionError("load of a concrete store: " + fullname)

sys.meta_path.insert(0, RejectWriterImports())
from company_wiki.automation.narrative_model import NarrativeModelRequest
from company_wiki.automation.narrative_model_caller import BudgetedNarrativeCaller, NarrativeBudgetCallError

lookups = []
def get_run(run_id):
    lookups.append(run_id)
    return None

caller = BudgetedNarrativeCaller(
    run_id="owned-original",
    store=SimpleNamespace(get_run=get_run),
    model=SimpleNamespace(request_bytes=lambda request: b"{}"),
)
runtime = SimpleNamespace(attempt=object(), checkpoint=lambda: None)
request = NarrativeModelRequest("prompt-fixture", "", "{}", "a" * 64)
try:
    caller.generate(runtime, request)
except NarrativeBudgetCallError as error:
    assert error.code == "MODEL_RUN_MISSING"
    assert lookups == ["owned-original"]
else:
    raise AssertionError("missing run was not reported")
"""
    source = Path(__file__).resolve().parents[2] / "src"
    result = subprocess.run(
        [sys.executable, "-B", "-c", program], cwd=tmp_path, capture_output=True, timeout=20,
        env={**os.environ, "PYTHONPATH": str(source)},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
