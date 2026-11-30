"""Read-only projections over public source and document-owner values."""

from .processed_document import PROCESSED_DOCUMENT_SCHEMA_VERSION, read_processed_document

__all__ = ["PROCESSED_DOCUMENT_SCHEMA_VERSION", "read_processed_document"]
