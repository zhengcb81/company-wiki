"""Historical maintenance must keep a native catalog snapshot and write boundary."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from company_wiki.source_catalog import reconciliation
from company_wiki.source_catalog.artifact_backfill import run_artifact_backfill
from company_wiki.source_catalog.backfill_v2 import run_backfill


def _run_missing_catalog(command, database, raw):
    if command == "artifact":
        return run_artifact_backfill(
            database, registry={}, allowed_roots=(raw,), now="2026-11-30T00:00:00Z",
        )
    if command == "assertions":
        return run_backfill(database, roots=("legacy",))
    return reconciliation.reconcile(database, raw)


@pytest.mark.parametrize("command", ["artifact", "assertions", "reconcile"])
def test_dry_run_missing_catalog_does_not_create_a_database(tmp_path, command):
    database = tmp_path / "missing #%.db"
    try:
        _run_missing_catalog(command, database, tmp_path)
    except sqlite3.OperationalError:
        pass
    assert not database.exists()


def _seed_reconciliation(database, derived):
    connection = sqlite3.connect(database)
    try:
        connection.executescript(
            """PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=0;
            CREATE TABLE sources (source_id TEXT PRIMARY KEY, content_sha256 TEXT);
            CREATE TABLE documents (document_id TEXT PRIMARY KEY, primary_source_id TEXT);
            CREATE TABLE artifacts (
                artifact_id TEXT PRIMARY KEY, document_id TEXT, source_id TEXT,
                artifact_role TEXT, path TEXT, content_sha256 TEXT, byte_size INTEGER,
                mime_type TEXT, generator_name TEXT, generator_version TEXT,
                status TEXT, error TEXT, metadata_json TEXT, created_at TEXT
            );"""
        )
        for prefix, suffix in (("aa", "one"), ("bb", "two")):
            source_hash = prefix * 32
            source_id, document_id = f"source-{suffix}", f"document-{suffix}"
            connection.execute("INSERT INTO sources VALUES (?,?)", (source_id, source_hash))
            connection.execute("INSERT INTO documents VALUES (?,?)", (document_id, source_id))
            file_path = derived / prefix / source_hash / "normalized.md"
            file_path.parent.mkdir(parents=True)
            file_path.write_text(
                f"---\ndocument_id: {document_id}\nsource_id: {source_id}\n"
                f"source_sha256: '{source_hash}'\nartifact_role: normalized\n"
                "parser_name: fixture\nparser_version: '1'\n---\nContent\n",
                encoding="utf-8",
            )
        connection.commit()
        return connection
    except BaseException:
        connection.close()
        raise


def test_reconciliation_reads_one_wal_snapshot(tmp_path, monkeypatch):
    database = tmp_path / "catalog #%.db"
    derived = tmp_path / "derived"
    with closing(_seed_reconciliation(database, derived)) as writer:
        before = database.read_bytes()
        wal = database.with_name(database.name + "-wal")
        assert wal.stat().st_size > 0
        parse = reconciliation._parse_frontmatter

        def update_between_files(path: Path):
            if path.parent.parent.name == "bb":
                writer.execute(
                    "UPDATE documents SET primary_source_id='new-source' WHERE document_id='document-two'"
                )
                writer.commit()
            return parse(path)

        monkeypatch.setattr(reconciliation, "_parse_frontmatter", update_between_files)
        report = reconciliation.reconcile(database, derived)

        assert report.matched == 2
        assert [row.document_id for row in report.rows] == ["document-one", "document-two"]
        assert database.read_bytes() == before
        assert writer.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0

        monkeypatch.setattr(reconciliation, "_parse_frontmatter", parse)
        newer = reconciliation.reconcile(database, derived)
        assert [row.verdict for row in newer.rows] == ["matched", "detached"]
        assert newer.rows[-1].reason == "document_not_in_catalog"


def test_reconciliation_apply_rolls_back_and_releases_native_write_lock(tmp_path, monkeypatch):
    database = tmp_path / "catalog #%.db"
    derived = tmp_path / "derived"
    with closing(_seed_reconciliation(database, derived)):
        parse = reconciliation._parse_frontmatter

        def remove_file_after_parsing(path: Path):
            facts = parse(path)
            if path.parent.parent.name == "bb":
                path.unlink()
            return facts

        monkeypatch.setattr(reconciliation, "_parse_frontmatter", remove_file_after_parsing)
        with pytest.raises(FileNotFoundError) as failure:
            reconciliation.reconcile(database, derived, dry_run=False)

        # Keep the failed call's traceback alive while another native handle
        # checks that both the partial transaction and its lock were released.
        assert failure.value.__traceback__ is not None
        with closing(sqlite3.connect(database, timeout=0)) as probe:
            probe.execute("BEGIN IMMEDIATE")
            assert probe.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
            probe.rollback()
