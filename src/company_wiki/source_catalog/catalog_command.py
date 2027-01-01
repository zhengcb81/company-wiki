"""Command-line interface for the multi-root source catalog."""

from __future__ import annotations

from company_wiki import runtime_feedback

import argparse
import dataclasses
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any, Sequence

from .config import load_catalog_config
from .acquisition import (
    ACQUISITION_SCHEMA_VERSION,
    AcquisitionCoordinator,
    AcquisitionResult,
    AcquisitionStatus,
)
from .acquisition_config import load_acquisition_config
from .acquisition_service import (
    SOURCE_ENSURE_SCHEMA_VERSION,
    SourceAcquisitionService,
    SourceEnsureResult,
    SourceEnsureStatus,
)
from .canonical_writer import CanonicalSourceWriter
from .catalog_facade import SourceCatalog
from .official_filing_ingest import OfficialFilingIngestRequest, ingest_official_filing
from .source_read_policy import source_read_policy_sha256
from .resolver import (
    SOURCE_QUERY_REQUEST_SCHEMA_VERSION,
    ResolutionResult,
    ResolutionStatus,
    SourceRequest,
    SourceResolver,
)
from .security_identity import (
    IdentityResult,
    IdentityStatus,
    OfficialSecurityMasterRefresher,
    SECURITY_MARKETS,
    SecurityIdentityResolutionError,
    SecurityIdentityResolver,
    SecurityMasterStore,
    load_identity_master,
)
from .lock import CatalogOperationLockedError
from .acquisition_failure import attach_acquisition_failure, published_acquisition_failure
from .acquisition_failure import failure_from_result
from .acquisition_observation import observation_from_budget, validated_observation
from .acquisition_journal import AcquisitionJournal
from .catalog_size_report import catalog_size_report
from .close_gap import CloseGapBinding
from .close_gap import CloseGapTransaction
from .download_budget import AcquisitionBudget, AcquisitionLimits
from .error_taxonomy import structured_error
from .policy import export_policy_2x
from .registration_scope import register_groups
from .resolver import build_resolution_envelope
from .source_operation import project_operation_result
from .source_reader import SourceRef
from .source_reader import SourceVersionReader
from .store import restore_document
from .store import retire_document

_logger = logging.getLogger(__name__)


def _retry_on_catalog_lock(
    fn: Any,
    *,
    action: str,
    deadline_seconds: float = 300.0,
    base_seconds: float = 5.0,
    factor: float = 2.0,
) -> Any:
    """Retry a catalog-write call with exponential backoff when the background
    worker holds the global operation lock (ADR-008 lock robustness).

    filing-fetch wraps its downloads in a worker pause-around, so this matters
    mainly for direct CLI usage while the worker's long batch holds the lock.
    The retry is deadline-bounded; exhaustion re-raises the lock error.
    """
    attempt = 1
    backoff = base_seconds
    deadline = time.monotonic() + max(0.0, deadline_seconds)
    while True:
        try:
            return fn()
        except CatalogOperationLockedError as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            wait = min(backoff, remaining)
            print(
                f"[source-catalog] {action} blocked by the catalog lock "
                f"(attempt {attempt}); retrying in {wait:.1f}s: {exc}",
                file=sys.stderr,
            )
            time.sleep(wait)
            attempt += 1
            backoff *= factor


