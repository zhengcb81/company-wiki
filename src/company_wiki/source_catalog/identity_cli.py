"""Standalone console entry point for read-only listed-company identification."""

from __future__ import annotations

from company_wiki.app.cli import source_identity as main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
