"""Consumer contract for the pure legacy PDF-extract-v3 adapter."""

from __future__ import annotations

import ast
from dataclasses import replace
import hashlib
import importlib
import inspect
import math
from pathlib import Path

import pytest


PDF_BYTES = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)
EXTRACTION_FIELDS = {
    "text",
    "pages_read",
    "total_pages",
    "total_chars",
    "quality_score",
    "is_scanned",
    "scan_confidence",
    "error",
}


def _adapter():
    return importlib.import_module(
        "company_wiki.parser_adapters.pdf_extract_v3"
    )


def _contracts():
    return importlib.import_module("company_wiki.source_contract")


def _ingest():
    return importlib.import_module("company_wiki.canonical_ingest")


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    return root


def _manifest(root: Path, *, mime_type: str = "application/pdf"):
    contracts = _contracts()
    suffix = ".pdf" if mime_type == "application/pdf" else ".md"
    content_sha256 = hashlib.sha256(PDF_BYTES).hexdigest()
    raw_path = root / "companies" / "测试公司" / "raw" / f"{content_sha256}{suffix}"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(PDF_BYTES)
    manifest = contracts.SourceManifest.from_file(
        root=root,
        file_path=raw_path,
        entity_ids=("TEST:000001",),
        source_type=contracts.SourceType.COMPANY_ANNOUNCEMENT,
        published_date="2026-03-25",
        retrieved_at="2026-07-18T12:34:56Z",
        collector_name="fixture_collector",
        collector_version="1.0.0",
        mime_type=mime_type,
    )
    return manifest, raw_path


def _extraction(**overrides):
    text = overrides.get("text", "第一段正文\n\n第二段正文")
    values = {
        "text": text,
        "pages_read": 2,
        "total_pages": 2,
        "total_chars": len(text),
        "quality_score": 0.95,
        "is_scanned": False,
        "scan_confidence": 0.0,
        "error": None,
    }
    values.update(overrides)
    if "text" in overrides and "total_chars" not in overrides:
        values["total_chars"] = len(overrides["text"])
    return values


def _tree_snapshot(root: Path) -> tuple[tuple[str, str], ...]:
    entries: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            entries.append((relative + "/", "directory"))
        else:
            entries.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
    return tuple(entries)


def test_adapter_has_a_narrow_source_only_public_api():
    module = _adapter()
    package = importlib.import_module("company_wiki.parser_adapters")

    assert package.adapt_pdf_extract_v3 is module.adapt_pdf_extract_v3
    assert set(module.__all__) == {
        "PDF_EXTRACT_V3_PARSER_NAME",
        "PDFExtractV3AdapterError",
        "adapt_pdf_extract_v3",
    }
    assert "source_id" not in inspect.signature(module.adapt_pdf_extract_v3).parameters


def test_adapter_does_not_import_or_call_legacy_runtime_or_writers():
    module = _adapter()
    source = inspect.getsource(module)
    tree = ast.parse(source)
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imports.update(
        (("." * node.level) + (node.module or ""))
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    )
    called_attributes = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }

    assert all(not name.startswith("scripts") for name in imports)
    assert imports.isdisjoint(
        {"sqlite3", "requests", "urllib", "httpx", "openai", "threading"}
    )
    assert called_attributes.isdisjoint(
        {"open", "mkdir", "write_text", "write_bytes", "unlink", "replace"}
    )
    for forbidden in (
        "KnowledgePatch",
        "ClaimType",
        "SourceRegistry",
        "RunStore",
        "StockWiki",
    ):
        assert forbidden not in source


def test_adapter_maps_global_paragraphs_and_exact_character_ranges(tmp_path):
    module = _adapter()
    contracts = _contracts()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)
    text = "第一段正文\n\n第二段正文"

    results = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(text=text),
        parser_version="3.0.0",
    )

    assert len(results) == 2
    first, second = results
    assert first.source_id == manifest.source_id
    assert first.coordinates == contracts.EvidenceCoordinates(
        paragraph_index=0,
        char_start=0,
        char_end=len("第一段正文"),
    )
    second_start = len("第一段正文\n\n")
    assert second.coordinates == contracts.EvidenceCoordinates(
        paragraph_index=1,
        char_start=second_start,
        char_end=len(text),
    )
    assert [item.raw_text for item in results] == ["第一段正文", "第二段正文"]
    assert all(item.parser_name == module.PDF_EXTRACT_V3_PARSER_NAME for item in results)
    assert all(item.parser_version == "3.0.0" for item in results)
    assert all(item.parse_status is contracts.ParseStatus.PARSED for item in results)


