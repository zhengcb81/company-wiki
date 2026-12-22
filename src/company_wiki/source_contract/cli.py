"""Read-only deterministic export CLI for company-wiki source contracts."""

from __future__ import annotations

from company_wiki import runtime_feedback

from .export_command import build_parser, execute

main = runtime_feedback.command("source-export")(execute)

__all__ = ["build_parser", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
