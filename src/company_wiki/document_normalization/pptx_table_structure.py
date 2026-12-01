"""Read PPTX table topology and map its cells to existing slide locators."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import io
import posixpath
from typing import Any

from .office_table_result import (
    CONTINUATION_NOT_APPLICABLE,
    DEPENDENCY_UNAVAILABLE,
    HEADER_SOURCE_NONE,
    MERGE_HORIZONTAL,
    MERGE_NONE,
    MERGE_VERTICAL_CONTINUE,
    MERGE_VERTICAL_START,
    P2_MERGE_UNRESOLVED,
    P2_SPAN_OUT_OF_GRID,
    P2_TABLE_LIMIT,
    STATUS_OK,
    STATUS_PARTIAL,
    STATUS_UNAVAILABLE,
    OfficeTableWork,
    empty_continuation,
    table_cell_text,
    table_diagnostic,
    table_result,
)
from .units import FORMAT_PPTX, PPTX_LOCATOR_SCHEMA


PPTX_MAIN_PART = "ppt/presentation.xml"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _table_codes(table_structure: Mapping[str, object]) -> set[str]:
    """Diagnostic codes attached to one table structure."""
    diagnostics = table_structure.get("diagnostics")
    if not isinstance(diagnostics, list):
        return set()
    return {
        str(entry["code"])
        for entry in diagnostics
        if isinstance(entry, Mapping) and "code" in entry
    }


def _pptx_module() -> Any:
    try:
        import pptx as module  # optional-sdk: pptx
    except ImportError:
        return None
    return module


def _pptx_cell_text(cell: Any) -> str:
    return table_cell_text(cell.text or "")


def _pptx_hmerge_overflows(
    cells: Sequence[Mapping[str, object]],
    columns: int | None,
    row_index: int,
    column: int,
) -> bool:
    """True when an ``hMerge="1"`` cell cannot be placed inside the grid.

    PresentationML keeps one ``a:tc`` per grid position, so a merged run is an
    origin cell that declares ``@gridSpan`` followed by ``@hMerge="1"`` cells.
    The run overflows when there is no origin at or before this column *in this
    row* whose declared span (or span-less single column) still reaches it, or
    when the position itself is already outside ``a:tblGrid``.  Either way the
    covered origin is unknown, so the span must be ``null`` rather than ``1``.
    """
    if columns is not None and column >= columns:
        return True
    origin_column: int | None = None
    for entry in cells:
        if entry.get("row") != row_index:
            continue
        if entry.get("merge") == MERGE_HORIZONTAL:
            continue
        origin_column = entry["column"]  # type: ignore[assignment]
    if origin_column is None:
        return True
    return column <= origin_column and column != origin_column


def _pptx_table_structure(
    *,
    table: Any,
    table_index: int,
    slide_number: int,
    shape_path: str,
    package_part: str,
    native_index: int,
) -> dict[str, object]:
    grid_column = table._tbl.tblGrid  # noqa: SLF001 - python-pptx exposes no public grid
    width_nodes = (
        grid_column.findall(A + "gridCol") if grid_column is not None else []
    )
    widths = [int(node.get("w")) for node in width_nodes if node.get("w")]
    columns = len(width_nodes) if grid_column is not None else None

    cells: list[dict[str, object]] = []
    table_diagnostics: list[dict[str, object]] = []
    origin_by_column: dict[int, str] = {}
    table_id = f"tbl-{table_index}"

    for row_index, row in enumerate(table.rows):
        column = 0
        for cell_index, cell in enumerate(row.cells):
            tc = cell._tc  # noqa: SLF001 - merge attributes live only on a:tc
            grid_span = tc.get("gridSpan")
            h_merge = tc.get("hMerge")
            v_merge = tc.get("vMerge")
            span_value = int(grid_span) if grid_span is not None else None

            signals = sum(
                1
                for flag in (
                    span_value is not None and span_value > 1,
                    h_merge == "1",
                    v_merge == "1",
                )
                if flag
            )
            # Unlike DOCX (where a `w:vMerge` continue cell carries no content of
            # its own), PresentationML still stores text in a `@vMerge="1"` cell
            # and `pptx_parser` emits a unit for it.  Keeping the text is what
            # preserves locator/text parity; the covered position is expressed by
            # `merge` alone.
            text = _pptx_cell_text(cell)

            if signals > 1:
                merge = MERGE_NONE
                column_span: int | None = None
                row_span: int | None = None
                table_diagnostics.append(
                    table_diagnostic(
                        P2_MERGE_UNRESOLVED,
                        table_id,
                        f"r{row_index}c{cell_index} conflicting merge signals",
                    )
                )
            elif span_value is not None and span_value > 1:
                if columns is not None and column + span_value > columns:
                    column_span = None
                    row_span = 1
                    merge = MERGE_NONE
                    table_diagnostics.append(
                        table_diagnostic(
                            P2_SPAN_OUT_OF_GRID,
                            table_id,
                            f"r{row_index}c{cell_index} gridSpan={span_value} "
                            f"exceeds grid columns={columns}",
                        )
                    )
                else:
                    column_span = span_value
                    row_span = 1
                    merge = MERGE_NONE
            elif h_merge == "1":
                merge = MERGE_HORIZONTAL
                row_span = 1
                # A horizontal continuation must sit under an origin in the same
                # row.  When it has none (or the row already ran past the grid),
                # the covered origin is unknown: report it exactly like an
                # over-wide `@gridSpan` instead of claiming a confirmed 1
                # (card §5.3 rule 4 covers both carriers).
                if _pptx_hmerge_overflows(
                    cells, columns, row_index, column
                ):
                    column_span = None
                    table_diagnostics.append(
                        table_diagnostic(
                            P2_SPAN_OUT_OF_GRID,
                            table_id,
                            f"r{row_index}c{column} hMerge has no origin left "
                            f"within grid columns={columns}",
                        )
                    )
                else:
                    column_span = 1
            elif v_merge == "1":
                merge = MERGE_VERTICAL_CONTINUE
                column_span = 1
                row_span = 1
                if column not in origin_by_column:
                    table_diagnostics.append(
                        table_diagnostic(
                            P2_MERGE_UNRESOLVED,
                            table_id,
                            f"r{row_index}c{cell_index} vertical continue "
                            "without an upper start",
                        )
                    )
            else:
                merge = MERGE_NONE
                column_span = 1
                row_span = 1

            if v_merge != "1":
                origin_by_column[column] = f"r{row_index}c{column}"

            cell_id = f"r{row_index}c{column}"
            locator = (
                f"{PPTX_LOCATOR_SCHEMA}|s={slide_number}"
                f"|p={shape_path}|c={row_index},{cell_index}"
            )
            cells.append(
                {
                    "cell_id": cell_id,
                    "row": row_index,
                    "column": column,
                    "row_span": row_span,
                    "column_span": column_span,
                    "merge": merge,
                    "locator": locator if _pptx_cell_text(cell) else None,
                    "text_refs": [],
                    "footnote_refs": [],
                    "text": text,
                }
            )
            # PresentationML keeps one `a:tc` per grid position: a spanned origin
            # declares `gridSpan` and the positions it covers keep their own
            # `hMerge="1"` cells.  The cursor therefore advances one column per
            # `a:tc`, and `column_span`/`merge` describe the coverage.
            column += 1

    # PresentationML marks only the continuation of a vertical merge (`vMerge="1"`);
    # the cell directly above an open merge is its start.
    for entry in cells:
        if entry["merge"] is not None and entry["merge"] == MERGE_NONE and entry[
            "column_span"
        ] in (1, None):
            below = next(
                (
                    candidate
                    for candidate in cells
                    if candidate["row"] == entry["row"] + 1  # type: ignore[operator]
                    and candidate["column"] == entry["column"]
                    and candidate["merge"] == MERGE_VERTICAL_CONTINUE
                ),
                None,
            )
            if below is not None:
                entry["merge"] = MERGE_VERTICAL_START

    return {
        "table_id": table_id,
        "package_part": package_part,
        "native_index": native_index,
        "grid": {"rows": len(table.rows), "columns": columns},
        "column_widths": widths or None,
        "header": {"rows": [], "source": HEADER_SOURCE_NONE},
        "cells": cells,
        "footnotes": [],
        "continuation": empty_continuation(CONTINUATION_NOT_APPLICABLE),
        "diagnostics": table_diagnostics,
    }

def _pptx_shape_tables(shape: Any, path: tuple[int, ...], out: list[Any]) -> None:
    shape_type = getattr(shape, "shape_type", None)
    if shape_type is not None and "GROUP" in str(shape_type).upper():
        for index, member in enumerate(shape.shapes):
            _pptx_shape_tables(member, path + (index,), out)
        return
    if getattr(shape, "has_table", False):
        out.append((".".join(str(part) for part in path), shape.table))


def extract_pptx_tables(
    original: bytes, source_sha256: str, work: OfficeTableWork
) -> dict[str, object]:
    module = _pptx_module()
    if module is None:
        return table_result(
            format_name=FORMAT_PPTX,
            source_sha256=source_sha256,
            tables=[],
            status=STATUS_UNAVAILABLE,
            diagnostics=[
                table_diagnostic(
                    DEPENDENCY_UNAVAILABLE, None, "python-pptx is not installed"
                )
            ],
            work=work,
        )
    try:
        presentation = module.Presentation(io.BytesIO(original))
    except Exception as exc:  # pragma: no cover - depends on the broken package
        raise ValueError("invalid PPTX package") from exc

    tables: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    status = STATUS_OK
    seen = 0

    for slide_number, slide in enumerate(presentation.slides, start=1):
        found: list[tuple[str, Any]] = []
        for index, shape in enumerate(slide.shapes):
            _pptx_shape_tables(shape, (index,), found)
        part = posixpath.normpath(
            str(slide.part.partname).lstrip("/")
        )
        for native_index, (shape_path, table) in enumerate(found):
            if seen >= work.limits.max_tables:
                diagnostics.append(
                    table_diagnostic(
                        P2_TABLE_LIMIT, None, f"max_tables={work.limits.max_tables}"
                    )
                )
                status = STATUS_PARTIAL
                work.exhausted = True
                break
            cell_count = sum(len(row.cells) for row in table.rows)
            chars = sum(
                len(_pptx_cell_text(cell))
                for row in table.rows
                for cell in row.cells
            )
            if not work.admits_table(cell_count, chars):
                limit = (
                    "max_cells"
                    if work.cells + cell_count > work.limits.max_cells
                    else "max_text_chars"
                )
                diagnostics.append(
                    table_diagnostic(
                        P2_TABLE_LIMIT, None, f"{limit} reached before table {seen}"
                    )
                )
                status = STATUS_PARTIAL
                work.exhausted = True
                break
            structure = _pptx_table_structure(
                table=table,
                table_index=work.tables,
                slide_number=slide_number,
                shape_path=shape_path,
                package_part=part,
                native_index=native_index,
            )
            work.take(cell_count, chars)
            seen += 1
            tables.append(structure)
            diagnostics.extend(structure["diagnostics"])  # type: ignore[arg-type]
            if P2_SPAN_OUT_OF_GRID in _table_codes(structure):
                status = STATUS_PARTIAL
        if work.exhausted:
            break

    return table_result(
        format_name=FORMAT_PPTX,
        source_sha256=source_sha256,
        tables=tables,
        status=status,
        diagnostics=diagnostics,
        work=work,
    )
