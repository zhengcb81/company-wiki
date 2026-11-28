"""Compatibility entry point for the owner application."""

from company_wiki.app.cli import processed_document as main
from company_wiki.runtime_feedback import run_cli

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(run_cli(main, machine_stderr=True))