def test_adapter_never_fabricates_physical_page_or_table_coordinates(tmp_path):
    module = _adapter()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    results = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(),
        parser_version="3.0.0",
    )

    for result in results:
        coordinates = result.coordinates
        assert coordinates.page_number is None
        assert coordinates.table_index is None
        assert coordinates.row_index is None
        assert coordinates.column_index is None


def test_adapter_preserves_auditable_aggregate_metadata(tmp_path):
    module = _adapter()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    result = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(),
        parser_version="3.0.0",
    )[0]

    assert result.to_evidence_span().to_dict()["structured_value"] == {
        "adapter": "pdf_extract_v3_aggregate",
        "physical_page_locator_available": False,
        "quality_score": 0.95,
        "scan_confidence": 0.0,
        "pages_read": 2,
        "total_pages": 2,
    }


def test_table_marker_is_text_only_and_flagged_ambiguous(tmp_path):
    module = _adapter()
    contracts = _contracts()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)
    text = "正文\n\n[TABLE 1]\n|项目|金额|\n|收入|100|"

    results = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(text=text),
        parser_version="3.0.0",
    )

    assert results[0].parse_status is contracts.ParseStatus.PARSED
    assert results[1].parse_status is contracts.ParseStatus.PARTIAL
    assert results[1].quality_flags == ("table_structure_ambiguous",)
    assert results[1].coordinates.table_index is None


def test_truncation_and_low_quality_become_extraction_flags(tmp_path):
    module = _adapter()
    contracts = _contracts()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    result = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(
            pages_read=1,
            total_pages=3,
            quality_score=0.29,
        ),
        parser_version="3.0.0",
    )[0]

    assert result.parse_status is contracts.ParseStatus.PARTIAL
    assert result.quality_flags == ("parser_warning", "truncated")


def test_adapter_rejects_missing_required_legacy_fields(tmp_path):
    module = _adapter()
    manifest, _ = _manifest(_root(tmp_path))
    absent_text = _extraction()
    del absent_text["text"]

    with pytest.raises(module.PDFExtractV3AdapterError, match="fields"):
        module.adapt_pdf_extract_v3(manifest=manifest, extraction=absent_text, parser_version="3.0.0")


@pytest.mark.parametrize(
    ("overrides", "error_text"),
    (
        ({"pages_read": True}, "pages_read"),
        ({"pages_read": 0}, "pages_read"),
        ({"total_pages": 1, "pages_read": 2}, "total_pages"),
        ({"total_chars": 999}, "total_chars"),
        ({"quality_score": math.nan}, "quality_score"),
        ({"quality_score": 1.1}, "quality_score"),
        ({"quality_score": 10**400}, "quality_score"),
        ({"is_scanned": 0}, "is_scanned"),
        ({"scan_confidence": -0.1}, "scan_confidence"),
    ),
)
def test_adapter_strictly_validates_legacy_value_types_and_identities(
    tmp_path,
    overrides,
    error_text,
):
    module = _adapter()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    with pytest.raises(module.PDFExtractV3AdapterError, match=error_text):
        module.adapt_pdf_extract_v3(
            manifest=manifest,
            extraction=_extraction(**overrides),
            parser_version="3.0.0",
        )


@pytest.mark.parametrize(
    ("overrides", "error_text"),
    (
        ({"error": "cannot open PDF"}, "error"),
        ({"is_scanned": True, "scan_confidence": 0.95}, "scanned"),
        ({"text": "", "pages_read": 0}, "empty"),
    ),
)
def test_adapter_rejects_error_scanned_and_empty_outputs(
    tmp_path,
    overrides,
    error_text,
):
    module = _adapter()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    with pytest.raises(module.PDFExtractV3AdapterError, match=error_text):
        module.adapt_pdf_extract_v3(
            manifest=manifest,
            extraction=_extraction(**overrides),
            parser_version="3.0.0",
        )


