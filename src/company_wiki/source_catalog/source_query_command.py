"""Local, zero-acquisition query transport for path-independent source refs.

Accepts either a JSON ``SourceRequest`` (or transcript-import lookup envelope)
on stdin when invoked with only ``--config``, or direct CLI query flags such as
``--config config/source_catalog.yaml --query SPGI --market US``.
"""

from __future__ import annotations

from company_wiki import runtime_feedback
from company_wiki.diagnostic_redaction import redact_text

from dataclasses import asdict, fields as dataclass_fields
from datetime import datetime, timezone
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

from company_wiki.json_cli import JsonArgumentParser

from .config import CatalogConfigError, load_catalog_config
from .reader import CatalogReaderUnavailable
from .source_request import (
    SOURCE_QUERY_REQUEST_SCHEMA_VERSION,
    SourceRequest,
    SourceResolutionError,
)
from .catalog_facade import SourceCatalog
from .source_reader import SOURCE_REF_SCHEMA_VERSION, SourceReadError, SourceVersionReader


_TRANSCRIPT_LOOKUP_SCHEMA = "company-wiki-transcript-import-lookup-request/1"
_REQUIRED_REQUEST_FIELDS = ("entity", "document_kind", "as_of_date")
_ALLOWED_REQUEST_FIELDS = frozenset(field.name for field in dataclass_fields(SourceRequest))
_CLI_QUERY_ATTRS = (
    "query",
    "entity",
    "market",
    "security_id",
    "document_kind",
    "as_of_date",
    "form_type",
    "fiscal_year",
    "fiscal_period",
    "language",
    "provider",
    "provider_document_id",
    "mode",
    "identity_scope",
    "issuer_link_id",
    "schema_version",
)
_REQUIRED_ARG_RE = re.compile(r"the following arguments are required:\s*(.+)")
_UNRECOGNIZED_ARG_RE = re.compile(r"unrecognized arguments:\s*(.+)")
_OPTION_ERR_RE = re.compile(r"argument\s+([^:]+):")
_FIELD_PREFIX_RE = re.compile(r"^([a-z_]+)\s+(?:must|is)\b")


class _InvalidRequestError(ValueError):
    """Structured invalid-request refusal with actionable diagnostics."""

    def __init__(
        self,
        detail: str,
        *,
        missing_fields: Sequence[str] = (),
        invalid_fields: Sequence[str] = (),
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.missing_fields = tuple(sorted(set(missing_fields)))
        self.invalid_fields = tuple(sorted(set(invalid_fields)))


def _emit(payload: dict[str, object]) -> None:
    runtime_feedback.document_results("source-query", payload)
    sys.stdout.write(
        json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        + "\n"
    )
    sys.stdout.flush()


def _emit_invalid_request(
    detail: str,
    *,
    missing_fields: Sequence[str] = (),
    invalid_fields: Sequence[str] = (),
) -> None:
    payload: dict[str, object] = {
        "schema_version": SOURCE_REF_SCHEMA_VERSION,
        "status": "blocked",
        "reason": "invalid_request",
        "detail": redact_text(detail),
        "matches": [],
        "candidates": [],
    }
    if missing_fields:
        payload["missing_fields"] = sorted(set(missing_fields))
    if invalid_fields:
        payload["invalid_fields"] = sorted(set(invalid_fields))
    _emit(payload)


def _parser() -> JsonArgumentParser:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="path to source_catalog.yaml",
    )
    parser.add_argument(
        "--query",
        default=None,
        help="company name, alias, or ticker (alias for --entity; enables CLI query mode)",
    )
    parser.add_argument(
        "--entity",
        default=None,
        help="company entity query (same as --query; enables CLI query mode)",
    )
    parser.add_argument("--market", default=None, help="listing market filter (e.g. US, CN, HK)")
    parser.add_argument("--security-id", default=None, help="exchange ticker / security identifier filter")
    parser.add_argument(
        "--document-kind",
        default=None,
        help="document kind filter (defaults to regulatory_filing in CLI query mode)",
    )
    parser.add_argument(
        "--as-of-date",
        default=None,
        help="YYYY-MM-DD historical cutoff (defaults to today UTC in CLI query mode)",
    )
    parser.add_argument("--form-type", default=None, help="filing form type filter (e.g. 10-K, 10-Q, 20-F)")
    parser.add_argument("--fiscal-year", type=int, default=None, help="four-digit fiscal year filter")
    parser.add_argument("--fiscal-period", default=None, help="fiscal period filter (e.g. FY, Q1, Q2, Q3, H1)")
    parser.add_argument("--language", default=None, help="document language filter")
    parser.add_argument("--provider", default=None, help="provider filter")
    parser.add_argument("--provider-document-id", default=None, help="provider document identifier filter")
    parser.add_argument(
        "--mode",
        choices=("exact", "latest_as_of"),
        default=None,
        help="selection mode (exact or latest_as_of)",
    )
    parser.add_argument(
        "--identity-scope",
        choices=("listing", "issuer"),
        default=None,
        help="identity scope (auto-selects schema 1.1 unless --schema-version is set)",
    )
    parser.add_argument(
        "--issuer-link-id",
        default=None,
        help="cross-market issuer link id (auto-selects schema 1.1 unless --schema-version is set)",
    )
    parser.add_argument(
        "--schema-version",
        default=None,
        help="SourceRequest schema version (1.0 or 1.1)",
    )
    return parser


