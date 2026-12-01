"""Read DOCX table topology and map its cells to existing body locators."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .office_table_package import OfficeTablePackage
from .office_table_result import (
    CONTINUATION_UNKNOWN,
    HEADER_SOURCE_NONE,
    HEADER_SOURCE_TBLHEADER,
    MERGE_NONE,
    MERGE_VERTICAL_CONTINUE,
    MERGE_VERTICAL_START,
    P2_CONTINUATION_UNKNOWN,
    P2_FOOTNOTE_UNRESOLVED,
    P2_MERGE_UNRESOLVED,
    P2_SPAN_OUT_OF_GRID,
    P2_TABLE_LIMIT,
    STATUS_OK,
    STATUS_PARTIAL,
    OfficeTableWork,
    empty_continuation,
    table_cell_text,
    table_diagnostic,
    table_result,
)
from .text import iter_qa_markers, normalize_text
from .units import DOCX_LOCATOR_SCHEMA, FORMAT_DOCX


DOCX_MAIN_PART = "word/document.xml"
DOCX_FOOTNOTES_PART = "word/footnotes.xml"
FOOTNOTE_REFERENCE = "footnoteReference"
# `w:footnote/@w:type` values that carry layout glyphs, never footnote content.
FOOTNOTE_LAYOUT_TYPES = frozenset(
    {"separator", "continuationseparator", "continuationnotice"}
)
LAST_RENDERED_PAGE_BREAK = "lastRenderedPageBreak"


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LAST_RENDERED_BREAK_TAG = W + LAST_RENDERED_PAGE_BREAK


def _docx_visible_text(node: Any) -> str:
    """Visible text of one DOCX node, mirroring the parser's selection rules."""
    tag = node.tag
    if tag in {W + "del", W + "moveFrom"}:
        return ""
    if tag == W + "r":
        hidden = node.find(W + "rPr/" + W + "vanish")
        if hidden is not None and hidden.get(W + "val", "true").casefold() not in {
            "false",
            "off",
            "0",
        }:
            return ""
    if tag in {W + "drawing", W + "pict", W + "object", W + "altChunk"}:
        return ""
    if tag == W + "t":
        return node.text or ""
    if tag in {W + "tab", W + "br", W + "cr"}:
        return " "
    return "".join(_docx_visible_text(child) for child in node)


def _docx_paragraph_text(node: Any) -> str:
    return table_cell_text(_docx_visible_text(node))


def _docx_cell_paragraphs(cell_node: Any) -> list[Any]:
    return [child for child in cell_node if child.tag == W + "p"]


def _docx_first_visible_index(paragraphs: Sequence[Any]) -> int | None:
    for index, node in enumerate(paragraphs):
        if _docx_paragraph_text(node):
            return index
    return None


def _docx_cell_text(paragraphs: Sequence[Any]) -> str:
    for node in paragraphs:
        text = _docx_paragraph_text(node)
        if text:
            return text
    return ""


def _paragraph_has_page_break(paragraph_node: Any) -> bool:
    """True when the paragraph itself carries ``w:lastRenderedPageBreak``.

    Runs, hyperlinks, smart tags and other inline wrappers are descended into; a
    nested ``w:tbl`` is not, because its page breaks are the nested table's
    evidence, not this cell's.
    """
    stack = [paragraph_node]
    while stack:
        node = stack.pop()
        for child in node:
            if child.tag == LAST_RENDERED_BREAK_TAG:
                return True
            if child.tag != W + "tbl":
                stack.append(child)
    return False


def _docx_first_unit_suffix(paragraph_node: Any) -> str:
    """The ``|ch=<start>:<end>`` suffix ``docx_parser.emit`` puts on the first unit.

    ``emit`` splits one paragraph's text at QA markers (``问：`` / ``Q:`` / ``答：`` …)
    and appends ``|ch=`` to *every* piece when it splits, so a cell whose first
    visible paragraph carries a mid-string marker never produces the bare
    ``|p=<i>`` locator at all.  Emitting that bare locator would name a unit the
    parser never emits (card §5.3 "逐字符相同"), so the structure records the
    first emitted piece's suffix instead — computed exactly the way ``emit``
    computes it, over the same ``normalize_text`` output.
    """
    text = normalize_text(_docx_visible_text(paragraph_node))
    starts = sorted({0, *(match.start("label") for match in iter_qa_markers(text))})
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(text)
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start == end:
            continue
        if len(starts) == 1:
            # No split: ``emit`` emits the bare locator for this paragraph.
            return ""
        return f"|ch={start}:{end}"
    return ""


