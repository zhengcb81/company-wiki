"""Compose the default parser for the existing processed-document API."""

from __future__ import annotations

from typing import Any

from company_wiki.document_model import ProcessedDocumentParserPort
from company_wiki.projection import (
    PROCESSED_DOCUMENT_SCHEMA_VERSION,
    read_processed_document as _project_processed_document,
)
from company_wiki.source_contract import SourceReadBudgetPort, SourceVersionPort

from .processed_document_parser import DefaultProcessedDocumentParser


def read_processed_document(
    reader: SourceVersionPort,
    request: Any,
    *,
    parser: ProcessedDocumentParserPort | None = None,
    budget: SourceReadBudgetPort | None = None,
) -> dict[str, Any]:
    return _project_processed_document(
        reader, request,
        parser=DefaultProcessedDocumentParser() if parser is None else parser,
        budget=budget,
    )


__all__ = ["PROCESSED_DOCUMENT_SCHEMA_VERSION", "read_processed_document"]