def _parse_cli_error(message: str) -> _InvalidRequestError:
    missing: list[str] = []
    invalid: list[str] = []
    req_match = _REQUIRED_ARG_RE.search(message)
    if req_match:
        missing.extend(
            token.strip()
            for token in req_match.group(1).split(",")
            if token.strip()
        )
    unrec_match = _UNRECOGNIZED_ARG_RE.search(message)
    if unrec_match:
        tokens = unrec_match.group(1).split()
        flags = [token.split("=", 1)[0] for token in tokens if token.startswith("-")]
        invalid.extend(flags or tokens)
    opt_match = _OPTION_ERR_RE.search(message)
    if opt_match:
        invalid.extend(
            token.strip()
            for token in opt_match.group(1).split("/")
            if token.strip()
        )
    return _InvalidRequestError(message, missing_fields=missing, invalid_fields=invalid)


def _request_from_cli_args(args: Any) -> dict[str, Any]:
    if args.query is not None and args.entity is not None and args.query != args.entity:
        raise _InvalidRequestError(
            "conflicting --query and --entity values; supply only one or make them equal",
            invalid_fields=("--entity", "--query"),
        )
    entity = args.query if args.query is not None else args.entity
    if entity is None:
        raise _InvalidRequestError(
            "missing required query argument: supply --query/--entity "
            "(or omit CLI query flags and pipe a JSON SourceRequest on stdin)",
            missing_fields=("entity",),
        )
    request_data: dict[str, Any] = {
        "entity": entity,
        "document_kind": (
            args.document_kind if args.document_kind is not None else "regulatory_filing"
        ),
        "as_of_date": (
            args.as_of_date
            if args.as_of_date is not None
            else datetime.now(timezone.utc).date().isoformat()
        ),
    }
    for attr in (
        "market",
        "security_id",
        "form_type",
        "fiscal_year",
        "fiscal_period",
        "language",
        "provider",
        "provider_document_id",
        "mode",
        "identity_scope",
        "issuer_link_id",
        "schema_version",
    ):
        value = getattr(args, attr)
        if value is not None:
            request_data[attr] = value
    if (
        (args.identity_scope is not None or args.issuer_link_id is not None)
        and args.schema_version is None
    ):
        request_data["schema_version"] = SOURCE_QUERY_REQUEST_SCHEMA_VERSION
    return request_data


