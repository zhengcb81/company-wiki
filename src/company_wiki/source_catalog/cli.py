"""Compatibility entry point for the owner application."""

from company_wiki.app.cli import source_catalog as main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
