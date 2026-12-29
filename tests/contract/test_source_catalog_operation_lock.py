"""Contracts for PID-reuse-safe Source Catalog operation locks."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading

import pytest


def _write_lock(catalog_dir: Path, payload: dict[str, object], *, mtime: float) -> Path:
    catalog_dir.mkdir(parents=True, exist_ok=True)
    path = catalog_dir / "operation.lock"
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def _identity(*, creation_time: float | None) -> dict[str, object]:
    return {
        "live": True,
        "creation_time": creation_time,
        "executable": "C:/Python/python.exe",
        "verification": "verified" if creation_time is not None else "unavailable",
    }


def test_new_lock_records_creation_identity_and_rejects_the_matching_owner(
    tmp_path, monkeypatch
):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=2_000.0),
        raising=False,
    )
    catalog_dir = tmp_path / ".source_catalog"

    with lock_module.CatalogOperationLock(catalog_dir, operation="normalize"):
        payload = json.loads((catalog_dir / "operation.lock").read_text("utf-8"))
        status = lock_module.operation_lock_status(catalog_dir)

        assert payload["process_creation_time"] == 2_000.0
        assert status["state"] == "live"
        assert status["identity_verification"] == "matched"
        assert status["process_creation_time"] == 2_000.0
        with pytest.raises(lock_module.CatalogOperationLockedError):
            with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
                pass


@pytest.mark.windows_native
@pytest.mark.skipif(os.name != "nt", reason="Win32 extended-path catalog lock contract")
def test_catalog_operation_lock_full_lifecycle_on_long_root(tmp_path, monkeypatch):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=2_000.0),
    )
    catalog_dir = tmp_path
    for index in range(4):
        catalog_dir = catalog_dir / (f"deep-{index}-" + "x" * 56)
        os.mkdir("\\\\?\\" + os.path.abspath(str(catalog_dir)))

    with lock_module.CatalogOperationLock(catalog_dir, operation="normalize"):
        assert lock_module.operation_lock_status(catalog_dir)["state"] == "live"
        with pytest.raises(lock_module.CatalogOperationLockedError):
            with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
                pytest.fail("a second owner entered a long-path operation lock")

    assert lock_module.operation_lock_status(catalog_dir)["state"] == "absent"


def test_reused_pid_with_mismatched_creation_identity_is_stale_and_replaceable(
    tmp_path, monkeypatch
):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=3_000.0),
        raising=False,
    )
    catalog_dir = tmp_path / ".source_catalog"
    _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "backfill_text_fingerprints",
            "token": "old-owner",
            "process_creation_time": 2_000.0,
        },
        mtime=2_100.0,
    )

    status = lock_module.operation_lock_status(catalog_dir)
    assert status["state"] == "stale"
    assert status["identity_verification"] == "mismatch"

    with lock_module.CatalogOperationLock(catalog_dir, operation="normalize"):
        replacement = json.loads(
            (catalog_dir / "operation.lock").read_text(encoding="utf-8")
        )
        assert replacement["token"] != "old-owner"
        assert replacement["process_creation_time"] == 3_000.0


def test_legacy_lock_is_stale_when_current_pid_started_after_lock_mtime(
    tmp_path, monkeypatch
):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=3_000.0),
        raising=False,
    )
    catalog_dir = tmp_path / ".source_catalog"
    _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "normalize",
            "token": "legacy-owner",
        },
        mtime=2_000.0,
    )

    status = lock_module.operation_lock_status(catalog_dir)
    assert status["state"] == "stale"
    assert status["identity_verification"] == "legacy_pid_reused"

    with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
        replacement = json.loads(
            (catalog_dir / "operation.lock").read_text(encoding="utf-8")
        )
        assert replacement["token"] != "legacy-owner"


def test_legacy_lock_fails_closed_when_creation_identity_is_unavailable(
    tmp_path, monkeypatch
):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=None),
        raising=False,
    )
    catalog_dir = tmp_path / ".source_catalog"
    _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "normalize",
            "token": "legacy-owner",
        },
        mtime=2_000.0,
    )

    status = lock_module.operation_lock_status(catalog_dir)
    assert status["state"] == "live"
    assert status["identity_verification"] == "legacy_unverified"
    with pytest.raises(lock_module.CatalogOperationLockedError):
        with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
            pass


def test_legacy_lock_fails_closed_when_process_predates_lock(tmp_path, monkeypatch):
    import company_wiki.source_catalog.lock as lock_module

    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=1_000.0),
    )
    catalog_dir = tmp_path / ".source_catalog"
    _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "normalize",
            "token": "legacy-owner",
        },
        mtime=2_000.0,
    )

    status = lock_module.operation_lock_status(catalog_dir)
    assert status["state"] == "live"
    assert status["identity_verification"] == "legacy_consistent"
    with pytest.raises(lock_module.CatalogOperationLockedError):
        with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
            pass


def test_stale_cleanup_never_removes_a_replaced_owner_token(tmp_path, monkeypatch):
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    path = _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "normalize",
            "token": "old-owner",
            "process_creation_time": 1_000.0,
        },
        mtime=1_100.0,
    )
    original_owner_status = lock_module._owner_status

    def replace_during_validation(lock_path, payload):
        if payload.get("token") == "old-owner":
            lock_path.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "operation": "export",
                        "token": "new-owner",
                        "process_creation_time": 3_000.0,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            return {
                "state": "stale",
                "pid": os.getpid(),
                "identity_verification": "mismatch",
                "process_creation_time": 1_000.0,
                "observed_process_creation_time": 3_000.0,
            }
        return original_owner_status(lock_path, payload)

    monkeypatch.setattr(lock_module, "_owner_status", replace_during_validation)
    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=3_000.0),
    )

    with pytest.raises(lock_module.CatalogOperationLockedError):
        with lock_module.CatalogOperationLock(catalog_dir, operation="scan"):
            pass

    assert json.loads(path.read_text(encoding="utf-8"))["token"] == "new-owner"


def test_stale_takeover_is_serialized_across_the_final_unlink(tmp_path, monkeypatch):
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    lock_path = _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "normalize",
            "token": "stale-owner",
            "process_creation_time": 1_000.0,
        },
        mtime=1_100.0,
    )
    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=3_000.0),
    )

    owner_a_at_unlink = threading.Event()
    allow_owner_a_unlink = threading.Event()
    owner_a_owned = threading.Event()
    owner_b_owned = threading.Event()
    release_owners = threading.Event()
    owner_b_done = threading.Event()
    errors: list[BaseException] = []
    original_unlink = Path.unlink
    paused = False

    def controlled_unlink(path, *args, **kwargs):
        nonlocal paused
        if (
            path == lock_path
            and threading.current_thread().name == "owner-a"
            and not paused
        ):
            paused = True
            owner_a_at_unlink.set()
            assert allow_owner_a_unlink.wait(5)
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", controlled_unlink)

    def acquire_a():
        try:
            with lock_module.CatalogOperationLock(catalog_dir, operation="scan"):
                owner_a_owned.set()
                release_owners.wait(5)
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    def acquire_b():
        try:
            with lock_module.CatalogOperationLock(catalog_dir, operation="export"):
                owner_b_owned.set()
                release_owners.wait(5)
        except lock_module.CatalogOperationLockedError:
            pass
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)
        finally:
            owner_b_done.set()

    owner_a = threading.Thread(target=acquire_a, name="owner-a")
    owner_b = threading.Thread(target=acquire_b, name="owner-b")
    owner_a.start()
    assert owner_a_at_unlink.wait(5)
    owner_b.start()

    owner_b_entered_during_takeover = owner_b_owned.wait(1)
    allow_owner_a_unlink.set()
    assert owner_a_owned.wait(5)
    release_owners.set()
    assert owner_b_done.wait(5)
    owner_a.join(5)
    owner_b.join(5)

    assert not owner_b_entered_during_takeover
    assert not owner_a.is_alive()
    assert not owner_b.is_alive()
    assert errors == []


@pytest.mark.windows_native
@pytest.mark.skipif(os.name != "nt", reason="Windows OpenProcess access-denied fast path")
def test_windows_open_process_access_denied_treats_pid_live_without_cim(monkeypatch):
    import company_wiki.source_catalog.lock as lock_module

    assert not hasattr(lock_module, "_windows_creation_time_via_cim")
    assert not hasattr(lock_module, "subprocess")

    class _FakeFn:
        argtypes = ()
        restype = None

        def __init__(self, result):
            self._result = result

        def __call__(self, *args):
            return self._result

    class _FakeKernel32:
        def __init__(self):
            self.OpenProcess = _FakeFn(0)
            self.GetExitCodeProcess = _FakeFn(0)
            self.GetProcessTimes = _FakeFn(0)
            self.QueryFullProcessImageNameW = _FakeFn(0)
            self.CloseHandle = _FakeFn(0)

    monkeypatch.setattr(lock_module.ctypes, "WinDLL", lambda *_a, **_kw: _FakeKernel32())

    monkeypatch.setattr(lock_module.ctypes, "get_last_error", lambda: 5)
    denied = lock_module._process_identity(12345)
    assert denied == {
        "live": True,
        "creation_time": None,
        "executable": None,
        "verification": "unavailable",
    }

    monkeypatch.setattr(lock_module.ctypes, "get_last_error", lambda: 87)
    missing = lock_module._process_identity(12345)
    assert missing == {
        "live": False,
        "creation_time": None,
        "executable": None,
        "verification": "not_live",
    }


@pytest.mark.windows_native
@pytest.mark.skipif(os.name != "nt", reason="Windows lock payload identity")
def test_real_windows_lock_payload_matches_the_current_process(tmp_path):
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    with lock_module.CatalogOperationLock(catalog_dir, operation="normalize"):
        payload = json.loads((catalog_dir / "operation.lock").read_text("utf-8"))
        status = lock_module.operation_lock_status(catalog_dir)

        assert isinstance(payload["process_creation_time"], float)
        assert status["state"] == "live"
        assert status["identity_verification"] == "matched"


def test_fg19_wait_timeout_seconds_validation(tmp_path):
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    for invalid in (True, False, -0.1, float("inf"), float("nan"), "1.0"):
        with pytest.raises(ValueError, match="wait_timeout_seconds"):
            lock_module.CatalogOperationLock(
                catalog_dir,
                operation="scan",
                wait_timeout_seconds=invalid,  # type: ignore[arg-type]
            )


def test_fg19_wait_timeout_seconds_waits_across_threads_and_acquires_on_release(tmp_path):
    import time
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    held = threading.Event()
    errors: list[BaseException] = []

    def holder():
        try:
            with lock_module.CatalogOperationLock(catalog_dir, operation="holder"):
                held.set()
                time.sleep(0.15)
        except BaseException as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    thread = threading.Thread(target=holder, name="fg19-holder")
    thread.start()
    assert held.wait(3.0)
    t0 = time.monotonic()
    with lock_module.CatalogOperationLock(
        catalog_dir, operation="waiter", wait_timeout_seconds=2.0
    ):
        elapsed = time.monotonic() - t0
        assert lock_module.operation_lock_status(catalog_dir)["operation"] == "waiter"
    thread.join(3.0)
    assert not errors
    assert 0.1 <= elapsed < 1.5


def test_fg19_wait_timeout_seconds_raises_when_holder_exceeds_timeout(tmp_path):
    import time
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    held = threading.Event()
    release = threading.Event()

    def holder():
        with lock_module.CatalogOperationLock(catalog_dir, operation="holder"):
            held.set()
            release.wait(3.0)

    thread = threading.Thread(target=holder, name="fg19-long-holder")
    thread.start()
    assert held.wait(3.0)
    try:
        t0 = time.monotonic()
        with pytest.raises(lock_module.CatalogOperationLockedError):
            with lock_module.CatalogOperationLock(
                catalog_dir, operation="waiter", wait_timeout_seconds=0.2
            ):
                pytest.fail("waiter should not acquire held lock")
        elapsed = time.monotonic() - t0
        assert 0.15 <= elapsed < 1.2
    finally:
        release.set()
        thread.join(3.0)


def test_fg19_same_pid_single_thread_contention_fails_immediately_without_sleeping(
    tmp_path, monkeypatch
):
    import time
    import company_wiki.source_catalog.lock as lock_module

    catalog_dir = tmp_path / ".source_catalog"
    with lock_module.CatalogOperationLock(catalog_dir, operation="outer"):
        t0 = time.monotonic()
        with pytest.raises(lock_module.CatalogOperationLockedError):
            with lock_module.CatalogOperationLock(
                catalog_dir, operation="inner", wait_timeout_seconds=15.0
            ):
                pytest.fail("same-thread contention must fail immediately")
        assert time.monotonic() - t0 < 0.5

    # Also test a legacy/synthetic lock payload without thread_id in single-threaded mode.
    monkeypatch.setattr(
        lock_module,
        "_process_identity",
        lambda _pid: _identity(creation_time=2_000.0),
    )
    monkeypatch.setattr(lock_module.threading, "active_count", lambda: 1)
    _write_lock(
        catalog_dir,
        {
            "pid": os.getpid(),
            "operation": "legacy-holder",
            "token": "legacy-tok",
            "process_creation_time": 2_000.0,
        },
        mtime=2_100.0,
    )
    t0 = time.monotonic()
    with pytest.raises(lock_module.CatalogOperationLockedError):
        with lock_module.CatalogOperationLock(
            catalog_dir, operation="scan", wait_timeout_seconds=15.0
        ):
            pytest.fail("same-PID single-thread contention must fail immediately")
    assert time.monotonic() - t0 < 0.5


def test_fg19_financial_statements_service_propagates_budget_and_waits_on_lock(
    tmp_path, monkeypatch
):
    from contextlib import closing
    import time
    import httpx
    import company_wiki.source_catalog.lock as lock_module
    from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
    from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
    from company_wiki.source_catalog.download_budget import AcquisitionBudget
    from company_wiki.source_catalog.financial_statements import contracts
    from company_wiki.source_catalog.financial_statements.hk_provider import (
        EastMoneyHKStatementsProvider,
    )
    from company_wiki.source_catalog.financial_statements.service import (
        FinancialStatementsService,
    )
    from company_wiki.source_catalog.models import CatalogConfig, RootSpec
    from company_wiki.source_catalog.security_identity import (
        SecurityMasterStore,
        SecurityRecord,
    )
    from company_wiki.source_catalog.service import SourceCatalog

    project = tmp_path / "wiki"
    companies = project / "companies"
    companies.mkdir(parents=True)
    config = CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(RootSpec("company_raw", companies, "company_raw", priority=10),),
    )
    with closing(SourceCatalog(config)) as catalog:
        catalog.scan()
    SecurityMasterStore(config.catalog_dir / "security_master").write_market(
        "HK",
        (
            SecurityRecord(
                "测试控股", "HK", "HKEX", "09999", "09999", ("测试",),
                True, "hkex", "https://www1.hkexnews.hk/", "99999", {},
            ),
        ),
        retrieved_at="2026-11-01T00:00:00Z",
        sources=("hkex",),
    )

    summary = {
        "version": "test",
        "result": {"pages": 1, "data": [{"SECUCODE": "09999.HK", "REPORT_LIST": [{
            "SECUCODE": "09999.HK", "START_DATE": "2024-04-01 00:00:00",
            "REPORT_DATE": "2025-03-31 00:00:00", "FISCAL_YEAR": "3-31",
            "CURRENCY": "人民币", "ACCOUNT_STANDARD": "国际会计准则", "REPORT_TYPE": "年报",
        }]}]},
        "success": True, "message": "ok", "code": 0,
    }
    income = {
        "version": "test",
        "result": {"pages": 1, "count": 1, "data": [{
            "STD_ITEM_CODE": "004001001", "STD_ITEM_NAME": "营业额",
            "AMOUNT": 1234567000000, "REPORT_DATE": "2025-03-31 00:00:00",
            "START_DATE": "2024-04-01 00:00:00", "DATE_TYPE_CODE": "001",
        }]},
        "success": True, "message": "ok", "code": 0,
    }

    def factory(budget):
        def handler(request: httpx.Request) -> httpx.Response:
            name = request.url.params.get("reportName", "")
            body = summary if "SUMMARY" in name else income
            return httpx.Response(200, content=json.dumps(body, ensure_ascii=False).encode("utf-8"))

        return httpx.Client(transport=BudgetedHTTPTransport(httpx.MockTransport(handler), budget))

    with closing(SourceCatalog(config)) as catalog:
        writer = CanonicalSourceWriter(catalog)
        seen_budgets: list[object] = []
        original_import = writer.import_third_party_dataset_bytes

        def observed_import(**kwargs):
            seen_budgets.append(kwargs.get("budget"))
            return original_import(**kwargs)

        monkeypatch.setattr(writer, "import_third_party_dataset_bytes", observed_import)
        service = FinancialStatementsService(
            catalog=catalog,
            writer=writer,
            provider=None,
            providers={"HK": EastMoneyHKStatementsProvider(http_client_factory=factory)},
        )
        held = threading.Event()

        def hold_global():
            with lock_module.CatalogOperationLock(config.catalog_dir, operation="concurrent_scan"):
                held.set()
                time.sleep(0.15)

        thread = threading.Thread(target=hold_global, name="fg19-fs-holder")
        thread.start()
        assert held.wait(3.0)
        try:
            req = contracts.StatementsRequest.from_payload({
                "schema_version": "financial-statements-request/1",
                "company_query": "09999",
                "market": "HK",
                "statements": ["income_statement"],
                "report_types": ["annual"],
                "as_of_date": "2026-11-27",
                "intent": "fetch_if_missing",
                "acquisition_limits": {
                    "max_bytes": 8_000_000,
                    "timeout_seconds": 30,
                    "max_cost_usd": "0.00",
                },
            })
            resp = service.handle_request(req)
        finally:
            thread.join(3.0)

        assert resp["status"] == "complete", resp
        assert seen_budgets and all(isinstance(b, AcquisitionBudget) for b in seen_budgets)
