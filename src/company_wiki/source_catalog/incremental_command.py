"""Public CLI for bounded incremental discovery and reading (scheduled refresh).

Both commands take one JSON request on stdin and write one JSON response on
stdout.  They reuse the generic catalog configuration and the existing
acquisition adapters; discovery never downloads an original, and the local
reading tier never calls a model.  The ``summary`` reading tier composes the
existing configured batch entry when its sidecar configuration is supplied.

The top-level scheduled-reading entry supplies the summary owner.
"""

from __future__ import annotations

from company_wiki import runtime_feedback
from company_wiki.cli_streams import operation_diagnostics

import argparse
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import sys
from typing import Sequence

from company_wiki.document_model import NARRATIVE_READ_RESULT_ROLE
from company_wiki.projection import read_persisted_narrative_result
from company_wiki.source_contract.source_version import SourceReadError

from .acquisition import AcquisitionCoordinator
from .acquisition_config import load_acquisition_config
from .config import load_catalog_config
from .download_budget import AcquisitionBudget
from .incremental_discovery import (
    IncrementalDiscoveryError,
    IncrementalDiscoveryRequest,
    IncrementalDiscoveryService,
)
from .incremental_read import (
    BACKLOG_UNREAD,
    INCREMENTAL_READ_REQUEST_SCHEMA,
    IncrementalReadError,
    IncrementalReadRequest,
    IncrementalReadService,
    READING_LEVEL_SUMMARY,
    ReadingBacklogRequest,
    ReadResultRef,
)
from .incremental_run_receipt import IncrementalRunReceipts, ReadingSummaryPort
from .narrative_artifact_store import (
    LocalNarrativeObjectStore, NarrativeArtifactNotVisibleError, NarrativeArtifactReader,
)
from .reader import CatalogReaderUnavailable
from .catalog_facade import SourceCatalog
from .incremental_discovery import DiscoveryIdentity, bind_discovery_identity


INCREMENTAL_READ_RESUME_REQUEST_SCHEMA = "cwp-incremental-read-resume-request/1"


def _parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="company-wiki-incremental",
        description="Bounded metadata discovery and bounded reading over exact sources",
    )
    parser.add_argument(
        "--config", type=Path, default=Path("config/source_catalog.yaml"),
        help="versioned source-catalog YAML configuration",
    )
    parser.add_argument("--request-stdin", action="store_true",
                        help="read the JSON request from standard input (the default)")
    parser.add_argument(
        "--acquisition-config", type=Path,
        default=Path("config/source_acquisition.yaml"),
        help="acquisition adapter configuration (discovery only)",
    )
    parser.add_argument(
        "--llm-config", type=Path,
        help="LLM provider configuration; enables the summary reading tier",
    )
    parser.add_argument("--llm-provider", choices=("minimax", "glm", "mimo", "deepseek", "openai"))
    parser.add_argument("--allow-local-model-http", action="store_true")
    parser.add_argument(
        "--summary-batch-config", type=Path,
        help=(
            "JSON sidecar with the batch engine settings the summary tier "
            "uses (profile, caps, pricing, model request fields); CWP-owned "
            "configuration, never carried by the caller"
        ),
    )
    parser.add_argument(
        "--automation-db", type=Path,
        help="automation database for the composed summary batch",
    )
    parser.add_argument(
        "--work-dir", type=Path,
        help="run-owned work directory for the composed summary batch",
    )
    return parser


def _read_request() -> dict:
    content = sys.stdin.buffer.read()
    if not content:
        raise ValueError("request body is empty")
    request = json.loads(content.decode("utf-8", errors="strict"))
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    return request


def _project_root(config_path: Path) -> Path:
    return config_path.parents[1]


