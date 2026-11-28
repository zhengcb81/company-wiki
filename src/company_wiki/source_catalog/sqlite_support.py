"""Compatibility import for the catalog storage connection policy."""

from company_wiki.catalog_storage import configure_tolerant_sqlite_text_decoding as configure_tolerant_sqlite_text_decoding

__all__ = ["configure_tolerant_sqlite_text_decoding"]
