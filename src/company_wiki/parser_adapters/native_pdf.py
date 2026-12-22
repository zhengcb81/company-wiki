"""Byte-only native PDF operations, preserving real PyMuPDF span font size, bold flags, and bbox."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

__all__ = [
    "NativePdfError",
    "PdfRichPage",
    "PdfTextBlock",
    "PdfTextLine",
    "PdfTextSpan",
    "extract_native_pdf_rich_pages",
    "read_native_pdf_pages",
    "read_native_pdf_prefix",
    "silence_pymupdf_diagnostics",
    "validate_native_pdf",
]


@dataclass(frozen=True)
class PdfTextSpan:
    """One PyMuPDF span with real typographic metadata."""

    text: str
    font_size: float
    is_bold: bool
    font_name: str
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class PdfTextLine:
    """One visual line assembled from PyMuPDF spans."""

    text: str
    bbox: tuple[float, float, float, float]
    max_font_size: float
    is_bold: bool
    spans: tuple[PdfTextSpan, ...]


@dataclass(frozen=True)
class PdfTextBlock:
    """One visual text block with real font size, bold flag, and bounding box."""

    bbox: tuple[float, float, float, float]
    lines: tuple[PdfTextLine, ...]
    text: str
    max_font_size: float
    median_font_size: float
    is_bold: bool


@dataclass(frozen=True)
class PdfRichPage:
    """One PDF page retaining real layout geometry and font hierarchy."""

    page_number: int
    width: float
    height: float
    blocks: tuple[PdfTextBlock, ...]
    body_font_size: float


def silence_pymupdf_diagnostics(module: Any) -> None:
    """Disable MuPDF's C-level stdout errors/warnings and stdout layout tips before reading PDFs."""
    no_recommend = getattr(module, "no_recommend_layout", None)
    if callable(no_recommend):
        no_recommend()
    tools = getattr(module, "TOOLS", None)
    if tools is None:
        return
    display_errors = getattr(tools, "mupdf_display_errors", None)
    if callable(display_errors):
        display_errors(False)
    display_warnings = getattr(tools, "mupdf_display_warnings", None)
    if callable(display_warnings):
        display_warnings(False)


class NativePdfError(ValueError):
    """The native PDF backend could not read the supplied document."""

    def __init__(
        self,
        message: str,
        *,
        reason: Literal["unreadable", "page_limit", "encrypted", "text_limit"] = "unreadable",
    ) -> None:
        super().__init__(message)
        self.reason = reason


@contextmanager
def _open_pdf(data: bytes) -> Iterator[Any]:
    import pymupdf

    silence_pymupdf_diagnostics(pymupdf)
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise NativePdfError("invalid PDF") from exc
    with document:
        if document.page_count < 1:
            raise NativePdfError("PDF has no pages")
        yield document


def validate_native_pdf(data: bytes) -> None:
    """Check that the byte buffer opens as a PDF with at least one page."""
    with _open_pdf(data):
        pass


def read_native_pdf_pages(
    data: bytes, *, max_pages: int, max_text_characters: int
) -> tuple[str, ...]:
    """Read the complete physical page sequence, or fail without a partial result."""
    pages: list[str] = []
    text_characters = 0
    try:
        with _open_pdf(data) as document:
            if document.is_encrypted:
                raise NativePdfError("PDF is encrypted", reason="encrypted")
            if document.page_count > max_pages:
                raise NativePdfError("PDF page limit exceeded", reason="page_limit")
            for page in document:
                text = page.get_text("text")
                text_characters += len(text)
                if text_characters > max_text_characters:
                    raise NativePdfError("PDF text limit exceeded", reason="text_limit")
                pages.append(text)
    except (ImportError, NativePdfError):
        raise
    except Exception as exc:
        raise NativePdfError("unreadable PDF") from exc
    return tuple(pages)


def read_native_pdf_prefix(
    data: bytes, *, max_pages: int, max_chars_per_page: int, checkpoint: Callable[[], None]
) -> tuple[str, ...]:
    """Return the requested prefix in physical page order, including empty pages."""
    checkpoint()
    pages: list[str] = []
    with _open_pdf(data) as document:
        for number in range(min(max_pages, document.page_count)):
            checkpoint()
            try:
                pages.append(document[number].get_text("text")[:max_chars_per_page])
            except (RuntimeError, ValueError) as exc:
                raise NativePdfError("unreadable PDF page") from exc
    return tuple(pages)


def _span_is_bold(flags: int, font_name: str) -> bool:
    if flags & 16:  # PyMuPDF bold flag bit
        return True
    lowered = font_name.casefold()
    return any(token in lowered for token in ("bold", "heavy", "black", "semibold", "demi", "hei", "cu"))


