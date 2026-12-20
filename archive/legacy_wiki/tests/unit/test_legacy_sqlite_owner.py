"""Native SQLite proofs for the retained legacy stores."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from company_wiki.app.legacy_deployment import create_deployment_manager
from company_wiki.domain import AnswerState, Question, SourceKind
from company_wiki.catalog_storage import QuestionRegistry, RunStore, SourceRegistry
from company_wiki.catalog_storage import Job, SchedulerDB, WriteMode


@pytest.mark.parametrize("store_type", [QuestionRegistry, RunStore, SourceRegistry, SchedulerDB])
def test_cold_readonly_legacy_does_not_bootstrap_absent_file(tmp_path, store_type):
    database = tmp_path / "不存在 # 100%.db"
    with pytest.raises(sqlite3.OperationalError):
        store_type(database, read_only=True)
    assert not database.exists()


def _seed(store, raw):
    if isinstance(store, QuestionRegistry):
        store.add(Question(id="question", text="原问题", owner="原发行人"))
    elif isinstance(store, RunStore):
        store.create_run("source", "v1", run_id="run")
        store.log_cost("run", 0.25)
    elif isinstance(store, SourceRegistry):
        store.register(raw, SourceKind.REGULATORY)
    else:
        store.create_job(Job(job_id="job", job_type="collect"))
        store.set_write_mode(WriteMode.FULL)


@pytest.mark.parametrize("store_type", [QuestionRegistry, RunStore, SourceRegistry, SchedulerDB])
def test_cold_legacy_reads_preserve_original_database_and_enforce_native_readonly(tmp_path, store_type):
    database = tmp_path / "原账本 # 100%.db"
    raw = tmp_path / "原文.txt"
    raw.write_text("original fixture", encoding="utf-8")
    original = store_type(database)
    _seed(original, raw)
    if not isinstance(original, SchedulerDB):
        original.close()
    before = database.read_bytes()
    before_mtime = database.stat().st_mtime_ns

    cold = store_type(database, read_only=True)
    if isinstance(cold, QuestionRegistry):
        assert cold.get("question").answer_state is AnswerState.UNANSWERED
    elif isinstance(cold, RunStore):
        assert cold.get_run("run")["source_id"] == "source"
        assert cold.get_total_cost("run") == 0.25
    elif isinstance(cold, SourceRegistry):
        assert cold.get_by_path(str(raw)).source_kind is SourceKind.REGULATORY
    else:
        assert cold.get_job("job").job_type == "collect"
        assert cold.get_write_mode() is WriteMode.FULL
    with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
        _seed(cold, raw)
    if not isinstance(cold, SchedulerDB):
        cold.close()
    assert database.read_bytes() == before
    assert database.stat().st_mtime_ns == before_mtime


@pytest.mark.parametrize("entrypoint", ["scheduler_read", "deployment_write"])
def test_legacy_existing_operation_does_not_recreate_disappeared_ledger(tmp_path, entrypoint):
    database = tmp_path / "scheduler.sqlite"
    original = tmp_path / "original.sqlite"
    scheduler = SchedulerDB(database)
    scheduler.create_job(Job(job_id="job", job_type="collect"))
    scheduler.log_budget_usage("job", 3, 0.125)
    deployment = create_deployment_manager(database)
    before = database.read_bytes()
    database.rename(original)

    with pytest.raises(sqlite3.OperationalError):
        if entrypoint == "scheduler_read":
            scheduler.get_budget_usage("job")
        else:
            deployment.activate_kill_switch("fixture")
    assert not database.exists()
    assert original.read_bytes() == before
    old = SchedulerDB(original)
    assert old.get_budget_usage("job") == {"total_tokens": 3, "total_cost_usd": 0.125}


def test_duplicate_legacy_delivery_releases_write_lock_without_charging_again(tmp_path: Path):
    database = tmp_path / "runs.db"
    with closing(RunStore(database)) as store:
        run = store.create_run("source", "v1", run_id="run")
        store.log_cost(run, 0.25)
        first = store.create_delivery(run, "patch", "company", "page", idempotency_key="receipt")
        again = store.create_delivery(run, "patch", "company", "page", idempotency_key="receipt")
        assert first == again
        with closing(sqlite3.connect(database, timeout=0.05)) as peer, peer:
            peer.execute("UPDATE runs SET status='completed' WHERE run_id=?", (run,))
        assert store.get_run(run)["status"] == "completed"
        assert store.get_total_cost(run) == 0.25
