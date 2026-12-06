"""CLI for one explicit, create-once official announcement collection."""

from __future__ import annotations

import argparse
from pathlib import Path

from company_wiki import runtime_feedback
from company_wiki.app.cli import collect_announcement as main

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="company-wiki-collect-announcement",
        description=(
            "Create one immutable announcement from an explicit official exchange URL"
        ),
    )
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--company", required=True)
    parser.add_argument("--entity-id", action="append", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--published-date", required=True)
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