def test_adapter_rejects_non_pdf_and_quarantined_manifests(tmp_path):
    module = _adapter()
    contracts = _contracts()
    root = _root(tmp_path)
    non_pdf, _ = _manifest(root, mime_type="text/markdown")

    with pytest.raises(module.PDFExtractV3AdapterError, match="application/pdf"):
        module.adapt_pdf_extract_v3(
            manifest=non_pdf,
            extraction=_extraction(),
            parser_version="3.0.0",
        )

    pdf_manifest, _ = _manifest(root)
    quarantined = replace(
        pdf_manifest,
        immutable_status=contracts.ImmutableStatus.QUARANTINED,
    )
    with pytest.raises(module.PDFExtractV3AdapterError, match="verified"):
        module.adapt_pdf_extract_v3(
            manifest=quarantined,
            extraction=_extraction(),
            parser_version="3.0.0",
        )


def test_invalid_parser_version_is_rejected_by_the_evidence_contract(tmp_path):
    module = _adapter()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)

    with pytest.raises(ValueError, match="parser_version"):
        module.adapt_pdf_extract_v3(
            manifest=manifest,
            extraction=_extraction(),
            parser_version="latest",
        )


def test_adapter_composes_with_ingest_and_replays_byte_identically(tmp_path):
    module = _adapter()
    ingest = _ingest()
    root = _root(tmp_path)
    manifest, _ = _manifest(root)
    results = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(),
        parser_version="3.0.0",
    )
    service = ingest.IngestService(root=root)

    first = service.ingest(manifest=manifest, parser_results=results)
    replay = service.ingest(
        manifest=manifest,
        parser_results=results,
        base=first,
    )

    assert first.counts == {"source_manifests": 1, "evidence_spans": 2}
    assert replay.canonical_json() == first.canonical_json()


def test_adapter_and_ingest_are_read_only_and_raw_drift_still_fails(tmp_path):
    module = _adapter()
    ingest = _ingest()
    contracts = _contracts()
    root = _root(tmp_path)
    manifest, raw_path = _manifest(root)
    before = _tree_snapshot(root)
    results = module.adapt_pdf_extract_v3(
        manifest=manifest,
        extraction=_extraction(),
        parser_version="3.0.0",
    )
    service = ingest.IngestService(root=root)

    service.ingest(manifest=manifest, parser_results=results)
    assert _tree_snapshot(root) == before

    raw_path.write_bytes(b"X" * len(PDF_BYTES))
    drifted = _tree_snapshot(root)
    with pytest.raises(contracts.SourceManifestMismatchError):
        service.ingest(manifest=manifest, parser_results=results)
    assert _tree_snapshot(root) == drifted


def test_adapter_contract_document_is_published_and_linked():
    root = Path(__file__).resolve().parents[2]
    document = root / "docs" / "contracts" / "pdf-extract-v3-adapter-v1.md"

    assert document.is_file()
    content = document.read_text(encoding="utf-8")
    assert "global paragraph" in content
    assert "page_number" in content
    assert "table_index" in content
    assert "fail closed" in content
    assert "](docs/source-catalog.md)" in (root / "README.md").read_text(encoding="utf-8")
    assert "](contracts/pdf-extract-v3-adapter-v1.md)" in (
        root / "docs" / "source-catalog.md"
    ).read_text(encoding="utf-8")


