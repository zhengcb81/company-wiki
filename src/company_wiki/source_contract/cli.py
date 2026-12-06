"""Read-only deterministic export CLI for company-wiki source contracts."""

from __future__ import annotations

import argparse
from pathlib import Path

from company_wiki import runtime_feedback
from company_wiki.app.cli import source_export as main

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="company-wiki-source-export",
        description="Read-only deterministic source-contract export to stdout",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    child = subparsers.add_parser(
        "export",
        help="verify immutable raw and emit one canonical export bundle",
    )
    child.add_argument("--root", type=Path, required=True, help="immutable source repository root")
    child.add_argument("--manifests", type=Path, action="append", default=[], help="Source Manifest JSONL input; repeatable")
    child.add_argument("--spans", type=Path, action="append", default=[], help="Evidence Span JSONL input; repeatable")
    child.add_argument("--base", type=Path, default=None, help="previous source export bundle for add-only incremental merge")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
