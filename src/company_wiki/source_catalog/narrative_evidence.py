"""Thin compatibility facade delegating narrative parsing & selection to ``company_wiki.narrative``."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from company_wiki.document_model.narrative import (
    DocumentStructure,
    NarrativeEvidencePackage,
    NarrativeParseResult,
    NarrativeUnit,
)
from company_wiki.narrative import (
    NARRATIVE_SELECTOR_NAME,
    NARRATIVE_SELECTOR_VERSION,
    NarrativeSelectorVersionError,
    PDF_PARSER_NAME,
    PDF_PARSER_VERSION,
    classify_document_kind,
    parse_pdf_bytes,
    parse_pdf_verified,
    parse_transcript_text,
    resolve_narrative_selector_version,
    select_narrative_evidence,
    verify_pdf_evidence_spans_bytes,
    verify_pdf_evidence_spans_verified,
    verify_replayed_units as verify_replayed_pdf_spans,
    verify_transcript_evidence_spans,
)
from company_wiki.source_contract import EvidenceSpan

from .transcript_versions import (
    TRANSCRIPT_PARSER_VERSION,
    TranscriptParserContract,
    transcript_parser_contract,
)

NARRATIVE_PARSER_NAME = PDF_PARSER_NAME
NARRATIVE_PARSER_VERSION = PDF_PARSER_VERSION


def parse_pdf(
    path: Path,
    *,
    source_id: str,
    source_sha256: str,
    parser_version: str = NARRATIVE_PARSER_VERSION,
    language: str = "zh",
    **kwargs: Any,
) -> NarrativeParseResult:
    """Read a PDF file from disk and delegate to ``parse_pdf_bytes``."""
    data = Path(path).read_bytes()
    return parse_pdf_bytes(
        data,
        source_id=source_id,
        source_sha256=source_sha256,
        parser_version=parser_version,
        language=language,
        **kwargs,
    )


__all__ = [
    "DocumentStructure",
    "NARRATIVE_PARSER_NAME",
    "NARRATIVE_PARSER_VERSION",
    "NARRATIVE_SELECTOR_NAME",
    "NARRATIVE_SELECTOR_VERSION",
    "NarrativeEvidencePackage",
    "NarrativeParseResult",
    "NarrativeSelectorVersionError",
    "NarrativeUnit",
    "TRANSCRIPT_PARSER_VERSION",
    "TranscriptParserContract",
    "classify_document_kind",
    "parse_pdf",
    "parse_pdf_bytes",
    "parse_pdf_verified",
    "parse_transcript_text",
    "resolve_narrative_selector_version",
    "select_narrative_evidence",
    "transcript_parser_contract",
    "verify_pdf_evidence_spans_bytes",
    "verify_pdf_evidence_spans_verified",
    "verify_replayed_pdf_spans",
    "verify_transcript_evidence_spans",
]
