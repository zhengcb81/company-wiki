"""Direct unit coverage for ``scan_catalog`` (Phase 6 D2).

The scanner is on the hot path of every canonical write, but it had no direct
test — only indirect coverage through writer/acquisition tests and two focus
admission cases.  These tests call ``scan_catalog`` directly so its report
shape, dry-run behaviour, and transaction/error handling are pinned.
"""

from __future__ import annotations

import pytest

from helpers.source_factory import canonical_source

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
from company_wiki.source_catalog.scanner import scan_catalog
from company_wiki.source_catalog.store import CatalogStore


def _config(tmp_path) -> CatalogConfig:
    project = tmp_path / "project"
    return CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(
            RootSpec("company_raw", project / "companies", "company_raw", priority=10),
        ),
    )


def _store(tmp_path) -> CatalogStore:
    return CatalogStore(_config(tmp_path).catalog_dir)


def test_scan_catalog_indexes_one_canonical_source(tmp_path):
    canonical_source(tmp_path)
    config = _config(tmp_path)
    store = _store(tmp_path)
    report = scan_catalog(config, store, root_ids={"company_raw"})
    # The primary file and its sidecar are scanned; the primary document is
    # indexed as an active location.
    assert report.files_seen >= 1
    assert report.locations_active >= 1
    assert report.errors == 0


def test_scan_catalog_dry_run_returns_report_without_store(tmp_path):
    canonical_source(tmp_path)
    config = _config(tmp_path)
    report = scan_catalog(config, None, dry_run=True, root_ids={"company_raw"})
    assert report is not None
    assert report.dry_run is True


def test_scan_catalog_requires_store_for_real_run(tmp_path):
    canonical_source(tmp_path)
    config = _config(tmp_path)
    with pytest.raises(TypeError):
        scan_catalog(config, None, root_ids={"company_raw"})


def test_scan_catalog_interrupts_run_on_error(tmp_path, monkeypatch):
    canonical_source(tmp_path)
    config = _config(tmp_path)
    store = _store(tmp_path)

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(store, "coalesced_transactions", _boom)
    with pytest.raises(RuntimeError):
        scan_catalog(config, store, root_ids={"company_raw"})
    # The interrupted scan run is recorded so no run is left dangling.
    with store.transaction() as connection:
        rows = connection.execute(
            "SELECT status FROM scan_runs WHERE status='running'"
        ).fetchall()
    assert rows == []