def _docx_cell_locator(
    *,
    table_index: int,
    row_index: int,
    column_index: int,
    paragraphs: Sequence[Any],
) -> str | None:
    """The locator ``docx_parser.table()`` already emits for this cell, or None.

    ``docx_parser`` numbers paragraphs over the cell's direct ``w:p`` children
    and skips blank ones, so the first *emitted* unit for a cell carries the
    index of the first paragraph with visible text.  A cell with no paragraph
    (or no visible text) has no unit at all and therefore no locator.  When
    that first paragraph is split at a QA marker, ``emit`` prefixes the piece
    range (``|ch=``); the suffix is part of the emitted locator and part of
    this cell's locator too.
    """
    index = _docx_first_visible_index(paragraphs)
    if index is None:
        return None
    return (
        f"{DOCX_LOCATOR_SCHEMA}|t={table_index}"
        f"|r={row_index}|c={column_index}|p={index}"
        f"{_docx_first_unit_suffix(paragraphs[index])}"
    )


# ------------------------------------------------------------------ DOCX merges


def _docx_int_attribute(node: Any, name: str) -> int | None:
    if node is None:
        return None
    raw = node.get(W + name)
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _docx_grid(node: Any) -> tuple[int | None, list[int] | None]:
    grid = node.find(W + "tblGrid")
    if grid is None:
        return None, None
    columns = grid.findall(W + "gridCol")
    widths = [_docx_int_attribute(column, "w") for column in columns]
    if any(width is None for width in widths):
        return len(columns), None
    return len(columns), [int(width) for width in widths if width is not None]


def _docx_header_rows(rows: Sequence[Any]) -> list[int]:
    marked: list[int] = []
    for index, node in enumerate(rows):
        marker = node.find(W + "trPr/" + W + "tblHeader")
        if marker is None:
            continue
        value = marker.get(W + "val", "true")
        if value.casefold() in {"false", "off", "0"}:
            continue
        marked.append(index)
    return marked


def _docx_vmerge(cell_node: Any) -> str | None:
    """``"restart"``, ``"continue"``, or ``None`` for no ``w:vMerge`` at all."""
    marker = cell_node.find(W + "tcPr/" + W + "vMerge")
    if marker is None:
        return None
    value = marker.get(W + "val")
    if value is None or value.casefold() == "continue":
        return "continue"
    if value.casefold() == "restart":
        return "restart"
    return "continue"


def _docx_footnote_texts(package: OfficeTablePackage) -> tuple[dict[str, str], bool]:
    """``(id -> text, part_present)`` for ``word/footnotes.xml``.

    Only notes that actually carry visible text are returned.  A ``w:footnote``
    that exists but yields no text is therefore indistinguishable from an absent
    id, which is exactly card §5.5's rule: the cell reference keeps
    ``text=None`` and records ``p2_footnote_unresolved`` instead of claiming an
    empty footnote (INTERFACES §1: ``""`` is never a stand-in for unknown).
    The ``separator``/``continuationSeparator``/``continuationNotice`` notes hold
    layout glyphs, never content, so they are skipped outright.
    """
    if not package.has(DOCX_FOOTNOTES_PART):
        return {}, False
    root = package.xml(DOCX_FOOTNOTES_PART)
    texts: dict[str, str] = {}
    for note in root.findall(W + "footnote"):
        footnote_id = note.get(W + "id")
        if footnote_id is None or footnote_id in texts:
            continue
        if (note.get(W + "type") or "").casefold() in FOOTNOTE_LAYOUT_TYPES:
            continue
        text = table_cell_text(" ".join(_docx_visible_text(node) for node in note))
        if not text:
            continue
        texts[footnote_id] = text
    return texts, True


