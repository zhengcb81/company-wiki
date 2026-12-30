"""Two-table SQLite ledger for summary execution and hard LLM cost accounting.

Tables
------
1. ``summary_ledger`` — per-work-item execution status, artifact reference,
   error code, and failure count for cooldown / resume.
2. ``llm_usage_log`` — per-attempt metered LLM reservations and settlements,
   enforcing the ``$2.00/day`` UTC hard cap and crash-safe unknown-cost
   accounting (never blindly re-running or zeroing uncertain paid calls).
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Iterator

DAILY_HARD_CAP_MICRO_USD = 2_000_000  # $2.00 / UTC day (hard bottom line)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS summary_ledger (
    work_key TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'skipped', 'failed', 'uncertain')),
    artifact_version_id TEXT,
    artifact_sha256 TEXT,
    artifact_byte_size INTEGER,
    error_code TEXT,
    failure_count INTEGER NOT NULL DEFAULT 0,
    is_transient INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_summary_ledger_run ON summary_ledger (run_id);
CREATE INDEX IF NOT EXISTS idx_summary_ledger_doc ON summary_ledger (document_id, updated_at);

CREATE TABLE IF NOT EXISTS llm_usage_log (
    usage_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'failed', 'unknown')),
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    reserved_micro_usd INTEGER NOT NULL DEFAULT 0,
    charged_micro_usd INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    created_at TEXT NOT NULL,
    settled_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_day ON llm_usage_log (created_at);
CREATE INDEX IF NOT EXISTS idx_llm_usage_run ON llm_usage_log (run_id);
CREATE INDEX IF NOT EXISTS idx_llm_usage_model ON llm_usage_log (model_id, created_at);
"""


