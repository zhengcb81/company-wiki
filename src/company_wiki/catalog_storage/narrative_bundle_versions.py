"""Own storage records for prepared narrative bundle versions."""

from __future__ import annotations

from dataclasses import astuple, dataclass
import sqlite3


@dataclass(frozen=True)
class NarrativeArtifactVersion:
    artifact_version_id: str
    work_key: str
    effect_id: str
    document_id: str
    source_id: str
    source_sha256: str
    artifact_role: str
    object_key: str
    content_sha256: str
    byte_size: int
    producer_name: str
    producer_version: str
    policy_sha256: str
    selection_status: str
    quality_status: str
    metadata_json: str
    status: str
    created_at: str
    activated_at: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "NarrativeArtifactVersion":
        return cls(**{key: row[key] for key in cls.__dataclass_fields__})


def prepared_bundle_versions(
    connection: sqlite3.Connection, *, limit: int,
    allowed_effect_ids: tuple[str, ...] | None,
) -> tuple[NarrativeArtifactVersion, ...]:
    """Read only committed prepared effects, preserving order and job scope."""
    if allowed_effect_ids == ():
        return ()
    scope_sql = ""
    parameters: tuple[object, ...] = ()
    if allowed_effect_ids is not None:
        scope_sql = "AND effect_id IN (" + ",".join("?" for _ in allowed_effect_ids) + ") "
        parameters = allowed_effect_ids
    rows = connection.execute(
        "SELECT * FROM narrative_artifact_versions WHERE status='prepared' "
        f"{scope_sql}"
        "ORDER BY created_at, artifact_version_id LIMIT ?",
        parameters + (limit,),
    ).fetchall()
    return tuple(NarrativeArtifactVersion.from_row(row) for row in rows)


def insert_prepared_bundle_version(
    connection: sqlite3.Connection, version: NarrativeArtifactVersion,
) -> None:
    """Store one prepared bundle in the writer's existing catalog transaction."""
    connection.execute(
        """INSERT INTO narrative_artifact_versions (
            artifact_version_id, work_key, effect_id, document_id,
            source_id, source_sha256, artifact_role, object_key,
            content_sha256, byte_size, producer_name, producer_version,
            policy_sha256, selection_status, quality_status, metadata_json,
            status, created_at, activated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        astuple(version),
    )
