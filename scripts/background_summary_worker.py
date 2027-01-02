#!/usr/bin/env python3
"""Thin CLI for the decoupled single-tick background LLM summary worker."""

from __future__ import annotations

import argparse
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if find_spec("company_wiki") is None:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from company_wiki.automation.background_summary import (  # noqa: E402
    DEFAULT_WINDOWS_TASK_NAME,
    install_windows_task,
    read_background_llm_telemetry,
    read_background_summary_status,
    render_windows_task_xml,
    run_background_summary_tick,
    uninstall_windows_task,
)


_CLEAN_EXIT_STATUSES = frozenset({
    "completed",
    "already_running",
    "batch_owner_busy",
    "daily_summary_budget_exceeded",
    "queue_empty",
    "tick_time_budget_reached",
    "paused_by_user",
    "dry_run",
})


def _resolve_repo_path(path: Path) -> Path:
    if path.is_absolute() or path.exists():
        return path
    candidate = REPO_ROOT / path
    return candidate if candidate.exists() else path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="background_summary_worker",
        description="Finite single-tick background LLM summary worker and task installer",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    tick = sub.add_parser("tick", help="Run one bounded background summarization tick")
    tick.add_argument("--config", type=Path, default=Path("config/source_catalog.yaml"))
    tick.add_argument(
        "--summary-config", type=Path, default=Path("config/background_summary.json")
    )
    tick.add_argument("--llm-config", type=Path, default=Path("config.yaml"))
    tick.add_argument(
        "--llm-provider",
        choices=("minimax", "glm", "mimo", "deepseek", "openai"),
        default=None,
    )
    tick.add_argument("--automation-db", type=Path, default=None)
    tick.add_argument("--work-dir", type=Path, default=None)
    tick.add_argument("--batch-size", type=int, default=None)
    tick.add_argument("--max-batches", type=int, default=None)
    tick.add_argument("--tick-seconds", type=float, default=None)
    tick.add_argument("--dry-run", action="store_true")
    tick.add_argument("--allow-local-model-http", action="store_true")

    status = sub.add_parser("status", help="Read-only background summary queue & budget status")
    status.add_argument("--config", type=Path, default=Path("config/source_catalog.yaml"))
    status.add_argument(
        "--summary-config", type=Path, default=Path("config/background_summary.json")
    )
    status.add_argument("--automation-db", type=Path, default=None)

    telemetry = sub.add_parser(
        "telemetry", help="Read-only multi-window LLM telemetry and stuck diagnostics"
    )
    telemetry.add_argument("--config", type=Path, default=Path("config/source_catalog.yaml"))
    telemetry.add_argument(
        "--summary-config", type=Path, default=Path("config/background_summary.json")
    )
    telemetry.add_argument("--window", choices=("today", "7d", "30d"), default="today")
    telemetry.add_argument("--automation-db", type=Path, default=None)

    install = sub.add_parser(
        "install-windows-task",
        help="Install (or preview) the Windows Task Scheduler job",
    )
    install.add_argument("--task-name", default=DEFAULT_WINDOWS_TASK_NAME)
    install.add_argument("--interval-minutes", type=int, default=15)
    install.add_argument("--python", type=Path, default=Path(sys.executable))
    install.add_argument("--config", type=Path, default=Path("config/source_catalog.yaml"))
    install.add_argument(
        "--summary-config", type=Path, default=Path("config/background_summary.json")
    )
    install.add_argument("--llm-config", type=Path, default=Path("config.yaml"))
    install.add_argument("--print-xml-only", action="store_true")

    uninstall = sub.add_parser(
        "uninstall-windows-task",
        help="Uninstall the Windows Task Scheduler job",
    )
    uninstall.add_argument("--task-name", default=DEFAULT_WINDOWS_TASK_NAME)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "tick":
        result = run_background_summary_tick(
            config_path=_resolve_repo_path(args.config),
            summary_config_path=_resolve_repo_path(args.summary_config),
            llm_config_path=_resolve_repo_path(args.llm_config),
            llm_provider=args.llm_provider,
            automation_db=args.automation_db,
            work_dir=args.work_dir,
            batch_size=args.batch_size,
            max_batches=args.max_batches,
            tick_seconds=args.tick_seconds,
            dry_run=args.dry_run,
            allow_local_model_http=args.allow_local_model_http,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("status") in _CLEAN_EXIT_STATUSES else 1

    if args.command == "status":
        report = read_background_summary_status(
            config_path=_resolve_repo_path(args.config),
            summary_config_path=_resolve_repo_path(args.summary_config),
            automation_db=args.automation_db,
        )
        print(json.dumps(report, ensure_ascii=False))
        return 0

    if args.command == "telemetry":
        report = read_background_llm_telemetry(
            config_path=_resolve_repo_path(args.config),
            summary_config_path=_resolve_repo_path(args.summary_config),
            window=args.window,
            automation_db=args.automation_db,
        )
        print(json.dumps(report, ensure_ascii=False))
        return 0

    if args.command == "install-windows-task":
        script_path = Path(__file__).resolve()
        config_path = _resolve_repo_path(args.config)
        summary_config_path = _resolve_repo_path(args.summary_config)
        llm_config_path = _resolve_repo_path(args.llm_config)
        if args.print_xml_only:
            xml_text = render_windows_task_xml(
                script_path=script_path,
                config_path=config_path,
                summary_config_path=summary_config_path,
                llm_config_path=llm_config_path,
                python_executable=args.python,
                task_name=args.task_name,
                interval_minutes=args.interval_minutes,
                working_directory=REPO_ROOT,
            )
            print(xml_text)
            return 0
        installed = install_windows_task(
            script_path=script_path,
            config_path=config_path,
            summary_config_path=summary_config_path,
            llm_config_path=llm_config_path,
            python_executable=args.python,
            task_name=args.task_name,
            interval_minutes=args.interval_minutes,
            working_directory=REPO_ROOT,
        )
        print(json.dumps(installed, ensure_ascii=False))
        return 0

    if args.command == "uninstall-windows-task":
        removed = uninstall_windows_task(task_name=args.task_name)
        print(json.dumps(removed, ensure_ascii=False))
        return 0

    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
