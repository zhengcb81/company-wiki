"""Read persisted pipeline inventory without opening the catalog writer."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from typing import Any, Sequence

from .reader import ReadOnlyCatalogSession

__all__ = ["PipelineInventory", "PipelineInventoryUnavailable", "read_pipeline_inventory"]


@dataclass(frozen=True)
class PipelineInventory:
    last_scan: dict[str, Any] | None
    index: dict[str, int]
    markdown: dict[str, int]
    summary_counts: dict[str, int]
    summary_failures: list[dict[str, Any]]
    scan_health: dict[str, Any]
    artifact_rows: int
    derived_file_count: int


class PipelineInventoryUnavailable(RuntimeError):
    """The persisted catalog inventory could not be read."""


def _count(reader: ReadOnlyCatalogSession, sql: str, params: Sequence[Any] = ()) -> int:
    row = reader.fetchone(sql, params)
    assert row is not None  # Every query here is a scalar aggregate without GROUP BY.
    return int(row[0])


def read_pipeline_inventory(
    database_path: Path,
    *,
    normalizer: tuple[str, str],
    summary_generator: str,
    observed_at: float,
) -> PipelineInventory | None:
    """Return detached inventory facts; the caller assembles operational status."""
    if not database_path.is_file():
        return None
    try:
        derived_file_count = _derived_file_count(database_path)
        with ReadOnlyCatalogSession(database_path, timeout=30.0, snapshot=True) as reader:
            return _inventory(reader, normalizer, summary_generator, observed_at, derived_file_count)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise PipelineInventoryUnavailable(f"{type(exc).__name__}: {str(exc)[:500]}") from exc


def _inventory(
    reader: ReadOnlyCatalogSession,
    normalizer: tuple[str, str],
    summary_generator: str,
    observed_at: float,
    derived_file_count: int,
) -> PipelineInventory:
    index = _index_counts(reader)
    summary_counts, summary_failures = _summary_facts(reader, summary_generator, observed_at)
    return PipelineInventory(
        last_scan=_last_scan(reader),
        index=index,
        markdown=_markdown_counts(reader, index, normalizer),
        summary_counts=summary_counts,
        summary_failures=summary_failures,
        scan_health=_scan_health(reader),
        artifact_rows=_count(reader, "SELECT COUNT(*) FROM artifacts"),
        derived_file_count=derived_file_count,
    )


def _derived_file_count(database_path: Path) -> int:
    # Historical status locates derived artifacts relative to the project.
    root = database_path.parent.parent / ".source_catalog" / "derived"
    return sum(entry.is_file() for entry in root.rglob("*")) if root.exists() else 0


def _last_scan(reader: ReadOnlyCatalogSession) -> dict[str, Any] | None:
    latest = reader.fetchone(
        """SELECT run_id,started_at,completed_at,status,report_json
        FROM scan_runs WHERE completed_at IS NOT NULL
        ORDER BY started_at DESC,rowid DESC LIMIT 1"""
    )
    last_scan: dict[str, Any] | None = None
    if latest is not None:
        report = json.loads(latest["report_json"] or "{}")
        last_scan = {
            "run_id": latest["run_id"],
            "started_at": latest["started_at"],
            "completed_at": latest["completed_at"],
            "status": latest["status"],
            **report,
            "new_sources": _count(
                reader,
                "SELECT COUNT(*) FROM sources WHERE first_seen_at>=? AND first_seen_at<=?",
                (latest["started_at"], latest["completed_at"]),
            ),
            "new_documents": _count(
                reader,
                "SELECT COUNT(*) FROM documents WHERE first_seen_at>=? AND first_seen_at<=?",
                (latest["started_at"], latest["completed_at"]),
            ),
        }
        if "error_details" not in report:
            legacy_error_rows = reader.fetchall(
                """SELECT root_id,relative_path,error FROM locations
                WHERE last_seen_run=? AND error IS NOT NULL
                AND trim(error)<>'' ORDER BY root_id,relative_path LIMIT 5""",
                (latest["run_id"],),
            )
            last_scan.update(
                {
                    "new_errors": None,
                    "known_quarantined": None,
                    "error_details": [
                        {
                            "root_id": row["root_id"],
                            "relative_path": row["relative_path"],
                            "error": row["error"],
                            "unchanged": None,
                        }
                        for row in legacy_error_rows
                    ],
                }
            )
    return last_scan


def _index_counts(reader: ReadOnlyCatalogSession) -> dict[str, int]:
    active_linked = _count(
        reader,
        """SELECT COUNT(*) FROM locations
        WHERE location_status='active' AND source_id IS NOT NULL""",
    )
    active_unique_sources = _count(
        reader,
        """SELECT COUNT(DISTINCT source_id) FROM locations
        WHERE location_status='active' AND source_id IS NOT NULL""",
    )
    document_statuses = {
        row["source_status"]: int(row["count"])
        for row in reader.fetchall(
            "SELECT source_status,COUNT(*) AS count FROM documents GROUP BY source_status"
        )
    }
    return {
        "physical_locations": _count(
            reader, "SELECT COUNT(*) FROM locations"
        ),
        "active_locations": _count(
            reader,
            "SELECT COUNT(*) FROM locations WHERE location_status='active'",
        ),
        "missing_locations": _count(
            reader,
            "SELECT COUNT(*) FROM locations WHERE location_status='missing'",
        ),
        "quarantined_locations": _count(
            reader,
            "SELECT COUNT(*) FROM locations WHERE location_status='quarantined'",
        ),
        "unique_sources": _count(reader, "SELECT COUNT(*) FROM sources"),
        "documents": _count(reader, "SELECT COUNT(*) FROM documents"),
        "active_documents": document_statuses.get("active", 0),
        "incomplete_documents": document_statuses.get("incomplete", 0),
        "quarantined_documents": document_statuses.get("quarantined", 0),
        "upstream_rejected_documents": document_statuses.get(
            "upstream_rejected", 0
        ),
        "duplicate_copies": max(0, active_linked - active_unique_sources),
        "unlinked_active_locations": _count(
            reader,
            """SELECT COUNT(*) FROM locations
            WHERE location_status='active' AND document_id IS NULL""",
        ),
    }


def _markdown_counts(
    reader: ReadOnlyCatalogSession, index: dict[str, int], normalizer: tuple[str, str],
) -> dict[str, int]:
    markdown_statuses = {
        row["status"]: int(row["count"])
        for row in reader.fetchall(
            """SELECT status,COUNT(*) AS count FROM artifacts
            WHERE artifact_role='normalized' AND generator_name=?
            AND generator_version=? GROUP BY status""",
            normalizer,
        )
    }
    markdown_eligible = _count(
        reader,
        """SELECT COUNT(*) FROM documents d
        JOIN sources s ON s.source_id=d.primary_source_id""",
    )
    blocked_statuses = {
        row["source_status"]: int(row["count"])
        for row in reader.fetchall(
            """SELECT source_status,COUNT(*) AS count FROM documents
            WHERE primary_source_id IS NULL GROUP BY source_status"""
        )
    }
    markdown_retryable_failed = _count(
        reader,
        """SELECT COUNT(*) FROM artifacts WHERE artifact_role='normalized'
        AND generator_name=? AND generator_version=? AND status='failed'
        AND COALESCE(json_extract(metadata_json,'$.terminal'),0)=0""",
        normalizer,
    )
    markdown_terminal_failed = _count(
        reader,
        """SELECT COUNT(*) FROM artifacts WHERE artifact_role='normalized'
        AND generator_name=? AND generator_version=? AND status='failed'
        AND COALESCE(json_extract(metadata_json,'$.terminal'),0)=1""",
        normalizer,
    )
    markdown_blocked = max(0, index["documents"] - markdown_eligible)
    blocked_quarantined = blocked_statuses.get("quarantined", 0)
    blocked_incomplete = blocked_statuses.get("incomplete", 0)
    return {
        "eligible": markdown_eligible,
        "pending": _count(
            reader,
            """SELECT COUNT(*) FROM documents d
            JOIN sources s ON s.source_id=d.primary_source_id
            WHERE NOT EXISTS (
                SELECT 1 FROM artifacts existing
                WHERE existing.document_id=d.document_id
                AND existing.artifact_role='normalized'
                AND existing.generator_name=? AND existing.generator_version=?
                AND NOT (
                    existing.status='failed'
                    AND COALESCE(json_extract(existing.metadata_json,'$.terminal'),0)=0
                )
            )""",
            normalizer,
        ),
        "blocked": markdown_blocked,
        "blocked_quarantined": blocked_quarantined,
        "blocked_incomplete": blocked_incomplete,
        "blocked_other": max(
            0,
            markdown_blocked - blocked_quarantined - blocked_incomplete,
        ),
        "in_progress": 0,
        "completed": markdown_statuses.get("completed", 0),
        "partial": markdown_statuses.get("partial", 0),
        "unsupported": markdown_statuses.get("unsupported", 0),
        "failed": markdown_statuses.get("failed", 0),
        "retryable_failed": markdown_retryable_failed,
        "terminal_failed": markdown_terminal_failed,
    }


def _summary_facts(
    reader: ReadOnlyCatalogSession, summary_generator: str, observed_at: float,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    llm_statuses = {
        row["status"]: int(row["count"])
        for row in reader.fetchall(
            """SELECT status,COUNT(*) AS count FROM artifacts
            WHERE artifact_role='summary' AND generator_name=? GROUP BY status""",
            (summary_generator,),
        )
    }
    llm_failure_rows = reader.fetchall(
        """SELECT document_id,failure_scope,error,retry_after,last_failed_at
        FROM llm_summary_failures WHERE generator_name=?""",
        (summary_generator,),
    )
    return {
        "eligible": _count(
            reader,
            """SELECT COUNT(DISTINCT d.document_id) FROM documents d
            JOIN artifacts a ON a.document_id=d.document_id
            WHERE a.artifact_role='normalized'""",
        ),
        "pending": _count(
            reader,
            """SELECT COUNT(DISTINCT d.document_id) FROM documents d
            JOIN artifacts a ON a.document_id=d.document_id
            WHERE a.artifact_role='normalized' AND NOT EXISTS (
                SELECT 1 FROM artifacts existing
                WHERE existing.document_id=d.document_id
                AND existing.artifact_role='summary'
                AND existing.generator_name=?
            ) AND NOT EXISTS (
                SELECT 1 FROM llm_summary_failures failure
                WHERE failure.document_id=d.document_id
                AND failure.generator_name=? AND failure.retry_after>?
            )""",
            (summary_generator, summary_generator, observed_at),
        ),
        "completed": llm_statuses.get("completed", 0),
        "partial": llm_statuses.get("partial", 0),
    }, [dict(row) for row in llm_failure_rows]


def _scan_health(reader: ReadOnlyCatalogSession) -> dict[str, Any]:
    scan_runs = reader.fetchall(
        """SELECT run_id,started_at,completed_at,status
        FROM scan_runs ORDER BY started_at DESC,rowid DESC LIMIT 20"""
    )
    running_scans = [r for r in scan_runs if r["status"] == "running"]
    interrupted_scans = [r for r in scan_runs if r["status"] == "interrupted"]
    completed_scans = [
        r
        for r in scan_runs
        if r["status"] in {"completed", "completed_with_errors"}
    ]
    interrupted_total = _count(
        reader,
        "SELECT COUNT(*) FROM scan_runs WHERE status='interrupted'",
    )
    stale_running = len(running_scans) > 0 and len(completed_scans) == 0
    return {
        "latest_running_scan": (
            {
                "run_id": running_scans[0]["run_id"],
                "started_at": running_scans[0]["started_at"],
                "status": running_scans[0]["status"],
            }
            if running_scans
            else None
        ),
        "stale_running_scan": stale_running,
        "last_completed_scan": (
            {
                "run_id": completed_scans[0]["run_id"],
                "started_at": completed_scans[0]["started_at"],
                "completed_at": completed_scans[0]["completed_at"],
                "status": completed_scans[0]["status"],
            }
            if completed_scans
            else None
        ),
        "recent_interrupted_count": len(interrupted_scans),
        "interrupted_total": interrupted_total,
    }