class SummaryBudgetExceededError(RuntimeError):
    """Raised when a daily or per-batch LLM cost/token ceiling would be exceeded."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(detail or code)


@dataclass(frozen=True)
class LedgerEntry:
    work_key: str
    run_id: str
    document_id: str
    source_id: str
    source_sha256: str
    status: str
    artifact_version_id: str | None
    artifact_sha256: str | None
    artifact_byte_size: int | None
    error_code: str | None
    failure_count: int
    is_transient: bool
    updated_at: str


@dataclass(frozen=True)
class UsageReservation:
    usage_id: str
    run_id: str
    document_id: str
    provider: str
    model_id: str
    reserved_micro_usd: int
    created_at: str


@dataclass(frozen=True)
class RunBudgetSnapshot:
    charged_tokens: int
    charged_micro_usd: int
    reserved_micro_usd: int
    model_requests: int
    model_attempts: int
    unknown_reservations: int
    unsettled_reservations: int

    def to_receipt_budget(self) -> dict[str, int]:
        return {
            "tokens": self.charged_tokens,
            "estimated_micro_usd": self.charged_micro_usd + self.reserved_micro_usd,
            "unknown_reservations": self.unknown_reservations,
            "unsettled_reservations": self.unsettled_reservations,
        }

    def to_usage_dict(self) -> dict[str, Any]:
        total_micro = self.charged_micro_usd + self.reserved_micro_usd
        return {
            "model_requests": self.model_requests,
            "model_attempts": self.model_attempts,
            "tokens": self.charged_tokens,
            "estimated_micro_usd": total_micro,
            "cost_usd": format(Decimal(total_micro).scaleb(-6), "f"),
            "cost_state": (
                "unknown"
                if (self.unknown_reservations or self.unsettled_reservations)
                else "settled"
            ),
            "unknown_reservations": self.unknown_reservations,
            "unsettled_reservations": self.unsettled_reservations,
        }


def utc_now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_day_prefix(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d")


def compute_micro_usd(
    input_tokens: int,
    output_tokens: int,
    *,
    input_micro_usd_per_million: int,
    output_micro_usd_per_million: int,
) -> int:
    """Compute exact ceiling micro-USD for token counts (never undercharges)."""
    in_num = max(0, input_tokens) * max(0, input_micro_usd_per_million)
    out_num = max(0, output_tokens) * max(0, output_micro_usd_per_million)
    total_num = in_num + out_num
    if total_num == 0:
        return 0
    return (total_num + 999_999) // 1_000_000


def _connect_rw(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


class SummaryLedger:
    """Minimal 2-table SQLite ledger enforcing the $2.00/day hard LLM cap."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._init_schema()

    def _init_schema(self) -> None:
        conn = _connect_rw(self.db_path)
        try:
            conn.executescript(_SCHEMA_SQL)
        finally:
            conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        conn = _connect_rw(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Crash recovery
    # ------------------------------------------------------------------
    def recover_stale_reservations(self, *, now: datetime | None = None) -> int:
        """Mark leftover in-flight reservations from a crashed process as ``unknown``.

        Unknown reservations remain counted against the daily $2.00 cap so a
        crash after sending an HTTP request never bypasses budget ceilings.
        """
        ts = utc_now_iso(now)
        with self._transaction() as conn:
            cur = conn.execute(
                """
                UPDATE llm_usage_log
                SET status = 'unknown',
                    error_code = COALESCE(error_code, 'PROCESS_CRASHED_IN_FLIGHT'),
                    settled_at = ?
                WHERE status = 'reserved'
                """,
                (ts,),
            )
            conn.execute(
                """
                UPDATE summary_ledger
                SET status = 'uncertain',
                    error_code = COALESCE(error_code, 'PROCESS_CRASHED_IN_FLIGHT'),
                    updated_at = ?
                WHERE status = 'running'
                """,
                (ts,),
            )
            return int(cur.rowcount or 0)

    # ------------------------------------------------------------------
    # Summary ledger rows
    # ------------------------------------------------------------------
    def get_entry(self, work_key: str) -> LedgerEntry | None:
        conn = _connect_rw(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM summary_ledger WHERE work_key = ?", (work_key,)
            ).fetchone()
            return self._row_to_entry(row) if row is not None else None
        finally:
            conn.close()

    def upsert_status(
        self,
        *,
        work_key: str,
        run_id: str,
        document_id: str,
        source_id: str,
        source_sha256: str,
        status: str,
        artifact_version_id: str | None = None,
        artifact_sha256: str | None = None,
        artifact_byte_size: int | None = None,
        error_code: str | None = None,
        is_transient: bool = False,
        now: datetime | None = None,
    ) -> None:
        ts = utc_now_iso(now)
        increment_fail = 1 if status in {"failed", "uncertain"} and not is_transient else 0
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO summary_ledger (
                    work_key, run_id, document_id, source_id, source_sha256,
                    status, artifact_version_id, artifact_sha256, artifact_byte_size,
                    error_code, failure_count, is_transient, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(work_key) DO UPDATE SET
                    run_id = excluded.run_id,
                    status = excluded.status,
                    artifact_version_id = COALESCE(excluded.artifact_version_id, summary_ledger.artifact_version_id),
                    artifact_sha256 = COALESCE(excluded.artifact_sha256, summary_ledger.artifact_sha256),
                    artifact_byte_size = COALESCE(excluded.artifact_byte_size, summary_ledger.artifact_byte_size),
                    error_code = excluded.error_code,
                    failure_count = CASE
                        WHEN excluded.status IN ('succeeded', 'skipped') THEN 0
                        ELSE summary_ledger.failure_count + ?
                    END,
                    is_transient = excluded.is_transient,
                    updated_at = excluded.updated_at
                """,
                (
                    work_key,
                    run_id,
                    document_id,
                    source_id,
                    source_sha256,
                    status,
                    artifact_version_id,
                    artifact_sha256,
                    artifact_byte_size,
                    error_code,
                    increment_fail,
                    1 if is_transient else 0,
                    ts,
                    increment_fail,
                ),
            )

    # ------------------------------------------------------------------
    # LLM usage reservation & settlement ($2.00/day hard ceiling)
    # ------------------------------------------------------------------
    def reserve_usage(
        self,
        *,
        run_id: str,
        document_id: str,
        provider: str,
        model_id: str,
        estimated_micro_usd: int,
        estimated_tokens: int = 0,
        daily_cap_micro_usd: int | None = None,
        run_cap_micro_usd: int | None = None,
        run_cap_tokens: int | None = None,
        now: datetime | None = None,
    ) -> UsageReservation:
        """Atomically verify daily ($2.00 hard ceiling) and batch budgets, then reserve."""
        if estimated_micro_usd < 0:
            raise ValueError("estimated_micro_usd must be non-negative")
        effective_daily_cap = DAILY_HARD_CAP_MICRO_USD
        if daily_cap_micro_usd is not None:
            effective_daily_cap = min(max(0, daily_cap_micro_usd), DAILY_HARD_CAP_MICRO_USD)
        ts = utc_now_iso(now)
        day_like = utc_day_prefix(now) + "%"
        usage_id = f"use-{uuid.uuid4().hex}"
        with self._transaction() as conn:
            daily_spent = self._query_daily_spent(conn, day_like)
            if daily_spent + estimated_micro_usd > effective_daily_cap:
                raise SummaryBudgetExceededError(
                    "daily_summary_budget_exceeded",
                    f"daily LLM spend ({daily_spent} + {estimated_micro_usd} micro-USD) "
                    f"exceeds cap {effective_daily_cap} micro-USD",
                )
            if run_cap_micro_usd is not None or run_cap_tokens is not None:
                snap = self._query_run_snapshot(conn, run_id)
                if (
                    run_cap_micro_usd is not None
                    and (snap.charged_micro_usd + snap.reserved_micro_usd + estimated_micro_usd)
                    > run_cap_micro_usd
                ):
                    raise SummaryBudgetExceededError(
                        "MODEL_BUDGET_DENIED",
                        "run cost ceiling reached",
                    )
                if (
                    run_cap_tokens is not None
                    and (snap.charged_tokens + max(0, estimated_tokens)) > run_cap_tokens
                ):
                    raise SummaryBudgetExceededError(
                        "MODEL_BUDGET_DENIED",
                        "run token ceiling reached",
                    )
            conn.execute(
                """
                INSERT INTO llm_usage_log (
                    usage_id, run_id, document_id, provider, model_id,
                    status, input_tokens, output_tokens,
                    reserved_micro_usd, charged_micro_usd, error_code,
                    created_at, settled_at
                ) VALUES (?, ?, ?, ?, ?, 'reserved', 0, 0, ?, 0, NULL, ?, NULL)
                """,
                (usage_id, run_id, document_id, provider, model_id, estimated_micro_usd, ts),
            )
        return UsageReservation(
            usage_id=usage_id,
            run_id=run_id,
            document_id=document_id,
            provider=provider,
            model_id=model_id,
            reserved_micro_usd=estimated_micro_usd,
            created_at=ts,
        )

    def settle_usage(
        self,
        usage_id: str,
        *,
        status: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        charged_micro_usd: int = 0,
        error_code: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Finalize a reservation as ``settled``, ``failed`` ($0), or ``unknown``."""
        if status not in {"settled", "failed", "unknown"}:
            raise ValueError(f"unsupported settlement status: {status!r}")
        ts = utc_now_iso(now)
        with self._transaction() as conn:
            if status == "failed":
                conn.execute(
                    """
                    UPDATE llm_usage_log
                    SET status = 'failed',
                        input_tokens = ?,
                        output_tokens = ?,
                        reserved_micro_usd = 0,
                        charged_micro_usd = 0,
                        error_code = ?,
                        settled_at = ?
                    WHERE usage_id = ?
                    """,
                    (max(0, input_tokens), max(0, output_tokens), error_code, ts, usage_id),
                )
            elif status == "unknown":
                # Preserve reserved_micro_usd so unknown bills remain counted against the daily cap.
                conn.execute(
                    """
                    UPDATE llm_usage_log
                    SET status = 'unknown',
                        input_tokens = ?,
                        output_tokens = ?,
                        error_code = ?,
                        settled_at = ?
                    WHERE usage_id = ?
                    """,
                    (max(0, input_tokens), max(0, output_tokens), error_code, ts, usage_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE llm_usage_log
                    SET status = 'settled',
                        input_tokens = ?,
                        output_tokens = ?,
                        reserved_micro_usd = 0,
                        charged_micro_usd = ?,
                        error_code = ?,
                        settled_at = ?
                    WHERE usage_id = ?
                    """,
                    (
                        max(0, input_tokens),
                        max(0, output_tokens),
                        max(0, charged_micro_usd),
                        error_code,
                        ts,
                        usage_id,
                    ),
                )

    def run_snapshot(self, run_id: str) -> RunBudgetSnapshot:
        conn = _connect_rw(self.db_path)
        try:
            return self._query_run_snapshot(conn, run_id)
        finally:
            conn.close()

    def daily_charged_micro_usd(self, *, now: datetime | None = None) -> int:
        conn = _connect_rw(self.db_path)
        try:
            return self._query_daily_spent(conn, utc_day_prefix(now) + "%")
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Pure read-only classmethods (safe when DB does not exist yet)
    # ------------------------------------------------------------------
    @classmethod
    def read_daily_charged_micro_usd(
        cls, db_path: Path, *, now: datetime | None = None
    ) -> int:
        if not db_path.is_file():
            return 0
        try:
            conn = _connect_ro(db_path)
        except sqlite3.Error:
            return 0
        try:
            return cls._query_daily_spent(conn, utc_day_prefix(now) + "%")
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    @classmethod
    def read_run_exists(cls, db_path: Path, run_id: str) -> bool:
        if not db_path.is_file():
            return False
        try:
            conn = _connect_ro(db_path)
        except sqlite3.Error:
            return False
        try:
            row = conn.execute(
                """
                SELECT 1 FROM summary_ledger WHERE run_id = ?
                UNION ALL
                SELECT 1 FROM llm_usage_log WHERE run_id = ?
                LIMIT 1
                """,
                (run_id, run_id),
            ).fetchone()
            return row is not None
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    @classmethod
    def read_run_snapshot(cls, db_path: Path, run_id: str) -> RunBudgetSnapshot | None:
        if not db_path.is_file():
            return None
        try:
            conn = _connect_ro(db_path)
        except sqlite3.Error:
            return None
        try:
            exists = conn.execute(
                """
                SELECT 1 FROM summary_ledger WHERE run_id = ?
                UNION ALL
                SELECT 1 FROM llm_usage_log WHERE run_id = ?
                LIMIT 1
                """,
                (run_id, run_id),
            ).fetchone()
            if exists is None:
                return None
            return cls._query_run_snapshot(conn, run_id)
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    @classmethod
    def read_failed_documents(cls, db_path: Path) -> list[dict[str, Any]]:
        """Return failed/uncertain summary rows for cooldown computation."""
        if not db_path.is_file():
            return []
        try:
            conn = _connect_ro(db_path)
        except sqlite3.Error:
            return []
        try:
            rows = conn.execute(
                """
                SELECT document_id AS subject_id,
                       error_code AS last_error_code,
                       run_id,
                       failure_count,
                       is_transient,
                       updated_at
                FROM summary_ledger
                WHERE status IN ('failed', 'uncertain')
                """
            ).fetchall()
            return [dict(row) for row in rows]
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    @classmethod
    def recently_rate_limited_models(
        cls,
        db_path: Path,
        *,
        window_seconds: int = 300,
        min_streak: int = 3,
        now: datetime | None = None,
    ) -> set[str]:
        """Return model IDs with >= ``min_streak`` consecutive trailing rate limits.

        Orders by completion timestamp ``COALESCE(settled_at, created_at)`` so
        concurrent in-flight successes finishing after a brief concurrency-burst
        429 clear the streak instead of falsely blacklisting a healthy model.
        """
        if not db_path.is_file() or window_seconds <= 0 or min_streak <= 0:
            return set()
        cutoff = utc_now_iso((now or datetime.now(timezone.utc)) - timedelta(seconds=window_seconds))
        try:
            conn = _connect_ro(db_path)
        except sqlite3.Error:
            return set()
        try:
            rows = conn.execute(
                """
                SELECT model_id, status, error_code, input_tokens, output_tokens
                FROM llm_usage_log
                WHERE COALESCE(settled_at, created_at) >= ?
                ORDER BY COALESCE(settled_at, created_at) ASC, rowid ASC
                """,
                (cutoff,),
            ).fetchall()
        except sqlite3.Error:
            return set()
        finally:
            conn.close()
        trailing: dict[str, int] = {}
        for row in rows:
            mid = row["model_id"]
            if not mid:
                continue
            if row["error_code"] == "MODEL_RATE_LIMIT":
                trailing[mid] = trailing.get(mid, 0) + 1
            elif row["status"] == "settled" and (
                (row["input_tokens"] or 0) > 0 or (row["output_tokens"] or 0) > 0
            ):
                trailing[mid] = 0
        return {mid for mid, count in trailing.items() if count >= min_streak}

    # ------------------------------------------------------------------
    # Internal queries
    # ------------------------------------------------------------------
    @staticmethod
    def _query_daily_spent(conn: sqlite3.Connection, day_like: str) -> int:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(
                CASE
                    WHEN status = 'settled' THEN charged_micro_usd
                    WHEN status IN ('reserved', 'unknown') THEN reserved_micro_usd
                    ELSE 0
                END
            ), 0) AS total
            FROM llm_usage_log
            WHERE created_at LIKE ?
            """,
            (day_like,),
        ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

    @staticmethod
    def _query_run_snapshot(conn: sqlite3.Connection, run_id: str) -> RunBudgetSnapshot:
        row = conn.execute(
            """
            SELECT
                COALESCE(SUM(input_tokens + output_tokens), 0) AS charged_tokens,
                COALESCE(SUM(CASE WHEN status = 'settled' THEN charged_micro_usd ELSE 0 END), 0) AS charged_micro_usd,
                COALESCE(SUM(CASE WHEN status IN ('reserved', 'unknown') THEN reserved_micro_usd ELSE 0 END), 0) AS reserved_micro_usd,
                COALESCE(SUM(CASE WHEN status = 'settled' AND (input_tokens > 0 OR output_tokens > 0) THEN 1 ELSE 0 END), 0) AS model_requests,
                COUNT(*) AS model_attempts,
                COALESCE(SUM(CASE WHEN status = 'unknown' THEN 1 ELSE 0 END), 0) AS unknown_reservations,
                COALESCE(SUM(CASE WHEN status = 'reserved' THEN 1 ELSE 0 END), 0) AS unsettled_reservations
            FROM llm_usage_log
            WHERE run_id = ?
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return RunBudgetSnapshot(0, 0, 0, 0, 0, 0, 0)
        return RunBudgetSnapshot(
            charged_tokens=int(row["charged_tokens"] or 0),
            charged_micro_usd=int(row["charged_micro_usd"] or 0),
            reserved_micro_usd=int(row["reserved_micro_usd"] or 0),
            model_requests=int(row["model_requests"] or 0),
            model_attempts=int(row["model_attempts"] or 0),
            unknown_reservations=int(row["unknown_reservations"] or 0),
            unsettled_reservations=int(row["unsettled_reservations"] or 0),
        )

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> LedgerEntry:
        return LedgerEntry(
            work_key=str(row["work_key"]),
            run_id=str(row["run_id"]),
            document_id=str(row["document_id"]),
            source_id=str(row["source_id"]),
            source_sha256=str(row["source_sha256"]),
            status=str(row["status"]),
            artifact_version_id=row["artifact_version_id"],
            artifact_sha256=row["artifact_sha256"],
            artifact_byte_size=row["artifact_byte_size"],
            error_code=row["error_code"],
            failure_count=int(row["failure_count"] or 0),
            is_transient=bool(row["is_transient"]),
            updated_at=str(row["updated_at"]),
        )


__all__ = [
    "DAILY_HARD_CAP_MICRO_USD",
    "LedgerEntry",
    "RunBudgetSnapshot",
    "SummaryBudgetExceededError",
    "SummaryLedger",
    "UsageReservation",
    "compute_micro_usd",
    "utc_day_prefix",
    "utc_now_iso",
]
