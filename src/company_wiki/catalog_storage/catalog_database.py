"""Own native catalog schema and read/write connection lifetimes."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import sqlite3
import time
from typing import Any
from uuid import uuid4

from company_wiki.narrative_artifact_contract import NarrativeArtifactDraft

from .identity_projection import ensure_identity_projection, refresh_identity_projection
from .narrative_bundle_versions import NarrativeArtifactVersion
from .narrative_local_reads import (
    NarrativeReadResultVersion,
    activate_local_read_result,
    confirm_local_read_result,
    find_local_read_result,
    register_local_read_result,
)
from .reader import (
    ReadOnlyCatalogSession, configure_tolerant_sqlite_text_decoding, read_catalog_format_version,
)

from .retirement_history import RetirementHistory, observe_retirement_history, record_retirement

__all__ = ["CatalogDatabase", "CatalogDatabaseSchema"]

_SQLITE_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class CatalogDatabaseSchema:
    """The source schema and its additive migration under one storage transaction."""

    version: str
    upgradeable_versions: frozenset[str]
    ddl: str
    apply_additions: Callable[[sqlite3.Connection], None]


def _execute_catalog_ddl(connection: sqlite3.Connection, ddl: str) -> None:
    """Keep DDL, trigger creation, seed and version bump in the same transaction.

    executescript commits an existing transaction. complete_statement also keeps
    the multi-statement artifact trigger intact, unlike splitting on semicolons.
    """
    pending = ""
    for line in ddl.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            connection.execute(pending)
            pending = ""
    if pending.strip():
        raise ValueError("incomplete source catalog schema statement")


def _catalog_structure(connection: sqlite3.Connection) -> dict[str, dict]:
    """Read only schema metadata, including keys and query indexes."""
    result = {}
    for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        table = str(row[0]).replace('"', '""')
        columns = {col[1]: tuple(col)[1:] for col in connection.execute(f'PRAGMA table_info("{table}")')}
        keys = {tuple(key)[1:] for key in connection.execute(f'PRAGMA foreign_key_list("{table}")')}
        indexes = set()
        for index in connection.execute(f'PRAGMA index_list("{table}")').fetchall():
            name = str(index[1]).replace('"', '""')
            fields = tuple(col[2] for col in connection.execute(f'PRAGMA index_info("{name}")'))
            # Autoindex names can differ after a legitimate additive migration.
            indexes.add((index[1] if index[3] == "c" else None, fields, index[2], index[4]))
        result[row[0]] = {"columns": columns, "keys": keys, "indexes": indexes}
    return result


@lru_cache(maxsize=1)
def _expected_catalog_structure(schema: CatalogDatabaseSchema) -> dict[str, dict]:
    """Compile the schema definition, never cache a database health decision."""
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        _execute_catalog_ddl(connection, schema.ddl)
        schema.apply_additions(connection)
        return _catalog_structure(connection)
    finally:
        connection.close()


def _require_catalog_structure(
    connection: sqlite3.Connection, schema: CatalogDatabaseSchema,
) -> None:
    actual = _catalog_structure(connection)
    for table, expected in _expected_catalog_structure(schema).items():
        found = actual.get(table)
        if found is None:
            raise ValueError(f"source catalog schema structure drift in {table}")
        bad_columns = any(
            found["columns"].get(name) != definition
            for name, definition in expected["columns"].items()
        )
        if (bad_columns or not expected["keys"].issubset(found["keys"])
                or not expected["indexes"].issubset(found["indexes"])):
            raise ValueError(f"source catalog schema structure drift in {table}")


def _require_catalog_integrity(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise ValueError(f"source catalog integrity_check failed: {integrity}")
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise ValueError(f"source catalog foreign_key_check violations: {[tuple(row) for row in violations]}")


class CatalogDatabase:
    """Keep catalog opens, schema transactions and batch lifetime in storage."""

    def __init__(
        self,
        database_path: Path,
        *,
        schema: CatalogDatabaseSchema,
    ) -> None:
        if not isinstance(database_path, Path):
            raise TypeError("database_path must be pathlib.Path")
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.__schema = schema
        self._coalesced_connection: sqlite3.Connection | None = None
        self._coalesced_operations = 0
        self._coalesced_max_operations = 0
        self.__initialize()

    def _read_session(self, *, snapshot: bool = False) -> ReadOnlyCatalogSession:
        return ReadOnlyCatalogSession(
            self.database_path, timeout=_SQLITE_TIMEOUT_SECONDS, snapshot=snapshot,
        )

    def committed_prepared_narrative_bundles(
        self, *, limit: int, allowed_effect_ids: tuple[str, ...] | None,
    ) -> tuple[NarrativeArtifactVersion, ...]:
        """List committed recovery work without opening or borrowing a writer."""
        with self._read_session() as session:
            return session.prepared_narrative_bundles(
                limit=limit, allowed_effect_ids=allowed_effect_ids,
            )

    def find_local_read_result(
        self, draft: NarrativeArtifactDraft, *, content_sha256: str,
    ) -> NarrativeReadResultVersion | None:
        with self._read_session(snapshot=True) as session:
            return find_local_read_result(session.fetchone, draft, content_sha256=content_sha256)

    def confirm_local_read_result(
        self, draft: NarrativeArtifactDraft, *, verified: NarrativeReadResultVersion,
    ) -> NarrativeReadResultVersion:
        with self._read_session(snapshot=True) as session:
            return confirm_local_read_result(session.fetchone, draft, verified=verified)

    def register_local_read_result(
        self, draft: NarrativeArtifactDraft, *, object_key: str, content_sha256: str, byte_size: int,
    ) -> tuple[NarrativeReadResultVersion, bool]:
        with self.transaction() as connection:
            return register_local_read_result(
                connection, draft, object_key=object_key,
                content_sha256=content_sha256, byte_size=byte_size,
            )

    def activate_local_read_result(
        self, work_key: str, *, verified_after_hash: str, activated_at: str,
    ) -> NarrativeReadResultVersion:
        with self.transaction() as connection:
            return activate_local_read_result(
                connection, work_key, verified_after_hash=verified_after_hash, activated_at=activated_at,
            )

    def apply_retirement(
        self, *, document_id: str, audit_id: str, reason: str, created_by: str,
        created_at: str,
    ) -> None:
        with self.transaction() as connection:
            record_retirement(
                connection, document_id=document_id, audit_id=audit_id, reason=reason,
                created_by=created_by, created_at=created_at,
            )

    def reconcile_retirement_history(self, *, reason: str, created_by: str) -> RetirementHistory:
        """Select and repair pending retirement in one write transaction."""
        with self.transaction() as connection:
            history = observe_retirement_history(lambda sql: list(connection.execute(sql)))
            created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            for item in history.pending:
                record_retirement(
                    connection, document_id=item.document_id, audit_id=f"retire-{uuid4().hex}",
                    reason=reason, created_by=created_by, created_at=created_at,
                )
        return history

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=_SQLITE_TIMEOUT_SECONDS)
        try:
            configure_tolerant_sqlite_text_decoding(connection)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(f"PRAGMA busy_timeout={int(_SQLITE_TIMEOUT_SECONDS * 1000)}")
            connection.execute("PRAGMA synchronous=NORMAL")
        except BaseException:
            connection.close()
            raise
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if self._coalesced_connection is not None:
            connection = self._coalesced_connection
            ensure_identity_projection(connection)
            try:
                yield connection
            except Exception:
                connection.rollback()
                connection.execute("BEGIN IMMEDIATE")
                self._coalesced_operations = 0
                raise
            else:
                self._coalesced_operations += 1
                if self._coalesced_operations >= self._coalesced_max_operations:
                    refresh_identity_projection(connection)
                    connection.commit()
                    connection.execute("BEGIN IMMEDIATE")
                    self._coalesced_operations = 0
            return
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            ensure_identity_projection(connection)
            yield connection
            refresh_identity_projection(connection)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def coalesced_transactions(self, *, max_operations: int = 250) -> Iterator[None]:
        """Reuse one connection and durably commit every bounded operation group."""
        if max_operations <= 0:
            raise ValueError("max_operations must be positive")
        if self._coalesced_connection is not None:
            raise RuntimeError("coalesced transaction scope is already active")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._coalesced_connection = connection
            self._coalesced_operations = 0
            self._coalesced_max_operations = max_operations
            ensure_identity_projection(connection)
            yield
            refresh_identity_projection(connection)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            self._coalesced_connection = None
            self._coalesced_operations = 0
            self._coalesced_max_operations = 0
            connection.close()

    def verify_schema(self) -> None:
        """Explicitly verify live catalog schema structure against the expected DDL."""
        connection = self._connect()
        try:
            connection.execute("BEGIN")
            _require_catalog_structure(connection, self.__schema)
            connection.rollback()
        finally:
            connection.close()

    def __initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute("BEGIN")
            recorded = read_catalog_format_version(
                connection, compatible_versions=self.__schema.upgradeable_versions | {self.__schema.version},
            )
            if recorded == self.__schema.version:
                mode_row = connection.execute("PRAGMA journal_mode").fetchone()
                connection.rollback()
                if mode_row is None or str(mode_row[0]).lower() != "wal":
                    self._enable_wal_with_contention_retry(connection)
                return
            connection.rollback()
            self._enable_wal_with_contention_retry(connection)
            connection.execute("BEGIN IMMEDIATE")
            # Another initializer may have finished while we waited for the lock.
            if read_catalog_format_version(
                connection, compatible_versions=self.__schema.upgradeable_versions | {self.__schema.version},
            ) == self.__schema.version:
                connection.commit()
                return
            _execute_catalog_ddl(connection, self.__schema.ddl)
            self.__schema.apply_additions(connection)
            existing = connection.execute(
                "SELECT value FROM catalog_meta WHERE key='schema_version'"
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO catalog_meta(key,value) VALUES('schema_version',?)",
                    (self.__schema.version,),
                )
            elif existing["value"] != self.__schema.version:
                raise ValueError("unsupported source catalog schema version")
            _require_catalog_structure(connection, self.__schema)
            _require_catalog_integrity(connection)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _enable_wal_with_contention_retry(
        connection: sqlite3.Connection, *, attempts: int = 20, wait_seconds: float = 0.05
    ) -> None:
        """Set WAL mode, tolerating concurrent first-time initializers.

        Switching journal_mode needs a brief exclusive window; a second
        concurrent CatalogStore initializer gets SQLITE_BUSY without the busy
        handler applying. Bounded retry with growing backoff keeps concurrent
        double-initialization (W19) safe without weakening lock discipline.
        """
        for attempt in range(attempts):
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                if "locked" not in message and "busy" not in message:
                    raise
                time.sleep(wait_seconds * (attempt + 1))
        connection.execute("PRAGMA journal_mode=WAL")

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        if self._coalesced_connection is not None:
            return self._coalesced_connection.execute(sql, tuple(params)).fetchone()
        with self._read_session() as reader:
            return reader.fetchone(sql, params)

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        if self._coalesced_connection is not None:
            return list(
                self._coalesced_connection.execute(sql, tuple(params)).fetchall()
            )
        with self._read_session() as reader:
            return reader.fetchall(sql, params)