def _docx_table_structure(
    *,
    node: Any,
    table_index: int,
    work: OfficeTableWork,
    footnote_texts: Mapping[str, str],
    footnotes_present: bool,
    footnote_budget: list[int],
) -> tuple[dict[str, object], bool]:
    """Build one table; returns ``(structure, over_grid)``."""
    rows = node.findall(W + "tr")
    columns, widths = _docx_grid(node)
    header_rows = _docx_header_rows(rows)

    cells: list[dict[str, object]] = []
    table_diagnostics: list[dict[str, object]] = []
    page_break_hints: list[str] = []
    table_footnotes: list[dict[str, object]] = []
    seen_footnotes: set[str] = set()
    over_grid = False
    # Per grid column: the cell id of the open vertical merge, if one is open.
    open_vertical: dict[int, str] = {}

    for row_index, row_node in enumerate(rows):
        column = 0
        for column_index, cell_node in enumerate(row_node.findall(W + "tc")):
            paragraphs = _docx_cell_paragraphs(cell_node)
            grid_span = _docx_int_attribute(
                cell_node.find(W + "tcPr/" + W + "gridSpan"), "val"
            )
            vmerge = _docx_vmerge(cell_node)
            cell_id = f"r{row_index}c{column}"
            # `w:gridSpan` absent confirms one column (card §5.3 rule 1).  A
            # present but non-positive value is not a confirmed width, so it is
            # treated like an out-of-grid span: `column_span=None`, never a
            # silent 1, and `occupied` records the one grid position the cell is
            # still known to sit on so the merge chain stays consistent.
            if grid_span is None:
                # No `w:gridSpan`: one column, confirmed (card §5.3 rule 1).
                span, column_span, occupied = 1, 1, 1
            elif grid_span <= 0:
                span, column_span, occupied = 1, None, 1
                over_grid = True
                table_diagnostics.append(
                    table_diagnostic(
                        P2_SPAN_OUT_OF_GRID,
                        f"tbl-{table_index}",
                        f"{cell_id} gridSpan={grid_span} is not a positive "
                        "column count",
                    )
                )
            elif columns is not None and column + grid_span > columns:
                span, column_span, occupied = grid_span, None, 1
                over_grid = True
                table_diagnostics.append(
                    table_diagnostic(
                        P2_SPAN_OUT_OF_GRID,
                        f"tbl-{table_index}",
                        f"{cell_id} gridSpan={grid_span} exceeds grid "
                        f"columns={columns}",
                    )
                )
            else:
                span, column_span, occupied = grid_span, grid_span, grid_span

            row_span: int | None = 1
            if vmerge == "restart":
                merge = MERGE_VERTICAL_START
                for offset in range(occupied):
                    open_vertical[column + offset] = cell_id
            elif vmerge == "continue":
                merge = MERGE_VERTICAL_CONTINUE
                if column not in open_vertical:
                    table_diagnostics.append(
                        table_diagnostic(
                            P2_MERGE_UNRESOLVED,
                            f"tbl-{table_index}",
                            f"{cell_id} vertical continue without an upper start",
                        )
                    )
                for offset in range(occupied):
                    open_vertical.setdefault(column + offset, cell_id)
            else:
                merge = MERGE_NONE
                for offset in range(occupied):
                    open_vertical.pop(column + offset, None)

            text = "" if merge == MERGE_VERTICAL_CONTINUE else _docx_cell_text(paragraphs)
            locator = _docx_cell_locator(
                table_index=table_index,
                row_index=row_index,
                column_index=column_index,
                paragraphs=paragraphs,
            )

            footnote_refs: list[dict[str, object]] = []
            for reference in cell_node.iter(W + FOOTNOTE_REFERENCE):
                footnote_id = reference.get(W + "id")
                if footnote_id is None:
                    continue
                text_value: str | None = None
                if footnote_id in footnote_texts:
                    candidate = footnote_texts[footnote_id]
                    if footnote_budget[0] + len(candidate) <= work.limits.max_footnote_chars:
                        footnote_budget[0] += len(candidate)
                        text_value = candidate
                        if footnote_id not in seen_footnotes:
                            seen_footnotes.add(footnote_id)
                            table_footnotes.append(
                                {
                                    "footnote_id": footnote_id,
                                    "text": candidate,
                                    "text_refs": [],
                                }
                            )
                    else:
                        table_diagnostics.append(
                            table_diagnostic(
                                P2_FOOTNOTE_UNRESOLVED,
                                f"tbl-{table_index}",
                                f"footnote {footnote_id} exceeds max_footnote_chars",
                            )
                        )
                else:
                    table_diagnostics.append(
                        table_diagnostic(
                            P2_FOOTNOTE_UNRESOLVED,
                            f"tbl-{table_index}",
                            "part_absent"
                            if not footnotes_present
                            else f"footnote {footnote_id} not found",
                        )
                    )
                footnote_refs.append(
                    {"footnote_id": footnote_id, "text": text_value}
                )

            for paragraph_node in paragraphs:
                # Scan only this cell's own paragraphs: a `w:lastRenderedPageBreak`
                # inside a nested `w:tbl` belongs to the nested table, and the
                # hint must name a cell of *this* table (card §5.4).
                if _paragraph_has_page_break(paragraph_node):
                    page_break_hints.append(cell_id)
                    break

            cells.append(
                {
                    "cell_id": cell_id,
                    "row": row_index,
                    "column": column,
                    "row_span": row_span,
                    "column_span": column_span,
                    "merge": merge,
                    "locator": locator,
                    "text_refs": [],
                    "footnote_refs": footnote_refs,
                    "text": text,
                }
            )
            column += span

    has_header = bool(header_rows)
    continuation = empty_continuation(CONTINUATION_UNKNOWN)
    continuation["page_break_hints"] = page_break_hints
    continuation["repeated_header"] = bool(page_break_hints) and has_header
    if page_break_hints and has_header:
        continuation["status"] = STATUS_OK
    elif not page_break_hints:
        # Word writes `w:lastRenderedPageBreak` only after a paged preview, so an
        # absent hint is genuinely unknown, never "no page break".
        table_diagnostics.append(
            table_diagnostic(
                P2_CONTINUATION_UNKNOWN,
                f"tbl-{table_index}",
                "no lastRenderedPageBreak hint in the package",
            )
        )

    structure = {
        "table_id": f"tbl-{table_index}",
        "package_part": DOCX_MAIN_PART,
        "native_index": table_index,
        "grid": {"rows": len(rows), "columns": columns},
        "column_widths": widths,
        "header": {
            "rows": header_rows,
            "source": HEADER_SOURCE_TBLHEADER if has_header else HEADER_SOURCE_NONE,
        },
        "cells": cells,
        "footnotes": table_footnotes,
        "continuation": continuation,
        "diagnostics": table_diagnostics,
    }
    return structure, over_grid