def test_scanning_owns_registration_without_assembly_or_assertion_writers(tmp_path):
    """Exercise a real scan and SQLite location without loading higher services."""
    from pathlib import Path
    import subprocess
    import sys

    canonical_source(tmp_path)
    repo = Path(__file__).resolve().parents[2]
    code = r"""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
for higher in ("registration_scope", "assertion_service", "source_reader"):
    sys.modules[f"company_wiki.source_catalog.{higher}"] = None
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.scanner import scan_catalog
from company_wiki.source_catalog.store import CatalogStore

project = Path.cwd() / "project"
config = CatalogConfig(project_root=project, catalog_dir=project / ".source_catalog",
                       roots=(RootSpec("company_raw", project / "companies", "company_raw"),))
store = CatalogStore(config.catalog_dir)
def registered():
    return {
        row["relative_path"]: (row["location_status"], row["source_id"])
        for row in store.fetchall("SELECT relative_path, location_status, source_id FROM locations")
    }

first = scan_catalog(config, store, root_ids={"company_raw"})
before = registered()
second = scan_catalog(config, store, root_ids={"company_raw"})
assert first.errors == second.errors == 0 and second.files_reused >= 1
assert registered() == before
source = next((project / "companies").rglob("*.txt"))
relative = source.relative_to(project / "companies").as_posix()
assert before[relative] == ("active", "urn:company-wiki:source:sha256:" + hashlib.sha256(source.read_bytes()).hexdigest())
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(repo / "src")],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("already_registered", [False, True])
def test_directed_registration_preserves_active_scan_and_newer_location(tmp_path, already_registered):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    original = canonical_source(tmp_path)
    absent = canonical_source(tmp_path, company="Removed", content=b"removed original")
    successor = {}
    if already_registered:
        successor["path"] = canonical_source(tmp_path, company="Later", content=b"new original")
    config = _config(tmp_path)
    store = CatalogStore(config.database_path)
    scan_catalog(config, store)

    def take_out(path):
        sidecar = path.with_name(path.name + ".source.json")
        original_bytes, metadata = path.read_bytes(), sidecar.read_bytes()
        path.unlink()
        sidecar.unlink()
        return original_bytes, metadata

    take_out(absent)
    if already_registered:
        staged = take_out(successor["path"])

    discovered = Event()
    resume = Event()

    def hold_after_discovery(*, current_path, detail, **_):
        if detail == "scanning root company_raw" and current_path == str(original.resolve()):
            discovered.set()
            if not resume.wait(15):
                raise TimeoutError("test did not release the full scan")

    catalog = SourceCatalog(config)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            full = pool.submit(scan_catalog, config, CatalogStore(config.database_path), progress=hold_after_discovery)
            try:
                assert discovered.wait(15), "full scan did not finish discovering its root"
                run = store.fetchone("SELECT run_id FROM scan_runs WHERE status='running'")
                assert run is not None
                if already_registered:
                    path = successor["path"]
                    path.write_bytes(staged[0])
                    path.with_name(path.name + ".source.json").write_bytes(staged[1])
                else:
                    path = canonical_source(tmp_path, company="Later", content=b"new original")
                relative = path.relative_to(config.roots[0].path).as_posix()
                directed = catalog.register_sources(root_id="company_raw", relative_paths={relative})
                full_while_directed = store.fetchone("SELECT status FROM scan_runs WHERE run_id=?", (run["run_id"],))
                assert full_while_directed is not None
                active_status = full_while_directed["status"]
                assert directed.errors == 0
            finally:
                resume.set()
            completed = full.result(timeout=15)

        def location_status(path):
            relative = path.relative_to(config.roots[0].path).as_posix()
            row = store.fetchone("SELECT location_status FROM locations WHERE relative_path=?", (relative,))
            assert row is not None
            return row["location_status"]

        assert (active_status, location_status(path)) == ("running", "active")
        assert completed.run_id == run["run_id"]
        assert (location_status(original), location_status(absent)) == ("active", "missing")
        assert store.fetchone("SELECT status FROM scan_runs WHERE run_id=?", (directed.run_id,))["status"] == "completed"
        assert store.fetchone("SELECT status FROM scan_runs WHERE run_id=?", (completed.run_id,))["status"] == "completed"
    finally:
        catalog.close()


def test_failed_directed_registration_records_only_its_own_interruption(tmp_path):
    original = canonical_source(tmp_path)
    config = _config(tmp_path)
    store = CatalogStore(config.database_path)
    relative = original.relative_to(config.roots[0].path).as_posix()

    def reject_publication(_store):
        raise RuntimeError("registration transaction failed")

    with pytest.raises(RuntimeError, match="registration transaction failed"):
        scan_catalog(config, store, root_ids={"company_raw"}, relative_paths={relative},
                     on_registered=reject_publication)

    runs = store.fetchall("SELECT run_id,status FROM scan_runs")
    assert len(runs) == 1 and runs[0]["run_id"].startswith("register-")
    assert runs[0]["status"] == "interrupted"
    assert store.fetchone("SELECT 1 FROM locations") is None
    assert original.exists()

    result = scan_catalog(config, store, root_ids={"company_raw"}, relative_paths={relative})
    assert result.errors == 0 and result.locations_active > 0
    assert store.fetchone("SELECT status FROM scan_runs WHERE run_id=?", (result.run_id,))["status"] == "completed"


def test_full_scan_reports_failed_open_without_marking_seen_original_missing(tmp_path, monkeypatch):
    from company_wiki.source_catalog import scanner

    original = canonical_source(tmp_path, company="ReadableIndex")
    absent = canonical_source(tmp_path, company="Removed")
    config = _config(tmp_path)
    store = CatalogStore(config.database_path)
    assert scan_catalog(config, store).errors == 0
    expected = original.read_bytes()
    absent.unlink()
    absent.with_name(absent.name + ".source.json").unlink()
    native_observe = scanner._observe_file

    def fail_only_one_open(candidate, **kwargs):
        if candidate.path == original:
            raise PermissionError("isolated fixture cannot open the original")
        return native_observe(candidate, **kwargs)

    monkeypatch.setattr(scanner, "_observe_file", fail_only_one_open)
    report = scan_catalog(config, store)
    locations = {
        row["relative_path"]: row["location_status"]
        for row in store.fetchall("SELECT relative_path,location_status FROM locations")
    }
    root = config.roots[0].path
    assert report.errors > 0
    assert locations[original.relative_to(root).as_posix()] == "active"
    assert locations[absent.relative_to(root).as_posix()] == "missing"
    assert original.read_bytes() == expected
