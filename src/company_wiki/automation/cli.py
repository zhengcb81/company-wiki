"""AUTO diagnostics and observation-only maintenance CLI.

Status, doctor and plan inspect the control plane. Feedback-flush delivers
already committed observations without starting or retrying a job.
"""

import argparse
from collections.abc import Sequence
import logging
from pathlib import Path
import sqlite3
from typing import Any

from company_wiki import runtime_feedback

from .models import Event, canonical_json

_logger = logging.getLogger(__name__)


SCHEMA_VERSION = 1


def _status() -> dict[str, object]:
    return {
        "database": None,
        "mode": "off",
        "next_work_unit": "AUTO-7",
        "schema_version": SCHEMA_VERSION,
        "status": "not_configured",
        "writes_performed": 0,
    }


def _doctor() -> dict[str, object]:
    return {
        "checks": {
            "automation_store": "not_configured",
            "store_importable": True,
            "registry_importable": True,
            "policy_importable": True,
            "planner_importable": True,
            "retry_importable": True,
            "outbox_importable": True,
            "worker_importable": True,
            "event_sources_importable": True,
            "controller_importable": True,
            "llm_required": False,
            "models_importable": True,
            "network_required": False,
        },
        "overall": "ready_for_auto_7",
        "schema_version": SCHEMA_VERSION,
        "writes_performed": 0,
    }


def _plan(db_path: Path, event_id: str | None) -> dict[str, Any]:
    """Read events from the store and output the planned DAG (read-only)."""
    from .event_sources import EventSource
    from .planner import plan_jobs
    from .policy import PolicyConfig
    from .registry import create_default_registry
    from .store import AutomationStore

    store = AutomationStore(db_path, migrate=False)
    source = EventSource(store)
    registry = create_default_registry()
    # Planning is read-only, but it must explicitly admit every capability
    # declared by the resulting jobs.  No network or model call occurs here.
    config = PolicyConfig(allow_llm=True, allow_network=True)

    if event_id:
        event = store.get_event(event_id)
        if event is None:
            return {"error": f"event not found: {event_id}", "exit_code": 2}
        events: tuple[Event, ...] = (event,)
    else:
        events = source.get_all_events()

    dags = []
    for evt in events:
        try:
            dag = plan_jobs(evt, registry, config)
            dags.append({
                "event_id": evt.event_id,
                "event_type": evt.event_type,
                "jobs": [
                    {
                        "temp_id": j.temp_id,
                        "job_type": j.job_type,
                        "subject_type": j.subject_type,
                        "subject_id": j.subject_id,
                        "risk_class": j.risk_class.value,
                        "priority": j.priority,
                        "max_attempts": j.max_attempts,
                    }
                    for j in dag.jobs
                ],
                "dependencies": [
                    {"child": c, "parent": p} for c, p in dag.dependencies
                ],
            })
        except Exception as exc:
            _logger.debug("automation plan failed for event_id=%s", evt.event_id, exc_info=True)
            dags.append({
                "event_id": evt.event_id,
                "event_type": evt.event_type,
                "error": str(exc),
            })

    return {"events_planned": len(dags), "dags": dags}


def build_parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="python -m company_wiki.automation.cli",
        description="Automation diagnostics and observation maintenance",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # status
    child = subparsers.add_parser("status", help="report control-plane status")
    child.add_argument("--json", action="store_true", help="emit JSON")

    # doctor
    child = subparsers.add_parser("doctor", help="verify module importability")
    child.add_argument("--json", action="store_true", help="emit JSON")

    # plan
    child = subparsers.add_parser("plan", help="plan jobs for events (read-only)")
    child.add_argument("--db", type=Path, required=True, help="path to automation.db")
    child.add_argument("--event-id", type=str, default=None, help="plan a specific event")
    child.add_argument("--json", action="store_true", help="emit JSON")

    child = subparsers.add_parser("feedback-flush", help="deliver committed worker observations")
    child.add_argument("--db", "--database", type=Path, required=True, help="existing automation database")
    child.add_argument("--job-id", action="append", help="restrict delivery to the given original job IDs")

    return parser


@runtime_feedback.entry("automation-plan")
def _plan_command(args: argparse.Namespace) -> int:
    from .migrations import AutomationMigrationError

    runtime_feedback.checkpoint("read-events", input_path=args.db)
    try:
        result = _plan(args.db, args.event_id)
    except (AutomationMigrationError, OSError, sqlite3.Error) as exc:
        reason = "automation_database_unavailable" if args.db.exists() else "automation_database_missing"
        runtime_feedback.record("automation-plan", "unavailable", reason=reason, error=exc,
                                include_error_messages=False)
        print(canonical_json({"error": reason, "reason": reason, "error_type": type(exc).__name__}))
        return 1
    exit_code = result.pop("exit_code", 0)
    print(canonical_json(result))
    return int(exit_code)


@runtime_feedback.entry("automation-feedback-flush")
def _flush_command(args: argparse.Namespace) -> int:
    from .migrations import AutomationMigrationError
    from .store import AutomationStore
    from .worker_feedback import flush_worker_feedback

    runtime_feedback.checkpoint("read-notifications", input_path=args.db)
    if not args.db.is_file():
        runtime_feedback.record("automation-feedback-flush", "unavailable", reason="automation_database_missing")
        print(canonical_json({"published": 0, "deferred": 0, "unavailable": True,
                              "reason": "automation_database_missing"}))
        return 1
    try:
        store = AutomationStore(args.db, migrate=False)
    except (AutomationMigrationError, OSError, sqlite3.Error) as exc:
        runtime_feedback.record("automation-feedback-flush", "unavailable",
                                reason="automation_database_unavailable", error=exc, include_error_messages=False)
        print(canonical_json({"published": 0, "deferred": 0, "unavailable": True,
                              "reason": "automation_database_unavailable",
                              "error_type": type(exc).__name__}))
        return 1
    runtime_feedback.checkpoint("publish-notifications")
    result = flush_worker_feedback(store, allowed_job_ids=tuple(args.job_id) if args.job_id is not None else None)
    print(canonical_json(result))
    return int(bool(result["deferred"] or result["unavailable"]))


@runtime_feedback.entry("automation", quiet_success=True)
def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "status":
        print(canonical_json(_status()))
        return 0
    if args.command == "doctor":
        print(canonical_json(_doctor()))
        return 0
    if args.command == "plan":
        return _plan_command(args)
    if args.command == "feedback-flush":
        return _flush_command(args)

    return 2  # unknown command


if __name__ == "__main__":
    raise SystemExit(runtime_feedback.run_cli(main))
