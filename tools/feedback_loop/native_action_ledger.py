"""SQLite ownership for native feedback actions and delivered packets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from typing import Any

from .host_paths import host_path, sqlite_read_uri


_ACTIONS = """CREATE TABLE IF NOT EXISTS actions (
    action_id TEXT PRIMARY KEY,
    request_digest TEXT NOT NULL,
    request TEXT NOT NULL,
    route TEXT,
    workspace TEXT,
    state TEXT NOT NULL,
    deadline REAL,
    receipt TEXT
)"""
_DELIVERIES = """CREATE TABLE IF NOT EXISTS native_deliveries (
    directory TEXT NOT NULL,
    packet TEXT NOT NULL,
    size INTEGER NOT NULL,
    modified_ns INTEGER NOT NULL,
    PRIMARY KEY (directory, packet)
)"""


class NativeActionLedger:
    def __init__(self, database: Path) -> None:
        self.__database = database.resolve()

    @contextmanager
    def __read(self, table: str = "actions") -> Iterator[sqlite3.Connection | None]:
        if not host_path(self.__database).exists():
            yield None
            return
        # The process-history owner can create the database before any action.
        # A cold read never creates this owner's schema as a side effect.
        with closing(sqlite3.connect(sqlite_read_uri(self.__database), uri=True, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            present = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
            yield connection if present is not None else None

    @contextmanager
    def __write(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(host_path(self.__database), timeout=10)) as connection, connection:
            connection.execute(_ACTIONS)
            connection.execute(_DELIVERIES)
            yield connection

    def get_action(self, key: str) -> dict[str, Any] | None:
        with self.__read() as connection:
            if connection is None:
                return None
            row = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (key,)
            ).fetchone()
            return dict(row) if row is not None else None

    @contextmanager
    def legacy_observations(self) -> Iterator[Iterator[dict[str, Any]]]:
        with self.__read() as connection:
            if connection is None:
                yield iter(())
                return
            rows = connection.execute("SELECT * FROM actions WHERE route IS NULL AND state = 'done'")
            yield (dict(row) for row in rows)

    @contextmanager
    def queued_on_idle_workspaces(self, workspace: str | None) -> Iterator[Iterator[dict[str, Any]]]:
        with self.__read() as connection:
            if connection is None:
                yield iter(())
                return
            rows = connection.execute(
                "SELECT action_id, workspace, request FROM actions AS queued WHERE state = 'queued' "
                "AND NOT EXISTS (SELECT 1 FROM actions AS running WHERE running.state = 'running' "
                "AND running.workspace = queued.workspace) "
                "AND (? IS NULL OR workspace = ?) ORDER BY rowid",
                (workspace, workspace),
            )
            yield (dict(row) for row in rows)

    def unresolved(self) -> tuple[dict[str, Any], ...]:
        with self.__read() as connection:
            if connection is None:
                return ()
            return tuple(dict(row) for row in connection.execute(
                "SELECT * FROM actions WHERE state IN ('running', 'unknown')"
            ))

    def native_deliveries(self, directory: Path) -> dict[str, tuple[int, int]]:
        with self.__read("native_deliveries") as connection:
            if connection is None:
                return {}
            return {name: (size, modified) for name, size, modified in connection.execute(
                "SELECT packet, size, modified_ns FROM native_deliveries WHERE directory = ?",
                (str(directory),),
            )}

    def confirm_native_delivery(self, path: Path, version: tuple[int, int]) -> None:
        with self.__write() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO native_deliveries VALUES (?, ?, ?, ?)",
                (str(path.parent), path.name, *version),
            )

    def insert_action(
        self, *, key: str, request_digest: str, request: str, route: str | None,
        workspace: str | None, state: str, receipt: str | None,
    ) -> bool:
        with self.__write() as connection:
            return connection.execute(
                "INSERT OR IGNORE INTO actions VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
                (key, request_digest, request, route, workspace, state, receipt),
            ).rowcount == 1

    def requeue_unstarted(self, key: str, observed: Mapping[str, Any]) -> bool:
        with self.__write() as connection:
            return connection.execute(
                "UPDATE actions SET state = 'queued', deadline = NULL "
                "WHERE action_id = ? AND state = 'failed' AND receipt = ? "
                "AND request_digest = ? AND request = ? AND route = ? AND workspace = ?",
                (key, observed["receipt"], observed["request_digest"], observed["request"],
                 observed["route"], observed["workspace"]),
            ).rowcount == 1

    def finish_running(self, key: str, state: str, receipt: str) -> None:
        with self.__write() as connection:
            connection.execute(
                "UPDATE actions SET state = ?, receipt = ? WHERE action_id = ? AND state = 'running'",
                (state, receipt, key),
            )

    def retain_unconfirmed(self, key: str, deadline: float, receipt: str) -> None:
        with self.__write() as connection:
            connection.execute(
                "UPDATE actions SET deadline = ?, receipt = ? WHERE action_id = ? AND state = 'running'",
                (deadline, receipt, key),
            )

    def record_unstarted_failure(self, key: str, receipt: str) -> None:
        with self.__write() as connection:
            connection.execute(
                "UPDATE actions SET receipt = ? WHERE action_id = ? AND state = 'queued'",
                (receipt, key),
            )

    def record_recovered_result(self, key: str, receipt: str) -> None:
        with self.__write() as connection:
            connection.execute(
                "UPDATE actions SET state = 'done', receipt = ? "
                "WHERE action_id = ? AND state IN ('running', 'unknown')",
                (receipt, key),
            )

    def claim(self, key: str, workspace: str, deadline: float) -> bool:
        with self.__write() as connection:
            return connection.execute(
                "UPDATE actions SET state = 'running', deadline = ?, receipt = NULL "
                "WHERE action_id = ? AND state = 'queued' "
                "AND NOT EXISTS (SELECT 1 FROM actions WHERE workspace = ? AND state = 'running')",
                (deadline, key, workspace),
            ).rowcount == 1
