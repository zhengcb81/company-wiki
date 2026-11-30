"""Own AUTO SQLite connection lifetime and immediate write transactions."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import sqlite3
from typing import TypeVar

from company_wiki.catalog_storage import (
    open_automation_readonly_connection,
    open_automation_writable_connection,
)
from .store_errors import StoreBusyError


T = TypeVar("T")


class UnitOfWork:
    def __init__(self, db_path: Path, *, timeout_seconds: float | None = None) -> None:
        self._db_path = db_path
        self._timeout_seconds = timeout_seconds

    def open_reader(self) -> sqlite3.Connection:
        if self._timeout_seconds is None:
            return open_automation_readonly_connection(self._db_path)
        return open_automation_readonly_connection(self._db_path, timeout_seconds=self._timeout_seconds)

    def open_writer(self) -> sqlite3.Connection:
        return open_automation_writable_connection(
            self._db_path, timeout_seconds=self._timeout_seconds, create=False,
        )

    def read(self, operation: Callable[[sqlite3.Connection], T]) -> T:
        connection = self.open_reader()
        try:
            return operation(connection)
        finally:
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