def _weighted_median_font(size_counts: dict[float, int], default: float = 10.5) -> float:
    if not size_counts:
        return default
    total = sum(size_counts.values())
    half = total / 2.0
    acc = 0
    for size, count in sorted(size_counts.items()):
        acc += count
        if acc >= half:
            return size
    return default


def _parse_bbox(raw: Any) -> tuple[float, float, float, float]:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        return (round(float(raw[0]), 2), round(float(raw[1]), 2), round(float(raw[2]), 2), round(float(raw[3]), 2))
    return (0.0, 0.0, 0.0, 0.0)


def extract_native_pdf_rich_pages(
    data: bytes,
    *,
    max_pages: int = 5000,
    max_text_characters: int = 50_000_000,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[PdfRichPage, ...]:
    """Extract PDF pages via ``page.get_text('dict')``, preserving span font size, bold flags, and bbox."""
    check = checkpoint or (lambda: None)
    raw_pages: list[tuple[int, float, float, list[PdfTextBlock]]] = []
    doc_font_counts: dict[float, int] = {}
    total_chars = 0

    try:
        with _open_pdf(data) as document:
            if document.is_encrypted:
                raise NativePdfError("PDF is encrypted", reason="encrypted")
            if document.page_count > max_pages:
                raise NativePdfError("PDF page limit exceeded", reason="page_limit")
            for idx, page in enumerate(document, start=1):
                check()
                rect = page.rect
                width = round(float(getattr(rect, "width", 595.0) or 595.0), 2)
                height = round(float(getattr(rect, "height", 842.0) or 842.0), 2)
                snapshot = page.get_text("dict", sort=False)
                blocks_out: list[PdfTextBlock] = []
                for blk in snapshot.get("blocks", ()):
                    if not isinstance(blk, dict) or blk.get("type", 0) != 0:
                        continue
                    lines_out: list[PdfTextLine] = []
                    block_font_counts: dict[float, int] = {}
                    bold_chars = 0
                    block_chars = 0
                    for raw_line in blk.get("lines", ()):
                        if not isinstance(raw_line, dict):
                            continue
                        spans_out: list[PdfTextSpan] = []
                        line_parts: list[str] = []
                        line_max_size = 0.0
                        line_bold_chars = 0
                        line_chars = 0
                        for raw_span in raw_line.get("spans", ()):
                            if not isinstance(raw_span, dict):
                                continue
                            text = str(raw_span.get("text") or "")
                            if not text:
                                continue
                            size = round(float(raw_span.get("size") or 10.5), 1)
                            flags = int(raw_span.get("flags") or 0)
                            font_name = str(raw_span.get("font") or "")
                            bold = _span_is_bold(flags, font_name)
                            spans_out.append(
                                PdfTextSpan(
                                    text=text,
                                    font_size=size,
                                    is_bold=bold,
                                    font_name=font_name,
                                    bbox=_parse_bbox(raw_span.get("bbox")),
                                )
                            )
                            line_parts.append(text)
                            n_chars = len(text.strip())
                            if n_chars:
                                line_max_size = max(line_max_size, size)
                                line_chars += n_chars
                                if bold:
                                    line_bold_chars += n_chars
                                block_font_counts[size] = block_font_counts.get(size, 0) + n_chars
                                doc_font_counts[size] = doc_font_counts.get(size, 0) + n_chars
                        line_text = "".join(line_parts).strip()
                        if not line_text:
                            continue
                        block_chars += line_chars
                        bold_chars += line_bold_chars
                        lines_out.append(
                            PdfTextLine(
                                text=line_text,
                                bbox=_parse_bbox(raw_line.get("bbox")),
                                max_font_size=line_max_size or 10.5,
                                is_bold=(line_chars > 0 and line_bold_chars * 2 >= line_chars),
                                spans=tuple(spans_out),
                            )
                        )
                    if not lines_out:
                        continue
                    block_text = "\n".join(line.text for line in lines_out).strip()
                    total_chars += len(block_text)
                    if total_chars > max_text_characters:
                        raise NativePdfError("PDF text limit exceeded", reason="text_limit")
                    blocks_out.append(
                        PdfTextBlock(
                            bbox=_parse_bbox(blk.get("bbox")),
                            lines=tuple(lines_out),
                            text=block_text,
                            max_font_size=max(line.max_font_size for line in lines_out),
                            median_font_size=_weighted_median_font(block_font_counts),
                            is_bold=(block_chars > 0 and bold_chars * 2 >= block_chars),
                        )
                    )
                raw_pages.append((idx, width, height, blocks_out))
    except (ImportError, NativePdfError):
        raise
    except Exception as exc:
        raise NativePdfError("unreadable PDF") from exc

    doc_body_size = _weighted_median_font(doc_font_counts)
    return tuple(
        PdfRichPage(
            page_number=page_num,
            width=w,
            height=h,
            blocks=tuple(blocks),
            body_font_size=doc_body_size,
        )
        for page_num, w, h, blocks in raw_pages
    )
