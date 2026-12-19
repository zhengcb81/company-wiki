"""Own AUTO SQLite connection lifetime, immediate write transactions and the
runtime-state row primitives used inside those transactions.

``UnitOfWork`` owns opening, ``BEGIN IMMEDIATE``, rollback and close.  The
functions below are the gate/job/attempt statements that a caller runs while
holding that transaction, so they live with the transaction owner rather than in
the runtime-state business module that used to issue them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import sqlite3
from typing import Any, TypeVar

from company_wiki.catalog_storage import (
    ATTEMPT_COLUMNS,
    JOB_COLUMNS,
    open_automation_readonly_connection,
    open_automation_writable_connection,
)
from .store_errors import StoreBusyError


__all__ = [
    "UnitOfWork",
    "select_attempt_row",
    "select_job_row",
    "select_latest_attempt_no",
    "select_runtime_gate",
    "update_runtime_gate",
]


T = TypeVar("T")


class UnitOfWork:
    def __init__(self, db_path: Path, *, timeout_seconds: float | None = None) -> None:
        self._db_path = db_path
        self._timeout_seconds = timeout_seconds

    def open_reader(self) -> sqlite3.Connection:
        if self._timeout_seconds is None:
            return open_automation_readonly_connection(self._db_path)
        return open_automation_readonly_connection(
            self._db_path, timeout_seconds=self._timeout_seconds,
        )

    def open_snapshot_reader(self) -> sqlite3.Connection:
        if self._timeout_seconds is None:
            return open_automation_readonly_connection(self._db_path, snapshot=True)
        return open_automation_readonly_connection(
            self._db_path, timeout_seconds=self._timeout_seconds, snapshot=True,
        )

    def open_writer(self) -> sqlite3.Connection:
        return open_automation_writable_connection(
            self._db_path, timeout_seconds=self._timeout_seconds, create=False,
        )

    def read(
        self,
        operation: Callable[[sqlite3.Connection], T],
        *,
        snapshot: bool = False,
    ) -> T:
        connection = self.open_reader()
        try:
            if snapshot and not connection.in_transaction:
                connection.execute("BEGIN")
            return operation(connection)
        finally:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            connection.close()

    def write(self, operation: Callable[[sqlite3.Connection], T], *, busy_message: str) -> T:
        connection = self.open_writer()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                result = operation(connection)
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")
            return result
        except sqlite3.OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise StoreBusyError(busy_message) from exc
            raise
        finally:
            connection.close()


def select_runtime_gate(connection: sqlite3.Connection) -> Any | None:
    """Return the singleton runtime gate row, or ``None`` when absent."""
    return connection.execute(
        "SELECT desired_state, control_generation, updated_at "
        "FROM runtime_gate WHERE singleton_id = 1"
    ).fetchone()


def update_runtime_gate(
    connection: sqlite3.Connection,
    *,
    desired_state: str,
    control_generation: int,
    updated_at: str,
    expected_generation: int,
) -> int:
    """Fence the gate to ``control_generation``; the row count proves it won."""
    cursor = connection.execute(
        "UPDATE runtime_gate SET desired_state = ?, "
        "control_generation = ?, updated_at = ? WHERE singleton_id = 1 "
        "AND control_generation = ?",
        (desired_state, control_generation, updated_at, expected_generation),
    )
    return cursor.rowcount


def select_job_row(connection: sqlite3.Connection, job_id: str) -> Any | None:
    """Return the full job row, or ``None``."""
    return connection.execute(
        f"SELECT {JOB_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()


def select_attempt_row(connection: sqlite3.Connection, attempt_id: str) -> Any | None:
    """Return the full attempt row, or ``None``."""
    return connection.execute(
        f"SELECT {ATTEMPT_COLUMNS} FROM attempts WHERE attempt_id = ?", (attempt_id,)
    ).fetchone()


def select_latest_attempt_no(connection: sqlite3.Connection, job_id: str) -> int:
    """Return the highest attempt number for the job (0 when it has none)."""
    return connection.execute(
        "SELECT COALESCE(MAX(attempt_no), 0) FROM attempts WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]
