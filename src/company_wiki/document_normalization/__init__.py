"""Deterministic HTML/PPTX normalization with versioned locator replay.

Public entry points (frozen by the R6-FORMAT construction card):

>>> from company_wiki.document_normalization import (
...     normalize_document, replay_unit, NormalizationLimits)
>>> limits = NormalizationLimits()
>>> doc = normalize_document(html_bytes, source_id=..., source_sha256=...,
...                          mime_type="text/html", limits=limits)
>>> text = replay_unit(html_bytes, source_sha256=...,
...                    unit=doc.units[0], limits=limits)

Default parsing and replay are pure. Explicit CPU local OCR enriches image
evidence in memory, with no network, downloads, database or durable full-text
or per-page image artifacts. Opaque image assets keep their byte identity.
"""

from __future__ import annotations

from .assets import OpaqueAsset
from .document import KNOWN_FORMATS, NormalizedDocument
from .errors import (
    NormalizationError,
    NormalizationLimitError,
    ReplayError,
    UnsupportedFormatError,
)
from .docx_parser import parse_docx as parse_docx
from .html_encoding import HTML_MIME_TYPES, decode_html_bytes, html_content_type, html_transport_charset
from .html_parser import parse_html as parse_html
from .limits import DEFAULT_LIMITS, MAX_ZIP_MEMBERS, NormalizationLimits
from .local_ocr import (
    LocalOCRAdapter,
    LocalOCRConfig,
    LocalOCRError,
    OCRLimits,
    OCRModelFile,
    OCRLine,
    ImageOCRResult,
)
from .pptx_parser import parse_pptx as parse_pptx
from .normalize import normalization_identity, normalize_document, normalize_verified_document
from .replay import replay_unit, replay_units, replay_evidence_spans, replay_verified_evidence_spans
from .units import (
    FORMAT_DOCX,
    DOCX_PARSER_VERSION,
    LEGACY_DOCX_PARSER_VERSION,
    FORMAT_HTML,
    FORMAT_PPTX,
    NORMALIZATION_SCHEMA,
    PARSER_NAME,
    PARSER_VERSION,
    PPTX_PARSER_VERSION,
    PPTX_OCR_PARSER_VERSION,
)
import company_wiki.document_normalization.table_shapes as table_shapes
import company_wiki.document_normalization.text_matching as text_matching

__all__ = [
    'DEFAULT_LIMITS',
    'FORMAT_DOCX',
    'DOCX_PARSER_VERSION',
    'LEGACY_DOCX_PARSER_VERSION',
    'FORMAT_HTML',
    'FORMAT_PPTX',
    'KNOWN_FORMATS',
    'MAX_ZIP_MEMBERS',
    'NORMALIZATION_SCHEMA',
    'NormalizationError',
    'NormalizationLimitError',
    'NormalizationLimits',
    'NormalizedDocument',
    'LocalOCRAdapter',
    'LocalOCRConfig',
    'LocalOCRError',
    'OCRLimits',
    'OCRModelFile',
    'OCRLine',
    'ImageOCRResult',
    'OpaqueAsset',
    'PARSER_NAME',
    'PARSER_VERSION',
    'ReplayError',
    'UnsupportedFormatError',
    'HTML_MIME_TYPES',
    'decode_html_bytes',
    'html_content_type',
    'html_transport_charset',
    'normalize_document',
    'normalize_verified_document',
    'replay_unit',
    'replay_units',
    'replay_evidence_spans',
    'replay_verified_evidence_spans',
    'normalization_identity',
    'PPTX_PARSER_VERSION',
    'PPTX_OCR_PARSER_VERSION',
    'table_shapes',
    'text_matching',
]
