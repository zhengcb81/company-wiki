"""Composition root for the owner's installed and Python module commands."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import EntryPoint
import json
import sys
from typing import Any, Generic, Protocol, TYPE_CHECKING, TypeVar, cast

from company_wiki import runtime_feedback
from company_wiki.source_contract.source_version import SOURCE_READ_RECEIPT_SCHEMA_VERSION

if TYPE_CHECKING:
    from company_wiki.automation.narrative_evidence_view import NarrativeEvidenceViewQuery
    from company_wiki.automation.narrative_transport import NarrativeTransportReader
    from company_wiki.source_catalog.incremental_run_receipt import ReadingSummaryPort

_T = TypeVar("_T")
_Command = Callable[[Sequence[str] | None], int]
_ListCommand = Callable[[list[str] | None], int]
_BoundCommands = Mapping[str, Callable[[list[str]], int]]


class _NarrativeRun(Protocol):
    def __call__(
        self, argv: Sequence[str] | None, *, loaded_model_options: dict | None,
    ) -> int: ...


class _WorkspaceRun(Protocol):
    def __call__(self, argv: list[str] | None, *, bound_handlers: _BoundCommands) -> int: ...


class _IncrementalRun(Protocol):
    def __call__(self, argv: Sequence[str] | None, *, summary_owner: ReadingSummaryPort) -> int: ...


class _NarrativeDispatch(Protocol):
    def __call__(
        self, operation: str, request: object, reader: NarrativeTransportReader, *,
        view_query: NarrativeEvidenceViewQuery | None,
        verify_replay: bool = False,
    ) -> tuple[bytes, dict[str, Any]]: ...


@dataclass(frozen=True)
class _Target(Generic[_T]):
    """An explicit in-package entry point connected only after run ownership."""

    reference: str

    def load(self) -> _T:
        return cast(_T, EntryPoint("company-wiki-app", self.reference, "company_wiki.app").load())


def _load(operation: str, target: _Target[_T]) -> _T:
    try:
        return target.load()
    except Exception as exc:
        runtime_feedback.record(operation, "unavailable", reason="command_initialization_failed", error=exc)
        raise


__all__ = [
    "canonical_browser",
    "collect_announcement",
    "company_sources",
    "dispatch_transport_request",
    "document_browser",
    "financial_statements",
    "legacy_source_link",
    "legacy_source_recovery",
    "local_prepare",
    "narrative_batch",
    "narrative_read",
    "official_source",
    "processed_document",
    "run_incremental",
    "scheduled_reading",
    "source_catalog",
    "source_citation",
    "source_export",
    "source_export_v2",
    "source_identity",
    "source_query",
    "source_read",
    "source_readiness",
    "source_stream",
    "t3_workspace",
    "transcript_import",
]

_INCREMENTAL_COMMANDS = {
    "discover-incremental", "read-incremental", "incremental-backlog",
    "read-incremental-status", "read-incremental-result",
}

# The application connects only these declared owner ports. External inputs
# cannot supply or change the module and callable names.
_SOURCE_CATALOG: _Target[_Command] = _Target(
    "company_wiki.source_catalog.catalog_command:execute"
)
_SOURCE_EXPORT: _Target[_Command] = _Target(
    "company_wiki.source_contract.export_command:execute"
)
_COLLECT_ANNOUNCEMENT: _Target[_Command] = _Target(
    "company_wiki.source_catalog.announcement_command:execute"
)
_SOURCE_IDENTITY: _Target[_Command] = _Target(
    "company_wiki.source_catalog.identity_command:execute"
)
_SOURCE_QUERY: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_query_command:execute"
)
_COMPANY_SOURCES: _Target[_Command] = _Target(
    "company_wiki.source_catalog.company_sources_command:execute"
)
_SOURCE_EXPORT_V2: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_export_command:execute"
)
_TRANSCRIPT_IMPORT: _Target[_ListCommand] = _Target(
    "company_wiki.source_catalog.transcript_import_command:execute"
)
_NARRATIVE_READ: _Target[_Command] = _Target(
    "company_wiki.automation.narrative_read_command:execute"
)
_NARRATIVE_BATCH: _Target[_NarrativeRun] = _Target(
    "company_wiki.automation.narrative_batch_command:execute"
)
_LOCAL_PREPARE: _Target[_Command] = _Target(
    "company_wiki.source_catalog.local_prepare_command:execute"
)
_OFFICIAL_SOURCE: _Target[_Command] = _Target(
    "company_wiki.source_catalog.official_source_command:execute"
)
_PROCESSED_DOCUMENT: _Target[_Command] = _Target(
    "company_wiki.source_catalog.processed_document_command:execute"
)
_CANONICAL_BROWSER: _Target[_Command] = _Target(
    "company_wiki.source_catalog.canonical_browser_command:execute"
)
_DOCUMENT_BROWSER: _Target[_Command] = _Target(
    "company_wiki.source_catalog.document_browser_command:execute"
)
_LEGACY_SOURCE_LINK: _Target[_Command] = _Target(
    "company_wiki.source_catalog.legacy_source_link_command:execute"
)
_LEGACY_SOURCE_RECOVERY: _Target[_Command] = _Target(
    "company_wiki.source_catalog.legacy_source_recovery_command:execute"
)
_SOURCE_CITATION: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_citation_command:execute"
)
_SOURCE_READINESS: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_readiness_command:execute"
)
_SOURCE_STREAM: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_stream_command:execute"
)
_FINANCIAL_STATEMENTS: _Target[_Command] = _Target(
    "company_wiki.source_catalog.financial_statements.command:execute"
)
_T3_WORKSPACE: _Target[_WorkspaceRun] = _Target(
    "company_wiki.source_catalog.t3_workspace_command:execute"
)
_SCHEDULED_READING: _Target[_IncrementalRun] = _Target(
    "company_wiki.source_catalog.incremental_command:run_incremental"
)
_SOURCE_READ: _Target[_Command] = _Target(
    "company_wiki.source_catalog.source_read_command:execute"
)
_SCHEDULED_SUMMARY: _Target[Callable[[], ReadingSummaryPort]] = _Target(
    "company_wiki.automation.scheduled_summary:ConfiguredReadingSummaries"
)
_NARRATIVE_DISPATCH: _Target[_NarrativeDispatch] = _Target(
    "company_wiki.automation.narrative_read_command:dispatch_transport_request"
)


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
    return _load("source-catalog", _SOURCE_CATALOG)(argv)


@runtime_feedback.command("source-export")
def source_export(argv: Sequence[str] | None = None) -> int:
    return _load("source-export", _SOURCE_EXPORT)(argv)


@runtime_feedback.command("collect-announcement")
def collect_announcement(argv: Sequence[str] | None = None) -> int:
    return _load("collect-announcement", _COLLECT_ANNOUNCEMENT)(argv)


@runtime_feedback.command("source-identity", machine_stderr=True)
def source_identity(argv: Sequence[str] | None = None) -> int:
    return _load("source-identity", _SOURCE_IDENTITY)(argv)


@runtime_feedback.command("source-query")
def source_query(argv: Sequence[str] | None = None) -> int:
    return _load("source-query", _SOURCE_QUERY)(argv)


@runtime_feedback.command("company-sources", machine_stderr=True)
def company_sources(argv: Sequence[str] | None = None) -> int:
    return _load("company-sources", _COMPANY_SOURCES)(argv)


@runtime_feedback.command("source-export-v2", machine_stderr=True)
def source_export_v2(argv: Sequence[str] | None = None) -> int:
    return _load("source-export-v2", _SOURCE_EXPORT_V2)(argv)


@runtime_feedback.command("transcript-import", machine_stderr=True)
def transcript_import(argv: list[str] | None = None) -> int:
    return _load("transcript-import", _TRANSCRIPT_IMPORT)(argv)


@runtime_feedback.command("narrative-read", machine_stderr=True)
def narrative_read(argv: Sequence[str] | None = None) -> int:
    return _load("narrative-read", _NARRATIVE_READ)(argv)


@runtime_feedback.command("narrative-batch")
def narrative_batch(
    argv: Sequence[str] | None = None, *, loaded_model_options: dict | None = None,
) -> int:
    return _load("narrative-batch", _NARRATIVE_BATCH)(argv, loaded_model_options=loaded_model_options)


@runtime_feedback.entry("local-source-prepare")
def local_prepare(argv: Sequence[str] | None = None) -> int:
    return _load("local-source-prepare", _LOCAL_PREPARE)(argv)


@runtime_feedback.entry("official-source", machine_stderr=True)
def official_source(argv: Sequence[str] | None = None) -> int:
    return _load("official-source", _OFFICIAL_SOURCE)(argv)


@runtime_feedback.entry("processed-document", machine_stderr=True)
def processed_document(argv: Sequence[str] | None = None) -> int:
    return _load("processed-document", _PROCESSED_DOCUMENT)(argv)


@runtime_feedback.entry("canonical-browser", machine_stderr=True)
def canonical_browser(argv: Sequence[str] | None = None) -> int:
    return _load("canonical-browser", _CANONICAL_BROWSER)(argv)


@runtime_feedback.entry("document-browser", machine_stderr=True)
def document_browser(argv: Sequence[str] | None = None) -> int:
    return _load("document-browser", _DOCUMENT_BROWSER)(argv)


@runtime_feedback.entry("legacy-source-link", machine_stderr=True)
def legacy_source_link(argv: Sequence[str] | None = None) -> int:
    return _load("legacy-source-link", _LEGACY_SOURCE_LINK)(argv)


@runtime_feedback.entry("legacy-source-recovery", machine_stderr=True)
def legacy_source_recovery(argv: Sequence[str] | None = None) -> int:
    return _load("legacy-source-recovery", _LEGACY_SOURCE_RECOVERY)(argv)


@runtime_feedback.entry("source-citation", machine_stderr=True)
def source_citation(argv: Sequence[str] | None = None) -> int:
    return _load("source-citation", _SOURCE_CITATION)(argv)


@runtime_feedback.entry("source-readiness", machine_stderr=True)
def source_readiness(argv: Sequence[str] | None = None) -> int:
    return _load("source-readiness", _SOURCE_READINESS)(argv)


@runtime_feedback.entry("source-stream", machine_stderr=True)
def source_stream(argv: Sequence[str] | None = None) -> int:
    return _load("source-stream", _SOURCE_STREAM)(argv)


@runtime_feedback.entry("financial-statements")
def financial_statements(argv: Sequence[str] | None = None) -> int:
    return _load("financial-statements", _FINANCIAL_STATEMENTS)(argv)


@runtime_feedback.entry("t3-workspace", quiet_success=True)
def t3_workspace(argv: list[str] | None = None) -> int:
    return _load("t3-workspace", _T3_WORKSPACE)(argv, bound_handlers={
        "catalog": source_catalog, "query": source_query,
        "local_prepare": local_prepare, "open": source_read,
    })


@runtime_feedback.entry("scheduled-reading")
def scheduled_reading(argv: Sequence[str] | None = None) -> int:
    execute = _load("scheduled-reading", _SCHEDULED_READING)
    summary_owner = _load("scheduled-reading", _SCHEDULED_SUMMARY)()
    return execute(argv, summary_owner=summary_owner)


@runtime_feedback.command("source-read", machine_stderr=True)
def source_read(argv: Sequence[str] | None = None) -> int:
    try:
        execute = _SOURCE_READ.load()
    except ImportError as exc:
        runtime_feedback.checkpoint("initialize-reader")
        runtime_feedback.record("source-read", "unavailable", reason="reader_initialization_failed", error=exc)
        receipt = {"schema_version": SOURCE_READ_RECEIPT_SCHEMA_VERSION, "status": "unavailable",
                   "reason": "reader_unavailable"}
        sys.stderr.write(json.dumps(receipt, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n")
        sys.stderr.flush()
        return 1
    return execute(argv)



def dispatch_transport_request(
    operation: str, request: object, reader: NarrativeTransportReader, *,
    view_query: NarrativeEvidenceViewQuery | None = None,
    verify_replay: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    dispatch = _load("narrative-read", _NARRATIVE_DISPATCH)
    if verify_replay:
        return dispatch(operation, request, reader, view_query=view_query, verify_replay=True)
    return dispatch(operation, request, reader, view_query=view_query)


def run_incremental(argv: Sequence[str] | None, *, summary_owner: ReadingSummaryPort) -> int:
    return _load("incremental", _SCHEDULED_READING)(argv, summary_owner=summary_owner)
