"""Composition root for the owner's installed and Python module commands."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
import sys

from company_wiki import runtime_feedback

__all__ = [
    "company_sources", "narrative_batch", "narrative_read", "source_catalog",
    "source_export_v2", "source_query", "transcript_import",
]

_INCREMENTAL_COMMANDS = {
    "discover-incremental", "read-incremental", "incremental-backlog",
    "read-incremental-status", "read-incremental-result",
}



@contextmanager
def _loading(operation: str) -> Iterator[None]:
    """Retain the original startup failure before rendering the CLI exit."""
    try:
        yield
    except Exception as exc:
        runtime_feedback.record(operation, "unavailable", reason="command_initialization_failed", error=exc)
        raise


@runtime_feedback.command("source-catalog", machine_stderr=True)
def source_catalog(argv: Sequence[str] | None = None) -> int:
    effective_argv = sys.argv[1:] if argv is None else argv
    command_index = 0
    if effective_argv and effective_argv[0] == "--config":
        command_index = 2
    elif effective_argv and effective_argv[0].startswith("--config="):
        command_index = 1
    if len(effective_argv) > command_index and effective_argv[command_index] in _INCREMENTAL_COMMANDS:
        with _loading("source-catalog"):
            from company_wiki.scheduled_reading import main

        return main([*effective_argv[:command_index], *effective_argv[command_index + 1:]])
    with _loading("source-catalog"):
        from company_wiki.source_catalog.catalog_command import execute

    return execute(argv)


@runtime_feedback.command("source-query")
def source_query(argv: Sequence[str] | None = None) -> int:
    with _loading("source-query"):
        from company_wiki.source_catalog.source_query_command import execute

    return execute(argv)


@runtime_feedback.command("company-sources", machine_stderr=True)
def company_sources(argv: Sequence[str] | None = None) -> int:
    with _loading("company-sources"):
        from company_wiki.source_catalog.company_sources_command import execute

    return execute(argv)


@runtime_feedback.command("source-export-v2", machine_stderr=True)
def source_export_v2(argv: Sequence[str] | None = None) -> int:
    with _loading("source-export-v2"):
        from company_wiki.source_catalog.source_export_command import execute

    return execute(argv)


@runtime_feedback.command("transcript-import", machine_stderr=True)
def transcript_import(argv: list[str] | None = None) -> int:
    with _loading("transcript-import"):
        from company_wiki.source_catalog.transcript_import_command import execute

    return execute(argv)


@runtime_feedback.command("narrative-read", machine_stderr=True)
def narrative_read(argv: Sequence[str] | None = None) -> int:
    with _loading("narrative-read"):
        from company_wiki.automation.narrative_read_command import execute

    return execute(argv)


@runtime_feedback.command("narrative-batch")
def narrative_batch(
    argv: Sequence[str] | None = None, *, loaded_model_options: dict | None = None,
) -> int:
    with _loading("narrative-batch"):
        from company_wiki.automation.narrative_batch_command import execute

    return execute(argv, loaded_model_options=loaded_model_options)
