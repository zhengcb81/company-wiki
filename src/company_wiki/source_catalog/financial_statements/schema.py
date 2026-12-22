"""Compatibility re-export of financial statements DDL (owned by ``catalog_storage.schema_ddl``)."""

from __future__ import annotations

from company_wiki.catalog_storage import (
    FINANCIAL_STATEMENTS_DDL,
    FINANCIAL_STATEMENTS_SCHEMA_NOTE,
    FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL,
)

__all__ = [
    "FINANCIAL_STATEMENTS_DDL",
    "FINANCIAL_STATEMENTS_SCHEMA_NOTE",
    "FINANCIAL_STATEMENT_OBSERVATION_SOURCES_DDL",
]
