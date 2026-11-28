"""Compatibility entry for the original incremental-reading module."""

from company_wiki.app.cli import run_incremental, scheduled_reading as main
from company_wiki.runtime_feedback import run_cli

__all__ = ["main", "run_incremental"]


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
