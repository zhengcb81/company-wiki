"""Classify observed native table-row wire facts across parsed carriers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def observes_pdf_table_row(unit: Mapping[str, Any]) -> bool:
    """Distinguish observed PDF layout rows from native table grids."""
    hints = unit.get("hints")
    if not isinstance(hints, Mapping):
        return False
    if hints.get("pdf_table_row") is True or hints.get("cells") is not None:
        return True
    # Older du-input/1 rows can lack both the marker and the fine slots. The
    # coordinate-derived page-scoped table ID identifies their original shape.
    page, row, table_id = unit.get("page"), hints.get("row"), hints.get("table_id")
    if not (
        unit.get("kind") in ("table_row", "table_header")
        and type(page) is int and page >= 0
        and type(row) is int and row >= 0
        and isinstance(table_id, str)
    ):
        return False
    page_id, _, table_index = table_id.partition(":t")
    return page_id == f"p{page}" and table_index.isdecimal()


__all__ = ["observes_pdf_table_row"]
