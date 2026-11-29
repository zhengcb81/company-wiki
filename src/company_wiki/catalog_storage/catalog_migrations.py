"""SQLite ownership for the resumable source-catalog shadow migration."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
from os.path import lexists
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from typing import Any

from .reader import ReadOnlyCatalogSession

JOURNAL_TABLE = "migration_journal"
ROLLBACK_JOURNAL_TABLE = "migration_rollback_journal"
_TIMEOUT_SECONDS = 5.0

_FetchOne = Callable[[str, tuple[Any, ...]], sqlite3.Row | None]
_FetchAll = Callable[[str, tuple[Any, ...]], list[sqlite3.Row]]


@dataclass(frozen=True, slots=True)
class MigrationSource:
    source_id: str
    content_sha256: str
    byte_size: int
    document_id: str | None


@dataclass(frozen=True, slots=True)
class CatalogMigrationBatch:
    sources: tuple[MigrationSource, ...]
    previous_binding: tuple[str, str] | None


def _journal_exists(fetchone: _FetchOne) -> bool:
    return fetchone(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (JOURNAL_TABLE,),
    ) is not None


def _read_batch(
    fetchone: _FetchOne, fetchall: _FetchAll, *, last_key: str | None, limit: int,
) -> CatalogMigrationBatch:
    row = fetchone("SELECT value FROM catalog_meta WHERE key='schema_version'", ())
    if row is None:
        raise ValueError("catalog schema_version unknown (missing catalog_meta)")
    version = str(row["value"])
    if not version.startswith("1."):
        raise ValueError(
            f"catalog schema_version {version!r} not supported by migration "
            "(fail closed on stale schema)"
        )

    binding = None
    if last_key and _journal_exists(fetchone):
        row = fetchone(
            f"SELECT code_hash, plan_hash FROM {JOURNAL_TABLE} ORDER BY committed_at DESC LIMIT 1",
            (),
        )
        if row is not None:
            binding = (row["code_hash"], row["plan_hash"])
    rows = fetchall(
        """SELECT s.source_id, s.content_sha256, s.byte_size, d.document_id
        FROM sources s LEFT JOIN documents d ON d.primary_source_id = s.source_id
        WHERE s.source_id > ? ORDER BY s.source_id LIMIT ?""",
        (last_key or "", limit),
    )
    return CatalogMigrationBatch(tuple(MigrationSource(*row) for row in rows), binding)


def read_catalog_migration(
    database_path: Path, *, last_key: str | None, limit: int,
) -> CatalogMigrationBatch:
    """Read the existing schema, optional resume journal and source page together."""
    with ReadOnlyCatalogSession(
        database_path, timeout=_TIMEOUT_SECONDS, snapshot=True, strict_text=True,
    ) as reader:
        return _read_batch(reader.fetchone, reader.fetchall, last_key=last_key, limit=limit)


class _MigrationTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.__connection = connection

    def __fetchone(self, sql: str, params: tuple[Any, ...]) -> sqlite3.Row | None:
        return self.__connection.execute(sql, params).fetchone()

    def __fetchall(self, sql: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
        return self.__connection.execute(sql, params).fetchall()

    def scan(self, *, last_key: str | None, limit: int) -> CatalogMigrationBatch:
        return _read_batch(self.__fetchone, self.__fetchall, last_key=last_key, limit=limit)

    def __ensure_journal(self) -> None:
        self.__connection.execute(
            f"""CREATE TABLE IF NOT EXISTS {JOURNAL_TABLE} (
                batch_id TEXT PRIMARY KEY, last_key TEXT NOT NULL, code_hash TEXT NOT NULL,
                plan_hash TEXT NOT NULL, input_hash TEXT NOT NULL, output_hash TEXT NOT NULL,
                created_assertions TEXT NOT NULL, committed_at TEXT NOT NULL
            )"""
        )

    def __ensure_rollback_journal(self) -> None:
        self.__connection.execute(
            f"""CREATE TABLE IF NOT EXISTS {ROLLBACK_JOURNAL_TABLE} (
                rollback_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, reverted_assertions TEXT NOT NULL,
                code_hash TEXT NOT NULL, plan_hash TEXT NOT NULL, rolled_back_at TEXT NOT NULL,
                FOREIGN KEY(batch_id) REFERENCES {JOURNAL_TABLE}(batch_id)
            )"""
        )

    def append_shadow_batch(
        self, batch: CatalogMigrationBatch, *, batch_id: str, code_hash: str,
        plan_hash: str, source_digest: str,
    ) -> tuple[int, int]:
        """Publish the source assertions and their journal within the same transaction."""
        created: list[str] = []
        skipped = 0
        for source in batch.sources:
            if not source.document_id:
                skipped += 1
                continue
            assertion_id = f"mig-{hashlib.sha256(source.source_id.encode()).hexdigest()[:16]}"
            if self.__fetchone(
                "SELECT 1 FROM source_metadata_assertions WHERE assertion_id=?", (assertion_id,),
            ) is not None:
                continue
            self.__connection.execute(
                """INSERT INTO source_metadata_assertions
                (assertion_id, source_id, document_id, content_sha256,
                 evidence_basis, evidence_json, decision, created_at, created_by, schema_version,
                 adapter_id, adapter_version, normalization_status, visibility_state)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    assertion_id, source.source_id, source.document_id, source.content_sha256,
                    "v2-migration", "{}", "verified", "2026-08-09", "wu-901", "2.0",
                    "migration_v1", "1.0.0", "capture_ready", "shadow",
                ),
            )
            created.append(assertion_id)
        self.__ensure_journal()
        self.__connection.execute(
            f"""INSERT INTO {JOURNAL_TABLE}
            (batch_id, last_key, code_hash, plan_hash, input_hash,
             output_hash, created_assertions, committed_at)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(batch_id) DO NOTHING""",
            (
                batch_id, batch.sources[-1].source_id, code_hash, plan_hash, source_digest,
                source_digest, json.dumps(created), "2026-08-09",
            ),
        )
        return len(created), skipped

    def rollback(self, *, batch_id: str, code_hash: str, plan_hash: str) -> dict[str, str | int]:
        row = self.__fetchone(
            f"SELECT * FROM {JOURNAL_TABLE} WHERE batch_id=?", (batch_id,),
        ) if _journal_exists(self.__fetchone) else None
        if row is None:
            raise KeyError(f"unknown migration batch {batch_id}")
        if (row["code_hash"], row["plan_hash"]) != (code_hash, plan_hash):
            raise ValueError("journal belongs to different code/plan hash — refusing rollback")
        assertion_ids = json.loads(row["created_assertions"] or "[]")
        for assertion_id in assertion_ids:
            self.__connection.execute(
                "UPDATE source_metadata_assertions SET visibility_state='shadow' WHERE assertion_id=?",
                (assertion_id,),
            )
        rollback_id = f"rb-{hashlib.sha256(batch_id.encode()).hexdigest()[:16]}"
        self.__ensure_rollback_journal()
        self.__connection.execute(
            f"""INSERT INTO {ROLLBACK_JOURNAL_TABLE}
            (rollback_id, batch_id, reverted_assertions, code_hash, plan_hash, rolled_back_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(rollback_id) DO NOTHING""",
            (rollback_id, batch_id, json.dumps(assertion_ids), code_hash, plan_hash, "2026-08-10"),
        )
        return {"batch_id": batch_id, "rollback_id": rollback_id, "reverted": len(assertion_ids)}


