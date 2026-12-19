"""Own AUTO SQLite handles, native open modes and bounded WAL setup."""

from __future__ import annotations

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import time
from typing import Iterator


__all__ = [
    "automation_schema_reference",
    "open_automation_readonly_connection",
    "open_automation_writable_connection",
]

_CONNECT_TIMEOUT_S = 30.0


def _configure_connection(connection: sqlite3.Connection, *, read_only: bool,
                          busy_timeout_ms: int = 30000) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    if busy_timeout_ms == 30000:
        connection.execute("PRAGMA busy_timeout = 30000")
    else:
        connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    if not read_only:
        mode_row = connection.execute("PRAGMA journal_mode").fetchone()
        if mode_row is None or str(mode_row[0]).lower() != "wal":
            connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")


def open_automation_writable_connection(
    db_path: Path, *, timeout_seconds: float | None = None, create: bool = True,
) -> sqlite3.Connection:
    """Open the AUTO writer with a bounded deadline and explicit file-creation intent."""
    # ``PRAGMA journal_mode = WAL`` needs an exclusive lock that SQLite's busy
    # timeout does NOT cover: concurrent init of the same fresh database can
    # race the first WAL switch and raise ``database is locked``.  Because WAL
    # mode is persisted in the database header, once a concurrent initializer
    # completes the switch our retried ``PRAGMA journal_mode = WAL`` is a
    # no-op. Yield bounded time so the peer can finish; three immediate retries
    # raced the same lock. One total deadline also bounds SQLite's busy waits.
    deadline = time.monotonic() + (_CONNECT_TIMEOUT_S if timeout_seconds is None else timeout_seconds)
    # SQLite enforces existing-only atomically via mode=rw. A caller-side stat
    # would leave a disappearance window before the writable handle is opened.
    database = str(db_path) if create else db_path.resolve().as_uri() + "?mode=rw"
    while True:
        remaining = max(0.001, deadline - time.monotonic())
        connection = sqlite3.connect(
            database, uri=not create, timeout=remaining, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        try:
            _configure_connection(connection, read_only=False,
                                  busy_timeout_ms=max(1, int(remaining * 1000)))
            return connection
        except sqlite3.OperationalError as exc:
            connection.close()
            message = str(exc).lower()
            error_code = getattr(exc, "sqlite_errorcode", None)
            locked = (error_code is not None and (error_code & 255) in
                      {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})
            if not locked and not any(term in message for term in (
                "database is locked", "database table is locked", "database schema is locked",
            )):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.01, remaining))
            if time.monotonic() >= deadline:
                raise
        except BaseException:
            connection.close()
            raise


def open_automation_readonly_connection(
    db_path: Path, *, timeout_seconds: float = _CONNECT_TIMEOUT_S, snapshot: bool = False,
) -> sqlite3.Connection:
    """Open a read-only connection on the existing database.

    Leaves the connection in autocommit mode by default so single-query reads
    do not hold open WAL read snapshots; pass ``snapshot=True`` when a caller
    requires multi-statement read consistency.
    """
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(
        uri, uri=True, timeout=timeout_seconds, isolation_level=None
    )
    connection.row_factory = sqlite3.Row
    try:
        _configure_connection(connection, read_only=True, busy_timeout_ms=max(1, int(timeout_seconds * 1000)))
        if snapshot:
            # Multi-statement schema or execution snapshots share one consistent view.
            connection.execute("BEGIN")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def automation_schema_reference() -> Iterator[sqlite3.Connection]:
    """Create a private in-memory schema reference for the AUTO migration owner."""
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        yield connection
