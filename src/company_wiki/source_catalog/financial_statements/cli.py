"""Compatibility entry point for the owner application."""

from company_wiki.app.cli import financial_statements as main
from company_wiki.runtime_feedback import run_cli

__all__ = ["FIXTURE_MANIFEST_VERSION", "FixtureFileTransport", "main"]


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
else:
    from .fixture_transport import FIXTURE_MANIFEST_VERSION, FixtureFileTransport
