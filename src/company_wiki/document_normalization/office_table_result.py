"""Shared Office table result vocabulary and one parse's output accounting."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import unicodedata


P2_OFFICE_TABLE_SCHEMA = "cwp-office-table/1"
P2_OFFICE_TABLE_VERSION = "1.0.0"
PARSER_NAME = "cwp_office_table_structure"

# Merge vocabulary (card §5.3).
MERGE_NONE = "none"
MERGE_HORIZONTAL = "horizontal"
MERGE_VERTICAL_START = "vertical_start"
MERGE_VERTICAL_CONTINUE = "vertical_continue"

STATUS_OK = "ok"
STATUS_PARTIAL = "partial"
STATUS_UNAVAILABLE = "unavailable"

CONTINUATION_UNKNOWN = "unknown"
CONTINUATION_NOT_APPLICABLE = "not_applicable"

HEADER_SOURCE_TBLHEADER = "tblHeader"
HEADER_SOURCE_NONE = "none"


P2_SPAN_OUT_OF_GRID = "p2_span_out_of_grid"
P2_MERGE_UNRESOLVED = "p2_merge_unresolved"
P2_FOOTNOTE_UNRESOLVED = "p2_footnote_unresolved"
P2_CONTINUATION_UNKNOWN = "p2_continuation_unknown"
P2_TABLE_LIMIT = "p2_table_limit"
DEPENDENCY_UNAVAILABLE = "dependency_unavailable"


@dataclass(frozen=True)
class OfficeTableLimits:
    """Finite per-call budget for one ``parse_office_tables`` call.

    This is a call-scoped limit, not a new human approval artifact: callers bound
    their own work and a smaller budget only narrows this one call.
    """

    max_tables: int = 64
    max_cells: int = 20000
    max_text_chars: int = 200000
    max_footnote_chars: int = 20000

    def __post_init__(self) -> None:
        for name in (
            "max_tables",
            "max_cells",
            "max_text_chars",
            "max_footnote_chars",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be a strictly positive int")
            if value <= 0:
                raise ValueError(f"{name} must be a strictly positive int")


def canonical_json(value: object) -> str:
    """Canonical JSON used for ``structure_sha256`` (INTERFACES §1)."""
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def table_structure_sha256(tables: list[dict[str, object]]) -> str:
    return hashlib.sha256(canonical_json(tables).encode("utf-8")).hexdigest()


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def table_cell_text(value: str) -> str:
    """Cell text is NFC-normalized and trimmed only (card §5.3)."""
    return _nfc(value).strip()


def table_diagnostic(code: str, table_id: str | None, detail: str) -> dict[str, object]:
    return {"code": code, "table_id": table_id, "detail": detail}


class OfficeTableWork:
    """Running budget for one parse; the only mutable parse state."""

    def __init__(self, limits: OfficeTableLimits) -> None:
        self.limits = limits
        self.tables = 0
        self.cells = 0
        self.chars = 0
        self.exhausted = False

    def admits_table(self, cells: int, chars: int) -> bool:
        if self.tables + 1 > self.limits.max_tables:
            return False
        if self.cells + cells > self.limits.max_cells:
            return False
        if self.chars + chars > self.limits.max_text_chars:
            return False
        return True

    def take(self, cells: int, chars: int) -> None:
        self.tables += 1
        self.cells += cells
        self.chars += chars


def empty_continuation(status: str) -> dict[str, object]:
    return {
        "page_break_hints": [],
        "repeated_header": False,
        "continuation_of": None,
        "status": status,
    }


def table_result(
    *,
    format_name: str,
    source_sha256: str,
    tables: list[dict[str, object]],
    status: str,
    diagnostics: list[dict[str, object]],
    work: OfficeTableWork,
) -> dict[str, object]:
    return {
        "schema_version": P2_OFFICE_TABLE_SCHEMA,
        "format": format_name,
        "source_sha256": source_sha256,
        "parser": {"name": PARSER_NAME, "version": P2_OFFICE_TABLE_VERSION},
        "tables": tables,
        "structure_sha256": table_structure_sha256(tables),
        "status": status,
        "diagnostics": diagnostics,
        "work_used": {
            "tables": work.tables,
            "cells": work.cells,
            "chars": work.chars,
        },
    }