def _docx_header_signature(table_structure: Mapping[str, object]) -> tuple[tuple[str, ...], ...] | None:
    header = table_structure.get("header")
    if not isinstance(header, Mapping):
        return None
    marked = header.get("rows")
    if not isinstance(marked, list) or not marked:
        return None
    cells = table_structure.get("cells")
    if not isinstance(cells, list):
        return None
    signature: list[tuple[str, ...]] = []
    for row_index in sorted(marked):
        texts = tuple(
            str(entry.get("text", ""))
            for entry in cells
            if entry.get("row") == row_index
        )
        signature.append(texts)
    return tuple(signature)


def _docx_continuation_links(tables: list[dict[str, object]]) -> None:
    """A table continues the previous one only on identical repeated headers."""
    previous: dict[str, object] | None = None
    for structure in tables:
        continuation = structure["continuation"]
        assert isinstance(continuation, dict)
        if previous is not None:
            earlier = previous["continuation"]
            assert isinstance(earlier, Mapping)
            if earlier.get("repeated_header") is True:
                left = _docx_header_signature(previous)
                right = _docx_header_signature(structure)
                if left is not None and left == right:
                    continuation["continuation_of"] = previous["table_id"]
        previous = structure


def _docx_table_work(node: Any) -> tuple[int, int]:
    """``(emitted cells, cell text chars)`` a DOCX table would consume.

    The unit is the emitted cell, not the raw ``w:tc`` position: a ``gridSpan=2``
    cell is one cell in ``cells``, so it must cost one, otherwise ``work_used``
    and ``max_cells`` would disagree with the structure they describe
    (card §5.1 "实际处理量").  A vertical continuation is still an emitted cell
    and still costs one, even though it carries no text.
    """
    cells = 0
    chars = 0
    for row_node in node.findall(W + "tr"):
        for cell_node in row_node.findall(W + "tc"):
            cells += 1
            if _docx_vmerge(cell_node) != "continue":
                chars += len(_docx_cell_text(_docx_cell_paragraphs(cell_node)))
    return cells, chars


