"""Compatibility entry for the owner narrative application."""

from company_wiki.app.cli import dispatch_transport_request, narrative_read as main

__all__ = ["main", "dispatch_transport_request"]


if __name__ == "__main__":
    raise SystemExit(main())