def _request_from_stdin() -> tuple[dict[str, Any], bool]:
    raw = sys.stdin.buffer.read()
    if not raw.strip():
        raise _InvalidRequestError(
            "empty request on stdin; provide a JSON SourceRequest object with required "
            "fields entity, document_kind, as_of_date (or pass CLI flags such as "
            "--query <entity> [--market <market>])",
            missing_fields=_REQUIRED_REQUEST_FIELDS,
        )
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _InvalidRequestError(f"request stdin must be valid UTF-8: {exc}") from exc
    try:
        request_data = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise _InvalidRequestError(
            f"request stdin is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc
    if not isinstance(request_data, dict):
        raise _InvalidRequestError(
            f"request must be a JSON object, got {type(request_data).__name__}"
        )
    transcript_lookup = request_data.get("schema_version") == _TRANSCRIPT_LOOKUP_SCHEMA
    if transcript_lookup:
        expected_keys = {"schema_version", "source_request"}
        missing_keys = sorted(expected_keys - set(request_data))
        extra_keys = sorted(set(request_data) - expected_keys)
        if missing_keys or extra_keys:
            parts: list[str] = []
            if missing_keys:
                parts.append(f"missing {', '.join(missing_keys)}")
            if extra_keys:
                parts.append(f"unexpected {', '.join(extra_keys)}")
            raise _InvalidRequestError(
                "transcript lookup request must contain only schema_version and "
                f"source_request ({'; '.join(parts)})",
                missing_fields=missing_keys,
                invalid_fields=extra_keys,
            )
        inner = request_data["source_request"]
        if not isinstance(inner, dict):
            raise _InvalidRequestError(
                "transcript lookup field 'source_request' must be a JSON object, "
                f"got {type(inner).__name__}",
                invalid_fields=("source_request",),
            )
        return inner, True
    return request_data, False


def _resolution_error_fields(
    message: str, request_data: dict[str, Any],
) -> tuple[list[str], list[str]]:
    missing: list[str] = []
    invalid: list[str] = []
    prefix_match = _FIELD_PREFIX_RE.match(message)
    if prefix_match and prefix_match.group(1) in _ALLOWED_REQUEST_FIELDS:
        invalid.append(prefix_match.group(1))
        return missing, invalid
    if "schema 1.1" in message:
        invalid.append("schema_version")
    elif "identity_scope and issuer_link_id must be supplied together" in message:
        if request_data.get("identity_scope") is None:
            missing.append("identity_scope")
        if request_data.get("issuer_link_id") is None:
            missing.append("issuer_link_id")
    elif "issuer identity scope requires market and forbids security_id" in message:
        if request_data.get("market") is None:
            missing.append("market")
        if request_data.get("security_id") is not None:
            invalid.append("security_id")
    elif "listing identity scope requires security_id" in message:
        missing.append("security_id")
    return missing, invalid


def _build_source_request(request_data: dict[str, Any]) -> SourceRequest:
    unknown = sorted(set(request_data) - _ALLOWED_REQUEST_FIELDS)
    missing = [name for name in _REQUIRED_REQUEST_FIELDS if name not in request_data]
    if unknown or missing:
        parts: list[str] = []
        if missing:
            parts.append(f"missing required field(s): {', '.join(missing)}")
        if unknown:
            parts.append(f"unexpected field(s): {', '.join(unknown)}")
        hint = ""
        if "query" in unknown and "entity" in missing:
            hint = " (use 'entity' in JSON requests, or pass --query on the CLI)"
        raise _InvalidRequestError(
            f"invalid source query request: {'; '.join(parts)}{hint}",
            missing_fields=missing,
            invalid_fields=unknown,
        )
    try:
        return SourceRequest(**request_data)
    except SourceResolutionError as exc:
        missing_fields, invalid_fields = _resolution_error_fields(str(exc), request_data)
        raise _InvalidRequestError(
            str(exc),
            missing_fields=missing_fields,
            invalid_fields=invalid_fields,
        ) from exc


def _validate_transcript_lookup(request: SourceRequest) -> None:
    missing: list[str] = []
    invalid: list[str] = []
    if request.document_kind != "investor_call_transcript":
        invalid.append("document_kind")
    for field_name in ("market", "security_id", "fiscal_year", "fiscal_period", "provider"):
        if getattr(request, field_name) is None:
            missing.append(field_name)
    if request.mode not in {None, "exact"}:
        invalid.append("mode")
    if missing or invalid:
        parts: list[str] = []
        if missing:
            parts.append(f"missing required field(s): {', '.join(missing)}")
        if invalid:
            parts.append(f"invalid field(s): {', '.join(invalid)}")
        raise _InvalidRequestError(
            "transcript import lookup requires document_kind='investor_call_transcript', "
            "mode in (null, 'exact'), and market/security_id/fiscal_year/fiscal_period/"
            f"provider ({'; '.join(parts)})",
            missing_fields=missing,
            invalid_fields=invalid,
        )


def execute(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    catalog: SourceCatalog | None = None
    try:
        try:
            args = parser.parse_args(argv)
        except ValueError as exc:
            raise _parse_cli_error(str(exc)) from exc
        cli_query_mode = any(getattr(args, attr) is not None for attr in _CLI_QUERY_ATTRS)
        if cli_query_mode:
            request_data = _request_from_cli_args(args)
            transcript_lookup = False
        else:
            request_data, transcript_lookup = _request_from_stdin()
        request = _build_source_request(request_data)
        if transcript_lookup:
            _validate_transcript_lookup(request)
        config = load_catalog_config(args.config)
        catalog = SourceCatalog(config)
        reader = SourceVersionReader(catalog)
        result = (
            reader.lookup_transcript_import(request)
            if transcript_lookup
            else reader.query_local(request)
        )
        result_data = asdict(result)
        if not result.excluded_candidates:
            result_data.pop("excluded_candidates")
        _emit({
            **result_data,
            "request_id": request.request_id,
            "candidates": [
                reader.describe_candidate(ref) for ref in result.matches
            ] if result.status in {"found", "unknown_publication", "ambiguous"} else [],
            "source_read_policy_sha256": reader.read_policy_sha256(),
        })
        return 0
    except SourceReadError as exc:
        _emit(
            {
                "schema_version": SOURCE_REF_SCHEMA_VERSION,
                "status": exc.status,
                "reason": exc.reason,
                "matches": [],
                "candidates": [],
            }
        )
        return 2
    except (CatalogConfigError, CatalogReaderUnavailable, OSError, sqlite3.Error):
        _emit(
            {
                "schema_version": SOURCE_REF_SCHEMA_VERSION,
                "status": "unavailable",
                "reason": "reader_unavailable",
                "matches": [],
                "candidates": [],
            }
        )
        return 2
    except _InvalidRequestError as exc:
        _emit_invalid_request(
            exc.detail,
            missing_fields=exc.missing_fields,
            invalid_fields=exc.invalid_fields,
        )
        return 2
    except (TypeError, UnicodeError, ValueError) as exc:
        _emit_invalid_request(str(exc) or "invalid request")
        return 2
    finally:
        if catalog is not None:
            catalog.close()


__all__ = ["execute", "main"]

main = runtime_feedback.command("source-query")(execute)
