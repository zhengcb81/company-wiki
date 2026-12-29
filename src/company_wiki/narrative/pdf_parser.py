"""Font-size-aware native PDF parser and exact byte-level locator replayer."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import hashlib
import unicodedata

from company_wiki.document_model.narrative import DocumentStructure, NarrativeUnit
from company_wiki.parser_adapters.native_pdf import (
    NativePdfError,
    PdfRichPage,
    extract_native_pdf_rich_pages,
)
from company_wiki.source_contract import EvidenceCoordinates, EvidenceSpan
from company_wiki.source_contract.source_version import VerifiedContent

from .layout import filter_running_furniture, is_toc_line, order_page_blocks

__all__ = [
    "PDF_PARSER_NAME",
    "PDF_PARSER_VERSION",
    "parse_pdf_bytes",
    "parse_pdf_rich_pages",
    "parse_pdf_verified",
    "verify_pdf_evidence_spans_bytes",
    "verify_pdf_evidence_spans_verified",
    "verify_replayed_units",
]

PDF_PARSER_NAME = "selective_narrative_parser"
PDF_PARSER_VERSION = "0.4.0"


def _unit_id(source_id: str, locator: str, raw_text: str) -> str:
    digest = hashlib.sha256(f"{source_id}|{locator}|{raw_text}".encode("utf-8")).hexdigest()
    return f"urn:company-wiki:narrative-unit:sha256:{digest}"


def _clean_block_text(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [line.strip() for line in nfc.split("\n") if line.strip()]
    return "\n".join(lines).strip()


def _looks_tabular(text: str) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False
    numeric_lines = sum(
        1 for ln in lines if sum(ch.isdigit() for ch in ln) >= 4 and ("  " in ln or "\t" in ln or "%" in ln)
    )
    return numeric_lines >= 2


def parse_pdf_rich_pages(
    pages: Sequence[PdfRichPage],
    *,
    source_id: str,
    source_sha256: str,
    language: str = "zh",
    parser_version: str = PDF_PARSER_VERSION,
) -> DocumentStructure:
    """Convert rich PyMuPDF pages into ordered, furniture-filtered NarrativeUnits."""
    furniture = filter_running_furniture(pages)
    units: list[NarrativeUnit] = []
    opaque_pages: list[int] = []
    total_lines = 0

    for page in pages:
        drop = furniture.get(page.page_number, set())
        kept_blocks = [blk for idx, blk in enumerate(page.blocks) if idx not in drop]
        ordered = order_page_blocks(kept_blocks, page_width=page.width, page_height=page.height)
        page_emitted = 0
        for para_idx, blk in enumerate(ordered):
            cleaned = _clean_block_text(blk.text)
            if not cleaned or is_toc_line(cleaned):
                continue
            page_emitted += 1
            total_lines += cleaned.count("\n") + 1
            coords = EvidenceCoordinates(
                page_number=page.page_number,
                paragraph_index=para_idx,
                char_start=0,
                char_end=len(cleaned),
            )
            uid = _unit_id(source_id, coords.locator(), cleaned)
            unit_kind = "pdf_table_block" if _looks_tabular(cleaned) else "pdf_paragraph"
            units.append(
                NarrativeUnit(
                    unit_id=uid,
                    source_id=source_id,
                    parser_name=PDF_PARSER_NAME,
                    parser_version=parser_version,
                    coordinates=coords,
                    raw_text=cleaned,
                    unit_kind=unit_kind,
                    source_role="company_filing",
                    language=language,
                    metadata={
                        "bbox": list(blk.bbox),
                        "page_width": page.width,
                        "page_height": page.height,
                        "max_font_size": blk.max_font_size,
                        "median_font_size": blk.median_font_size,
                        "body_font_size": page.body_font_size,
                        "is_bold": blk.is_bold,
                    },
                )
            )
        if page_emitted == 0 and not page.blocks:
            opaque_pages.append(page.page_number)

    return DocumentStructure(
        source_id=source_id,
        source_sha256=source_sha256,
        language=language,
        units=tuple(units),
        page_count=len(pages),
        pages_read=len(pages),
        opaque_pages=tuple(opaque_pages),
        line_count=total_lines,
        mime_type="application/pdf",
        layout_coverage={
            "complete": not opaque_pages,
            "geometry_available": True,
            "deferred_page_count": 0,
            "deferred_unit_count": 0,
            "deferred_limited": False,
        },
    )


def parse_pdf_bytes(
    data: bytes,
    *,
    source_id: str,
    source_sha256: str,
    language: str = "zh",
    max_pages: int = 5_000,
    checkpoint: Callable[[], None] | None = None,
    parser_version: str = PDF_PARSER_VERSION,
    **kwargs: object,
) -> DocumentStructure:
    """Parse PDF bytes via PyMuPDF ``get_text('dict')`` with real font/bbox hierarchy."""
    del kwargs
    if not isinstance(data, bytes):
        raise TypeError("PDF data must be bytes")
    if hashlib.sha256(data).hexdigest() != source_sha256:
        raise ValueError("PDF changed before narrative parsing")
    try:
        pages = extract_native_pdf_rich_pages(data, max_pages=max_pages, checkpoint=checkpoint)
    except NativePdfError as exc:
        return DocumentStructure(
            source_id=source_id,
            source_sha256=source_sha256,
            language=language,
            units=(),
            page_count=0,
            pages_read=0,
            errors=(f"pdf_parse_error:{exc.reason}",),
            mime_type="application/pdf",
        )
    return parse_pdf_rich_pages(
        pages,
        source_id=source_id,
        source_sha256=source_sha256,
        language=language,
        parser_version=parser_version,
    )


def parse_pdf_verified(
    content: VerifiedContent,
    *,
    source_id: str | None = None,
    source_sha256: str | None = None,
    language: str = "zh",
    checkpoint: Callable[[], None] | None = None,
    parser_version: str = PDF_PARSER_VERSION,
    **kwargs: object,
) -> DocumentStructure:
    """Consume an already-verified PDF buffer without re-hashing."""
    del kwargs
    if not isinstance(content, VerifiedContent) or not isinstance(content.data, bytes):
        raise ValueError("verified PDF source identity differs from its buffer")
    if (source_id is not None and content.source_id != source_id) or (
        source_sha256 is not None and content.content_sha256 != source_sha256
    ):
        raise ValueError("verified PDF source identity differs from its buffer")
    verified = VerifiedContent.verified_observation(content)
    try:
        pages = extract_native_pdf_rich_pages(verified.data, checkpoint=checkpoint)
    except NativePdfError as exc:
        return DocumentStructure(
            source_id=verified.source_id,
            source_sha256=verified.content_sha256,
            language=language,
            units=(),
            page_count=0,
            pages_read=0,
            errors=(f"pdf_parse_error:{exc.reason}",),
            mime_type="application/pdf",
        )
    return parse_pdf_rich_pages(
        pages,
        source_id=verified.source_id,
        source_sha256=verified.content_sha256,
        language=language,
        parser_version=parser_version,
    )


def verify_replayed_units(
    evidence_spans: Sequence[EvidenceSpan],
    units: Sequence[NarrativeUnit],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Verify selected EvidenceSpans match parsed NarrativeUnits exactly."""
    by_locator = {
        (unit.source_id, unit.coordinates.locator()): unit.raw_text for unit in units
    }
    verified: list[str] = []
    failed: list[str] = []
    for span in evidence_spans:
        actual = by_locator.get((span.source_id, span.locator))
        if actual is not None and actual == span.raw_text:
            verified.append(span.span_id)
        else:
            failed.append(span.span_id)
    return tuple(verified), tuple(failed)


def verify_pdf_evidence_spans_bytes(
    data: bytes,
    *,
    source_id: str,
    source_sha256: str,
    evidence_spans: Sequence[EvidenceSpan],
    language: str = "zh",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Replay PDF bytes and verify every EvidenceSpan matches exact locator and text."""
    parsed = parse_pdf_bytes(
        data,
        source_id=source_id,
        source_sha256=source_sha256,
        language=language,
    )
    if parsed.errors:
        return (), tuple(span.span_id for span in evidence_spans)
    return verify_replayed_units(evidence_spans, parsed.units)


def verify_pdf_evidence_spans_verified(
    content: VerifiedContent,
    *,
    evidence_spans: Sequence[EvidenceSpan],
    language: str = "zh",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parsed = parse_pdf_verified(content, language=language)
    if parsed.errors:
        return (), tuple(span.span_id for span in evidence_spans)
    return verify_replayed_units(evidence_spans, parsed.units)
