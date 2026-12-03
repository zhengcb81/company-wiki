"""Shared document normalization and parser selection for ingestion and replay."""

from __future__ import annotations

from company_wiki.source_contract.source_version import VerifiedContent

from ._source_input import _NormalizationSource
from .document import NormalizedDocument
from .docx_parser import SUPPORTED_MIME_TYPES as _DOCX_MIME_TYPES
from .docx_parser import _parse_docx
from .errors import UnsupportedFormatError
from .html_encoding import html_transport_charset
from .html_parser import SUPPORTED_MIME_TYPES as _HTML_MIME_TYPES
from .html_parser import _parse_html
from .limits import DEFAULT_LIMITS, NormalizationLimits
from .local_ocr import LocalOCRError
from .ocr_composition import adapter_identity, enrich_pptx
from .pptx_parser import SUPPORTED_MIME_TYPES as _PPTX_MIME_TYPES
from .pptx_parser import _parse_pptx
from .units import (
    DOCX_PARSER_VERSION,
    FORMAT_DOCX,
    PARSER_NAME,
    PARSER_VERSION,
    PPTX_OCR_PARSER_VERSION,
    PPTX_PARSER_VERSION,
    require_parser_version,
)


def normalize_document(
    original: bytes,
    *,
    source_id: str,
    source_sha256: str,
    mime_type: str,
    limits: NormalizationLimits | None = None,
    parser_version: str | None = None,
    ocr=None,
    ocr_limits=None,
) -> NormalizedDocument:
    """Verify raw source bytes and normalize exactly that source version."""
    limits = DEFAULT_LIMITS if limits is None else limits
    source = _NormalizationSource.from_bytes(
        original, source_id=source_id, source_sha256=source_sha256, limits=limits,
    )
    return _normalize_source(
        source, mime_type=mime_type, limits=limits, parser_version=parser_version,
        ocr=ocr, ocr_limits=ocr_limits,
    )


def normalize_verified_document(
    content: VerifiedContent,
    *,
    mime_type: str,
    limits: NormalizationLimits | None = None,
    parser_version: str | None = None,
    ocr=None,
    ocr_limits=None,
) -> NormalizedDocument:
    """Normalize an immutable source-owner observation within the parser's limits."""
    limits = DEFAULT_LIMITS if limits is None else limits
    source = _NormalizationSource.from_verified(content, limits=limits)
    return _normalize_source(
        source, mime_type=mime_type, limits=limits, parser_version=parser_version,
        ocr=ocr, ocr_limits=ocr_limits,
    )


def _normalize_source(
    source: _NormalizationSource,
    *,
    mime_type: str,
    limits: NormalizationLimits,
    parser_version: str | None,
    ocr=None,
    ocr_limits=None,
) -> NormalizedDocument:
    if not isinstance(mime_type, str) or not mime_type.strip():
        raise UnsupportedFormatError("mime_type must be non-empty text")
    mime_main = mime_type.split(";")[0].strip().lower()
    if mime_main in _DOCX_MIME_TYPES:
        version = DOCX_PARSER_VERSION if parser_version is None else parser_version
        require_parser_version(FORMAT_DOCX, version)
        return _parse_docx(
            source, limits=limits, parser_version=version,
        )
    if mime_main in _HTML_MIME_TYPES:
        if parser_version not in {None, PARSER_VERSION}:
            raise ValueError("unsupported HTML parser_version")
        return _parse_html(source, limits=limits, content_type=mime_type)
    if mime_main in _PPTX_MIME_TYPES:
        version = (
            parser_version
            if parser_version is not None
            else (PPTX_OCR_PARSER_VERSION if ocr is not None else PPTX_PARSER_VERSION)
        )
        if version == PPTX_OCR_PARSER_VERSION and ocr is None:
            raise LocalOCRError("OCR_ADAPTER_REQUIRED")
        if ocr is not None and version != PPTX_OCR_PARSER_VERSION:
            raise ValueError(f"OCR requires PPTX parser_version {PPTX_OCR_PARSER_VERSION}")
        document = _parse_pptx(
            source,
            mime_type=mime_type,
            limits=limits,
            parser_version=PPTX_PARSER_VERSION
            if version == PPTX_OCR_PARSER_VERSION
            else version,
        )
        if version == PPTX_OCR_PARSER_VERSION:
            return enrich_pptx(document, ocr=ocr, limits=limits, ocr_limits=ocr_limits)
        return document
    raise UnsupportedFormatError(
        f"unsupported mime_type {mime_type!r}; supported: "
        f"{sorted(_HTML_MIME_TYPES | _PPTX_MIME_TYPES | _DOCX_MIME_TYPES)}"
    )


def normalization_identity(mime_type: str, *, ocr=None) -> dict:
    """Pathless derivation identity for MAIN's batch/artifact generation manifest."""
    mime_main = mime_type.split(";")[0].strip().lower()
    if mime_main in _DOCX_MIME_TYPES:
        return {"parser_name": PARSER_NAME, "parser_version": DOCX_PARSER_VERSION, "format": FORMAT_DOCX}
    if mime_main in _HTML_MIME_TYPES:
        identity = {
            "parser_name": PARSER_NAME,
            "parser_version": PARSER_VERSION,
            "format": "html",
        }
        charset = html_transport_charset(mime_type)
        if charset is not None:
            identity["transport_charset"] = charset
        return identity
    if mime_main not in _PPTX_MIME_TYPES:
        raise UnsupportedFormatError("unsupported normalization MIME")
    identity = {
        "parser_name": PARSER_NAME,
        "parser_version": PPTX_OCR_PARSER_VERSION
        if ocr is not None
        else PPTX_PARSER_VERSION,
        "format": "pptx",
    }
    if ocr is not None:
        manifest, fingerprint = adapter_identity(ocr)
        identity.update(ocr_identity=manifest, ocr_fingerprint=fingerprint)
    return identity
