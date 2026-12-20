"""Local, zero-acquisition transport for the canonical issuer browse.

Reads one JSON request from stdin, writes one compact JSON response line to
stdout.  The StockWiki proof CLI deployment (interpreter, code root, trusted
workspace root) comes only from fixed operator arguments — never from the
business JSON. Read-only: no download, refresh, OCR, model call, registration
or backfill is triggered. The D00 E13 integration addendum permits the narrow
CN path to read the exact indexed PDF SourceRef under its byte/page/text
limits for ``cn-primary-uscc/1`` issuer proof. No physical path is emitted.
Transport
failures emit a single JSON error line on stderr (``unavailable``) and exit
2; malformed requests are ``blocked``.  In-band states (``available`` /
``empty`` / ``partial`` / ``stale`` / ``unsupported``) are successful
responses on stdout with exit 0.
"""

from __future__ import annotations

from company_wiki import runtime_feedback

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

from company_wiki.json_cli import JsonArgumentParser, write_json_line

from .config import CatalogConfigError, load_catalog_config
from .public_canonical_browser import (
    REQUEST_SCHEMA,
    RESPONSE_SCHEMA,
    CanonicalBrowseError,
    PublicCanonicalBrowser,
)
from .reader import CatalogReaderUnavailable
from .catalog_facade import SourceCatalog
from .source_reader import SourceReadError


_MAX_REQUEST_BYTES = 65_536


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise ValueError(f"nonfinite JSON constant: {name}")


def _read_request() -> dict[str, Any]:
    raw = sys.stdin.buffer.read(_MAX_REQUEST_BYTES + 1)
    if len(raw) > _MAX_REQUEST_BYTES:
        raise ValueError("request exceeds limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("request is not UTF-8") from exc
    try:
        request = json.loads(
            text, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant,
        )
    except RecursionError as original_error:
        raise ValueError("request nesting too deep") from original_error
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    if request.get("schema_version") != REQUEST_SCHEMA:
        raise ValueError("unsupported request version")
    return request


def _emit_error(state: str, reason: str) -> None:
    runtime_feedback.refusal(state, reason)
    write_json_line(
        sys.stderr,
        {"schema_version": RESPONSE_SCHEMA,
         "state": state, "reason": reason},
    )


def execute(argv: Sequence[str] | None = None) -> int:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    # Legacy invocation compatibility only: no subprocess is started and
    # these values are never consumed.  The trusted caller supplies
    # ``verified_issuer_proof`` explicitly in the request JSON.
    parser.add_argument("--sw-python", type=str, default=None)
    parser.add_argument("--sw-cli", type=str, default=None)
    parser.add_argument("--sw-root", type=str, default=None)
    catalog: SourceCatalog | None = None
    try:
        args = parser.parse_args(argv)
        runtime_feedback.checkpoint("load-request", input_path=args.config)
        request = _read_request()
        catalog = SourceCatalog(load_catalog_config(args.config))
        # Probe the catalog once so an unreadable catalog is the transport
        # fault it is (unavailable), even when no proof is supplied and the
        # binding itself would short-circuit.
        catalog.check_readable()
        runtime_feedback.checkpoint("resolve-canonical")
        proof = request.get("verified_issuer_proof") \
            if isinstance(request, dict) else None
        browser = PublicCanonicalBrowser(catalog, verified_issuer_proof=proof)
        response = browser.browse(request)
        write_json_line(sys.stdout, response)
        return 0
    except CanonicalBrowseError as exc:
        _emit_error("blocked", exc.reason)
        return 2
    except SourceReadError as exc:
        state = exc.status if exc.status in {"blocked", "unavailable"} \
            else "unavailable"
        reason = exc.reason if isinstance(exc.reason, str) \
            and re.fullmatch(r"[a-z0-9_]{1,128}", exc.reason) \
            else "canonical_browse_unavailable"
        _emit_error(state, reason)
        return 2
    except (CatalogConfigError, CatalogReaderUnavailable, OSError,
            sqlite3.Error):
        _emit_error("unavailable", "canonical_browse_unavailable")
        return 2
    except (TypeError, UnicodeError, ValueError):
        _emit_error("blocked", "invalid_request")
        return 2
    finally:
        if catalog is not None:
            catalog.close()


main = runtime_feedback.entry("canonical-browser", machine_stderr=True)(execute)


__all__ = ["execute", "main"]
