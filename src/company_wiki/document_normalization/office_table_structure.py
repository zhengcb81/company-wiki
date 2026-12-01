"""Public extraction and replay of bounded DOCX/PPTX table structures.

Native decoders own format-specific topology and locators. Replay binds the
result to the immutable original bytes and the canonical table structure.
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib

from .docx_table_structure import DOCX_MAIN_PART, extract_docx_tables
from .office_table_package import OfficeTablePackage
from .office_table_result import (
    P2_OFFICE_TABLE_SCHEMA,
    P2_OFFICE_TABLE_VERSION,
    PARSER_NAME,
    OfficeTableLimits,
    OfficeTableWork,
    canonical_json,
    table_structure_sha256,
)
from .pptx_table_structure import PPTX_MAIN_PART, extract_pptx_tables


# Replay compares these per table and per cell (card §5.5).  `cells` is handled
# separately because it is a list, and `table_id` because it keys the message.
TABLE_FIELDS = (
    "package_part",
    "native_index",
    "grid",
    "column_widths",
    "header",
    "footnotes",
    "continuation",
    "diagnostics",
)
CELL_FIELDS = (
    "row",
    "column",
    "locator",
    "merge",
    "row_span",
    "column_span",
    "text",
    "text_refs",
    "footnote_refs",
)


def parse_office_tables(
    original: bytes,
    *,
    source_sha256: str,
    limits: OfficeTableLimits = OfficeTableLimits(),
) -> dict[str, object]:
    """Read the table structure of one DOCX/PPTX package.

    ``original`` is the immutable source bytes and ``source_sha256`` its verified
    digest; a mismatch raises ``ValueError("source_sha256 mismatch")`` before any
    parsing.  The format follows the package parts, not a caller-declared MIME
    type: ``word/document.xml`` means DOCX, ``ppt/presentation.xml`` means PPTX,
    and neither raises ``ValueError("unsupported_office_format")``.
    """
    if hashlib.sha256(original).hexdigest() != source_sha256:
        raise ValueError("source_sha256 mismatch")
    with OfficeTablePackage(original) as package:
        work = OfficeTableWork(limits)
        if package.has(DOCX_MAIN_PART):
            return extract_docx_tables(package, source_sha256, work)
        if package.has(PPTX_MAIN_PART):
            return extract_pptx_tables(original, source_sha256, work)
        raise ValueError("unsupported_office_format")


def replay_office_tables(
    original: bytes,
    structure: Mapping[str, object],
) -> dict[str, object]:
    """Recompute ``structure`` from ``original`` and refuse any difference.

    The accepted structure must carry exactly ``cwp-office-table/1``.  The replay
    compares per cell the ``locator``, ``merge``, ``row_span``, and
    ``column_span``, then the ``structure_sha256`` over the whole table list, so
    a single edited field is always detected.
    """
    if not isinstance(structure, Mapping):
        raise ValueError("unsupported structure version")
    if structure.get("schema_version") != P2_OFFICE_TABLE_SCHEMA:
        raise ValueError("unsupported structure version")
    claimed_sha = structure.get("source_sha256")
    if not isinstance(claimed_sha, str) or not claimed_sha:
        raise ValueError("structure lacks source_sha256")
    recomputed = parse_office_tables(original, source_sha256=claimed_sha)

    claimed_tables = structure.get("tables")
    observed_tables = recomputed["tables"]
    if not isinstance(claimed_tables, list) or not isinstance(observed_tables, list):
        raise ValueError("structure tables are invalid")
    if len(claimed_tables) != len(observed_tables):
        raise ValueError(
            "replay mismatch: table count "
            f"expected {len(claimed_tables)} observed {len(observed_tables)}"
        )

    for claimed, observed in zip(claimed_tables, observed_tables, strict=True):
        if not isinstance(claimed, Mapping):
            raise ValueError("structure tables are invalid")
        table_id = observed["table_id"]
        if claimed.get("table_id") != table_id:
            raise ValueError(
                f"replay mismatch: {table_id} table_id "
                f"expected {canonical_json(claimed.get('table_id'))} "
                f"observed {canonical_json(table_id)}"
            )
        # Every table-level field is compared, not only the cells, so a changed
        # header/grid/footnotes cannot be silently recomputed away (card §5.5).
        for field in TABLE_FIELDS:
            expected = claimed.get(field)
            seen = observed[field]
            if expected != seen:
                raise ValueError(
                    f"replay mismatch: {table_id} {field} "
                    f"expected {canonical_json(expected)} "
                    f"observed {canonical_json(seen)}"
                )
        claimed_cells = claimed.get("cells")
        observed_cells = observed["cells"]
        if not isinstance(claimed_cells, list) or len(claimed_cells) != len(
            observed_cells
        ):
            raise ValueError(
                f"replay mismatch: {table_id} cells "
                f"expected {len(claimed_cells) if isinstance(claimed_cells, list) else 'invalid'} "
                f"observed {len(observed_cells)}"  # type: ignore[arg-type]
            )
        for claimed_cell, observed_cell in zip(
            claimed_cells, observed_cells, strict=True
        ):
            if not isinstance(claimed_cell, Mapping):
                raise ValueError(f"replay mismatch: {table_id} cell is invalid")
            cell_id = observed_cell["cell_id"]  # type: ignore[index]
            if claimed_cell.get("cell_id") != cell_id:
                raise ValueError(
                    f"replay mismatch: {table_id} {cell_id} cell_id "
                    f"expected {canonical_json(claimed_cell.get('cell_id'))} "
                    f"observed {canonical_json(cell_id)}"
                )
            for field in CELL_FIELDS:
                expected = claimed_cell.get(field)
                seen = observed_cell[field]  # type: ignore[index]
                if expected != seen:
                    raise ValueError(
                        f"replay mismatch: {table_id} {cell_id} {field} "
                        f"expected {canonical_json(expected)} "
                        f"observed {canonical_json(seen)}"
                    )

    # Backstop, deliberately last: the field comparisons above name the culprit,
    # so this only fires when the supplied tables differ in some field this
    # version does not know about (a future key, a dropped key).  It never
    # replaces the precise message.
    claimed_hash = structure.get("structure_sha256")
    supplied_hash = table_structure_sha256(claimed_tables)
    if claimed_hash != supplied_hash:
        raise ValueError(
            "replay mismatch: structure_sha256 does not match the supplied tables "
            f"expected {canonical_json(claimed_hash)} "
            f"observed {canonical_json(supplied_hash)}"
        )
    observed_hash = recomputed["structure_sha256"]
    if claimed_hash != observed_hash:
        raise ValueError(
            "replay mismatch: structure_sha256 "
            f"expected {canonical_json(claimed_hash)} "
            f"observed {canonical_json(observed_hash)}"
        )
    return recomputed


__all__ = [
    "OfficeTableLimits",
    "P2_OFFICE_TABLE_SCHEMA",
    "P2_OFFICE_TABLE_VERSION",
    "PARSER_NAME",
    "canonical_json",
    "parse_office_tables",
    "replay_office_tables",
]
