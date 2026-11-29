"""Persisted inputs for deterministic extraction-quality reports."""

from __future__ import annotations

from typing import Any

from .reader import ReadOnlyCatalogSession

__all__ = [
    "current_normalized_artifacts", "has_narrative_artifacts", "quality_document_rows",
    "quality_evidence_rows", "quality_location_counts",
]


def quality_document_rows(
    session: ReadOnlyCatalogSession, *, source_id: str | None, document_id: str | None,
) -> list[dict[str, Any]]:
    select = """SELECT d.document_id,d.primary_source_id,d.source_status,
        s.content_sha256,s.byte_size,s.mime_type
        FROM documents d LEFT JOIN sources s ON s.source_id=d.primary_source_id"""
    if source_id is not None:
        return [dict(row) for row in session.fetchall(
            select + " WHERE d.primary_source_id=? ORDER BY d.document_id LIMIT 2",
            (source_id,),
        )]
    row = session.fetchone(select + " WHERE d.document_id=?", (document_id,))
    return [dict(row)] if row is not None else []


def quality_location_counts(
    session: ReadOnlyCatalogSession, *, document_id: str, source_id: str | None,
) -> tuple[tuple[str, int], ...]:
    scope = "document_id=?" if source_id is None else "document_id=? AND source_id=?"
    params = (document_id,) if source_id is None else (document_id, source_id)
    rows = session.fetchall(
        "SELECT location_status,COUNT(*) AS count FROM locations WHERE " + scope
        + " GROUP BY location_status ORDER BY location_status",
        params,
    )
    return tuple((str(row["location_status"]), int(row["count"])) for row in rows)


def current_normalized_artifacts(
    session: ReadOnlyCatalogSession, document_id: str, *, normalizer: str, version: str,
) -> list[dict[str, Any]]:
    return [dict(row) for row in session.fetchall(
        """SELECT source_id,status,metadata_json FROM artifacts
        WHERE document_id=? AND artifact_role='normalized'
        AND generator_name=? AND generator_version=? LIMIT 2""",
        (document_id, normalizer, version),
    )]


def has_narrative_artifacts(session: ReadOnlyCatalogSession) -> bool:
    return session.fetchone(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='narrative_artifact_versions'"
    ) is not None


def quality_evidence_rows(
    session: ReadOnlyCatalogSession, document_id: str,
) -> list[dict[str, Any]]:
    return [dict(row) for row in session.fetchall(
        """SELECT span_id,source_id,locator,raw_text,span_json,
        parser_name,parser_version,parse_status FROM evidence_spans
        WHERE document_id=? ORDER BY locator,span_id""",
        (document_id,),
    )]
