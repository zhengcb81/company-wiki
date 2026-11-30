"""Own the native SQLite lifecycle of retained legacy ledgers."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from typing import Any, Literal

__all__ = ["LegacySQLiteDatabase"]


class LegacySQLiteDatabase:
    """Separate explicit legacy bootstrap from ordinary reads and updates."""

    def __init__(self, database_path: Path, *, read_only: bool = False) -> None:
        self.__path = Path(database_path)
        self.__read_only = read_only
        self.__memory: sqlite3.Connection | None = None
        self.__closed = False

    @contextmanager
    def __session(self, mode: Literal["ro", "rw", "rwc"]) -> Iterator[sqlite3.Connection]:
        if self.__closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        if self.__memory is not None:
            yield self.__memory
            return
        if self.__read_only:
            mode = "ro"
        memory = str(self.__path) == ":memory:"
        if memory and mode != "rwc":
            raise sqlite3.OperationalError("unable to open database file")
        database = ":memory:" if memory else self.__path.resolve().as_uri() + f"?mode={mode}"
        connection = sqlite3.connect(database, uri=not memory)
        connection.row_factory = sqlite3.Row
        if memory:
            self.__memory = connection
            yield connection
        else:
            with closing(connection):
                yield connection

    def initialize(self, schema: str, *, version: int | None = None, wal: bool = False) -> None:
        with self.__session("rwc") as connection:
            if self.__read_only:
                return
            if wal:
                connection.execute("PRAGMA journal_mode=WAL")
            if version is not None and connection.execute("PRAGMA user_version").fetchone()[0] >= version:
                return
            script = "BEGIN IMMEDIATE;\n" + schema
            if version is not None:
                script += f"\nPRAGMA user_version={version};"
            with connection:
                connection.executescript(script)

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.__session("ro") as connection:
            return connection.execute(sql, tuple(params)).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.__session("ro") as connection:
            return connection.execute(sql, tuple(params)).fetchall()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self.__session("rw") as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    def close(self) -> None:
        self.__closed = True
        if self.__memory is not None:
            self.__memory.close()
            self.__memory = None
