"""Compatibility entry for the verified source reader."""

from company_wiki.app.cli import source_read as main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