def test_adapter_normalizes_native_text_and_producer_observations_at_its_boundary(tmp_path):
    adapter = _adapter()
    contracts = _contracts()
    manifest, source = _manifest(_root(tmp_path))
    original_bytes = source.read_bytes()
    raw_text = "Cafe\u0301\r\n\r\nRevenue drivers include capacity and geographic mix."
    normalized = "Café\n\nRevenue drivers include capacity and geographic mix."
    extraction = _extraction(text=raw_text, scan_confidence=0.08, raw_provider_metadata={"confidence_model": "historical"})
    converted = adapter.adapt_pdf_extract_v3(manifest=manifest, extraction=extraction, parser_version="3.0.0")
    assert [item.raw_text for item in converted] == normalized.split("\n\n")
    for item in converted:
        assert normalized[item.coordinates.char_start:item.coordinates.char_end] == item.raw_text
        assert item.structured_value["scan_confidence"] == 0.08
        assert item.structured_value["physical_page_locator_available"] is False
        assert item.parse_status is contracts.ParseStatus.PARSED
        assert set(item.structured_value["adapter_diagnostics"]) == {"normalized_extracted_text", "native_scan_confidence"}
    assert source.read_bytes() == original_bytes
    again = adapter.adapt_pdf_extract_v3(manifest=manifest, extraction=extraction, parser_version="3.0.0")
    assert again == converted


def test_historical_pdf_length_is_a_diagnostic_for_actual_short_native_report(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    extractor = importlib.import_module("scripts.pdf_extract_v3")
    path = tmp_path / "short-annual.pdf"
    with fitz.open() as document:
        page = document.new_page()
        for index in range(18):
            page.insert_text((40, 45 + index * 18), "Management describes capacity and expansion in its key markets.")
        document.save(path)
    original = path.read_bytes()
    extraction = extractor.extract_pdf_text_v3(str(path))
    result = extractor.validate_extraction(extraction, "annual_report")
    assert extraction["is_scanned"] is False and extraction["text"].strip()
    assert result["status"] == "passed"
    assert result["checks"]["length"]["passed"] is False
    assert "length" in result["warnings"]
    assert "length" not in result["failed_checks"]
    assert path.read_bytes() == original
    assert extractor.validate_extraction({**extraction, "text": ""}, "annual_report")["status"] == "failed"


@pytest.mark.parametrize(
    ("pages", "max_pages", "scanned", "status", "text_pages"),
    [
        (("native",) * 6, None, False, "passed", 6),
        (("raster",), None, True, "needs_review", 0),
        (("rotated_raster",), None, True, "needs_review", 0),
        (("blank",), None, False, "failed", 0),
        (("icon",), None, False, "failed", 0),
        (("watermark_with_text",), None, False, "passed", 1),
        (("raster", "native"), None, False, "passed", 1),
        (("raster", "native"), 1, True, "needs_review", 0),
        (("blank", "raster"), 1, False, "failed", 0),
    ],
)
def test_native_pdf_classifies_visible_raster_and_preserves_sparse_text(
    tmp_path, pages, max_pages, scanned, status, text_pages
):
    fitz = pytest.importorskip("pymupdf")
    extractor = importlib.import_module("scripts.pdf_extract_v3")
    path = tmp_path / "extraction.pdf"
    raster = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 70), False)
    raster.clear_with(255)
    for y in range(5, 65, 7):
        for x in range(3, 34):
            raster.set_pixel(x, y, (20, 20, 20))
    with fitz.open() as document:
        for part in pages:
            page = document.new_page(width=400, height=600)
            if part in {"raster", "rotated_raster", "watermark_with_text"}:
                page.insert_image(page.rect, pixmap=raster, keep_proportion=False)
            if part == "icon":
                page.insert_image(fitz.Rect(10, 10, 40, 40), pixmap=raster)
            if part in {"native", "watermark_with_text"}:
                page.insert_text((60, 60), "Management updates capex.")
            if part == "rotated_raster":
                page.set_rotation(90)
        document.save(path)

    original = path.read_bytes()
    extracted = extractor.extract_pdf_text_v3(path, max_pages=max_pages)
    validation = extractor.validate_extraction(extracted, "annual_report")
    assert extracted["error"] is None
    assert extracted["total_pages"] == len(pages) and extracted["pages_read"] == text_pages
    assert extracted["is_scanned"] is scanned
    assert validation["status"] == status
    assert ("is_scanned" in validation["failed_checks"]) is scanned
    if text_pages:
        assert "Management updates capex." in extracted["text"]
        assert validation["failed_checks"] == []
    assert path.read_bytes() == original