def _parser() -> argparse.ArgumentParser:
    parser = runtime_feedback.ArgumentParser(
        prog="company-wiki-source-catalog",
        description="Catalog source versions, verify raw documents, and export read-only policy snapshots.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/source_catalog.yaml"),
        help="versioned source-catalog YAML configuration",
    )
    parser.add_argument(
        "--failure-result-v1",
        action="store_true",
        help="emit a structured result on a bound ensure or close-gap error with --source-ref-v2",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "discover-incremental",
        help="enumerate bounded provider metadata for the scheduled refresh",
    )
    subparsers.add_parser(
        "read-incremental",
        help="read exact registered sources at the declared reading level",
    )

    scan = subparsers.add_parser("scan", help="scan and hash configured source roots")
    scan.add_argument(
        "--dry-run",
        action="store_true",
        help="count candidates without creating catalog files",
    )
    scan.add_argument(
        "--root-id", action="append", help="scan only this configured root; repeatable"
    )
    register = subparsers.add_parser("register", help="register explicit source groups without root discovery")
    register.add_argument("--root-id", required=True)
    register.add_argument(
        "--relative-path", action="append",
        required=True, help="source group within --root-id; repeatable; no missing sweep",
    )

    source_facts = subparsers.add_parser("source-facts", help="verify bytes and atomically record source facts")
    source_facts.add_argument("--request", type=Path, required=True)

    fingerprint_backfill = subparsers.add_parser(
        "fingerprint-backfill",
        help="compute normalized-text fingerprints for documents lacking one",
    )
    fingerprint_backfill.add_argument("--limit", type=int)

    subparsers.add_parser(
        "policy-export",
        help=(
            "export the root policy snapshot (policy_hash + roots with "
            "${PROJECT_ROOT}-tokenized path_refs) for consumers"
        ),
    )
    subparsers.add_parser("status", help="show catalog counts")

    documents_cmd = subparsers.add_parser(
        "documents", help="manage catalog documents (retire, restore)"
    )
    documents_sub = documents_cmd.add_subparsers(dest="document_action")
    retire_cmd = documents_sub.add_parser(
        "retire", help="soft-delete a document: retired + audit, nothing removed"
    )
    retire_cmd.add_argument("--document-id", required=True)
    retire_cmd.add_argument("--reason", required=True)
    retire_cmd.add_argument("--created-by", default="cli")
    restore_cmd = documents_sub.add_parser(
        "restore", help="reactivate a retired document: active + audit"
    )
    restore_cmd.add_argument("--document-id", required=True)
    restore_cmd.add_argument("--reason", required=True)
    restore_cmd.add_argument("--created-by", default="cli")

    identify = subparsers.add_parser(
        "identify",
        help="resolve a company name, alias, or ticker to one verified listed security",
    )
    identify.add_argument("--query", required=True)
    identify.add_argument("--market")
    identify.add_argument("--exchange")
    identify.add_argument("--identity-cache-dir", type=Path)
    identify.add_argument("--refresh", action="store_true")

    identity_link = subparsers.add_parser(
        "identity-link",
        help="derive cross-market issuer links from an exact verified SEC 20-F SourceRef",
    )
    identity_link.add_argument("--document-id", required=True)
    identity_link.add_argument("--source-id", required=True)
    identity_link.add_argument("--content-sha256", required=True)

    query = subparsers.add_parser(
        "query", help="query catalog metadata and artifact paths"
    )
    query.add_argument("--text")
    query.add_argument("--entity")
    query.add_argument("--document-kind")
    query.add_argument("--source-status")
    query.add_argument("--limit", type=int, default=100)

    subparsers.add_parser(
        "size-report",
        help="read-only catalog size / disk-health report (Phase 4 monitoring)",
    )

    resolve = subparsers.add_parser(
        "resolve",
        help="resolve an existing source before any downloader is considered",
    )
    resolve_identity = resolve.add_mutually_exclusive_group(required=True)
    resolve_identity.add_argument("--entity")
    resolve_identity.add_argument("--company-query")
    resolve.add_argument("--document-kind", required=True)
    resolve.add_argument("--as-of-date", required=True)
    resolve.add_argument("--market")
    resolve.add_argument("--exchange")
    resolve.add_argument("--security-id")
    resolve.add_argument("--identity-scope", choices=("listing", "issuer"))
    resolve.add_argument("--issuer-link-id")
    resolve.add_argument("--identity-cache-dir", type=Path)
    resolve.add_argument("--form-type")
    resolve.add_argument("--fiscal-year", type=int)
    resolve.add_argument("--fiscal-period")
    resolve.add_argument("--language")
    resolve.add_argument("--provider")
    resolve.add_argument("--provider-document-id")
    resolve.add_argument("--mode", choices=("exact", "latest_as_of"))

    ensure = subparsers.add_parser(
        "ensure",
        help="resolve first and optionally acquire one missing source through configured adapters",
    )
    ensure_identity = ensure.add_mutually_exclusive_group(required=True)
    ensure_identity.add_argument("--entity")
    ensure_identity.add_argument("--company-query")
    ensure.add_argument("--document-kind", required=True)
    ensure.add_argument("--as-of-date", required=True)
    ensure.add_argument("--market")
    ensure.add_argument("--exchange")
    ensure.add_argument("--security-id")
    ensure.add_argument("--identity-scope", choices=("listing", "issuer"))
    ensure.add_argument("--issuer-link-id")
    ensure.add_argument("--identity-cache-dir", type=Path)
    ensure.add_argument("--form-type")
    ensure.add_argument("--fiscal-year", type=int)
    ensure.add_argument("--fiscal-period")
    ensure.add_argument("--language")
    ensure.add_argument("--provider")
    ensure.add_argument("--provider-document-id")
    ensure.add_argument(
        "--mode",
        choices=("exact", "latest_as_of"),
        help=(
            "latest_as_of checks current provider metadata; an explicit download "
            "intent can fetch the unique latest source within the supplied limits"
        ),
    )
    ensure.add_argument(
        "--source-ref-v2",
        action="store_true",
        help="emit a pathless versioned operation result for consumer processes",
    )
    ensure.add_argument(
        "--allow-download",
        action="store_true",
        help="explicitly permit adapter discovery/fetch when the catalog has no reusable source",
    )
    ensure.add_argument("--max-download-bytes", type=int)
    ensure.add_argument("--max-download-seconds", type=float)
    ensure.add_argument("--max-download-cost-usd")
    ensure.add_argument("--binding-file", type=Path,
                        help="optional download target scope; read-only ensure ignores it")
    ensure.add_argument(
        "--allow-acquisition-while-paused",
        action="store_true",
        help=(
            "deprecated compatibility flag; a finite explicit download is independent "
            "of legacy background-worker state"
        ),
    )
    ensure.add_argument(
        "--acquisition-config",
        type=Path,
        default=Path("config/source_acquisition.yaml"),
    )
    ensure.add_argument(
        "--worker-config",
        type=Path,
        default=Path("config/source_catalog_worker.yaml"),
        help="deprecated compatibility option; finite acquisition does not read it",
    )

    close_gap = subparsers.add_parser(
        "close-gap",
        help=(
            "fetch a missing source through the same bounded service as ensure; "
            "an optional legacy binding only narrows provider/accession scope"
        ),
    )
    close_gap_identity = close_gap.add_mutually_exclusive_group(required=True)
    close_gap_identity.add_argument("--entity")
    close_gap_identity.add_argument("--company-query")
    close_gap.add_argument("--binding-file", type=Path,
                           help="optional target scope; old hashes/expiry are diagnostic")
    close_gap.add_argument("--max-download-bytes", type=int)
    close_gap.add_argument("--max-download-seconds", type=float)
    close_gap.add_argument("--max-download-cost-usd")
    close_gap.add_argument("--document-kind", required=True)
    close_gap.add_argument("--as-of-date", required=True)
    close_gap.add_argument("--market")
    close_gap.add_argument("--exchange")
    close_gap.add_argument("--security-id")
    close_gap.add_argument("--identity-cache-dir", type=Path)
    close_gap.add_argument("--form-type")
    close_gap.add_argument("--fiscal-year", type=int)
    close_gap.add_argument("--fiscal-period")
    close_gap.add_argument("--language")
    close_gap.add_argument("--provider")
    close_gap.add_argument("--provider-document-id")
    close_gap.add_argument("--mode", choices=("exact", "latest_as_of"))
    close_gap.add_argument("--source-ref-v2", action="store_true",
                           help="emit a pathless versioned operation result for consumer processes")
    close_gap.add_argument(
        "--acquisition-config",
        type=Path,
        default=Path("config/source_acquisition.yaml"),
    )
    close_gap.add_argument(
        "--allow-acquisition-while-paused",
        action="store_true",
        help="deprecated compatibility flag; finite acquisition ignores legacy worker state",
    )
    close_gap.add_argument(
        "--worker-config",
        type=Path,
        default=Path("config/source_catalog_worker.yaml"),
        help="deprecated compatibility option; close-gap does not read it",
    )

    import_official = subparsers.add_parser(
        "import-official-filing",
        help=(
            "download (bounded) or register a local official IR / international-exchange "
            "filing into immutable company storage and the canonical catalog"
        ),
    )
    import_official.add_argument("--entity", required=True)
    import_official.add_argument("--document-kind", required=True)
    import_official.add_argument("--title", required=True)
    import_official.add_argument("--source-url", required=True)
    import_official.add_argument("--market")
    import_official.add_argument("--security-id")
    import_official.add_argument("--publisher")
    import_official.add_argument("--filing-date")
    import_official.add_argument("--fiscal-year", type=int)
    import_official.add_argument("--fiscal-period")
    import_official.add_argument("--language")
    import_official.add_argument("--form-type")
    import_official.add_argument("--provider-document-id")
    import_official.add_argument("--as-of-date")
    import_official.add_argument("--local-file", type=Path)
    import_official.add_argument("--max-download-bytes", type=int)
    import_official.add_argument("--max-download-seconds", type=float)
    import_official.add_argument(
        "--acquisition-config",
        type=Path,
        default=Path("config/source_acquisition.yaml"),
    )
    return parser


