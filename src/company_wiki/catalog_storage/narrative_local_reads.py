"""Native observations for persisted local narrative reading products."""

from __future__ import annotations

from dataclasses import astuple, dataclass
import sqlite3


@dataclass(frozen=True)
class NarrativeReadResultVersion:
    """One visible local reading product of one exact original.

    Read results live in their own additive table: they have no outbox effect
    and must never be mistaken for a narrative bundle of the same source.
    """

    artifact_version_id: str
    work_key: str
    document_id: str
    source_id: str
    source_sha256: str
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
    def from_row(cls, row: sqlite3.Row) -> "NarrativeReadResultVersion":
        return cls(**{key: row[key] for key in cls.__dataclass_fields__})

@dataclass(frozen=True)
class LocalNarrativeReadObservation:
    """The exact visible version and original-source facts from one query."""

    version: NarrativeReadResultVersion
    parent_current: bool


_LOCAL_READ_SQL = """SELECT r.*,
    CASE WHEN d.primary_source_id=r.source_id AND d.source_status='active'
              AND s.content_sha256=r.source_sha256 THEN 1 ELSE 0 END AS parent_current
    FROM narrative_read_results AS r
    LEFT JOIN documents AS d ON d.document_id=r.document_id
    LEFT JOIN sources AS s ON s.source_id=d.primary_source_id
    WHERE r.document_id=? AND r.source_id=? AND r.source_sha256=? AND r.status='visible'"""


def _local_observation(row: sqlite3.Row | None) -> LocalNarrativeReadObservation | None:
    if row is None:
        return None
    return LocalNarrativeReadObservation(NarrativeReadResultVersion.from_row(row), bool(row["parent_current"]))


def exact_local_read_observation(
    connection: sqlite3.Connection, *,
    artifact_version_id: str, document_id: str, source_id: str, source_sha256: str,
) -> LocalNarrativeReadObservation | None:
    return _local_observation(connection.execute(
        _LOCAL_READ_SQL + " AND r.artifact_version_id=?",
        (document_id, source_id, source_sha256, artifact_version_id),
    ).fetchone())


def latest_local_read_observation(
    connection: sqlite3.Connection, *, document_id: str, source_id: str, source_sha256: str,
) -> LocalNarrativeReadObservation | None:
    return _local_observation(connection.execute(
        _LOCAL_READ_SQL + " ORDER BY r.activated_at DESC, r.created_at DESC, r.artifact_version_id DESC LIMIT 1",
        (document_id, source_id, source_sha256),
    ).fetchone())


def insert_local_read_result(connection: sqlite3.Connection, version: NarrativeReadResultVersion) -> None:
    """Write one prepared reading product in the existing catalog transaction."""

    connection.execute(
        """INSERT INTO narrative_read_results (
            artifact_version_id, work_key, document_id, source_id,
            source_sha256, object_key, content_sha256, byte_size,
            producer_name, producer_version, policy_sha256,
            selection_status, quality_status, metadata_json, status,
            created_at, activated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        astuple(version),
    )