def _run_discovery(args: argparse.Namespace, request: dict) -> dict:
    config_path = args.config.resolve(strict=True)
    project_root = _project_root(config_path)
    config = load_catalog_config(config_path, project_root=project_root)
    acquisition_path = args.acquisition_config
    if not acquisition_path.is_absolute():
        acquisition_path = project_root / acquisition_path
    acquisition = load_acquisition_config(
        acquisition_path.resolve(strict=True), project_root=project_root
    )
    catalog = SourceCatalog(config)
    try:
        coordinator = AcquisitionCoordinator(
            catalog=catalog, adapters=acquisition.build_registry(),
            staging_root=acquisition.staging_root,
        )
        service = IncrementalDiscoveryService(catalog=catalog, coordinator=coordinator)
        parsed = IncrementalDiscoveryRequest.from_dict(request)
        budget = AcquisitionBudget.from_limits(
            max_response_bytes=parsed.limits.max_bytes, max_seconds=parsed.limits.max_seconds,
            max_cost_usd=parsed.limits.max_cost_usd,
        )
        response = service.discover(parsed, budget=budget)
        return response.to_dict()
    finally:
        catalog.close()


def _scheduled_backlog(catalog: SourceCatalog, service: IncrementalReadService,
                       request: dict) -> dict:

    identity = DiscoveryIdentity.from_dict(request.get("identity"))
    market = request["identity"]["market"]
    bound = bind_discovery_identity(catalog, identity, market)
    limits = request.get("limits") or {}
    kinds = request.get("document_kinds")
    if isinstance(kinds, list):
        kinds = ["investor_call_transcript" if kind == "earnings_transcript" else kind for kind in kinds]
    parsed = ReadingBacklogRequest.from_dict({
        "schema_version": "cwp-reading-backlog-request/1",
        "entity": bound.entity,
        "document_kinds": kinds,
        "since_date": request.get("since_date"),
        "as_of_date": request.get("as_of_date"),
        "cursor": request.get("cursor"),
        "reading_level": request.get("reading_level"),
        "limits": {"max_items": limits.get("max_items", 64)},
    })
    page = service.backlog(replace(parsed, source_market=market, security_id=bound.security_id))
    return {
        "schema_version": "cwp-incremental-backlog/1",
        "sources": [item.source_ref.to_dict() for item in page.items if item.state == BACKLOG_UNREAD],
        "next_cursor": page.next_cursor,
        "usage": page.usage,
    }


def _run_read(args: argparse.Namespace, request: dict, summary_owner: ReadingSummaryPort) -> dict:
    config_path = args.config.resolve(strict=True)
    project_root = _project_root(config_path)
    config = load_catalog_config(config_path, project_root=project_root)
    schema = request.get("schema_version")
    if schema == "cwp-incremental-read-result-request/1":
        result_ref = ReadResultRef.from_dict(request.get("result_ref"))
        missing = ("the exact read result is not visible"
                   if result_ref.role == NARRATIVE_READ_RESULT_ROLE else "the narrative artifact is not visible")
        try:
            with closing(NarrativeArtifactReader(
                config.database_path, LocalNarrativeObjectStore(config.catalog_dir),
            )) as reader:
                if reader.existing_catalog_schema() is None:
                    raise NarrativeArtifactNotVisibleError(missing)
                return read_persisted_narrative_result(reader, result_ref)
        except CatalogReaderUnavailable as error:
            if error.missing:
                raise NarrativeArtifactNotVisibleError(missing) from error
            raise

    catalog = SourceCatalog(config)
    try:
        service = IncrementalReadService(catalog=catalog)
        if schema == "cwp-incremental-backlog-request/1":
            return _scheduled_backlog(catalog, service, request)
        automation_db = (args.automation_db or config.catalog_dir / "automation.sqlite3").resolve()
        receipts = IncrementalRunReceipts(service, directory=config.catalog_dir / "reading-runs",
                                          automation_db=automation_db, summary_owner=summary_owner)
        if schema == "cwp-incremental-read-status-request/1":
            return receipts.status(request.get("run_id"))
        if schema in {INCREMENTAL_READ_REQUEST_SCHEMA, INCREMENTAL_READ_RESUME_REQUEST_SCHEMA}:
            resume = schema == INCREMENTAL_READ_RESUME_REQUEST_SCHEMA
            if resume and set(request) != {"schema_version", "request"}:
                raise IncrementalReadError("invalid_reading_resume_request")
            parsed = IncrementalReadRequest.from_dict(request["request"] if resume else request)

            def configured_summary(**kwargs):
                return summary_owner.run(args, config_path, parsed.limits.max_seconds, automation_db, **kwargs)

            summary_runner = configured_summary if parsed.reading_level == READING_LEVEL_SUMMARY else None
            if resume:
                return receipts.resume_existing(
                    parsed,
                    summary_runner=summary_runner,
                    new_summary_configured=args.summary_batch_config is not None,
                )
            return receipts.read(
                parsed, summary_runner=summary_runner,
                new_summary_configured=args.summary_batch_config is not None,
            )
        backlog = ReadingBacklogRequest.from_dict(request)
        return service.backlog(backlog).to_dict()
    finally:
        catalog.close()


