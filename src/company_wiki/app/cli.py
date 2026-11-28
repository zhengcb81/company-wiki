"""Composition root for the owner's installed and Python module commands."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
import sys

from company_wiki import runtime_feedback

__all__ = [
    "company_sources", "narrative_batch", "narrative_read", "source_catalog",
    "source_export_v2", "source_query", "transcript_import",
    "canonical_browser", "document_browser", "financial_statements", "legacy_source_link",
    "legacy_source_recovery", "local_prepare", "official_source", "processed_document",
    "scheduled_reading", "source_citation", "source_readiness", "source_stream", "t3_workspace",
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
        return scheduled_reading([*effective_argv[:command_index], *effective_argv[command_index + 1:]])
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


@runtime_feedback.entry("local-source-prepare")
def local_prepare(argv: Sequence[str] | None = None) -> int:
    with _loading("local-source-prepare"):
        from company_wiki.source_catalog.local_prepare_command import execute

    return execute(argv)


@runtime_feedback.entry("official-source", machine_stderr=True)
def official_source(argv: Sequence[str] | None = None) -> int:
    with _loading("official-source"):
        from company_wiki.source_catalog.official_source_command import execute

    return execute(argv)


@runtime_feedback.entry("processed-document", machine_stderr=True)
def processed_document(argv: Sequence[str] | None = None) -> int:
    with _loading("processed-document"):
        from company_wiki.source_catalog.processed_document_command import execute

    return execute(argv)


@runtime_feedback.entry("canonical-browser", machine_stderr=True)
def canonical_browser(argv: Sequence[str] | None = None) -> int:
    with _loading("canonical-browser"):
        from company_wiki.source_catalog.canonical_browser_command import execute

    return execute(argv)


@runtime_feedback.entry("document-browser", machine_stderr=True)
def document_browser(argv: Sequence[str] | None = None) -> int:
    with _loading("document-browser"):
        from company_wiki.source_catalog.document_browser_command import execute

    return execute(argv)


@runtime_feedback.entry("legacy-source-link", machine_stderr=True)
def legacy_source_link(argv: Sequence[str] | None = None) -> int:
    with _loading("legacy-source-link"):
        from company_wiki.source_catalog.legacy_source_link_command import execute

    return execute(argv)


@runtime_feedback.entry("legacy-source-recovery", machine_stderr=True)
def legacy_source_recovery(argv: Sequence[str] | None = None) -> int:
    with _loading("legacy-source-recovery"):
        from company_wiki.source_catalog.legacy_source_recovery_command import execute

    return execute(argv)


@runtime_feedback.entry("source-citation", machine_stderr=True)
def source_citation(argv: Sequence[str] | None = None) -> int:
    with _loading("source-citation"):
        from company_wiki.source_catalog.source_citation_command import execute

    return execute(argv)


@runtime_feedback.entry("source-readiness", machine_stderr=True)
def source_readiness(argv: Sequence[str] | None = None) -> int:
    with _loading("source-readiness"):
        from company_wiki.source_catalog.source_readiness_command import execute

    return execute(argv)


@runtime_feedback.entry("source-stream", machine_stderr=True)
def source_stream(argv: Sequence[str] | None = None) -> int:
    with _loading("source-stream"):
        from company_wiki.source_catalog.source_stream_command import execute

    return execute(argv)


@runtime_feedback.entry("financial-statements")
def financial_statements(argv: Sequence[str] | None = None) -> int:
    with _loading("financial-statements"):
        from company_wiki.source_catalog.financial_statements.command import execute

    return execute(argv)


@runtime_feedback.entry("t3-workspace", quiet_success=True)
def t3_workspace(argv: list[str] | None = None) -> int:
    with _loading("t3-workspace"):
        from company_wiki.source_catalog.t3_workspace_command import execute
        from company_wiki.source_catalog.source_reader_cli import main as source_read

    return execute(argv, bound_handlers={
        "catalog": source_catalog, "query": source_query,
        "local_prepare": local_prepare, "open": source_read,
    })

@runtime_feedback.entry("scheduled-reading")
def scheduled_reading(argv: Sequence[str] | None = None) -> int:
    with _loading("scheduled-reading"):
        from company_wiki.automation.scheduled_summary import ConfiguredReadingSummaries
        from company_wiki.source_catalog.incremental_command import run_incremental

    return run_incremental(argv, summary_owner=ConfiguredReadingSummaries())
