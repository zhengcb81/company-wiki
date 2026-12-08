"""Classify storage-driver failures without leaking the driver into business code.

Business modules keep their own error taxonomy (for example
``PromptInjectionReviewError``) but must decide whether a failure came from the
storage driver.  They cannot import that driver at runtime, so the predicate
lives here in the storage owner and the caller only sees a boolean.
"""

from __future__ import annotations

import sqlite3


__all__ = [
    "is_storage_error",
    "is_storage_integrity_error",
    "is_storage_operational_error",
]


def is_storage_error(exc: BaseException) -> bool:
    """True when ``exc`` was raised by the SQLite driver."""
    return isinstance(exc, sqlite3.Error)


def is_storage_integrity_error(exc: BaseException) -> bool:
    """True for a unique/foreign-key/check constraint violation."""
    return isinstance(exc, sqlite3.IntegrityError)


def is_storage_operational_error(exc: BaseException) -> bool:
    """True for a driver-level operational failure (busy, locked, DDL error)."""
    return isinstance(exc, sqlite3.OperationalError)