@runtime_feedback.entry("incremental")
def run_incremental(argv: Sequence[str] | None, *, summary_owner: ReadingSummaryPort) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        parser.error("unrecognized arguments: " + " ".join(unknown))
    request: dict = {}
    related_run = None
    try:
        runtime_feedback.checkpoint("load-request", input_path=args.config)
        request = _read_request()
        operation = request.get("schema_version", "")
        original_request = request.get("request") if operation == INCREMENTAL_READ_RESUME_REQUEST_SCHEMA else request
        related_run = original_request.get("run_id") if isinstance(original_request, dict) else None
        with operation_diagnostics():
            if operation == "cwp-incremental-discovery-request/1":
                runtime_feedback.checkpoint("discover", related_run_id=related_run)
                response = _run_discovery(args, request)
            elif operation in {
                INCREMENTAL_READ_REQUEST_SCHEMA, INCREMENTAL_READ_RESUME_REQUEST_SCHEMA,
                "cwp-reading-backlog-request/1",
                "cwp-incremental-backlog-request/1", "cwp-incremental-read-status-request/1",
                "cwp-incremental-read-result-request/1",
            }:
                runtime_feedback.checkpoint("read", related_run_id=related_run)
                response = _run_read(args, request, summary_owner)
            else:
                raise ValueError("request schema_version must be a cwp-incremental request")
    except (
        IncrementalDiscoveryError, IncrementalReadError, ValueError, OSError, KeyError,
        SourceReadError, CatalogReaderUnavailable, sqlite3.Error,
    ) as exc:
        runtime_feedback.record("incremental", "failed", reason=type(exc).__name__, error=exc,
                                run=related_run or "")
        print(json.dumps({
            "schema_version": "cwp-incremental-error/1",
            "error": str(exc), "error_type": type(exc).__name__,
        }, ensure_ascii=False), file=sys.stderr)
        if args.request_stdin:
            code = str(exc)
            if not code.isascii() or not code.replace("_", "").isalnum():
                code = "incremental_request_failed"
            print(json.dumps({"schema_version": "cwp-incremental-error/1", "error": {"code": code}}))
        return 2
    if operation in {INCREMENTAL_READ_REQUEST_SCHEMA, INCREMENTAL_READ_RESUME_REQUEST_SCHEMA}:
        runtime_feedback.document_results("read-incremental", response)
    if operation == INCREMENTAL_READ_RESUME_REQUEST_SCHEMA and response["resume_status"] != "resumed":
        runtime_feedback.record(
            "read-incremental-resume", "unavailable", run=related_run or "",
            reason=response["resume_status"],
        )
    print(json.dumps(response, ensure_ascii=False))
    return 0


__all__ = ["run_incremental"]