def _plain(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "to_dict"):
        return _plain(value.to_dict())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _plain(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _read_only_ensure_result(resolution: ResolutionResult) -> dict[str, Any]:
    """Render an ``ensure``-compatible envelope without a write attempt.

    An exact request without ``--allow-download`` cannot stage, import, or
    journal anything. Keeping it on the reader avoids forcing a writable
    catalog merely to report a reusable or missing source.
    """
    if resolution.status in {
        ResolutionStatus.REUSED_EXACT,
        ResolutionStatus.REUSED_EQUIVALENT,
    }:
        ensure_status = SourceEnsureStatus.REUSED
        acquisition_status = AcquisitionStatus.REUSED
        reason = "existing_catalog_source_reused_before_adapter"
    elif resolution.status is ResolutionStatus.AMBIGUOUS:
        ensure_status = SourceEnsureStatus.AMBIGUOUS
        acquisition_status = AcquisitionStatus.AMBIGUOUS
        reason = resolution.reason
    else:
        ensure_status = SourceEnsureStatus.MISSING
        acquisition_status = AcquisitionStatus.MISSING
        reason = (
            "identity_conflict_no_download"
            if resolution.status is ResolutionStatus.IDENTITY_CONFLICT
            else "download_required_but_not_allowed"
        )
    return SourceEnsureResult(
        schema_version=SOURCE_ENSURE_SCHEMA_VERSION,
        status=ensure_status,
        acquisition=AcquisitionResult(
            schema_version=ACQUISITION_SCHEMA_VERSION,
            status=acquisition_status,
            resolution=resolution,
            reason=reason,
        ),
        resolution=resolution,
        attempt=None,
    ).to_dict()


def _acquisition_for_command(args, project_root: Path):
    """Resolve request and operator limits once, before discovery or download."""
    path = args.acquisition_config
    if not path.is_absolute():
        path = project_root / path
    config = load_acquisition_config(path.resolve(strict=True), project_root=project_root)
    requested = AcquisitionLimits(
        max_response_bytes=args.max_download_bytes,
        max_seconds=args.max_download_seconds,
        max_cost_usd=args.max_download_cost_usd,
    )
    budget = config.request_limits.start_budget(requested, default_seconds=config.timeout_seconds)
    args._acquisition_budget = budget
    return config, budget


def _acquisition_binding_from_args(args, request, budget, project_root):
    """Read optional legacy target/cap data shared by both CLI wrappers."""

    binding_path = args.binding_file
    if binding_path is None:
        return None
    if not binding_path.is_absolute():
        binding_path = project_root / binding_path
    payload = json.loads(binding_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("acquisition scope must be a JSON object")
    accessions = payload.get("allowed_accessions")
    if not isinstance(accessions, list):
        raise ValueError("allowed_accessions must be an array")
    return CloseGapBinding(
        request_id=str(payload.get("request_id", request.request_id)),
        gap_plan_hash=str(payload.get("gap_plan_hash", "")),
        policy_hash=str(payload.get("policy_hash", "")),
        provider=payload["provider"], allowed_accessions=tuple(accessions),
        max_items=payload.get("max_items", 1),
        max_bytes=payload.get("max_bytes", budget.max_response_bytes),
        expires_at=str(payload.get("expires_at", "")),
    )


def _run_ensure_command(
    args: argparse.Namespace,
    config: Any,
    project_root: Path,
    get_catalog: Any,
    source_request: Any,
) -> dict[str, Any]:
    """Execute the read-only or acquisition-capable ``ensure`` command."""
    request, identity = source_request(allow_download=args.allow_download)
    if not args.allow_download and request.mode != "latest_as_of":
        args._acquisition_budget = None
        result = _read_only_ensure_result(SourceResolver(get_catalog()).resolve(request))
        return (
            {"identity": identity.to_dict(), "source_ensure": result}
            if identity
            else result
        )

    acquisition_config, budget = _acquisition_for_command(args, project_root)
    binding = (_acquisition_binding_from_args(args, request, budget, project_root)
               if args.allow_download else None)
    candidate_scope = binding.restrict(budget) if binding is not None else None
    _ = get_catalog().store

    ensured = _retry_on_catalog_lock(
        lambda: SourceAcquisitionService(
            coordinator=AcquisitionCoordinator(
                catalog=get_catalog(),
                adapters=acquisition_config.build_registry(),
                staging_root=acquisition_config.staging_root,
            ),
            writer=CanonicalSourceWriter(
                get_catalog(), staging_root=acquisition_config.staging_root
            ),
            journal=AcquisitionJournal(config.catalog_dir),
        ).ensure(request, budget=budget, candidate_scope=candidate_scope),
        action="ensure",
    )

    ensure_policy = None  # Current source operations use steady facts, not rollout permissions.
    ensure_dict = _plain(ensured)
    resolution_dict = ensure_dict.get("resolution")
    if isinstance(resolution_dict, dict):
        resolution_dict["policy_export"] = _policy_export_payload(config)
        resolution_dict["source_read_policy_sha256"] = source_read_policy_sha256(
            config, ensure_policy
        )
        resolution_dict["resolution_envelope"] = build_resolution_envelope(
            ensured.resolution,
            policy_snapshot={"policy_hash": resolution_dict["policy_export"]["policy_hash"]},
            journal=AcquisitionJournal(config.catalog_dir),
            bundle=get_catalog().bundle_for_resolution(ensured.resolution),
            store=get_catalog().store,
            project_root=project_root,
        ).to_dict()
    return (
        {"identity": identity.to_dict(), "source_ensure": ensure_dict}
        if identity
        else ensure_dict
    )


def _policy_export_payload(config) -> dict[str, Any]:
    """ZR-405: the root policy export payload (policy_hash + roots),
    shared by the ``policy-export`` command and the resolve/ensure response
    bodies so consumers validate containment against exactly what the wiki
    exports.

    The payload is the verbatim ``export_policy_2x`` document plus its
    canonical hash: consumers re-compute the hash over the SAME bytes
    (excluding the ``policy_hash`` envelope key) — tokenizing or reshaping
    the roots here would break the byte-for-byte hash contract.  Paths are
    absolute by construction (the wiki->filing channel is a local
    subprocess; the RESOLUTION ENVELOPE carries the redacted copies for
    any external output).
    """

    policy_hash, policy = export_policy_2x(config)
    return {
        "schema_version": policy["schema_version"],
        "policy_hash": policy_hash,
        "reusable_root_kinds": list(policy["reusable_root_kinds"]),
        "roots": policy["roots"],
    }


def _report_error(
    exc: Exception,
    *,
    operation: str,
    request: SourceRequest | None,
    budget: AcquisitionBudget | None,
) -> int:
    diagnostic = structured_error(exc)
    runtime_feedback.record(
        "source-catalog", "failed", reason=diagnostic.get("reason") or diagnostic["error_type"], error=exc,
    )
    print(json.dumps(diagnostic, ensure_ascii=False, sort_keys=True), file=sys.stderr)
    if request is not None:
        observation = diagnostic.get("acquisition_observation") or validated_observation(
            observation_from_budget(budget, outcome="failed")
        )
        failure_result = {
            "schema_version": "source-operation-failure/1",
            "operation": operation,
            "request_id": request.request_id,
            "error_type": diagnostic["error_type"],
            "acquisition_failure": diagnostic.get("acquisition_failure"),
            "acquisition_observation": observation,
        }
        sys.stdout.write(json.dumps(failure_result, ensure_ascii=False, sort_keys=True) + "\n")
        sys.stdout.flush()
    return 1


def execute(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    args = parser.parse_args(argv)
    runtime_feedback.checkpoint(args.command or "catalog-operation", input_path=args.config)
    config_path = args.config.resolve(strict=True)
    project_root = config_path.parents[1]
    config = load_catalog_config(config_path, project_root=project_root)

    catalog: SourceCatalog | None = None

    def get_catalog() -> SourceCatalog:
        nonlocal catalog
        if catalog is None:
            catalog = SourceCatalog(config)
        return catalog

    def security_master_store() -> SecurityMasterStore:
        configured = getattr(args, "identity_cache_dir", None)
        path = configured or (config.catalog_dir / "security_master")
        if not path.is_absolute():
            path = project_root / path
        return SecurityMasterStore(path)

    def identify_company() -> IdentityResult:
        store = security_master_store()
        result = SecurityIdentityResolver(
            load_identity_master(store, market=args.market)
        ).identify(
            args.company_query,
            market=args.market,
            exchange=args.exchange,
        )
        if result.status is not IdentityStatus.RESOLVED or result.resolved is None:
            raise SecurityIdentityResolutionError(result)
        if (
            args.security_id
            and args.security_id.casefold() != result.resolved.security_id.casefold()
        ):
            raise SecurityIdentityResolutionError(
                IdentityResult(
                    query=result.query,
                    normalized_query=result.normalized_query,
                    market_hint=result.market_hint,
                    exchange_hint=result.exchange_hint,
                    status=IdentityStatus.CONFLICT,
                    reason="explicit_security_id_conflicts_with_verified_identity",
                    resolved=None,
                    candidates=result.candidates,
                )
            )
        return result

    emit_failure_result = (
        args.failure_result_v1
        and getattr(args, "source_ref_v2", False)
        and args.command in {"ensure", "close-gap"}
    )
    failure_request: SourceRequest | None = None

    def source_request(
        *, allow_download: bool = False
    ) -> tuple[SourceRequest, IdentityResult | None]:
        nonlocal failure_request
        identity = identify_company() if args.company_query else None
        resolved = identity.resolved if identity else None
        request = SourceRequest(
            entity=resolved.canonical_name if resolved else args.entity,
            market=resolved.market if resolved else args.market,
            security_id=resolved.security_id if resolved else args.security_id,
            identity_scope=(
                (
                    "listing" if resolved.security_id else "issuer"
                ) if resolved and resolved.issuer_link_id
                else getattr(args, "identity_scope", None)
            ),
            issuer_link_id=(
                resolved.issuer_link_id if resolved else getattr(args, "issuer_link_id", None)
            ),
            document_kind=args.document_kind,
            form_type=args.form_type,
            fiscal_year=args.fiscal_year,
            fiscal_period=args.fiscal_period,
            language=args.language,
            provider=args.provider,
            provider_document_id=args.provider_document_id,
            as_of_date=args.as_of_date,
            mode=getattr(args, "mode", None),
            allow_download=allow_download,
            schema_version=(
                SOURCE_QUERY_REQUEST_SCHEMA_VERSION
                if (resolved and resolved.issuer_link_id)
                or getattr(args, "issuer_link_id", None)
                else "1.0"
            ),
        )
        if emit_failure_result:
            failure_request = request
        return request, identity

    def report_error(exc: Exception) -> int:
        return _report_error(
            exc, operation=args.command, request=failure_request,
            budget=getattr(args, "_acquisition_budget", None),
        )

    try:
        if args.command == "scan":
            result: Any = get_catalog().scan(
                dry_run=args.dry_run,
                root_ids=set(args.root_id) if args.root_id else None,
            )
        elif args.command == "register":

            result = register_groups(
                get_catalog(), args.root_id, set(args.relative_path),
            )
        elif args.command == "source-facts":

            with args.request.open("rb") as source_facts_stream:
                payload = source_facts_stream.read()
            request_object = json.loads(payload.decode("utf-8"))
            if not isinstance(request_object, dict) or set(request_object) != {"source_ref", "facts", "evidence"}:
                raise ValueError("source facts request fields differ")
            result = get_catalog().record_source_facts(
                ref=SourceRef(**request_object["source_ref"]), facts=request_object["facts"],
                evidence=request_object["evidence"],
            )
        elif args.command == "fingerprint-backfill":
            result = get_catalog().backfill_text_fingerprints(limit=args.limit)
        elif args.command == "policy-export":
            result = _policy_export_payload(config)
        elif args.command == "status":
            result = get_catalog().status()
        elif args.command == "documents":
            if getattr(args, "document_action", None) == "retire":

                result = retire_document(
                    get_catalog().store,
                    document_id=args.document_id,
                    reason=args.reason,
                    created_by=getattr(args, "created_by", "cli"),
                )
            elif getattr(args, "document_action", None) == "restore":

                result = restore_document(
                    get_catalog().store,
                    document_id=args.document_id,
                    reason=args.reason,
                    created_by=getattr(args, "created_by", "cli"),
                )
            else:
                return 2
        elif args.command == "identify":
            normalized_market = (
                args.market.strip().upper()
                if isinstance(args.market, str) and args.market.strip()
                else None
            )
            if normalized_market is not None and normalized_market not in SECURITY_MARKETS:
                result = IdentityResult(
                    query=args.query,
                    normalized_query=args.query.strip(),
                    market_hint=normalized_market,
                    exchange_hint=args.exchange,
                    status=IdentityStatus.MISSING,
                    reason="unsupported_market",
                    resolved=None,
                    candidates=(),
                ).to_dict()
            else:
                master_store = security_master_store()
                refresh = None
                if args.refresh:
                    markets = (normalized_market,) if normalized_market else SECURITY_MARKETS
                    refresh = OfficialSecurityMasterRefresher(master_store).refresh(
                        markets=markets
                    )
                identified_identity = SecurityIdentityResolver(
                    load_identity_master(master_store, market=normalized_market)
                ).identify(
                    args.query,
                    market=normalized_market,
                    exchange=args.exchange,
                )
                result = identified_identity.to_dict()
                if refresh is not None:
                    result["refresh"] = refresh
        elif args.command == "identity-link":
            result = get_catalog().register_sec_20f_listing_link(
                document_id=args.document_id,
                source_id=args.source_id,
                content_sha256=args.content_sha256,
            )
        elif args.command == "query":
            result = get_catalog().query(
                text=args.text,
                entity=args.entity,
                document_kind=args.document_kind,
                source_status=args.source_status,
                limit=args.limit,
            )
        elif args.command == "size-report":
            result = catalog_size_report(config.database_path)
        elif args.command == "resolve":
            request, identity = source_request()
            policy = None  # Legacy runtime snapshots require an explicit compatibility caller.
            resolution = SourceResolver(get_catalog(), runtime_policy=policy).resolve(
                request
            )
            source_resolution = resolution.to_dict()
            # ZR-405: the response carries the root policy export so the
            # filing consumer can validate handle containment against the
            # SAME policy the wiki exported (no independent allowlist).
            source_resolution["policy_export"] = _policy_export_payload(config)
            source_resolution["source_read_policy_sha256"] = source_read_policy_sha256(
                config, policy
            )
            # FC-704: journal-reconciled outcome + policy/epoch + bundle
            # status ride on the resolution (read-only: the journal is read,
            # never appended, by the resolve command).
            # FC-902: the snapshot-consistent SourceBundle rides too when a
            # document was reused (SELECT-only; fail-closed on hash drift).
            source_resolution["resolution_envelope"] = build_resolution_envelope(
                resolution,
                policy_snapshot={"policy_hash": source_resolution["policy_export"]["policy_hash"]},
                journal=AcquisitionJournal(config.catalog_dir),
                bundle=get_catalog().bundle_for_resolution(resolution),
                store=get_catalog().reader,
                project_root=project_root,
            ).to_dict()
            result = (
                {"identity": identity.to_dict(), "source_resolution": source_resolution}
                if identity
                else source_resolution
            )
        elif args.command == "ensure":
            result = _run_ensure_command(
                args,
                config,
                project_root,
                get_catalog,
                source_request,
            )
        elif args.command == "close-gap":

            request, identity = source_request()
            acquisition_config, budget = _acquisition_for_command(args, project_root)
            binding = _acquisition_binding_from_args(args, request, budget, project_root)
            _ = get_catalog().store
            closed = _retry_on_catalog_lock(
                lambda: CloseGapTransaction(
                    catalog=get_catalog(),
                    coordinator=AcquisitionCoordinator(
                        catalog=get_catalog(),
                        adapters=acquisition_config.build_registry(),
                        staging_root=acquisition_config.staging_root,
                    ),
                    writer=CanonicalSourceWriter(
                        get_catalog(),
                        staging_root=acquisition_config.staging_root,
                    ),
                    journal=AcquisitionJournal(config.catalog_dir),
                ).execute(binding, request, budget=budget),
                action="close-gap",
            )
            result = (
                {"identity": identity.to_dict(), "close_gap": closed.to_dict()}
                if identity
                else closed.to_dict()
            )
        elif args.command == "import-official-filing":
            acq_path = args.acquisition_config
            if not acq_path.is_absolute():
                acq_path = project_root / acq_path
            staging_root = (
                load_acquisition_config(acq_path.resolve(strict=True), project_root=project_root).staging_root
                if acq_path.exists()
                else (config.catalog_dir / "staging")
            )
            limits = (
                AcquisitionLimits(
                    max_response_bytes=args.max_download_bytes,
                    max_seconds=args.max_download_seconds,
                    max_cost_usd="0",
                )
                if (args.max_download_bytes is not None or args.max_download_seconds is not None)
                else None
            )
            ingest_req = OfficialFilingIngestRequest(
                entity=args.entity,
                document_kind=args.document_kind,
                title=args.title,
                source_url=args.source_url,
                market=args.market,
                security_id=args.security_id,
                publisher=args.publisher,
                filing_date=args.filing_date,
                fiscal_year=args.fiscal_year,
                fiscal_period=args.fiscal_period,
                language=args.language,
                form_type=args.form_type,
                provider_document_id=args.provider_document_id,
                as_of_date=args.as_of_date,
                local_file=args.local_file,
            )
            imported = _retry_on_catalog_lock(
                lambda: ingest_official_filing(
                    writer=CanonicalSourceWriter(get_catalog(), staging_root=staging_root),
                    request=ingest_req,
                    limits=limits,
                ),
                action="import-official-filing",
            )
            result = imported.to_dict()
        else:  # pragma: no cover - argparse requires a registered command
            raise RuntimeError(f"unsupported source-catalog command: {args.command}")
    except Exception as exc:
        _logger.debug("source-catalog command %s failed", args.command, exc_info=True)
        if hasattr(args, "_acquisition_budget"):
            if published_acquisition_failure(exc) is None:
                attach_acquisition_failure(exc, budget=args._acquisition_budget, code="acquisition_validation_failed")
        return report_error(exc)
    diagnostic = failure_from_result(result)
    if diagnostic is not None:
        result["acquisition_failure"] = diagnostic
    if getattr(args, "source_ref_v2", False):
        try:
            result = project_operation_result(
                result, operation=args.command,
                reader=SourceVersionReader(get_catalog()),
            )
        except Exception as exc:
            _logger.debug("source-catalog v2 projection for %s failed", args.command, exc_info=True)
            if diagnostic is not None:
                setattr(exc, "acquisition_failure", diagnostic)
            elif hasattr(args, "_acquisition_budget"):
                attach_acquisition_failure(exc, budget=args._acquisition_budget, code="acquisition_validation_failed")
            return report_error(exc)
    if args.command == "ensure" and args.binding_file is not None and not args.allow_download:
        print("--binding-file describes download targets and was ignored for this read-only ensure.",
              file=sys.stderr)
    sys.stdout.write(json.dumps(_plain(result), ensure_ascii=False, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0


__all__ = ["execute", "main"]

main = runtime_feedback.command("source-catalog", machine_stderr=True)(execute)
