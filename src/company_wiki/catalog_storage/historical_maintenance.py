"""SQLite access for historical catalog backfill and reconciliation."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Any

from .reader import ReadOnlyCatalogSession, configure_tolerant_sqlite_text_decoding

__all__ = ["CatalogHistoryMaintenance", "open_catalog_history_maintenance"]

_Row = dict[str, Any]
_Params = tuple[Any, ...]
_FetchOne = Callable[[str, _Params], sqlite3.Row | None]
_FetchAll = Callable[[str, _Params], list[sqlite3.Row]]

_BINDINGS_DDL = """
CREATE TABLE IF NOT EXISTS artifact_bindings (
    binding_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL UNIQUE,
    source_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    generator_name TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    bundle_hash TEXT NOT NULL,
    evidence_basis TEXT NOT NULL,
    visibility_state TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL
)
"""


class CatalogHistoryMaintenance:
    """Expose catalog facts and shadow writes without handing out a connection."""

    def __init__(
        self, fetchone: _FetchOne, fetchall: _FetchAll, writer: sqlite3.Connection | None = None,
    ) -> None:
        self.__fetchone = fetchone
        self.__fetchall = fetchall
        self.__writer = writer

    def __execute_write(self, sql: str, params: _Params) -> sqlite3.Cursor:
        if self.__writer is None:
            raise PermissionError("historical catalog maintenance is read-only")
        return self.__writer.execute(sql, params)

    def artifact_candidates(self) -> list[_Row]:
        return [
            dict(row)
            for row in self.__fetchall(
                """SELECT a.artifact_id, a.document_id, a.source_id, a.artifact_role,
                          a.path, a.content_sha256, a.byte_size, a.mime_type,
                          a.generator_name, a.generator_version, a.status, a.error,
                          a.metadata_json, a.created_at, d.primary_source_id,
                          s.content_sha256 AS source_content_sha256
                   FROM artifacts a
                   LEFT JOIN documents d ON d.document_id = a.document_id
                   LEFT JOIN sources s ON s.source_id = d.primary_source_id
                   ORDER BY a.artifact_id""",
                (),
            )
        ]

    def ensure_artifact_bindings(self) -> None:
        self.__execute_write(_BINDINGS_DDL, ())

    def append_artifact_binding(
        self, *, artifact_id: str, binding_id: str, proposal: Mapping[str, str],
        evidence_basis: str, schema_version: str, created_at: str, created_by: str,
    ) -> bool:
        cursor = self.__execute_write(
            """INSERT OR IGNORE INTO artifact_bindings
               (binding_id, artifact_id, source_id, document_id, content_sha256,
                generator_name, generator_version, bundle_hash, evidence_basis,
                visibility_state, schema_version, created_at, created_by)
               VALUES (?,?,?,?,?,?,?,?,?,'shadow',?,?,?)""",
            (binding_id, artifact_id, proposal["source_id"], proposal["document_id"],
             proposal["content_sha256"], proposal["generator_name"], proposal["generator_version"],
             proposal["bundle_hash"], evidence_basis, schema_version, created_at, created_by),
        )
        return cursor.rowcount == 1

    def regulatory_documents(self, roots: tuple[str, ...]) -> list[_Row]:
        placeholders = ",".join("?" for _ in roots)
        return [
            dict(row)
            for row in self.__fetchall(
                f"""SELECT d.document_id, d.title, d.source_status, d.document_kind,
                           d.metadata_json, d.primary_source_id, s.content_sha256,
                           (SELECT GROUP_CONCAT(l.root_id) FROM locations l
                             WHERE l.document_id = d.document_id) AS root_ids
                    FROM documents d
                    LEFT JOIN sources s ON s.source_id = d.primary_source_id
                    WHERE d.source_type = 'regulatory_filing'
                      AND (SELECT COUNT(*) FROM locations l
                            WHERE l.document_id = d.document_id
                              AND l.root_id IN ({placeholders})) > 0
                    ORDER BY d.document_id""",
                roots,
            )
        ]

    def latest_verified_assertion(self, source_id: str) -> _Row | None:
        row = self.__fetchone(
            """SELECT content_sha256 FROM source_metadata_assertions
               WHERE source_id=? AND decision='verified'
               ORDER BY created_at DESC LIMIT 1""",
            (source_id,),
        )
        return dict(row) if row is not None else None

    def append_legacy_assertion(
        self, *, assertion_id: str, source_id: str, document_id: str,
        content_sha256: str | None, acquisition: Mapping[str, Any],
    ) -> None:
        self.__execute_write(
            """INSERT INTO source_metadata_assertions
               (assertion_id, source_id, document_id, entity, market, security_id,
                document_kind, form_type, fiscal_year, fiscal_period, provider,
                provider_document_id, source_url, filing_date, content_sha256,
                evidence_basis, evidence_json, decision, created_at, created_by,
                schema_version, adapter_id, adapter_version, normalized_sha256,
                normalization_status, visibility_state)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                assertion_id, source_id, document_id,
                acquisition.get("company_name"), acquisition.get("market"), acquisition.get("security_id"),
                acquisition.get("document_kind"), acquisition.get("form_type"), acquisition.get("fiscal_year"),
                acquisition.get("fiscal_period"), acquisition.get("provider"),
                acquisition.get("provider_document_id"), acquisition.get("source_url"),
                acquisition.get("filing_date"), content_sha256, "legacy-backfill-v1",
                json.dumps({"origin": "legacy-backfill-v1", "provider": acquisition.get("provider"),
                            "provider_document_id": acquisition.get("provider_document_id"),
                            "source_url": acquisition.get("source_url")}),
                "verified", "2026-08-09", "wu-902", "2.0", "legacy_bridge_v1", "1.0.0",
                "", "capture_ready", "shadow",
            ),
        )

    def source_for_reconciliation(self, source_id: str) -> _Row | None:
        row = self.__fetchone(
            "SELECT source_id, content_sha256 FROM sources WHERE source_id=?", (source_id,),
        )
        return dict(row) if row is not None else None

    def document_binds_source(self, document_id: str, source_id: str) -> bool:
        return self.__fetchone(
            "SELECT document_id FROM documents WHERE document_id=? AND primary_source_id=?",
            (document_id, source_id),
        ) is not None

    def artifact_for_role(self, document_id: str, role: str) -> _Row | None:
        row = self.__fetchone(
            "SELECT artifact_id FROM artifacts WHERE document_id=? AND artifact_role=?",
            (document_id, role),
        )
        return dict(row) if row is not None else None

    def record_reconciled_artifact(
        self, *, artifact_id: str, document_id: str | None, source_id: str | None, role: str,
        path: Path, content_sha256: str, byte_size: int, generator: str, version: str,
        created_at: str,
    ) -> None:
        self.__execute_write(
            """INSERT INTO artifacts
               (artifact_id, document_id, source_id, artifact_role, path,
                content_sha256, byte_size, mime_type, generator_name, generator_version,
                status, error, metadata_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'text/markdown', ?, ?, 'completed', NULL, '{}', ?)""",
            (artifact_id, document_id, source_id, role, str(path), content_sha256,
             byte_size, generator, version, created_at),
        )


@contextmanager
def open_catalog_history_maintenance(
    database_path: Path, *, dry_run: bool, strict_text: bool = True, foreign_keys: bool = False,
) -> Iterator[CatalogHistoryMaintenance]:
    """Read one live snapshot or apply one transaction to an existing catalog."""
    if dry_run:
        with ReadOnlyCatalogSession(
            database_path, timeout=5.0, snapshot=True, strict_text=strict_text,
        ) as reader:
            yield CatalogHistoryMaintenance(reader.fetchone, reader.fetchall)
        return

    uri = database_path.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as connection:
        connection.row_factory = sqlite3.Row
        if not strict_text:
            configure_tolerant_sqlite_text_decoding(connection)
        if foreign_keys:
            connection.execute("PRAGMA foreign_keys=ON")
        with connection:
            connection.execute("BEGIN")
            yield CatalogHistoryMaintenance(
                lambda sql, params: connection.execute(sql, params).fetchone(),
                lambda sql, params: connection.execute(sql, params).fetchall(),
                connection,
            )
