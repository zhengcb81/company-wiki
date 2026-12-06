"""B-02: one finite batch runs through injected store Protocols, not sqlite constructors.

The doubles below implement only the published store surface. They drive the
public ``run_batch_with_ports`` entry point; neither ``_run_prepared`` nor the
concrete ``AutomationStore``/``NarrativeRunStore`` constructors are patched.
"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from company_wiki.automation import narrative_batch as batch
from company_wiki.automation.models import RuntimeState, canonical_json
from company_wiki.automation.narrative_batch_ports import BatchCatalogPorts
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
from unit.test_narrative_batch import _request


class MemoryStore:
    """In-memory stand-in for the AUTO store surface used by one batch."""

    def __init__(self, gate):
        self.calls = []
        self.gate = gate
        self.events = {}

    def read_runtime_gate(self):
        self.calls.append("read_runtime_gate")
        return self.gate

    def set_runtime_gate(self, desired_state, *, updated_at, expected_generation=None):
        self.calls.append("set_runtime_gate")
        return self.gate

    def put_event(self, value):
        self.calls.append("put_event")
        self.events[value.event_id] = value
        return SimpleNamespace(value=value)

    def get_event(self, event_id):
        self.calls.append("get_event")
        return self.events.get(event_id)

    def list_jobs(self, *, status=None, job_ids=None, event_ids=None):
        self.calls.append("list_jobs")
        return ()

    def has_running_jobs_outside_scope(self, job_ids):
        self.calls.append("has_running_jobs_outside_scope")
        return False

    def list_attempts(self, job_id):
        self.calls.append("list_attempts")
        return ()

    def retry_paid_narrative_summary(self, *, run_id, job_id, request_sha256, now, expected_generation):
        self.calls.append("retry_paid_narrative_summary")
        return ()

    def list_effects(self, job_id):
        self.calls.append("list_effects")
        return ()

    def effect_ids_for_jobs(self, allowed_job_ids, *, effect_type):
        self.calls.append("effect_ids_for_jobs")
        return ()

    def effect_deliveries_for_jobs(self, job_ids):
        self.calls.append("effect_deliveries_for_jobs")
        return ()

    def list_outbox_entries(self, *, status=None, limit=100, allowed_job_ids=None):
        self.calls.append("list_outbox_entries")
        return ()


class MemoryRuns:
    """In-memory stand-in for the narrative-run store surface used by one batch."""

    def __init__(self, gate, existing_run=None):
        self.calls = []
        self.gate = gate
        self.existing_run = existing_run
        self.created = None

    def get_run(self, run_id):
        self.calls.append("get_run")
        return self.existing_run

    def job_bindings(self, run_id):
        self.calls.append("job_bindings")
        return {}

    def final_generations(self, run_id):
        self.calls.append("final_generations")
        return {}

    def activate_run(self, run_id, *, expected_generation, updated_at):
        self.calls.append("activate_run")
        return self.gate

    def reservations_for_run(self, run_id):
        self.calls.append("reservations_for_run")
        return ()

    def settle_finished_attempt_reservations(self, *, run_id, settled_at):
        self.calls.append("settle_finished_attempt_reservations")
        return ()

    def budget_snapshot(self, run_id):
        self.calls.append("budget_snapshot")
        return SimpleNamespace()

    def create_run(self, **kwargs):
        self.calls.append("create_run")
        self.created = kwargs
        return SimpleNamespace(
            run_id=kwargs["run_id"], job_ids=(), blocked=False,
            input_hash=kwargs["input_hash"],
        )

    def settle_published_summary_output(self, *, run_id, summary_job_id, verify_job_id,
                                        final_artifact, settled_at):
        self.calls.append("settle_published_summary_output")
        return None

    def block_run(self, run_id, *, error_code, updated_at):
        self.calls.append("block_run")
        return SimpleNamespace(run_id=run_id, blocked=True)


class MemoryStorePorts:
    """Pure in-memory owner for both store handles and the read-only probe."""

    def __init__(self, *, existing_run=None):
        self.calls = []
        self.gate = SimpleNamespace(
            desired_state=RuntimeState.PAUSED, control_generation=0,
        )
        self.existing_run = existing_run
        self.store = MemoryStore(self.gate)
        self.runs = MemoryRuns(self.gate, existing_run)

    def read_existing_run(self, run_id):
        self.calls.append("read_existing_run")
        return self.existing_run

    def open_existing(self):
        self.calls.append("open_existing")
        if self.existing_run is None:
            return None
        return SimpleNamespace(store=self.store, runs=self.runs)

    def open_new(self):
        self.calls.append("open_new")
        return SimpleNamespace(store=self.store, runs=self.runs)


def _harness(tmp_path, monkeypatch, *, existing_run=None):
    request = _request()
    store_ports = MemoryStorePorts(existing_run=existing_run)
    binding = batch.BatchEvents("a" * 64, (), (), {}, {}, None)
    receipt = {"run_id": request.run_id, "source": "memory-store-ports"}

    monkeypatch.setattr(
        NarrativeNormalization, "from_project",
        classmethod(lambda cls, *args, **kwargs: SimpleNamespace(snapshot=lambda: {})),
    )
    monkeypatch.setattr(
        NarrativeNormalization, "from_snapshot",
        classmethod(lambda cls, *args, **kwargs: SimpleNamespace(snapshot=lambda: {})),
    )
    monkeypatch.setattr(batch, "document_work_budget_factory", lambda: (lambda: None))
    monkeypatch.setattr(batch, "_current_sources", lambda *args, **kwargs: ((), ()))
    monkeypatch.setattr(batch, "_events_from_sources", lambda *args, **kwargs: binding)
    monkeypatch.setattr(batch, "_resume_binding", lambda *args, **kwargs: (binding, {}, ()))
    monkeypatch.setattr(batch, "_paid_summary_recovery_candidates", lambda *args: ())
    monkeypatch.setattr(
        batch, "build_batch_storage_budget",
        lambda *args, **kwargs: SimpleNamespace(owned_accounting=object(), check=lambda **kw: None),
    )
    monkeypatch.setattr(batch, "_final_documents", lambda *args, **kwargs: [
        {"status": "completed"},
    ])
    monkeypatch.setattr(batch, "_receipt", lambda *args, **kwargs: receipt)

    @contextmanager
    def open_ports(*, project_root, catalog_config_path, deadline):
        yield BatchCatalogPorts(
            reader=SimpleNamespace(),
            replay_reader=SimpleNamespace(),
            projection_loader=lambda _subject: pytest.fail("no projection in this fixture"),
            storage=SimpleNamespace(
                storage_is_within=lambda _directory: False,
                legacy_narrative_generation_directory=lambda: tmp_path / "generations",
            ),
            publication=SimpleNamespace(
                open_narrative_artifact_reader=lambda: SimpleNamespace(close=lambda: None),
                open_narrative_artifact_store=lambda **kw: pytest.fail("no jobs in this fixture"),
                operation_lock=lambda **kw: contextmanager(lambda: (yield))(),
            ),
        )

    db_path = tmp_path / "automation.db"
    kwargs = dict(
        project_root=tmp_path,
        catalog_config_path=tmp_path / "catalog.json",
        db_path=db_path,
        work_dir=tmp_path / "work",
    )
    return request, kwargs, open_ports, store_ports, receipt, binding, db_path


def test_fresh_batch_uses_injected_store_ports_without_sqlite(tmp_path, monkeypatch):
    request, kwargs, open_ports, store_ports, receipt, _binding, db_path = _harness(tmp_path, monkeypatch)

    result = batch.run_batch_with_ports(
        request, open_ports=open_ports, store_ports=store_ports, **kwargs
    )

    assert result == receipt
    assert store_ports.calls == ["read_existing_run", "open_existing", "open_new"]
    assert "create_run" in store_ports.runs.calls
    assert "read_runtime_gate" in store_ports.store.calls
    assert store_ports.runs.created["run_id"] == request.run_id
    assert not db_path.exists()


def test_resume_batch_uses_injected_store_ports_without_sqlite(tmp_path, monkeypatch):
    request = _request()
    existing = SimpleNamespace(
        run_id=request.run_id,
        binding_json=canonical_json({}),
        job_ids=(),
        blocked=False,
        input_hash="a" * 64,
    )
    _, kwargs, open_ports, store_ports, receipt, _binding, db_path = _harness(
        tmp_path, monkeypatch, existing_run=existing
    )

    result = batch.run_batch_with_ports(
        request, open_ports=open_ports, store_ports=store_ports, **kwargs
    )

    assert result == receipt
    assert store_ports.calls == ["read_existing_run", "open_existing"]
    assert "open_new" not in store_ports.calls
    assert "get_run" in store_ports.runs.calls
    assert "create_run" not in store_ports.runs.calls
    assert not db_path.exists()


def test_default_owner_still_constructs_local_sqlite_store_ports(tmp_path):
    from company_wiki.automation.narrative_batch_store_host import LocalBatchStorePorts

    db_path = tmp_path / "automation.db"
    ports = LocalBatchStorePorts(db_path)
    assert ports.read_existing_run("run-a") is None
    assert ports.open_existing() is None
    opened = ports.open_new()
    assert opened.store is not None and opened.runs is not None
    assert ports.open_existing() is not None
