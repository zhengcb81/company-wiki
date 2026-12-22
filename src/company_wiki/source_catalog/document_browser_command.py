"""Local, zero-acquisition transport for the public document browse.

Reads one JSON request from stdin (browse or exact version reopen), writes
one compact JSON response line to stdout.  Read-only: no download, OCR or
summary is triggered.  Transport failures emit a single JSON error line on
stderr (``unavailable``) and exit 2; malformed requests are ``blocked``.
In-band browse states (``available`` / ``empty`` / ``partial`` / ``stale``,
reopen ``not_found``) are successful responses on stdout with exit 0.
"""

from __future__ import annotations

from company_wiki import runtime_feedback

import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

from company_wiki.json_cli import JsonArgumentParser, write_json_line

from ..wire_json import parse_json
from .config import CatalogConfigError, load_catalog_config
from .public_document_browser import (
    BROWSE_REQUEST_SCHEMA,
    BROWSE_RESPONSE_SCHEMA,
    BY_SOURCE_REF_REQUEST_SCHEMA,
    REOPEN_REQUEST_SCHEMA,
    PublicBrowseError,
    PublicDocumentBrowser,
    find_version_by_source_ref,
)
from .reader import CatalogReaderUnavailable
from .catalog_facade import SourceCatalog
from .source_reader import SourceReadError


_MAX_REQUEST_BYTES = 65_536


def _read_request() -> dict[str, Any]:
    raw = sys.stdin.buffer.read(_MAX_REQUEST_BYTES + 1)
    if len(raw) > _MAX_REQUEST_BYTES:
        raise ValueError("request exceeds limit")
    request = parse_json(raw.decode("utf-8"))
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    if request.get("schema_version") not in {
        BROWSE_REQUEST_SCHEMA, REOPEN_REQUEST_SCHEMA, BY_SOURCE_REF_REQUEST_SCHEMA,
    }:
        raise ValueError("unsupported request version")
    return request


def _emit_error(state: str, reason: str) -> None:
    runtime_feedback.refusal(state, reason)
    write_json_line(
        sys.stderr,
        {"schema_version": BROWSE_RESPONSE_SCHEMA,
         "state": state, "reason": reason},
    )


def execute(argv: Sequence[str] | None = None) -> int:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    catalog: SourceCatalog | None = None
    try:
        args = parser.parse_args(argv)
        runtime_feedback.checkpoint("load-request", input_path=args.config)
        request = _read_request()
        if request["schema_version"] == BY_SOURCE_REF_REQUEST_SCHEMA:
            document_id = request.get("document_id")
            source_id = request.get("source_id")
            content_sha256 = request.get("content_sha256")
            if (not isinstance(document_id, str) or not isinstance(source_id, str)
                    or not isinstance(content_sha256, str)):
                raise ValueError("request source ref fields are invalid")
            catalog = SourceCatalog(load_catalog_config(args.config))
            runtime_feedback.checkpoint("read-documents")
            response = find_version_by_source_ref(
                catalog, document_id, source_id, content_sha256,
            )
            write_json_line(sys.stdout, response)
            return 0
        catalog = SourceCatalog(load_catalog_config(args.config))
        browser = PublicDocumentBrowser(catalog)
        runtime_feedback.checkpoint("read-documents")
        if request["schema_version"] == BROWSE_REQUEST_SCHEMA:
            response = browser.browse(request)
        else:
            response = browser.reopen_document_version(request)
        write_json_line(sys.stdout, response)
        return 0
    except PublicBrowseError as exc:
        _emit_error("blocked", exc.reason)
        return 2
    except SourceReadError as exc:
        blocked = exc.status in {"blocked", "invalid_request", "not_found", "not_indexed"}
        _emit_error("blocked" if blocked else "unavailable", exc.reason)
        return 2
    except LookupError:
        _emit_error("unavailable", "source_version_not_projected")
        return 2
    except (CatalogConfigError, CatalogReaderUnavailable, OSError, sqlite3.Error):
        _emit_error("unavailable", "browse_unavailable")
        return 2
    except (TypeError, UnicodeError, ValueError):
        _emit_error("blocked", "invalid_request")
        return 2
    finally:
        if catalog is not None:
            catalog.close()


main = runtime_feedback.entry("document-browser", machine_stderr=True)(execute)


__all__ = ["execute", "main"]