def _connect(database_path: Path, *, writable: bool) -> sqlite3.Connection:
    mode = "rw" if writable else "ro"
    return sqlite3.connect(
        database_path.resolve().as_uri() + f"?mode={mode}", uri=True, timeout=_TIMEOUT_SECONDS,
    )


@contextmanager
def edit_catalog_migration(database_path: Path) -> Iterator[_MigrationTransaction]:
    """Keep reads, writes and rollback within one existing-catalog transaction."""
    with closing(_connect(database_path, writable=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            yield _MigrationTransaction(connection)


@contextmanager
def copy_catalog_migration(database_path: Path, *, copy_path: Path | None) -> Iterator[Path]:
    """Create a private SQLite snapshot of committed data and clean up the owned copy."""
    with ExitStack() as cleanup:
        if copy_path is None:
            directory = cleanup.enter_context(
                TemporaryDirectory(prefix="catalog-validation-", dir=database_path.parent),
            )
            copy_path = Path(directory) / "catalog.sqlite3"
        else:
            # A rollback journal or WAL belongs to its original database.
            # SQLite can delete it when a scratch database reuses that name.
            for suffix in ("-journal", "-wal", "-shm"):
                companion = copy_path.with_name(copy_path.name + suffix)
                if lexists(companion):
                    raise FileExistsError(f"SQLite copy destination has an existing companion: {companion}")
        # Exclusive creation leaves caller-owned files intact, including when the
        # supplied destination aliases the source.
        with copy_path.open("xb"):
            pass
        cleanup.callback(copy_path.unlink, missing_ok=True)
        with (
            closing(_connect(database_path, writable=False)) as source,
            closing(_connect(copy_path, writable=True)) as target,
        ):
            source.execute("BEGIN")
            # Establish the snapshot before backup. A source lock error is
            # reported by SQLite's bounded ordinary read acquisition.
            source.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE").fetchone()
        yield copy_path
