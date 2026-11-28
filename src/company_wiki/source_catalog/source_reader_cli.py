"""Binary local transport for an exact, verified source version.

stdout carries only source bytes.  stderr carries one JSON receipt after a
complete successful write, or one JSON refusal with no successful receipt.
Callers must require exit code 0, the receipt and their own byte hash check.
"""

from __future__ import annotations

from company_wiki import runtime_feedback

import argparse
from dataclasses import asdict
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, NoReturn, Sequence, cast

from company_wiki.source_contract.source_version import SOURCE_READ_RECEIPT_SCHEMA_VERSION, SourceReadError


__all__ = ["main"]


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise ValueError(message)


def _digest_argument(value: str) -> str:
    """Validate wire syntax before initializing a catalog or reader."""
    if re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise argparse.ArgumentTypeError("digest must be lowercase SHA-256")
    return value


def _emit_receipt(payload: dict[str, object], *, include_runtime_trace: bool) -> None:
    if include_runtime_trace:
        payload["runtime_trace"] = runtime_feedback.trace_reference()
    line = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


@runtime_feedback.command("source-read", machine_stderr=True)
def main(argv: Sequence[str] | None = None) -> int:
    # Import the reader under its owning invocation so loading a dependency
    # can fail with the same durable context and machine receipt as other errors.
    try:
        from .config import CatalogConfigError, load_catalog_config
        from .reader import CatalogReaderUnavailable
        from .security_code import canonical_security_code
        from .service import SourceCatalog
        from .source_availability import AVAILABILITY_RECEIPT_SCHEMA_VERSION, verified_availability_evidence
        from .source_reader import SourceVersionReader
    except ImportError as exc:
        runtime_feedback.checkpoint("initialize-reader")
        runtime_feedback.record("source-read", "unavailable", reason="reader_initialization_failed", error=exc)
        _emit_receipt(
            {"schema_version": SOURCE_READ_RECEIPT_SCHEMA_VERSION, "status": "unavailable",
             "reason": "reader_unavailable"},
            include_runtime_trace=False,
        )
        return 1
    parser = _JsonArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--content-sha256", required=True, type=_digest_argument)
    parser.add_argument("--purpose", default="filing_reuse")
    parser.add_argument(
        "--exact-pair", action="store_true",
        help="Resolve the exact registered pair, including non-primary history versions.",
    )
    parser.add_argument("--expected-read-policy-sha256", type=_digest_argument)
    parser.add_argument("--include-availability-evidence", action="store_true",
                        help="Return receipt 2.2 with existing historical capture evidence, or null.")
    parser.add_argument("--include-canonical-identity", action="store_true",
                        help="Project market code formatting without changing observed manifest facts.")
    parser.add_argument("--include-runtime-trace", action="store_true",
                        help="Include the owner runtime identity and trace availability in the receipt.")
    include_runtime_trace = False
    catalog: SourceCatalog | None = None
    try:
        args = parser.parse_args(argv)
        include_runtime_trace = args.include_runtime_trace
        runtime_feedback.checkpoint("resolve-source", input_path=args.config, source_id=args.source_id)
        config = load_catalog_config(args.config)
        catalog = SourceCatalog(config)
        reader = SourceVersionReader(catalog)
        query = reader.query_exact_pair_ref if args.exact_pair else reader.query_ref
        ref = query(args.document_id, args.source_id, args.content_sha256)
        runtime_feedback.checkpoint("verify-original", source_id=ref.source_id)
        opened, manifest = reader.open_described_version(
            ref, purpose=args.purpose,
            expected_read_policy_sha256=args.expected_read_policy_sha256,
        )
        extension: dict[str, Any] = {}
        if args.include_canonical_identity:
            market = cast(str | None, manifest.get("market"))
            security_id = cast(str | None, manifest.get("security_id"))
            extension["canonical_identity"] = {"schema_version": "source-canonical-identity/1",
                "market": market, "security_id": canonical_security_code(security_id, market)}
        if args.include_availability_evidence:
            extension["availability_evidence"] = verified_availability_evidence(catalog, ref)
        runtime_feedback.checkpoint("deliver-bytes", source_id=opened.source_id)
        sys.stdout.buffer.write(opened.data)
        sys.stdout.buffer.flush()
        _emit_receipt(
            {
                "schema_version": (AVAILABILITY_RECEIPT_SCHEMA_VERSION
                                   if args.include_availability_evidence
                                   else SOURCE_READ_RECEIPT_SCHEMA_VERSION),
                "status": "ok",
                "document_id": opened.document_id,
                "source_id": opened.source_id,
                "content_sha256": opened.content_sha256,
                "byte_size": opened.byte_size,
                "policy_sha256": opened.policy_sha256,
                "source_read_policy_sha256": opened.source_read_policy_sha256,
                "read_at": opened.read_at,
                "manifest": manifest,
                "review": asdict(opened.review) if opened.review is not None else None,
                **extension,
            },
            include_runtime_trace=include_runtime_trace,
        )
        return 0
    except SourceReadError as exc:
        runtime_feedback.record("source-read", exc.status, reason=exc.reason, error=exc, source_id=args.source_id)
        _emit_receipt(
            {
                "schema_version": SOURCE_READ_RECEIPT_SCHEMA_VERSION,
                "status": exc.status,
                "reason": exc.reason,
            },
            include_runtime_trace=include_runtime_trace,
        )
        return 2
    except (CatalogConfigError, CatalogReaderUnavailable, OSError, sqlite3.Error) as exc:
        runtime_feedback.record("source-read", "unavailable", reason="reader_unavailable", error=exc)
        _emit_receipt(
            {
                "schema_version": SOURCE_READ_RECEIPT_SCHEMA_VERSION,
                "status": "unavailable",
                "reason": "reader_unavailable",
            },
            include_runtime_trace=include_runtime_trace,
        )
        return 2
    except (TypeError, UnicodeError, ValueError) as exc:
        runtime_feedback.record("source-read", "blocked", reason="invalid_request", error=exc)
        _emit_receipt({"schema_version": SOURCE_READ_RECEIPT_SCHEMA_VERSION,
                       "status": "blocked", "reason": "invalid_request"},
                      include_runtime_trace=include_runtime_trace)
        return 2
    finally:
        if catalog is not None:
            catalog.close()


if __name__ == "__main__":
    raise SystemExit(main())
