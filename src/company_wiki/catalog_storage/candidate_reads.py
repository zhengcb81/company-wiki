"""Native catalog candidate pages and queue rows, bounded before projection."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .identity_projection import identity_candidate_clause, register_identity_read_functions
from .reader import ReadOnlyCatalogSession


@dataclass(frozen=True, slots=True)
class CatalogCandidateRows:
    """Detached storage records for the domain to qualify and serialize."""

    documents: tuple[dict[str, Any], ...]
    entities: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    locations: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


class CatalogCandidateReads:
    """Read through one existing catalog session and keep SQL inside storage."""

    def __init__(self, session: ReadOnlyCatalogSession) -> None:
        register_identity_read_functions(session)
        self.__session = session

    def documents(
        self, *, identity_tokens: tuple[str, ...], as_of_date: str | None,
        document_kinds: tuple[str, ...], after_document_id: str | None,
        order: str, limit: int,
    ) -> CatalogCandidateRows:
        with self.__session.snapshot():
            conditions = ["d.source_status IN ('active', 'retired')"]
            parameters: list[Any] = []
            if as_of_date is not None:
                conditions.append("(d.published_date IS NULL OR d.published_date <= ?)")
                parameters.append(as_of_date)
            if document_kinds:
                marks = ",".join("?" for _ in document_kinds)
                conditions.append(f"d.document_kind IN ({marks})")
                parameters.extend(document_kinds)
            if after_document_id is not None:
                conditions.append("d.document_id > ?")
                parameters.append(after_document_id)

            order_by = (
                "d.document_id ASC"
                if order == "document_id"
                else "COALESCE(d.published_date, '') DESC, d.document_id ASC"
            )
            identity_clause, identity_params = identity_candidate_clause(self.__session, identity_tokens)
            rows = self.__session.fetchall(
                f"""SELECT d.document_id, d.primary_source_id AS document_source_id,
                           d.title, d.document_kind, d.published_date,
                           d.source_status, d.metadata_json,
                           s.content_sha256, s.byte_size, s.mime_type
                    FROM documents d
                    LEFT JOIN sources s ON s.source_id = d.primary_source_id
                    WHERE {' AND '.join(conditions)}
                      {identity_clause}
                    ORDER BY {order_by}
                    LIMIT ?""",
                (*parameters, *identity_params, limit),
            )
            entities: dict[str, list[dict[str, Any]]] = {}
            document_ids = [str(row["document_id"]) for row in rows]
            for start in range(0, len(document_ids), 500):
                batch = document_ids[start:start + 500]
                marks = ",".join("?" for _ in batch)
                for entity in self.__session.fetchall(
                    f"""SELECT de.document_id, e.entity_id, e.name, e.entity_kind
                        FROM document_entities de
                        JOIN entities e ON e.entity_id = de.entity_id
                        WHERE de.document_id IN ({marks})
                        ORDER BY de.document_id, e.entity_id""",
                    tuple(batch),
                ):
                    entities.setdefault(str(entity["document_id"]), []).append(dict(entity))
            return CatalogCandidateRows(tuple(dict(row) for row in rows), entities=entities)

    def filings(
        self, *, kind_values: tuple[str, ...], source_statuses: tuple[str, ...], entity: str | None,
        root_ids: tuple[str, ...] | None, fiscal_year: int | None, published_on_or_before: str | None,
        limit: int, offset: int, identity_tokens: tuple[str, ...] | None, after_document_id: str | None,
    ) -> CatalogCandidateRows:
        with self.__session.snapshot():
            kind_clause = (
                "d.document_kind = ?" if len(kind_values) == 1
                else "d.document_kind IN (" + ", ".join("?" for _ in kind_values) + ")"
            )
            placeholders = ", ".join("?" for _ in source_statuses)
            root_clause = ""
            root_params: tuple[str, ...] = ()
            if root_ids:
                root_placeholders = ", ".join("?" for _ in root_ids)
                root_clause = (
                    "AND d.document_id IN ("
                    f"SELECT document_id FROM locations WHERE root_id IN ({root_placeholders}) "
                    "AND role = 'original_primary' AND location_status = 'active')"
                )
                root_params = root_ids
            entity_clause = (
                "AND d.document_id IN (SELECT document_id FROM document_entities de "
                "JOIN entities e ON e.entity_id = de.entity_id WHERE e.name = ?)"
                if entity
                else ""
            )
            entity_params = (entity,) if entity else ()
            # fiscal_year lives inside metadata_json (no dedicated column); an
            # advisory json_extract filter narrows the slice so a 100-cap cannot
            # shadow an older-period request. The resolver's Python _fiscal_year
            # gate remains authoritative.
            #
            # json_valid() guard (B-VR05M-01, P0): without it, json_extract on a malformed
            # value raises `sqlite3.OperationalError: malformed JSON` IN SQL, before the
            # Python guard below can turn it into a state - measured for `{not json` AND for
            # the empty string.
            #
            # The row is EXCLUDED when filtered (B-VR05M2-05, correction): an earlier attempt
            # kept unreadable rows visible via `NOT json_valid(...) OR ...`, and a verifier
            # then measured that a corrupted row could occupy the `limit` and SHADOW a genuine
            # period match - losing a valid answer is worse than not listing a row whose
            # period cannot be established.  An unreadable row cannot be shown to match a
            # period, so it is not a match; the UNFILTERED read still reports it as
            # blocked/unreadable_metadata.
            fiscal_clause = (
                "AND (json_valid(d.metadata_json)"
                " AND (json_extract(d.metadata_json, '$.acquisition.fiscal_year') = ?"
                " OR json_extract(d.metadata_json, '$.dayu_meta.fiscal_year') = ?))"
                if fiscal_year is not None
                else ""
            )
            fiscal_params: tuple[int, ...] = (
                (fiscal_year, fiscal_year) if fiscal_year is not None else ()
            )
            published_clause = (
                "AND d.published_date <= ?" if published_on_or_before is not None else ""
            )
            published_params = (
                (published_on_or_before,) if published_on_or_before is not None else ()
            )
            identity_clause, identity_params = "", ()
            if identity_tokens is not None:
                identity_clause, identity_params = identity_candidate_clause(self.__session, identity_tokens)
            cursor_clause = "AND d.document_id > ?" if after_document_id is not None else ""
            cursor_params = (after_document_id,) if after_document_id is not None else ()
            order = "d.document_id" if identity_tokens is not None else "d.published_date DESC, d.title, d.document_id"
            entity_rows = self.__session.fetchall(
                f"""SELECT d.document_id, d.primary_source_id, d.title, d.source_type,
                           d.document_kind, d.published_date, d.source_status,
                           d.metadata_json, d.first_seen_at, d.last_seen_at,
                           s.content_sha256, s.byte_size
                    FROM documents d
                    LEFT JOIN sources s ON s.source_id = d.primary_source_id
                    WHERE {kind_clause}
                      AND d.source_status IN ({placeholders})
                      {entity_clause}
                      {root_clause}
                      {fiscal_clause}
                      {published_clause}
                      {identity_clause}
                      {cursor_clause}
                    ORDER BY {order}
                    LIMIT ? OFFSET ?
                    """,
                (
                    *kind_values,
                    *source_statuses,
                    *entity_params,
                    *root_params,
                    *fiscal_params,
                    *published_params,
                    *identity_params,
                    *cursor_params,
                    limit,
                    offset,
                ),
            )
            if not entity_rows:
                return CatalogCandidateRows(())
            ids = [row["document_id"] for row in entity_rows]
            id_placeholders = ", ".join("?" for _ in ids)
            # WU-3.2 reviewer: batch entities/locations in 2 queries instead of
            # N+1 per-document lookups (100-doc cap previously meant 200 queries).
            entities: dict[str, list[dict[str, Any]]] = {}
            for row in self.__session.fetchall(
                f"""SELECT de.document_id, e.entity_id, e.name, e.entity_kind,
                           de.confidence, de.method
                    FROM document_entities de
                    JOIN entities e ON e.entity_id = de.entity_id
                    WHERE de.document_id IN ({id_placeholders})
                    ORDER BY de.document_id, e.entity_id""",
                tuple(ids),
            ):
                entities.setdefault(row["document_id"], []).append(dict(row))
            locations: dict[str, list[dict[str, Any]]] = {}
            for row in self.__session.fetchall(
                f"""SELECT l.location_id, l.document_id, l.root_id, l.relative_path,
                           l.absolute_path, l.source_id, l.role, l.location_status,
                           l.observed_size, l.observed_mtime_ns, l.error,
                           l.manifest_json, l.metadata_json, r.priority AS root_priority
                    FROM locations l
                    JOIN roots r ON r.root_id = l.root_id
                    WHERE l.document_id IN ({id_placeholders})
                    ORDER BY l.document_id, r.priority, l.root_id, l.relative_path""",
                tuple(ids),
            ):
                locations.setdefault(row["document_id"], []).append(dict(row))
            return CatalogCandidateRows(tuple(dict(row) for row in entity_rows), entities, locations)

    def backlog(
        self, *, document_kinds: tuple[str, ...], entity: str | None,
        use_observed_date: bool, since_date: str | None, as_of_date: str | None,
        cursor: str | None, identity_tokens: tuple[str, ...] | None, limit: int,
    ) -> list[dict[str, Any]]:
        with self.__session.snapshot():
            where = ["d.source_status='active'", "d.primary_source_id IS NOT NULL"]
            parameters: list[object] = []
            kind_placeholders = ",".join("?" for _ in document_kinds)
            where.append(f"d.document_kind IN ({kind_placeholders})")
            parameters.extend(document_kinds)
            if entity is not None and not use_observed_date:
                where.append(
                    "EXISTS (SELECT 1 FROM document_entities de JOIN entities e "
                    "ON e.entity_id=de.entity_id WHERE de.document_id=d.document_id AND e.name=?)"
                )
                parameters.append(entity)
            # Local availability may queue an undated original for reading.
            dated_at = (
                "COALESCE(d.published_date, substr(d.first_seen_at, 1, 10))"
                if use_observed_date else "d.published_date"
            )
            if since_date is not None:
                where.append(f"{dated_at} >= ?")
                parameters.append(since_date)
            if as_of_date is not None:
                where.append(f"{dated_at} <= ?")
                parameters.append(as_of_date)
            if cursor is not None:
                where.append("d.document_id > ?")
                parameters.append(cursor)
            identity_filter = ""
            if identity_tokens is not None:
                identity_filter, identity_parameters = identity_candidate_clause(self.__session, identity_tokens)
                parameters.extend(identity_parameters)
            rows = self.__session.fetchall(
                f"""SELECT d.document_id, d.primary_source_id, d.document_kind,
                           d.published_date, d.title, s.content_sha256, s.byte_size, s.mime_type
                    FROM documents d JOIN sources s ON s.source_id=d.primary_source_id
                    WHERE {' AND '.join(where)} {identity_filter}
                    ORDER BY d.document_id LIMIT ?""",
                (*parameters, limit),
            )
            return [dict(row) for row in rows]

    def unsummarized_core_filings(
        self,
        *,
        document_kinds: tuple[str, ...],
        mime_types: tuple[str, ...],
        limit: int,
    ) -> list[dict[str, Any]]:
        """Read active core filings lacking a visible narrative bundle."""
        if not document_kinds or not all(
            isinstance(kind, str) and kind.strip() for kind in document_kinds
        ):
            raise ValueError("document_kinds must be a non-empty tuple of strings")
        if not mime_types or not all(
            isinstance(mime, str) and mime.strip() for mime in mime_types
        ):
            raise ValueError("mime_types must be a non-empty tuple of strings")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        with self.__session.snapshot():
            kind_marks = ",".join("?" for _ in document_kinds)
            mime_marks = ",".join("?" for _ in mime_types)
            rows = self.__session.fetchall(
                f"""SELECT d.document_id, d.primary_source_id, d.document_kind,
                           d.published_date, d.title, d.last_seen_at,
                           s.content_sha256, s.byte_size, s.mime_type
                    FROM documents d
                    JOIN sources s ON s.source_id = d.primary_source_id
                    WHERE d.source_status = 'active'
                      AND d.primary_source_id IS NOT NULL
                      AND d.document_kind IN ({kind_marks})
                      AND s.mime_type IN ({mime_marks})
                      AND EXISTS (
                          SELECT 1 FROM locations l
                          WHERE l.document_id = d.document_id
                            AND l.source_id = d.primary_source_id
                            AND +l.location_status = 'active'
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM narrative_artifact_versions v
                          WHERE v.document_id = d.document_id
                            AND v.source_id = d.primary_source_id
                            AND v.source_sha256 = s.content_sha256
                            AND v.artifact_role = 'narrative_bundle'
                            AND v.status = 'visible'
                      )
                    ORDER BY
                      CASE d.document_kind
                        WHEN 'annual_report' THEN 0
                        WHEN 'prospectus' THEN 1
                        WHEN 'semi_annual_report' THEN 2
                        WHEN 'quarterly_report' THEN 3
                        ELSE 9
                      END ASC,
                      COALESCE(d.published_date, substr(d.last_seen_at, 1, 10), '') DESC,
                      d.document_id ASC
                    LIMIT ?""",
                (*document_kinds, *mime_types, limit),
            )
            return [dict(row) for row in rows]

    def all_sources_have_visible_narrative_bundle(
        self,
        sources: Sequence[tuple[str, str, str]],
    ) -> bool:
        """Return True iff every ``(document_id, source_id, source_sha256)`` has a visible bundle."""
        if not sources:
            return False
        with self.__session.snapshot():
            for document_id, source_id, source_sha256 in sources:
                row = self.__session.fetchone(
                    """SELECT 1 FROM narrative_artifact_versions v
                       WHERE v.document_id = ?
                         AND v.source_id = ?
                         AND v.source_sha256 = ?
                         AND v.artifact_role = 'narrative_bundle'
                         AND v.status = 'visible'
                       LIMIT 1""",
                    (document_id, source_id, source_sha256),
                )
                if row is None:
                    return False
            return True
