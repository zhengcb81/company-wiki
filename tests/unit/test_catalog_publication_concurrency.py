"""Real SQLite concurrency, scanner snapshot and atomic registration controls."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import hashlib
import sqlite3
from threading import Event

import pytest

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog, scanner
from company_wiki.source_catalog.registration_scope import register_catalog_sources
from company_wiki.source_catalog.source_group_scope import SourceRegistrationScope
from company_wiki.source_catalog.store import CatalogStore
from helpers.source_factory import canonical_source


@pytest.fixture
def lake(tmp_path):
    path = canonical_source(tmp_path)
    root = tmp_path / "project" / "companies"
    config = CatalogConfig(
        project_root=tmp_path / "project",
        catalog_dir=tmp_path / "catalog",
        roots=(RootSpec("raw", root, "company_raw"),),
    )
    catalog = SourceCatalog(config)
    try:
        yield catalog, path, path.relative_to(root).as_posix()
    finally:
        catalog.close()


@pytest.mark.parametrize("pause_point", ["scan_root_strategy", "_observe_file"])
@pytest.mark.parametrize("directed", [False, True], ids=["full", "directed"])
def test_scan_read_preparation_does_not_hold_sqlite_writer(lake, monkeypatch, pause_point, directed):
    catalog, _, relative = lake
    reached, release = Event(), Event()
    prepare = getattr(scanner, pause_point)

    def pause(*args, **kwargs):
        reached.set()
        if not release.wait(timeout=8):
            raise AssertionError("scanner preparation did not resume")
        return prepare(*args, **kwargs)

    def scan():
        separate_catalog = SourceCatalog(catalog.config)
        try:
            if directed:
                return separate_catalog.register_sources(root_id="raw", relative_paths={relative})
            return separate_catalog.scan()
        finally:
            separate_catalog.close()

    monkeypatch.setattr(scanner, pause_point, pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(scan)
        try:
            assert reached.wait(timeout=8)
            with closing(sqlite3.connect(catalog.config.database_path, timeout=0.05)) as other:
                other.execute("BEGIN IMMEDIATE")
                # Commit actual metadata on the independent writer connection.
                other.execute("INSERT INTO catalog_meta(key,value) VALUES('probe','written')")
                other.commit()
                assert other.execute("SELECT COUNT(*) FROM documents").fetchone() == (0,)
        finally:
            release.set()
        report = result.result(timeout=8)
    assert report.errors == 0 and report.files_hashed >= 1
    assert catalog.reader.fetchone("SELECT value FROM catalog_meta WHERE key='probe'")[0] == "written"
    registered = catalog.reader.location_registration("raw", relative)
    assert registered is not None and registered.status == "active"


@pytest.mark.parametrize("fail_callback", [False, True], ids=["publish", "rollback"])
def test_directed_registration_and_owner_facts_share_visibility(lake, fail_callback):
    catalog, _, relative = lake
    scope = SourceRegistrationScope("raw", frozenset({relative}))

    def finish_registration(store):
        with closing(sqlite3.connect(catalog.config.database_path)) as external_reader:
            assert external_reader.execute("SELECT COUNT(*) FROM sources").fetchone() == (0,)
            assert external_reader.execute("SELECT COUNT(*) FROM locations").fetchone() == (0,)
        assert store.fetchone("SELECT COUNT(*) FROM locations")[0] > 0
        with store.transaction() as current:
            current.execute("INSERT INTO catalog_meta(key,value) VALUES('registered','true')")
        if fail_callback:
            raise RuntimeError("simulated owner assertion failure")

    if fail_callback:
        with pytest.raises(RuntimeError, match="simulated owner assertion failure"):
            register_catalog_sources(catalog.config, catalog.store, scope, on_registered=finish_registration)
    else:
        register_catalog_sources(catalog.config, catalog.store, scope, on_registered=finish_registration)
    locations = catalog.reader.fetchone("SELECT COUNT(*) FROM locations")[0]
    owner_fact = catalog.reader.fetchone("SELECT value FROM catalog_meta WHERE key='registered'")
    assert (locations > 0) == (not fail_callback)
    assert (owner_fact is not None) == (not fail_callback)
    assert catalog.reader.fetchone("SELECT status FROM scan_runs")[0] == (
        "interrupted" if fail_callback else "completed"
    )


def test_directed_scan_does_not_publish_a_changed_prepared_original(lake, monkeypatch):
    catalog, path, relative = lake
    original = path.read_bytes()
    replacement = original + b" revised after observation"
    observe = scanner._observe_file

    def change_after_observation(candidate, **kwargs):
        result = observe(candidate, **kwargs)
        if candidate.path == path:
            path.write_bytes(replacement)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(scanner, "_observe_file", change_after_observation)
        with pytest.raises(OSError, match="changed during catalog scan"):
            catalog.register_sources(root_id="raw", relative_paths={relative})
    assert catalog.reader.location_registration("raw", relative) is None
    assert path.read_bytes() == replacement

    report = catalog.register_sources(root_id="raw", relative_paths={relative})
    found = catalog.reader.location_registration("raw", relative)
    assert report.errors == 0 and found is not None
    assert found.source_id.endswith(hashlib.sha256(replacement).hexdigest())



def test_prepared_batches_preserve_full_scan_missing_semantics(lake, monkeypatch):
    catalog, obsolete, relative = lake
    assert catalog.scan().errors == 0
    obsolete.unlink()
    obsolete.with_name(obsolete.name + ".source.json").unlink()
    for title in ("First", "Second", "Third"):
        fresh = canonical_source(
            catalog.config.project_root.parent, company=title,
            content=title.encode("ascii"),
        )
        assert fresh.is_file()

    monkeypatch.setattr(scanner, "_SCAN_WRITE_BATCH_SIZE", 2)
    report = catalog.scan()
    assert report.errors == 0
    assert report.locations_missing >= 1 and report.locations_active >= 3
    prior = catalog.reader.location_registration("raw", relative)
    assert prior is not None and prior.status == "missing"
    assert catalog.reader.fetchone(
        "SELECT status FROM scan_runs WHERE run_id=?", (report.run_id,),
    )[0] == "completed"



def test_scan_rechecks_observation_after_waiting_for_sqlite_writer(lake, monkeypatch):
    catalog, path, relative = lake
    prepared, start_sql, attempted = Event(), Event(), Event()
    original_transaction = CatalogStore.coalesced_transactions
    original_connect = CatalogStore._connect

    @contextmanager
    def prepare_then_wait(store, *args, **kwargs):
        prepared.set()
        if not start_sql.wait(timeout=8):
            raise AssertionError("test did not start the write attempt")
        with original_transaction(store, *args, **kwargs):
            yield

    def traced_connection(store):
        connection = original_connect(store)
        if prepared.is_set():
            def trace(statement):
                if statement == "BEGIN IMMEDIATE":
                    attempted.set()

            connection.set_trace_callback(trace)
        return connection

    def register():
        scanner_catalog = SourceCatalog(catalog.config)
        try:
            return scanner_catalog.register_sources(root_id="raw", relative_paths={relative})
        finally:
            scanner_catalog.close()

    monkeypatch.setattr(CatalogStore, "coalesced_transactions", prepare_then_wait)
    monkeypatch.setattr(CatalogStore, "_connect", traced_connection)
    replacement = path.read_bytes() + b" changed while SQLite writer was occupied"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(register)
        try:
            assert prepared.wait(timeout=8)
            with closing(sqlite3.connect(catalog.config.database_path)) as competing_writer:
                competing_writer.execute("BEGIN IMMEDIATE")
                start_sql.set()
                try:
                    assert attempted.wait(timeout=8)
                    path.write_bytes(replacement)
                finally:
                    competing_writer.rollback()
        finally:
            start_sql.set()
        with pytest.raises(OSError, match="changed during catalog scan"):
            future.result(timeout=8)
    assert catalog.reader.location_registration("raw", relative) is None
    assert catalog.reader.fetchone("SELECT status FROM scan_runs")[0] == "interrupted"
    assert path.read_bytes() == replacement
