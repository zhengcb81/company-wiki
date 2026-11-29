"""Resolve duplicate durable writes consistently across AUTO repositories."""

from __future__ import annotations

from dataclasses import dataclass
import sqlite3
from typing import Any, Generic, Protocol, TypeVar

from .store_errors import IdempotencyConflictError, IntegrityViolationError


T = TypeVar("T")


@dataclass(frozen=True)
class PutResult(Generic[T]):
    value: T
    created: bool


class _IdempotencyModel(Protocol):
    def to_dict(self) -> dict[str, Any]: ...


def _idempotent_match(
    existing: _IdempotencyModel, new: _IdempotencyModel, ignore_key: str
) -> bool:
    d1 = {k: v for k, v in existing.to_dict().items() if k != ignore_key}
    d2 = {k: v for k, v in new.to_dict().items() if k != ignore_key}
    return d1 == d2


def resolve_idempotency(
    conn: sqlite3.Connection,
    table: str,
    pk_col: str,
    natural_key_cols: tuple[str, ...],
    ignore_col: str,
    col_list: str,
    from_row_fn,
    value,
    exc: sqlite3.IntegrityError,
):
    pk_value = getattr(value, pk_col)
    row = conn.execute(
        f"SELECT {col_list} FROM {table} WHERE {pk_col} = ?", (pk_value,)
    ).fetchone()
    if row is not None:
        existing = from_row_fn(row)
        if _idempotent_match(existing, value, ignore_col):
            return PutResult(value=existing, created=False)
        raise IdempotencyConflictError(
            f"{table} {pk_col}={pk_value} already exists with different content"
        )
    nk_values = tuple(getattr(value, c) for c in natural_key_cols)
    where = " AND ".join(f"{c} = ?" for c in natural_key_cols)
    row = conn.execute(
        f"SELECT {col_list} FROM {table} WHERE {where}", nk_values
    ).fetchone()
    if row is not None:
        existing = from_row_fn(row)
        if _idempotent_match(existing, value, ignore_col):
            return PutResult(value=existing, created=False)
        raise IdempotencyConflictError(
            f"{table} natural key already exists with different content"
        )
    raise IntegrityViolationError(
        f"INSERT {table} failed but no matching record found: {exc}"
    )
