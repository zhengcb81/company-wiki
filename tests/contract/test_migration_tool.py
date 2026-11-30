"""WU-901 RED/audit tests: migration tool (MIG-01..08)."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from company_wiki.source_catalog.migration import (  # noqa: E402
    MigrationConfig,
    migration_start,
)


def _catalog(tmp_path: Path, n_sources: int = 10) -> Path:
    """A small catalog with n sources (no assertion rows yet)."""
    import sqlite3

    path = tmp_path / "catalog.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    con.execute("INSERT INTO catalog_meta VALUES ('schema_version','1.2.0')")
    con.execute("CREATE TABLE sources (source_id TEXT PRIMARY KEY, "
                "content_sha256 TEXT, byte_size INTEGER)")
    for i in range(n_sources):
        con.execute("INSERT INTO sources VALUES (?,?,?)",
                    (f"s{i:04d}", f"{i:064x}", 100))
    # production schema: assertions FK to documents via primary_source_id;
    # a source without a documents row is an orphan (skipped, counted).
    con.execute("CREATE TABLE documents (document_id TEXT PRIMARY KEY, "
                "primary_source_id TEXT, title TEXT, source_type TEXT, "
                "source_status TEXT)")
    for i in range(n_sources):
        con.execute("INSERT INTO documents VALUES (?,?,?,?,?)",
                    (f"d{i:04d}", f"s{i:04d}", f"title-{i}", "file", "active"))
    con.execute("CREATE TABLE source_metadata_assertions (assertion_id TEXT "
                "PRIMARY KEY, source_id TEXT, document_id TEXT, content_sha256 "
                "TEXT, evidence_basis TEXT, evidence_json TEXT, decision TEXT, "
                "created_at TEXT, created_by TEXT, schema_version TEXT, "
                "adapter_id TEXT, adapter_version TEXT, "
                "normalization_status TEXT, visibility_state TEXT)")
    con.execute("CREATE TABLE migration_journal (batch_id TEXT PRIMARY KEY, "
                "last_key TEXT, code_hash TEXT, plan_hash TEXT, input_hash "
                "TEXT, output_hash TEXT, created_assertions TEXT, "
                "committed_at TEXT)")
    con.commit()
    con.close()
    return path



@pytest.mark.parametrize("mode", ["dry-run", "verify"])
def test_preview_reads_existing_catalog_without_initializing_journals(tmp_path, mode):
    catalog = _catalog(tmp_path)
    with closing(sqlite3.connect(catalog)) as conn:
        conn.execute("DROP TABLE migration_journal")
        conn.commit()
    original = catalog.read_bytes()

    result = migration_start(
        catalog, config=MigrationConfig("c1", "p1"), mode=mode, last_key="s0001",
    )

    assert result.processed == 8
    assert result.resumed_from == "s0001"
    assert result.created_assertions == 0
    assert catalog.read_bytes() == original
    with closing(sqlite3.connect(catalog)) as conn:
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'migration_%journal'"
        ).fetchall()
    assert tables == []


@pytest.mark.parametrize("mode", ["dry-run", "verify", "apply"])
def test_missing_catalog_is_never_created_by_migration(tmp_path, mode):
    catalog = tmp_path / "not-present.sqlite3"

    with pytest.raises(sqlite3.Error):
        migration_start(catalog, config=MigrationConfig("c1", "p1"), mode=mode)

    assert list(tmp_path.iterdir()) == []


def test_validation_clone_uses_committed_wal_and_leaves_owner_files_intact(tmp_path):
    original = _catalog(tmp_path)
    directory = tmp_path / "catalog # 50%"
    directory.mkdir()
    catalog = original.rename(directory / original.name)
    wal = catalog.with_name(catalog.name + "-wal")
    with closing(sqlite3.connect(catalog)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO sources VALUES ('s0010', ?, 10)", ("a" * 64,))
        writer.execute("INSERT INTO documents VALUES ('d0010', 's0010', 'new', 'file', 'active')")
        writer.commit()
        writer.execute("INSERT INTO sources VALUES ('s0011', ?, 10)", ("b" * 64,))
        writer.execute("INSERT INTO documents VALUES ('d0011', 's0011', 'pending', 'file', 'active')")
        main_bytes, wal_bytes = catalog.read_bytes(), wal.read_bytes()
        assert wal_bytes

        result = migration_start(
            catalog, config=MigrationConfig("c1", "p1"),
            mode="apply", validate_on_copy=True,
        )

        assert result.processed == 11
        assert result.created_assertions == 11
        assert result.journal[0]["last_key"] == "s0010"
        assert writer.execute("SELECT COUNT(*) FROM source_metadata_assertions").fetchone() == (0,)
        assert catalog.read_bytes() == main_bytes
        assert wal.read_bytes() == wal_bytes
        assert set(directory.iterdir()) == {catalog, wal, catalog.with_name(catalog.name + "-shm")}


def test_validation_clone_cannot_overwrite_an_existing_copy_destination(tmp_path):
    catalog = _catalog(tmp_path)
    chosen_copy = tmp_path / "existing-original.sqlite3"
    expected = b"existing independent bytes"
    chosen_copy.write_bytes(expected)

    with pytest.raises(FileExistsError):
        migration_start(
            catalog, config=MigrationConfig("c1", "p1"),
            mode="apply", validate_on_copy=True, copy_path=chosen_copy,
        )

    assert chosen_copy.read_bytes() == expected



def test_validation_clone_does_not_adopt_existing_rollback_journal(tmp_path):
    catalog = _catalog(tmp_path)
    chosen_copy = tmp_path / "fresh.sqlite3"
    existing_journal = chosen_copy.with_name(chosen_copy.name + "-journal")
    existing_journal.write_bytes(b"independent diagnostic bytes")

    with pytest.raises(FileExistsError):
        migration_start(
            catalog, config=MigrationConfig("c1", "p1"),
            mode="apply", validate_on_copy=True, copy_path=chosen_copy,
        )

    assert not chosen_copy.exists()
    assert existing_journal.read_bytes() == b"independent diagnostic bytes"



def test_migration_transaction_cannot_execute_caller_sql(tmp_path):
    from company_wiki.catalog_storage import edit_catalog_migration

    catalog = _catalog(tmp_path)
    original = catalog.read_bytes()
    with edit_catalog_migration(catalog) as transaction:
        assert transaction.scan(last_key=None, limit=1).sources[0].source_id == "s0000"
        with pytest.raises(AttributeError):
            transaction._fetchone("PRAGMA user_version=99", ())
    assert catalog.read_bytes() == original


def test_mig01_dry_run_writes_nothing(tmp_path):
    catalog = _catalog(tmp_path)
    result = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                             mode="dry-run")
    assert result.processed == 10
    assert result.created_assertions == 0
    import sqlite3

    con = sqlite3.connect(catalog)
    count = con.execute("SELECT COUNT(*) FROM source_metadata_assertions").fetchone()[0]
    assert count == 0  # dry-run: zero writes


def test_mig02_apply_creates_assertions_and_journal(tmp_path):
    catalog = _catalog(tmp_path, n_sources=12)
    result = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                             mode="apply", batch_size=5)
    assert result.processed == 5
    assert result.created_assertions == 5
    import sqlite3

    con = sqlite3.connect(catalog)
    journal = con.execute("SELECT * FROM migration_journal").fetchall()
    assert len(journal) == 1
    assert journal[0][1] == "s0004"  # last key of the first batch


def test_mig04_resume_from_last_key(tmp_path):
    catalog = _catalog(tmp_path, n_sources=12)
    first = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                            mode="apply", batch_size=5)
    second = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                             mode="apply", batch_size=5,
                             last_key=first.journal[0]["last_key"])
    assert second.resumed_from == "s0004"
    assert second.processed == 5  # next 5 sources
    assert second.created_assertions == 5


def test_mig05_different_plan_hash_refuses_resume(tmp_path):
    catalog = _catalog(tmp_path, n_sources=6)
    first = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                            mode="apply", batch_size=5)
    with pytest.raises(ValueError, match="refusing resume"):
        migration_start(catalog, config=MigrationConfig("c2", "p2"),
                        mode="apply", batch_size=5,
                        last_key=first.journal[0]["last_key"])


def test_mig06_repeat_apply_no_duplicates(tmp_path):
    catalog = _catalog(tmp_path, n_sources=5)
    migration_start(catalog, config=MigrationConfig("c1", "p1"),
                    mode="apply", batch_size=5)
    migration_start(catalog, config=MigrationConfig("c1", "p1"),
                    mode="apply", batch_size=5)  # same batch again
    import sqlite3

    con = sqlite3.connect(catalog)
    count = con.execute("SELECT COUNT(*) FROM source_metadata_assertions").fetchone()[0]
    assert count == 5  # idempotent: no duplicates


def test_mig07_unknown_mode_rejected(tmp_path):
    with pytest.raises(ValueError, match="unknown mode"):
        migration_start(_catalog(tmp_path), config=MigrationConfig("c1", "p1"),
                        mode="explode")


def test_mig08_input_output_hash_recorded(tmp_path):
    catalog = _catalog(tmp_path, n_sources=3)
    result = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                             mode="apply", batch_size=3)
    assert result.journal[0]["input_hash"]
    assert result.journal[0]["output_hash"]
    assert result.journal[0]["input_hash"] == result.journal[0]["output_hash"]


def test_mig09_orphan_source_skipped_not_fk_crash(tmp_path):
    """A source with no documents row cannot carry a FK-bound assertion on
    real catalogs: it is skipped and counted, never a crash (WU-906 drill A
    surfaced this against the production schema)."""
    catalog = _catalog(tmp_path, n_sources=4)
    con = sqlite3.connect(catalog)
    # remove one document row -> s0003 becomes an orphan source
    con.execute("DELETE FROM documents WHERE document_id='d0003'")
    con.commit()
    con.close()
    result = migration_start(catalog, config=MigrationConfig("c1", "p1"),
                             mode="apply", batch_size=4)
    assert result.processed == 4
    assert result.created_assertions == 3
    assert result.skipped == 1  # the orphan, counted not crashed
    con = sqlite3.connect(catalog)
    n = con.execute(
        "SELECT COUNT(*) FROM source_metadata_assertions").fetchone()[0]
    con.close()
    assert n == 3