def _docx_table_order(body: Any) -> list[Any | None]:
    """Tables in the order ``docx_parser`` numbers them (``t=<i>``).

    ``body.iter(W + "tbl")`` yields every table in document order, but the
    parser numbers a different subset: ``table()`` numbers a table on entry
    and recurses only into a ``w:tbl`` that is a *direct* child of a cell
    (a ``w:sdt``-wrapped nested table inside a cell is reported as an
    unsupported element and never entered), while ``body()`` descends the
    ``w:sdt`` / ``w:customXml`` / ``w:ins`` / ``w:moveTo`` wrappers.  A real
    research note whose cells carry ``w:sdt``-wrapped nested tables shifted
    every later ``t=`` index under ``body.iter``, so this walk replicates the
    parser exactly.

    ``w:del`` / ``w:moveFrom`` regions never *emit* a table (``body`` walks
    them with ``visible=False``), but ``docx_parser`` still advances the very
    counter ``table()`` reads for ``t=``: inside an invisible walk a ``w:tbl``
    child adds its whole raw subtree (``child.iter(W + "tbl")``) and only the
    ``sdt`` / ``customXml`` / ``ins`` / ``moveTo`` / nested ``del`` /
    ``moveFrom`` wrappers are descended — a table inside a ``w:p`` is never
    reached, exactly as ``body()`` never descends a paragraph.  Every such
    deleted-region table therefore consumes a ``t=`` index without yielding a
    structure: it is emitted here as ``None``, so a visible table's *position*
    in the returned list is exactly the parser's ``t=`` index, and the caller
    skips the placeholders without spending budget on them.
    """

    order: list[Any | None] = []

    def walk_table(table_node: Any) -> None:
        order.append(table_node)
        for row_node in table_node.findall(W + "tr"):
            for cell_node in row_node.findall(W + "tc"):
                for child in cell_node:
                    if child.tag == W + "tbl":
                        walk_table(child)

    def walk_body(node: Any, visible: bool = True) -> None:
        for child in node:
            if child.tag == W + "tbl":
                if visible:
                    walk_table(child)
                else:
                    # body(visible=False) counts the whole raw subtree of a
                    # direct w:tbl child and never emits anything from it.
                    order.extend(None for _ in child.iter(W + "tbl"))
            elif child.tag in {W + "del", W + "moveFrom"}:
                walk_body(child, visible=False)
            elif child.tag in {
                W + "sdt",
                W + "customXml",
                W + "ins",
                W + "moveTo",
            }:
                # ``docx_parser.body()`` descends into ``w:sdtContent`` for a
                # ``w:sdt`` and into the wrapper itself otherwise, keeping the
                # current visibility; following the same shape keeps the
                # numbering aligned.
                content = (
                    child.find(W + "sdtContent")
                    if child.tag == W + "sdt"
                    else None
                )
                walk_body(content if content is not None else child, visible)

    walk_body(body, visible=True)
    return order


def extract_docx_tables(
    package: OfficeTablePackage, source_sha256: str, work: OfficeTableWork
) -> dict[str, object]:
    document = package.xml(DOCX_MAIN_PART)
    body = document.find(W + "body")
    if body is None:
        raise ValueError("DOCX document body is missing")
    footnote_texts, footnotes_present = _docx_footnote_texts(package)

    table_nodes = _docx_table_order(body)
    tables: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    status = STATUS_OK
    footnote_budget = [0]
    seen_in_tables = 0

    for position, node in enumerate(table_nodes):
        if node is None:
            # A deleted-region table consumed the parser's t= index without
            # being processed: no structure, no budget, no cells — but every
            # later table keeps the index the parser gives it.
            continue
        if seen_in_tables >= work.limits.max_tables:
            diagnostics.append(
                table_diagnostic(P2_TABLE_LIMIT, None, f"max_tables={work.limits.max_tables}")
            )
            status = STATUS_PARTIAL
            work.exhausted = True
            break
        cell_count, chars = _docx_table_work(node)
        if not work.admits_table(cell_count, chars):
            limit = (
                "max_cells"
                if work.cells + cell_count > work.limits.max_cells
                else "max_text_chars"
            )
            diagnostics.append(
                table_diagnostic(
                    P2_TABLE_LIMIT,
                    None,
                    f"{limit} reached before table {seen_in_tables}",
                )
            )
            status = STATUS_PARTIAL
            work.exhausted = True
            break
        structure, over_grid = _docx_table_structure(
            node=node,
            table_index=position,
            work=work,
            footnote_texts=footnote_texts,
            footnotes_present=footnotes_present,
            footnote_budget=footnote_budget,
        )
        work.take(cell_count, chars)
        seen_in_tables += 1
        tables.append(structure)
        diagnostics.extend(structure["diagnostics"])  # type: ignore[arg-type]
        if over_grid:
            status = STATUS_PARTIAL

    _docx_continuation_links(tables)
    return table_result(
        format_name=FORMAT_DOCX,
        source_sha256=source_sha256,
        tables=tables,
        status=status,
        diagnostics=diagnostics,
        work=work,
    )
