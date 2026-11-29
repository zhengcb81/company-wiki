"""Versioned AutomationStore schema migration and read-only validation.

This module owns the frozen DDL, the version migration algorithm and the
read-only schema report.  It deliberately depends only on the Python standard
library: it does not import the legacy scheduler, generate business IDs, perform
CRUD, read configuration/environment variables, or open a default database path.

Ordinary opens inspect version/structure. Data integrity and foreign keys are
scanned once before actual migration commits, or by explicit validate_database.

Hard rules (enforced by tests M01-M17 and the boundary scan):

* The DDL statements are frozen; a missing table, extra table, altered column,
  altered unique constraint or altered foreign key is a drift error, never
  silently repaired.
* Every connection applies the same PRAGMAs; write transactions are explicit and
  roll back on any failure.
* A pre-existing file that is not SQLite, or a schema that has drifted, fails
  closed.  Read-only classification and validation never modify the file, so a
  rejected migration leaves the database byte-for-byte untouched.
"""

from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 8

EXPECTED_TABLES_V1 = frozenset(
    {
        "events",
        "jobs",
        "job_dependencies",
        "attempts",
        "approvals",
        "effects",
        "outbox",
        "notifications",
    }
)
EXPECTED_TABLES_V2 = EXPECTED_TABLES_V1 | {"runtime_gate"}
EXPECTED_TABLES_V7 = EXPECTED_TABLES_V2 | {
    "narrative_runs", "narrative_run_jobs", "narrative_model_reservations",
}
EXPECTED_TABLES = EXPECTED_TABLES_V7 | {"narrative_storage_allocations"}

BackupHook = Callable[[Path, int, int], Path]

SQLITE_HEADER = b"SQLite format 3\x00"
_CONNECT_TIMEOUT_S = 5.0


