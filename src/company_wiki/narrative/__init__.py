"""Slim structural narrative parsing and evidence selection package.

Replaces 52K LOC of overfit regexes and micro-geometry heuristics with:
- Multi-market CN/HK/US document-type routing (``profiles``)
- Font-size-aware logical section tree and multi-column reading order (``layout``)
- Table header / unit / footnote binding and financial-note T4 preservation (``tables``)
- Transcript & IR Q&A turn pairing (``transcript``)
- Native PyMuPDF span-rich PDF parsing & exact locator replay (``pdf_parser``)
- Budgeted evidence selection with RF-compatible ``citation_views`` (``selector``)
"""

from .layout import (
    SectionAssignment,
    build_section_tree,
    classify_section_role,
    detect_heading_level,
    filter_running_furniture,
    is_toc_line,
    order_page_blocks,
)
from .pdf_parser import (
    PDF_PARSER_NAME,
    PDF_PARSER_VERSION,
    parse_pdf_bytes,
    parse_pdf_rich_pages,
    parse_pdf_verified,
    verify_pdf_evidence_spans_bytes,
    verify_pdf_evidence_spans_verified,
    verify_replayed_units,
)
from .profiles import (
    DocumentProfile,
    classify_document_kind,
    is_procedural_document,
    resolve_document_profile,
)
from .selector import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MAX_SPANS,
    NARRATIVE_SELECTOR_NAME,
    NARRATIVE_SELECTOR_VERSION,
    NarrativeSelectorVersionError,
    SUPPORTED_SELECTOR_VERSIONS,
    resolve_narrative_selector_version,
    select_narrative_evidence,
)
from .tables import (
    TableContext,
    bind_table_contexts,
    is_operating_note_table,
    is_pure_financial_statement_table,
    parse_unit_scale,
)
from .transcript import (
    TRANSCRIPT_PARSER_NAME,
    TRANSCRIPT_PARSER_VERSION,
    parse_transcript_text,
    verify_transcript_evidence_spans,
)

__all__ = [
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_SPANS",
    "DocumentProfile",
    "NARRATIVE_SELECTOR_NAME",
    "NARRATIVE_SELECTOR_VERSION",
    "NarrativeSelectorVersionError",
    "PDF_PARSER_NAME",
    "PDF_PARSER_VERSION",
    "SUPPORTED_SELECTOR_VERSIONS",
    "SectionAssignment",
    "TRANSCRIPT_PARSER_NAME",
    "TRANSCRIPT_PARSER_VERSION",
    "TableContext",
    "bind_table_contexts",
    "build_section_tree",
    "classify_document_kind",
    "classify_section_role",
    "detect_heading_level",
    "filter_running_furniture",
    "is_operating_note_table",
    "is_procedural_document",
    "is_pure_financial_statement_table",
    "is_toc_line",
    "order_page_blocks",
    "parse_pdf_bytes",
    "parse_pdf_rich_pages",
    "parse_pdf_verified",
    "parse_transcript_text",
    "parse_unit_scale",
    "resolve_document_profile",
    "resolve_narrative_selector_version",
    "select_narrative_evidence",
    "verify_pdf_evidence_spans_bytes",
    "verify_pdf_evidence_spans_verified",
    "verify_replayed_units",
    "verify_transcript_evidence_spans",
]
