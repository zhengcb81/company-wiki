"""Compatibility entry for the original incremental-reading module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from company_wiki.app.cli import scheduled_reading as main
from company_wiki.runtime_feedback import run_cli

if TYPE_CHECKING:
    from .incremental_command import ReadingSummaryPort

__all__ = ["main", "run_incremental"]


def run_incremental(argv: Sequence[str] | None, *, summary_owner: ReadingSummaryPort) -> int:
    from .incremental_command import run_incremental as execute

    return execute(argv, summary_owner=summary_owner)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
