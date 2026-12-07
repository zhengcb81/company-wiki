"""Schema-inspection and transaction statements for the AUTO migration owner.

The frozen DDL tuples and the migration algorithm remain in
``company_wiki.automation.migrations`` because the tests patch its
``_execute_statement`` seam and enumerate its DDL contract.  Every literal
statement that the migration algorithm *executes* lives here instead, so the
migration module itself holds no SQL.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any


__all__ = [
    "begin_immediate",
    "check_foreign_key_violations",
    "check_schema_integrity",
    "commit",
    "rollback",
    "select_index_columns",
    "select_runtime_gate_rows",
    "select_table_columns",
    "select_table_foreign_keys",
    "select_table_indexes",
    "select_user_table_names",
    "select_user_version",
    "write_user_version",
]


def select_user_table_names(connection: sqlite3.Connection) -> Sequence[Any]:
    """Return the user table names (SQLite internals excluded), sorted."""
    return connection.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()


def select_user_version(connection: sqlite3.Connection) -> int:
    """Return the database ``user_version`` header value."""
    return connection.execute("PRAGMA user_version").fetchone()[0]


def select_table_columns(
    connection: sqlite3.Connection, table: str,
) -> Sequence[Any]:
    """Return ``PRAGMA table_info`` rows for one table."""
    return connection.execute(f'PRAGMA table_info("{table}")').fetchall()


def select_table_indexes(
    connection: sqlite3.Connection, table: str,
) -> Sequence[Any]:
    """Return ``PRAGMA index_list`` rows for one table."""
    return connection.execute(f'PRAGMA index_list("{table}")').fetchall()


def select_index_columns(
    connection: sqlite3.Connection, index_name: str,
) -> Sequence[Any]:
    """Return ``PRAGMA index_xinfo`` rows for one index."""
    return connection.execute(f'PRAGMA index_xinfo("{index_name}")').fetchall()


def select_table_foreign_keys(
    connection: sqlite3.Connection, table: str,
) -> Sequence[Any]:
    """Return ``PRAGMA foreign_key_list`` rows for one table."""
    return connection.execute(f'PRAGMA foreign_key_list("{table}")').fetchall()


def select_runtime_gate_rows(connection: sqlite3.Connection) -> Sequence[Any]:
    """Return up to two runtime gate rows (validity needs exactly one)."""
    return connection.execute(
        "SELECT singleton_id, desired_state, control_generation, updated_at "
        "FROM runtime_gate LIMIT 2"
    ).fetchall()


def check_schema_integrity(connection: sqlite3.Connection) -> str:
    """Return the ``PRAGMA integrity_check`` verdict string."""
    return connection.execute("PRAGMA integrity_check").fetchone()[0]


def check_foreign_key_violations(connection: sqlite3.Connection) -> Sequence[Any]:
    """Return every ``PRAGMA foreign_key_check`` violation row."""
    return connection.execute("PRAGMA foreign_key_check").fetchall()


def write_user_version(connection: sqlite3.Connection, version: int) -> None:
    """Persist the schema version in the database header.

    ``PRAGMA`` arguments cannot be bound, so the value is coerced to ``int``
    before interpolation; a non-integer argument raises instead of reaching
    the statement text.
    """
    connection.execute(f"PRAGMA user_version = {int(version)}")


def begin_immediate(connection: sqlite3.Connection) -> None:
    """Start the migration write transaction with an immediate write lock."""
    connection.execute("BEGIN IMMEDIATE")


def rollback(connection: sqlite3.Connection) -> None:
    """Roll back the migration write transaction."""
    connection.execute("ROLLBACK")


def commit(connection: sqlite3.Connection) -> None:
    """Commit the migration write transaction."""
    connection.execute("COMMIT")
