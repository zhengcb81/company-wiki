"""Owner of SQLite read handles for the source catalog."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any

from .narrative_bundle_versions import NarrativeArtifactVersion, prepared_bundle_versions
from .narrative_local_reads import (
    LocalNarrativeReadObservation,
    exact_local_read_observation,
    latest_local_read_observation,
)

__all__ = [
    "ReadOnlyCatalogSession",
    "catalog_status_counts",
    "configure_tolerant_sqlite_text_decoding",
    "summarize_scan_runs",
]


_CATALOG_STATUS_QUERIES: tuple[tuple[str, str], ...] = (
    ("sources", "SELECT COUNT(*) FROM sources"),
    ("documents", "SELECT COUNT(*) FROM documents"),
    ("active_locations", "SELECT COUNT(*) FROM locations WHERE location_status='active'"),
    ("missing_locations", "SELECT COUNT(*) FROM locations WHERE location_status='missing'"),
    ("normalized_artifacts", "SELECT COUNT(*) FROM artifacts WHERE artifact_role='normalized'"),
    ("summary_artifacts", "SELECT COUNT(*) FROM artifacts WHERE artifact_role='summary'"),
    (
        "llm_summary_artifacts",
        "SELECT COUNT(*) FROM artifacts WHERE artifact_role='summary' "
        "AND generator_name='source_catalog_llm_summary'",
    ),
    ("evidence_spans", "SELECT COUNT(*) FROM evidence_spans"),
)


def catalog_status_counts(fetchone: Callable[[str], sqlite3.Row | None]) -> dict[str, int]:
    """Return the standard catalog row counts from a single read snapshot."""
    return {
        key: int(row[0]) if (row := fetchone(sql)) is not None else 0
        for key, sql in _CATALOG_STATUS_QUERIES
    }


def summarize_scan_runs(
    fetchall: Callable[[str], list[sqlite3.Row]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int, int]:
    """Return (latest_running, latest_completed, interrupted_count, total_runs)."""
    rows = fetchall(
        "SELECT * FROM scan_runs ORDER BY started_at DESC, rowid DESC LIMIT 20"
    )
    latest_running: dict[str, Any] | None = None
    latest_completed: dict[str, Any] | None = None
    interrupted = 0
    for row in rows:
        status = row["status"]
        if status == "running" and latest_running is None:
            latest_running = {
                "run_id": row["run_id"],
                "started_at": row["started_at"],
                "status": "running",
            }
        if status in {"completed", "completed_with_errors"} and latest_completed is None:
            latest_completed = {
                "run_id": row["run_id"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "status": status,
            }
        if status == "interrupted":
            interrupted += 1
    return latest_running, latest_completed, interrupted, len(rows)


def configure_tolerant_sqlite_text_decoding(connection: sqlite3.Connection) -> None:
    """Keep historical invalid UTF-8 visible as replacement characters."""
    connection.text_factory = lambda raw: raw.decode("utf-8", "replace")


def read_catalog_format_version(
    connection: sqlite3.Connection, *, compatible_versions: frozenset[str],
) -> str | None:
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )}
    if "catalog_meta" not in tables:
        if tables:
            raise ValueError("source catalog schema structure: missing catalog_meta")
        return None
    row = connection.execute(
        "SELECT value FROM catalog_meta WHERE key='schema_version'"
    ).fetchone()
    recorded = row[0] if row else None
    if recorded is not None and recorded not in compatible_versions:
        raise ValueError(f"unsupported source catalog schema version: {recorded!r}")
    return recorded


class ReadOnlyCatalogSession:
    """Keep the native handle private and enforce read-only I/O over live catalogs."""

    def __init__(
        self, database_path: Path, *, timeout: float, snapshot: bool = False,
        strict_text: bool = False,
    ) -> None:
        uri = database_path.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=timeout, check_same_thread=False)
        try:
            connection.row_factory = sqlite3.Row
            if not strict_text:
                configure_tolerant_sqlite_text_decoding(connection)
            connection.execute("PRAGMA query_only=ON")
            connection.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
            if snapshot:
                # Keep related SELECTs on one generation until this session closes.
                connection.execute("BEGIN")
        except BaseException:
            connection.close()
            raise
        self.__connection = connection
        self.__access = RLock()

    @contextmanager
    def snapshot(self) -> Iterator[None]:
        """Hold one native read snapshot across a sequence of catalog queries."""
        with self.__access:
            owns_transaction = not self.__connection.in_transaction
            if owns_transaction:
                self.__connection.execute("BEGIN")
            try:
                yield
            finally:
                if owns_transaction:
                    self.__connection.rollback()

    def prepared_narrative_bundles(
        self, *, limit: int, allowed_effect_ids: tuple[str, ...] | None,
    ) -> tuple[NarrativeArtifactVersion, ...]:
        with self.__access:
            return prepared_bundle_versions(
                self.__connection, limit=limit, allowed_effect_ids=allowed_effect_ids,
            )

    def observe_latest_local_narrative_read(
        self, *, document_id: str, source_id: str, source_sha256: str,
    ) -> LocalNarrativeReadObservation | None:
        with self.__access:
            return latest_local_read_observation(
                self.__connection, document_id=document_id, source_id=source_id, source_sha256=source_sha256,
            )

    def observe_local_narrative_read(
        self, *, artifact_version_id: str, document_id: str, source_id: str, source_sha256: str,
    ) -> LocalNarrativeReadObservation | None:
        """Read an exact local product and its original at the same observed version."""
        with self.__access:
            return exact_local_read_observation(
                self.__connection, artifact_version_id=artifact_version_id, document_id=document_id,
                source_id=source_id, source_sha256=source_sha256,
            )


    def catalog_schema_version(self, *, compatible_versions: frozenset[str]) -> str | None:
        """Check the current schema without filling missing metadata or applying DDL."""
        with self.__access:
            return read_catalog_format_version(self.__connection, compatible_versions=compatible_versions)


    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        # The Python connection can share cached statements across cursors.
        # Keep binding, stepping and reading the row in the same critical section.
        with self.__access:
            return self.__connection.execute(sql, tuple(params)).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.__access:
            return list(self.__connection.execute(sql, tuple(params)).fetchall())

    def create_function(self, name: str, arity: int, function: Callable[..., Any], *, deterministic: bool) -> None:
        """Register an in-memory legacy query helper without exposing the connection."""
        with self.__access:
            self.__connection.create_function(name, arity, function, deterministic=deterministic)

    def close(self) -> None:
        with self.__access:
            self.__connection.close()

    def __enter__(self) -> ReadOnlyCatalogSession:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