# --------------------------------------------------------------------------- #
# Frozen schema v1 DDL (single source of truth; matches AUTO-D exactly).
# --------------------------------------------------------------------------- #
_DDL_V1_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE events (
      event_id TEXT PRIMARY KEY,
      event_type TEXT NOT NULL,
      subject_type TEXT NOT NULL,
      subject_id TEXT NOT NULL,
      input_hash TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      policy_version TEXT NOT NULL,
      occurred_at TEXT NOT NULL,
      observed_at TEXT NOT NULL,
      UNIQUE(event_type, subject_type, subject_id, input_hash, policy_version)
    )
    """,
    """
    CREATE TABLE jobs (
      job_id TEXT PRIMARY KEY,
      job_key TEXT NOT NULL UNIQUE,
      job_type TEXT NOT NULL,
      subject_type TEXT NOT NULL,
      subject_id TEXT NOT NULL,
      input_hash TEXT NOT NULL,
      policy_version TEXT NOT NULL,
      handler_version TEXT NOT NULL,
      risk_class TEXT NOT NULL,
      status TEXT NOT NULL,
      priority INTEGER NOT NULL DEFAULT 0,
      not_before TEXT NOT NULL,
      max_attempts INTEGER NOT NULL,
      created_from_event_id TEXT NOT NULL REFERENCES events(event_id),
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      last_error_code TEXT,
      last_error_detail TEXT
    )
    """,
    """
    CREATE TABLE job_dependencies (
      job_id TEXT NOT NULL REFERENCES jobs(job_id),
      depends_on_job_id TEXT NOT NULL REFERENCES jobs(job_id),
      required_status TEXT NOT NULL DEFAULT 'succeeded',
      PRIMARY KEY(job_id, depends_on_job_id)
    )
    """,
    """
    CREATE TABLE attempts (
      attempt_id TEXT PRIMARY KEY,
      job_id TEXT NOT NULL REFERENCES jobs(job_id),
      attempt_no INTEGER NOT NULL,
      worker_id TEXT NOT NULL,
      lease_token TEXT NOT NULL UNIQUE,
      lease_until TEXT NOT NULL,
      started_at TEXT NOT NULL,
      heartbeat_at TEXT NOT NULL,
      finished_at TEXT,
      outcome TEXT,
      result_json TEXT,
      error_code TEXT,
      error_detail TEXT,
      UNIQUE(job_id, attempt_no)
    )
    """,
    """
    CREATE TABLE approvals (
      approval_id TEXT PRIMARY KEY,
      job_id TEXT NOT NULL REFERENCES jobs(job_id),
      action_hash TEXT NOT NULL,
      reviewer_principal TEXT NOT NULL,
      reviewer_session_id TEXT NOT NULL,
      role TEXT NOT NULL,
      decision TEXT NOT NULL,
      decided_at TEXT NOT NULL,
      receipt_hash TEXT NOT NULL,
      UNIQUE(job_id, role, reviewer_principal, receipt_hash)
    )
    """,
    """
    CREATE TABLE effects (
      effect_id TEXT PRIMARY KEY,
      effect_key TEXT NOT NULL UNIQUE,
      job_id TEXT NOT NULL REFERENCES jobs(job_id),
      effect_type TEXT NOT NULL,
      target TEXT NOT NULL,
      before_hash TEXT,
      intended_after_hash TEXT,
      actual_after_hash TEXT,
      status TEXT NOT NULL,
      created_at TEXT NOT NULL,
      verified_at TEXT
    )
    """,
    """
    CREATE TABLE outbox (
      outbox_id TEXT PRIMARY KEY,
      effect_id TEXT NOT NULL UNIQUE REFERENCES effects(effect_id),
      payload_json TEXT NOT NULL,
      status TEXT NOT NULL,
      attempt_count INTEGER NOT NULL DEFAULT 0,
      not_before TEXT NOT NULL,
      lease_token TEXT,
      lease_until TEXT,
      last_error TEXT
    )
    """,
    """
    CREATE TABLE notifications (
      notification_id TEXT PRIMARY KEY,
      notification_key TEXT NOT NULL UNIQUE,
      job_id TEXT REFERENCES jobs(job_id),
      channel TEXT NOT NULL,
      severity TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      status TEXT NOT NULL,
      created_at TEXT NOT NULL,
      delivered_at TEXT
    )
    """,
)

# Backward-compatible private alias retained for the original v1 contract tests.
_DDL_STATEMENTS = _DDL_V1_STATEMENTS

_DDL_V2_STATEMENTS: tuple[str, ...] = (
    """
    ALTER TABLE attempts
    ADD COLUMN runtime_generation INTEGER NOT NULL DEFAULT 0
    """,
    """
    CREATE TABLE runtime_gate (
      singleton_id INTEGER PRIMARY KEY CHECK(singleton_id=1),
      desired_state TEXT NOT NULL CHECK(desired_state IN ('paused','enabled')),
      control_generation INTEGER NOT NULL CHECK(control_generation>=1),
      updated_at TEXT NOT NULL
    )
    """,
    """
    INSERT INTO runtime_gate (
      singleton_id, desired_state, control_generation, updated_at
    ) VALUES (1, 'paused', 1, '1970-01-01T00:00:00Z')
    """,
    """
    CREATE INDEX idx_jobs_claim
    ON jobs(status, not_before, priority DESC, created_at, job_id)
    """,
    """
    CREATE INDEX idx_attempts_latest
    ON attempts(job_id, attempt_no DESC)
    """,
    """
    CREATE INDEX idx_outbox_claim
    ON outbox(status, not_before, lease_until, outbox_id)
    """,
)

_DDL_V3_STATEMENTS: tuple[str, ...] = (
    """CREATE TABLE narrative_runs (
      run_id TEXT PRIMARY KEY,
      input_hash TEXT NOT NULL,
      scope_sha256 TEXT NOT NULL,
      model_id TEXT NOT NULL,
      prompt_version TEXT NOT NULL,
      pricing_version TEXT NOT NULL,
      input_micro_usd_per_million_tokens INTEGER NOT NULL CHECK(input_micro_usd_per_million_tokens>=0),
      output_micro_usd_per_million_tokens INTEGER NOT NULL CHECK(output_micro_usd_per_million_tokens>=0),
      max_tokens INTEGER NOT NULL CHECK(max_tokens>=0),
      max_micro_usd INTEGER NOT NULL CHECK(max_micro_usd>=0),
      max_output_bytes INTEGER NOT NULL CHECK(max_output_bytes>=0),
      state TEXT NOT NULL CHECK(state IN ('open','blocked')),
      block_reason TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE narrative_run_jobs (
      run_id TEXT NOT NULL REFERENCES narrative_runs(run_id),
      job_id TEXT NOT NULL UNIQUE REFERENCES jobs(job_id),
      input_hash TEXT NOT NULL,
      handler_version TEXT NOT NULL,
      PRIMARY KEY(run_id,job_id)
    )""",
    """CREATE TABLE narrative_model_reservations (
      attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
      run_id TEXT NOT NULL REFERENCES narrative_runs(run_id),
      job_id TEXT NOT NULL,
      request_sha256 TEXT NOT NULL,
      input_tokens_bound INTEGER NOT NULL CHECK(input_tokens_bound>=0),
      max_output_tokens INTEGER NOT NULL CHECK(max_output_tokens>=0),
      output_bytes_bound INTEGER NOT NULL CHECK(output_bytes_bound>=0),
      reserved_micro_usd INTEGER NOT NULL CHECK(reserved_micro_usd>=0),
      usage_status TEXT NOT NULL CHECK(usage_status IN ('reserved','known','unknown')),
      input_tokens INTEGER CHECK(input_tokens>=0),
      output_tokens INTEGER CHECK(output_tokens>=0),
      estimated_micro_usd INTEGER CHECK(estimated_micro_usd>=0),
      response_sha256 TEXT,
      error_code TEXT,
      output_bytes INTEGER CHECK(output_bytes>=0),
      output_sha256 TEXT,
      reserved_at TEXT NOT NULL,
      usage_settled_at TEXT,
      output_settled_at TEXT,
      FOREIGN KEY(run_id,job_id) REFERENCES narrative_run_jobs(run_id,job_id),
      CHECK((usage_status='known' AND input_tokens IS NOT NULL AND output_tokens IS NOT NULL AND estimated_micro_usd IS NOT NULL)
         OR (usage_status!='known' AND input_tokens IS NULL AND output_tokens IS NULL AND estimated_micro_usd IS NULL))
    )""",
    """CREATE INDEX idx_narrative_reservations_run
       ON narrative_model_reservations(run_id,attempt_id)""",
)


_DDL_V4_STATEMENTS: tuple[str, ...] = (
    """ALTER TABLE narrative_runs ADD COLUMN last_runtime_generation INTEGER
       CHECK(last_runtime_generation IS NULL OR
             (typeof(last_runtime_generation)='integer' AND last_runtime_generation>=1))""",
)

_DDL_V5_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE narrative_runs ADD COLUMN binding_json TEXT",
)

_DDL_V6_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE narrative_run_jobs ADD COLUMN final_generation_json TEXT",
)

_DDL_V7_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE narrative_model_reservations ADD COLUMN paid_response_json TEXT",
)

_DDL_V8_STATEMENTS: tuple[str, ...] = (
    """CREATE TABLE narrative_storage_allocations (
      run_id TEXT NOT NULL REFERENCES narrative_runs(run_id),
      store_id TEXT NOT NULL,
      object_key TEXT NOT NULL,
      byte_size INTEGER NOT NULL CHECK(byte_size>=0),
      created_bytes INTEGER CHECK(created_bytes>=0 AND created_bytes<=byte_size),
      PRIMARY KEY(run_id,store_id,object_key)
    )""",
)


# --------------------------------------------------------------------------- #
# Migration errors (stable code strings; original exceptions chained).
# --------------------------------------------------------------------------- #
class AutomationMigrationError(Exception):
    """Base class for all migration/validation failures."""

    code = "automation_migration_error"

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.code)
        self.detail = detail


class InvalidDatabasePathError(AutomationMigrationError):
    code = "invalid_database_path"


class InvalidDatabaseFileError(AutomationMigrationError):
    code = "invalid_database_file"


class UnsupportedSchemaVersionError(AutomationMigrationError):
    code = "unsupported_schema_version"


class UnknownSchemaError(AutomationMigrationError):
    code = "unknown_schema"


class SchemaDriftError(AutomationMigrationError):
    code = "schema_drift"


class MigrationExecutionError(AutomationMigrationError):
    code = "migration_execution"


class BackupError(AutomationMigrationError):
    code = "backup_failed"


# --------------------------------------------------------------------------- #
# Frozen report value objects.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MigrationReport:
    from_version: int
    to_version: int
    applied_versions: tuple[int, ...]
    backup_path: str | None
    schema_fingerprint: str


@dataclass(frozen=True)
class SchemaStructure:
    """Metadata inspection only; makes no claim about stored data health."""

    user_version: int
    tables: tuple[str, ...]
    schema_fingerprint: str


@dataclass(frozen=True)
class SchemaReport(SchemaStructure):
    integrity_ok: bool
    foreign_key_violations: tuple[tuple, ...]


# --------------------------------------------------------------------------- #
# Public seam: a single private hook through which every DDL statement flows.
# Production code calls ``connection.execute(sql)`` only via this function.
# --------------------------------------------------------------------------- #
def _execute_statement(connection: sqlite3.Connection, sql: str) -> sqlite3.Cursor:
    return connection.execute(sql)


# --------------------------------------------------------------------------- #
# Path and file guards.
# --------------------------------------------------------------------------- #
def _require_valid_path_object(db_path) -> Path:
    if not isinstance(db_path, Path):
        raise InvalidDatabasePathError("db_path must be a pathlib.Path instance")
    if db_path.name == ":memory:" or str(db_path) == ":memory:":
        raise InvalidDatabasePathError(":memory: databases are not supported")
    if db_path.name == "":
        raise InvalidDatabasePathError("db_path must include a database file name")
    return db_path


def _require_writable_target(db_path: Path) -> None:
    parent = db_path.parent
    if not parent.is_dir():
        raise InvalidDatabasePathError(
            f"parent directory does not exist; refusing to create it: {parent}"
        )


def _ensure_sqlite_file(db_path: Path) -> None:
    """Reject a non-empty file that is not a SQLite database.  Empty files are
    treated as valid uninitialized databases (they migrate at v0 -> v1)."""
    size = db_path.stat().st_size
    if size == 0:
        return
    with db_path.open("rb") as handle:
        header = handle.read(len(SQLITE_HEADER))
    if header != SQLITE_HEADER:
        raise InvalidDatabaseFileError(f"not a SQLite database file: {db_path}")


# --------------------------------------------------------------------------- #
# Connection helpers.
# --------------------------------------------------------------------------- #
def _configure_connection(connection: sqlite3.Connection, *, read_only: bool,
                          busy_timeout_ms: int = 5000) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    if busy_timeout_ms == 5000:
        connection.execute("PRAGMA busy_timeout = 5000")
    else:
        connection.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    if not read_only:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = FULL")


def open_writable_connection(db_path: Path, *, timeout_seconds: float | None = None) -> sqlite3.Connection:
    """Connect to the AUTO writer schema with a bounded acquisition deadline."""
    # ``PRAGMA journal_mode = WAL`` needs an exclusive lock that SQLite's busy
    # timeout does NOT cover: concurrent init of the same fresh database can
    # race the first WAL switch and raise ``database is locked``.  Because WAL
    # mode is persisted in the database header, once a concurrent initializer
    # completes the switch our retried ``PRAGMA journal_mode = WAL`` is a
    # no-op. Yield bounded time so the peer can finish; three immediate retries
    # raced the same lock. One total deadline also bounds SQLite's busy waits.
    deadline = time.monotonic() + (_CONNECT_TIMEOUT_S if timeout_seconds is None else timeout_seconds)
    while True:
        remaining = max(0.001, deadline - time.monotonic())
        connection = sqlite3.connect(
            str(db_path), timeout=remaining, isolation_level=None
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


def open_readonly_connection(db_path: Path, *, timeout_seconds: float = _CONNECT_TIMEOUT_S) -> sqlite3.Connection:
    """Open a read-only transaction on the existing database."""
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(
        uri, uri=True, timeout=timeout_seconds, isolation_level=None
    )
    connection.row_factory = sqlite3.Row
    try:
        _configure_connection(connection, read_only=True, busy_timeout_ms=max(1, int(timeout_seconds * 1000)))
        # Version, tables and validation must share a snapshot. In autocommit mode
        # a concurrent migration can otherwise commit between those reads.
        connection.execute("BEGIN")
    except BaseException:
        connection.close()
        raise
    return connection


# An already running ledger may load this module after an in-place update.
_open_readonly_connection = open_readonly_connection
_open_connection = open_writable_connection


def _user_tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [row[0] for row in rows]


def _user_version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


# --------------------------------------------------------------------------- #
# Structured schema fingerprint (independent of sqlite_master whitespace).
# --------------------------------------------------------------------------- #
def _read_structure(
    connection: sqlite3.Connection, expected_tables: frozenset[str]
) -> dict:
    structure: dict[str, dict] = {}
    for table in sorted(expected_tables):
        columns = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        col_tuples = tuple(
            (
                row["cid"],
                row["name"],
                row["type"],
                row["notnull"],
                row["dflt_value"],
                row["pk"],
            )
            for row in columns
        )
        unique_indexes: list[tuple] = []
        ordinary_indexes: list[tuple] = []
        for index in connection.execute(f'PRAGMA index_list("{table}")').fetchall():
            info = connection.execute(
                f'PRAGMA index_xinfo("{index["name"]}")'
            ).fetchall()
            index_columns = tuple(
                (row["name"], row["desc"])
                for row in info
                if row["key"] == 1 and row["name"] is not None
            )
            if index["origin"] == "u":
                unique_indexes.append(tuple(name for name, _desc in index_columns))
            elif index["origin"] == "c":
                ordinary_indexes.append((index["name"], index_columns))
        foreign_keys = connection.execute(
            f'PRAGMA foreign_key_list("{table}")'
        ).fetchall()
        fk_tuples = tuple(
            (
                row["seq"],
                row["from"],
                row["table"],
                row["to"],
                row["on_update"],
                row["on_delete"],
            )
            for row in sorted(foreign_keys, key=lambda r: r["seq"])
        )
        structure[table] = {
            "columns": col_tuples,
            "unique": tuple(sorted(unique_indexes)),
            "indexes": tuple(sorted(ordinary_indexes)),
            "foreign_keys": fk_tuples,
        }
    return structure


@functools.lru_cache(maxsize=8)
def _expected_structure(version: int) -> dict:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        for statement in _DDL_V1_STATEMENTS:
            connection.execute(statement)
        if version in (2, 3, 4, 5, 6, 7, 8):
            for statement in _DDL_V2_STATEMENTS:
                connection.execute(statement)
            tables = EXPECTED_TABLES_V2
            if version in (3, 4, 5, 6, 7, 8):
                for statement in _DDL_V3_STATEMENTS:
                    connection.execute(statement)
                tables = EXPECTED_TABLES_V7
                if version in (4, 5, 6, 7, 8):
                    for statement in _DDL_V4_STATEMENTS:
                        connection.execute(statement)
                if version in (5, 6, 7, 8):
                    for statement in _DDL_V5_STATEMENTS:
                        connection.execute(statement)
                if version in (6, 7, 8):
                    for statement in _DDL_V6_STATEMENTS:
                        connection.execute(statement)
                if version in (7, 8):
                    for statement in _DDL_V7_STATEMENTS:
                        connection.execute(statement)
                if version == 8:
                    for statement in _DDL_V8_STATEMENTS:
                        connection.execute(statement)
                    tables = EXPECTED_TABLES
        elif version == 1:
            tables = EXPECTED_TABLES_V1
        else:
            raise ValueError(f"unsupported expected schema version: {version}")
        return _read_structure(connection, tables)
    finally:
        connection.close()


def _require_expected_structure(
    connection: sqlite3.Connection, *, version: int = SCHEMA_VERSION
) -> None:
    expected_tables = _tables_for_version(version)
    tables = set(_user_tables(connection))
    if tables != expected_tables:
        missing = sorted(expected_tables - tables)
        extra = sorted(tables - expected_tables)
        raise SchemaDriftError(f"table set mismatch; missing={missing} extra={extra}")
    actual = _read_structure(connection, expected_tables)
    expected = _expected_structure(version)
    differences = [
        table
        for table in sorted(set(actual) | set(expected))
        if actual.get(table) != expected.get(table)
    ]
    if differences:
        raise SchemaDriftError(f"schema structure drift in: {differences}")
    if version >= 2:
        gate_rows = connection.execute(
            "SELECT singleton_id, desired_state, control_generation, updated_at "
            "FROM runtime_gate LIMIT 2"
        ).fetchall()
        if len(gate_rows) != 1:
            raise SchemaDriftError("runtime_gate must contain exactly one row")
        gate = gate_rows[0]
        gate_valid = (
            gate["singleton_id"] == 1
            and gate["desired_state"] in {"paused", "enabled"}
            and isinstance(gate["control_generation"], int)
            and gate["control_generation"] >= 1
            and isinstance(gate["updated_at"], str)
            and bool(gate["updated_at"])
        )
        if not gate_valid:
            raise SchemaDriftError("runtime_gate row is invalid")


def _require_database_integrity(connection: sqlite3.Connection) -> None:
    """Scan data once, at an explicit check or before a real migration commits."""
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise SchemaDriftError(f"integrity_check failed: {integrity}")
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise SchemaDriftError(
            f"foreign_key_check violations: {[tuple(row) for row in violations]}"
        )


def _canonical_json(value) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _fingerprint(
    connection: sqlite3.Connection, *, version: int = SCHEMA_VERSION
) -> str:
    expected_tables = _tables_for_version(version)
    return hashlib.sha256(
        _canonical_json(_read_structure(connection, expected_tables)).encode("utf-8")
    ).hexdigest()

def _tables_for_version(version: int) -> frozenset[str]:
    if version == 1:
        return EXPECTED_TABLES_V1
    if version == 2:
        return EXPECTED_TABLES_V2
    if version in (3, 4, 5, 6, 7):
        return EXPECTED_TABLES_V7
    if version == 8:
        return EXPECTED_TABLES
    raise ValueError(f"unsupported schema version: {version}")


# --------------------------------------------------------------------------- #
# Backup hook.
# --------------------------------------------------------------------------- #
def _perform_backup(
    db_path: Path,
    *,
    from_version: int,
    pre_existing: bool,
    backup_hook: BackupHook | None,
) -> str | None:
    if backup_hook is None or not pre_existing:
        return None
    try:
        target = backup_hook(db_path, from_version, SCHEMA_VERSION)
    except BackupError:
        raise
    except Exception as exc:  # noqa: BLE001 - hook is untrusted caller code
        raise BackupError(f"backup hook raised: {exc}") from exc
    if target is None:
        raise BackupError("backup hook returned no path")
    target_path = Path(target)
    if target_path == db_path:
        raise BackupError("backup path must differ from the source database")
    if not target_path.exists() or not target_path.is_file():
        raise BackupError(f"backup receipt file does not exist: {target_path}")
    return str(target_path)


# --------------------------------------------------------------------------- #
# Read-only classification (never modifies the file).
# --------------------------------------------------------------------------- #
def _classify_existing(db_path: Path) -> str:
    connection = open_readonly_connection(db_path)
    try:
        version = _user_version(connection)
        if version > SCHEMA_VERSION:
            raise UnsupportedSchemaVersionError(
                f"user_version {version} is newer than supported {SCHEMA_VERSION}"
            )
        tables = _user_tables(connection)
        if version == SCHEMA_VERSION:
            return f"v{version}"
        if version in (1, 2, 3, 4, 5, 6, 7):
            _require_expected_structure(connection, version=version)
            return f"v{version}"
        unknown = [name for name in tables if name not in EXPECTED_TABLES_V1]
        if unknown:
            raise UnknownSchemaError(
                f"unrecognized tables in uninitialized database: {unknown}"
            )
        return "v0_empty"
    finally:
        connection.close()


def _validate_current_readonly(db_path: Path) -> MigrationReport:
    connection = open_readonly_connection(db_path)
    try:
        version = _user_version(connection)
        if version > SCHEMA_VERSION:
            raise UnsupportedSchemaVersionError(
                f"user_version {version} is newer than supported {SCHEMA_VERSION}"
            )
        if version != SCHEMA_VERSION:
            raise SchemaDriftError("schema version changed during read-only classification")
        _require_expected_structure(connection, version=SCHEMA_VERSION)
        return MigrationReport(
            SCHEMA_VERSION, SCHEMA_VERSION, (), None, _fingerprint(connection)
        )
    finally:
        connection.close()


def _apply_write_migration(
    connection: sqlite3.Connection, backup_path_str: str | None
) -> MigrationReport:
    version = _user_version(connection)
    if version > SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"user_version {version} is newer than supported {SCHEMA_VERSION}"
        )
    if version == SCHEMA_VERSION:
        # Another worker migrated between classification and the write lock.
        _require_expected_structure(connection, version=SCHEMA_VERSION)
        return MigrationReport(
            SCHEMA_VERSION, SCHEMA_VERSION, (), None, _fingerprint(connection)
        )
    from_version = version
    try:
        applied_versions: list[int] = []
        if version == 0:
            tables = _user_tables(connection)
            unknown = [name for name in tables if name not in EXPECTED_TABLES_V1]
            if unknown:
                raise UnknownSchemaError(
                    f"unrecognized tables in uninitialized database: {unknown}"
                )
            for statement in _DDL_V1_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 1")
            version = 1
            applied_versions.append(1)
        if version == 1:
            _require_expected_structure(connection, version=1)
            for statement in _DDL_V2_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 2")
            version = 2
            applied_versions.append(2)
        if version == 2:
            _require_expected_structure(connection, version=2)
            for statement in _DDL_V3_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 3")
            version = 3
            applied_versions.append(3)
        if version == 3:
            _require_expected_structure(connection, version=3)
            for statement in _DDL_V4_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 4")
            version = 4
            applied_versions.append(4)
        if version == 4:
            _require_expected_structure(connection, version=4)
            for statement in _DDL_V5_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 5")
            version = 5
            applied_versions.append(5)
        if version == 5:
            _require_expected_structure(connection, version=5)
            for statement in _DDL_V6_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 6")
            applied_versions.append(6)
            version = 6
        if version == 6:
            _require_expected_structure(connection, version=6)
            for statement in _DDL_V7_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 7")
            applied_versions.append(7)
            version = 7
        if version == 7:
            _require_expected_structure(connection, version=7)
            for statement in _DDL_V8_STATEMENTS:
                _execute_statement(connection, statement)
            connection.execute("PRAGMA user_version = 8")
            applied_versions.append(8)
    except sqlite3.OperationalError as exc:
        raise MigrationExecutionError(
            f"DDL execution failed and was rolled back: {exc}"
        ) from exc
    _require_expected_structure(connection, version=SCHEMA_VERSION)
    _require_database_integrity(connection)
    return MigrationReport(
        from_version,
        SCHEMA_VERSION,
        tuple(applied_versions),
        backup_path_str,
        _fingerprint(connection, version=SCHEMA_VERSION),
    )


def migrate_database(
    db_path: Path, *, backup_hook: BackupHook | None = None
) -> MigrationReport:
    """Create or validate the automation database at the current schema.

    A new file or empty v0 database applies v1 through v5 in one transaction. A
    frozen, valid v1/v2/v3 database requires a successful explicit backup hook before
    it is upgraded in one transaction. The v4-to-v5 nullable binding column is
    additive and atomic, so it needs no full database backup or human receipt.
    Existing v5 databases get read-only schema inspection, without a data scan.
    New databases and actual upgrades get one integrity/FK check before commit.
    """
    db_path = _require_valid_path_object(db_path)
    _require_writable_target(db_path)
    pre_existing = db_path.exists()
    if pre_existing:
        if not db_path.is_file():
            raise InvalidDatabasePathError(
                f"target path is not a regular file: {db_path}"
            )
        _ensure_sqlite_file(db_path)
        classification = _classify_existing(db_path)
    else:
        classification = "new"

    if classification == f"v{SCHEMA_VERSION}":
        return _validate_current_readonly(db_path)

    from_version = {f"v{version}": version for version in range(1, SCHEMA_VERSION)}.get(classification, 0)
    if classification in {"v1", "v2", "v3"} and backup_hook is None:
        raise BackupError(f"v{from_version} to v{SCHEMA_VERSION} upgrade requires an explicit backup hook")
    backup_path_str = _perform_backup(
        db_path,
        from_version=from_version,
        pre_existing=(classification == "v0_empty" or from_version > 0),
        backup_hook=backup_hook,
    )

    connection = open_writable_connection(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            report = _apply_write_migration(connection, backup_path_str)
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")
        return report
    finally:
        connection.close()


def _inspect_schema(connection: sqlite3.Connection) -> SchemaStructure:
    version = _user_version(connection)
    if version > SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"user_version {version} is newer than supported {SCHEMA_VERSION}"
        )
    tables = _user_tables(connection)
    if version in (1, 2, 3, 4, 5, 6, 7, 8):
        _require_expected_structure(connection, version=version)
        fingerprint = _fingerprint(connection, version=version)
    else:
        unknown = [name for name in tables if name not in EXPECTED_TABLES_V1]
        if unknown:
            raise UnknownSchemaError(f"unrecognized tables in database: {unknown}")
        fingerprint = hashlib.sha256(
            _canonical_json({"version": 0, "tables": tables}).encode("utf-8")
        ).hexdigest()
    return SchemaStructure(version, tuple(tables), fingerprint)


def _inspection_connection(db_path: Path) -> sqlite3.Connection:
    db_path = _require_valid_path_object(db_path)
    if not db_path.exists() or not db_path.is_file():
        raise InvalidDatabasePathError(f"database file does not exist: {db_path}")
    _ensure_sqlite_file(db_path)
    return open_readonly_connection(db_path)


@contextmanager
def read_schema_snapshot(db_path: Path):
    """Read supported owner data and its validated schema in one transaction."""
    with closing(_inspection_connection(db_path)) as connection:
        yield connection, _inspect_schema(connection)


def inspect_schema(db_path: Path) -> SchemaStructure:
    """Read-only version/structure inspection; never scans all stored rows."""
    with read_schema_snapshot(db_path) as (_, structure):
        return structure


def validate_database(db_path: Path) -> SchemaReport:
    """Explicit, read-only deep check; never creates or repairs a database."""
    connection = _inspection_connection(db_path)
    try:
        structure = _inspect_schema(connection)
        _require_database_integrity(connection)
        return SchemaReport(
            user_version=structure.user_version,
            tables=structure.tables,
            schema_fingerprint=structure.schema_fingerprint,
            integrity_ok=True,
            foreign_key_violations=(),
        )
    finally:
        connection.close()


__all__ = [
    "SCHEMA_VERSION",
    "EXPECTED_TABLES",
    "BackupHook",
    "MigrationReport",
    "SchemaStructure",
    "SchemaReport",
    "AutomationMigrationError",
    "InvalidDatabasePathError",
    "InvalidDatabaseFileError",
    "UnsupportedSchemaVersionError",
    "UnknownSchemaError",
    "SchemaDriftError",
    "MigrationExecutionError",
    "BackupError",
    "inspect_schema",
    "migrate_database",
    "open_readonly_connection",
    "open_writable_connection",
    "read_schema_snapshot",
    "validate_database",
]
