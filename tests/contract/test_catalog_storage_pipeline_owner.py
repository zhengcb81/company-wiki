"""Contract for the pipeline status path owned by catalog storage."""
import builtins
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

import pytest

from company_wiki.catalog_storage.reader import ReadOnlyCatalogSession
from company_wiki.source_catalog.reader import ReadOnlyCatalogReader
from company_wiki.source_catalog.store import CatalogStore, read_pipeline_status


def _snapshot(directory: Path) -> dict[str, tuple[bytes, int]]:
    return {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in directory.iterdir() if path.is_file()
    }


def _insert_completed_scan(connection: sqlite3.Connection, report: bytes) -> None:
    connection.execute(
        "INSERT INTO scan_runs VALUES (?, ?, ?, ?, CAST(? AS TEXT))",
        ("latest", "2026-11-25T00:00:00Z", "2026-11-25T00:01:00Z", "completed", report),
    )
    connection.commit()


def test_pipeline_wire_preserves_legacy_text_without_writing_or_migrating(tmp_path):
    work = tmp_path / "资料 #100%"
    database = work / "catalog.sqlite3"
    CatalogStore(database)
    with closing(sqlite3.connect(database)) as fixture:
        fixture.execute("PRAGMA journal_mode=DELETE").fetchone()
        _insert_completed_scan(fixture, b'{"warning":"legacy \xff"}')
        schema = tuple(fixture.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name"))
    before = _snapshot(work)

    result = read_pipeline_status(database)

    assert result["schema_version"] == "1.0" and result["available"] and result["error"] is None
    assert result["last_scan"] == {
        "run_id": "latest", "started_at": "2026-11-25T00:00:00Z", "completed_at": "2026-11-25T00:01:00Z",
        "status": "completed", "warning": "legacy \ufffd", "new_sources": 0, "new_documents": 0,
        "new_errors": None, "known_quarantined": None, "error_details": [],
    }
    assert result["index"]["documents"] == result["markdown"]["pending"] == 0
    assert result["health"]["artifacts"]["artifact_rows"] == 0
    assert _snapshot(work) == before
    with closing(sqlite3.connect(database)) as fixture:
        assert tuple(fixture.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name")) == schema


def test_pipeline_and_existing_read_port_share_the_storage_open_with_live_wal(tmp_path, monkeypatch):
    database = tmp_path / "catalog #read%.sqlite3"
    CatalogStore(database)
    original_connect = sqlite3.connect
    origins = []

    def tracked_connect(path, /, **kwargs):
        origins.append((sys._getframe(1).f_globals["__name__"], path, kwargs))
        return original_connect(path, **kwargs)

    with closing(sqlite3.connect(database)) as producer:
        producer.execute("PRAGMA wal_autocheckpoint=0")
        _insert_completed_scan(producer, b"{}")
        wal = database.with_name(database.name + "-wal")
        assert wal.is_file() and wal.stat().st_size > 0
        before = database.read_bytes(), wal.read_bytes()
        filenames = set(tmp_path.iterdir())
        monkeypatch.setattr(sqlite3, "connect", tracked_connect)

        assert read_pipeline_status(database)["last_scan"]["run_id"] == "latest"
        with ReadOnlyCatalogReader(database) as existing:
            assert existing.fetchone("SELECT run_id FROM scan_runs")["run_id"] == "latest"
        assert (database.read_bytes(), wal.read_bytes()) == before
        assert set(tmp_path.iterdir()) == filenames

    assert [name for name, _, _ in origins] == ["company_wiki.catalog_storage.reader"] * 2
    assert all(uri == database.resolve().as_uri() + "?mode=ro" and options["uri"]
               for _, uri, options in origins)


def test_pipeline_inventory_uses_one_wal_snapshot_and_releases_it(tmp_path, monkeypatch):
    database = tmp_path / "catalog.sqlite3"
    CatalogStore(database)
    fetchone = ReadOnlyCatalogSession.fetchone

    with closing(sqlite3.connect(database, timeout=1.0)) as producer:
        assert producer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        _insert_completed_scan(producer, b"{}")
        committed_between_queries = False

        def commit_after_last_scan(reader, sql, params=()):
            nonlocal committed_between_queries
            row = fetchone(reader, sql, params)
            if not committed_between_queries and "FROM scan_runs WHERE completed_at IS NOT NULL" in sql:
                assert row["run_id"] == "latest"
                producer.execute(
                    "INSERT INTO scan_runs VALUES (?, ?, ?, ?, ?)",
                    ("newer", "2026-11-26T00:00:00Z", "2026-11-26T00:01:00Z", "completed", "{}"),
                )
                producer.commit()
                committed_between_queries = True
            return row

        monkeypatch.setattr(ReadOnlyCatalogSession, "fetchone", commit_after_last_scan)
        with ReadOnlyCatalogReader(database) as ordinary:
            assert ordinary.fetchone("SELECT run_id FROM scan_runs")["run_id"] == "latest"
            first = read_pipeline_status(database)
            assert committed_between_queries
            next_status = read_pipeline_status(database)
            assert first["available"] and first["schema_version"] == "1.0"
            assert first["last_scan"]["run_id"] == first["health"]["scan"]["last_completed_scan"]["run_id"] == "latest"
            assert next_status["last_scan"]["run_id"] == "newer"
            assert next_status["health"]["scan"]["last_completed_scan"]["run_id"] == "newer"
            assert ordinary.fetchone("SELECT run_id FROM scan_runs ORDER BY started_at DESC")["run_id"] == "newer"
            busy, _, _ = producer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            assert busy == 0

def test_pipeline_probe_of_missing_database_has_no_side_effect(tmp_path):
    database = tmp_path / "absent" / "catalog.sqlite3"

    result = read_pipeline_status(database)

    assert (result["schema_version"], result["available"], result["error"]) == ("1.0", False, None)
    assert result["current"] == {"stage": "unavailable", "active_documents": 0}
    assert not database.parent.exists()



def test_pipeline_preserves_detached_artifact_diagnosis_without_writing(tmp_path):
    catalog = tmp_path / ".source_catalog"
    database = catalog / "catalog.sqlite3"
    CatalogStore(database)
    with closing(sqlite3.connect(database)) as fixture:
        fixture.execute("PRAGMA journal_mode=DELETE").fetchone()
    derived = catalog / "derived"
    derived.mkdir()
    sample = derived / "historical.md"
    sample.write_text("retained artifact fixture", encoding="utf-8")
    before = _snapshot(catalog), _snapshot(derived)

    result = read_pipeline_status(database)

    assert result["health"]["artifacts"] == {
        "artifact_rows": 0,
        "artifact_index_empty": True,
        "derived_detached_count": 1,
        "reconciliation_needed": True,
    }
    assert "derived files detached" in result["explanations"]["markdown_pending_reason"]
    assert (_snapshot(catalog), _snapshot(derived)) == before


def test_reader_closes_sqlite_if_identity_support_cannot_load(tmp_path, monkeypatch):
    database = tmp_path / "catalog.sqlite3"
    CatalogStore(database)
    original_connect = sqlite3.connect
    original_import = builtins.__import__
    closed = []

    class TrackedConnection(sqlite3.Connection):
        def close(self):
            closed.append(self)
            super().close()

    def observed_connect(*args, **kwargs):
        return original_connect(*args, factory=TrackedConnection, **kwargs)

    def missing_identity(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "identity_candidates" and level == 1:
            raise ImportError("identity support missing during startup")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(sqlite3, "connect", observed_connect)
    monkeypatch.setattr(builtins, "__import__", missing_identity)
    with pytest.raises(ImportError, match="identity support missing during startup"):
        ReadOnlyCatalogReader(database)
    assert len(closed) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        closed[0].execute("SELECT 1")
