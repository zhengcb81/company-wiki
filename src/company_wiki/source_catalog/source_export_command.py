"""Publish a verified, pathless SourceExport v2 bundle from catalog refs."""

from __future__ import annotations

from company_wiki import runtime_feedback

import sqlite3
import sys
from pathlib import Path
from typing import Sequence

from company_wiki.json_cli import JsonArgumentParser, write_json_line
from company_wiki.source_contract import EvidenceSpan, SourceExportBundleV2
from company_wiki.source_contract.source_version import SourceRefMismatchError
from company_wiki.wire_json import parse_json

from .config import CatalogConfigError, load_catalog_config
from .reader import CatalogReaderUnavailable
from .catalog_facade import SourceCatalog
from .source_reader import (
    SOURCE_REF_SCHEMA_VERSION,
    SourceReadError,
    SourceRef,
    SourceVersionReader,
)


_REQUEST_FIELDS = frozenset({"schema_version", "source_refs", "evidence_spans"})


def _read_request() -> tuple[tuple[SourceRef, ...], tuple[EvidenceSpan, ...]]:
    raw = sys.stdin.buffer.read()
    request = parse_json(raw.decode("utf-8"))
    if not isinstance(request, dict) or set(request) != _REQUEST_FIELDS:
        raise ValueError("request fields are not exact")
    if request["schema_version"] != SOURCE_REF_SCHEMA_VERSION:
        raise ValueError("unsupported request version")
    raw_refs = request["source_refs"]
    raw_spans = request["evidence_spans"]
    if not isinstance(raw_refs, list) or not isinstance(raw_spans, list):
        raise ValueError("source_refs and evidence_spans must be arrays")
    refs = tuple(SourceRef.from_dict(item) for item in raw_refs)
    spans = tuple(EvidenceSpan.from_dict(item) for item in raw_spans)
    return refs, spans


def _emit_error(status: str, reason: str) -> None:
    runtime_feedback.record("source-export-v2", status, reason=reason, error=sys.exc_info()[1])
    write_json_line(
        sys.stderr,
        {
            "schema_version": SOURCE_REF_SCHEMA_VERSION,
            "status": status,
            "reason": reason,
        },
    )


def execute(argv: Sequence[str] | None = None) -> int:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    catalog: SourceCatalog | None = None
    try:
        args = parser.parse_args(argv)
        refs, spans = _read_request()
        catalog = SourceCatalog(load_catalog_config(args.config))
        bundle = SourceExportBundleV2.build(
            source_reader=SourceVersionReader(catalog).as_export_port(),
            refs=refs,
            evidence_spans=spans,
        )
        write_json_line(sys.stdout, bundle.to_dict())
        return 0
    except SourceReadError as exc:
        _emit_error(exc.status, exc.reason)
        return 2
    except SourceRefMismatchError:
        _emit_error("unavailable", "expected_version_mismatch")
        return 2
    except (CatalogConfigError, CatalogReaderUnavailable, OSError, sqlite3.Error):
        _emit_error("unavailable", "export_unavailable")
        return 2
    except (TypeError, UnicodeError, ValueError):
        _emit_error("blocked", "invalid_request")
        return 2
    finally:
        if catalog is not None:
            catalog.close()


__all__ = ["execute", "main"]

main = runtime_feedback.command("source-export-v2", machine_stderr=True)(execute)
