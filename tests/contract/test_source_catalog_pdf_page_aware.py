"""Production-wiring contracts for page-aware source-catalog PDF normalization."""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from typing import Any

import pytest


def _normalizer_module():
    return importlib.import_module("company_wiki.source_catalog.normalizer")


def _file_identity(path: Path) -> tuple[int, int, str]:
    stat = path.stat()
    return (
        stat.st_size,
        stat.st_mtime_ns,
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def _draw_table_page(page: Any) -> None:
    page.insert_text((50, 25), "Narrative before table")
    page.insert_text((50, 190), "Narrative after table")
    for x in (50, 150, 250):
        page.draw_line((x, 50), (x, 150))
    for y in (50, 100, 150):
        page.draw_line((50, y), (250, y))
    for point, value in (
        ((65, 80), "A"),
        ((165, 80), "B"),
        ((65, 130), "1"),
        ((165, 130), "2"),
    ):
        page.insert_text(point, value)


def test_pdf_parser_keeps_table_cells_if_optional_markdown_fails(tmp_path, monkeypatch):
    from company_wiki.source_contract import SourceManifest, SourceType

    fitz = pytest.importorskip("pymupdf")
    table_type = pytest.importorskip("pymupdf.table").Table
    path = tmp_path / "table.pdf"
    with fitz.open() as document:
        _draw_table_page(document.new_page(width=300, height=300))
        document.save(path)
    manifest = SourceManifest.from_file(
        root=tmp_path,
        file_path=path,
        entity_ids=("TEST:000001",),
        source_type=SourceType.COMPANY_ANNOUNCEMENT,
        published_date="2026-03-25",
        retrieved_at="2026-07-19T12:00:00Z",
        collector_name="fixture_collector",
        collector_version="1.0.0",
        mime_type="application/pdf",
    )
    before = _file_identity(path)

    def refuse_markdown(self, *args, **kwargs):
        raise RuntimeError("optional Markdown renderer failed")

    monkeypatch.setattr(table_type, "to_markdown", refuse_markdown)
    result = _normalizer_module()._pdf_markdown(path, manifest)

    assert result.status == "completed"
    assert _file_identity(path) == before
    assert [
        item.raw_text for item in result.parser_results if item.coordinates.table_index is not None
    ] == ["A", "B", "1", "2"]
    assert [
        item.raw_text for item in result.parser_results if item.coordinates.paragraph_index is not None
    ] == ["Narrative before table", "Narrative after table"]
    assert "loc:v1/page:1/table:0/row:0/column:0" in result.body


class _PageWithoutTableAPI:
    def get_text(self, mode: str, *, sort: bool):
        assert mode == "blocks"
        assert sort is True
        return [(10.0, 10.0, 100.0, 20.0, "Narrative\n", 0, 0)]


class _PageWithBrokenText:
    def find_tables(self):
        return type("Finder", (), {"tables": ()})()

    def get_text(self, mode: str, *, sort: bool):
        raise RuntimeError("synthetic page text failure")


def test_snapshot_builder_marks_missing_table_api_as_layout_ambiguous():
    normalizer = _normalizer_module()

    pages = normalizer._pymupdf_page_snapshots([_PageWithoutTableAPI()])

    assert pages == (
        {
            "page_number": 1,
            "text": "Narrative",
            "tables": (),
            "quality_score": 1.0,
            "ocr_used": False,
            "ocr_confidence": None,
            "layout_ambiguous": True,
            "encoding_repaired": False,
            "error": None,
        },
    )


def test_snapshot_builder_preserves_page_identity_on_text_extraction_error():
    normalizer = _normalizer_module()

    pages = normalizer._pymupdf_page_snapshots([_PageWithBrokenText()])

    assert len(pages) == 1
    assert pages[0]["page_number"] == 1
    assert pages[0]["text"] == ""
    assert pages[0]["tables"] == ()
    assert pages[0]["error"].startswith("RuntimeError:")


def test_snapshot_builder_normalizes_non_nfc_table_cells():
    """Non-NFC table cells (e.g. U+2126 OHM SIGN) must be NFC-normalized so
    pdf_page_aware's strict input validation does not reject a valid PDF.
    Regression for the two prospectus PDFs that failed with
    ``PageAwarePDFAdapterError: table cell must use Unicode NFC``.
    """
    import unicodedata

    normalizer = _normalizer_module()

    class _Table:
        bbox = (10.0, 10.0, 200.0, 100.0)
        row_count = 1
        col_count = 1

        def extract(self):
            return [("\u2126",)]  # OHM SIGN, non-NFC; NFC form is U+03A9

    class _Finder:
        tables = (_Table(),)

    class _Page:
        def find_tables(self):
            return _Finder()

        def get_text(self, mode: str, *, sort: bool):
            assert mode == "blocks"
            assert sort is True
            return []

    pages = normalizer._pymupdf_page_snapshots([_Page()])
    assert len(pages) == 1
    tables = pages[0]["tables"]
    assert len(tables) == 1
    (cell,) = tables[0]["data"][0]
    assert cell == "\u03a9"
    assert unicodedata.normalize("NFC", cell) == cell
