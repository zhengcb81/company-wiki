"""Native catalog reads and transitions for local narrative reading products."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import astuple, dataclass, replace
import sqlite3
from typing import Any
from uuid import uuid4

from company_wiki.narrative_artifact_contract import (
    NarrativeArtifactConflictError,
    NarrativeArtifactDraft,
    NarrativeArtifactNotVisibleError,
    NarrativeSourceNotCurrentError,
    artifact_metadata_binding,
)
from company_wiki.narrative_subject import NarrativeSubject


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


def _insert_local_read_result(connection: sqlite3.Connection, version: NarrativeReadResultVersion) -> None:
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


_CURRENT_SOURCE_SQL = """SELECT d.primary_source_id, d.source_status, s.content_sha256
    FROM documents AS d LEFT JOIN sources AS s ON s.source_id=d.primary_source_id
    WHERE d.document_id=?"""


def require_current_narrative_parents(
    *, document_id: str, source_id: str, source_sha256: str, subject: NarrativeSubject | None,
    fetchone: Callable[[str, tuple[str, ...]], sqlite3.Row | None],
) -> None:
    """Validate all declared parent relations without opening or parsing raw files."""
    refs: tuple[dict[str, Any], ...]
    if subject is None:
        refs = ({"document_id": document_id, "source_id": source_id,
                 "content_sha256": source_sha256},)
    else:
        refs = subject.parent_source_refs
        anchor = refs[0]
        if (document_id, source_id, source_sha256) != (
            anchor["document_id"], anchor["source_id"], anchor["content_sha256"],
        ):
            raise NarrativeArtifactConflictError("artifact anchor differs from its real first parent")
    seen = set()
    for ref in refs:
        identity = (ref["document_id"], ref["source_id"], ref["content_sha256"])
        if identity in seen:
            continue
        seen.add(identity)
        current = fetchone(_CURRENT_SOURCE_SQL, (ref["document_id"],))
        if (current is None or current["primary_source_id"] != ref["source_id"]
                or current["content_sha256"] != ref["content_sha256"]
                or current["source_status"] != "active"):
            raise NarrativeSourceNotCurrentError("artifact parent is no longer the active primary")


def find_local_read_result(
    fetchone: Callable[[str, tuple[str, ...]], sqlite3.Row | None],
    draft: NarrativeArtifactDraft, *, content_sha256: str,
) -> NarrativeReadResultVersion | None:
    """One exact binding predicate used by every prepare/reuse observation."""
    require_current_narrative_parents(
        document_id=draft.document_id, source_id=draft.source_id,
        source_sha256=draft.source_sha256, subject=None, fetchone=fetchone,
    )
    row = fetchone("SELECT * FROM narrative_read_results WHERE work_key=?", (draft.work_key,))
    if row is None:
        return None
    version = NarrativeReadResultVersion.from_row(row)
    if (
        version.document_id != draft.document_id
        or version.source_id != draft.source_id
        or version.source_sha256 != draft.source_sha256
        or version.content_sha256 != content_sha256
        or version.producer_name != draft.producer_name
        or version.producer_version != draft.producer_version
        or version.policy_sha256 != draft.policy_sha256
        or version.selection_status != draft.selection_status
        or version.quality_status != draft.quality_status
        or version.metadata_json != draft.metadata_json
        or version.status not in {"prepared", "visible"}
    ):
        raise NarrativeArtifactConflictError("read-result work key is already bound to different content")
    return version


def confirm_local_read_result(
    fetchone: Callable[[str, tuple[str, ...]], sqlite3.Row | None],
    draft: NarrativeArtifactDraft, *, verified: NarrativeReadResultVersion,
) -> NarrativeReadResultVersion:
    current = find_local_read_result(fetchone, draft, content_sha256=verified.content_sha256)
    if current == verified:
        return verified
    if current is not None and verified.status == "prepared" and current.status == "visible":
        if replace(current, status="prepared", activated_at=verified.activated_at) == verified:
            return current
    raise NarrativeArtifactConflictError("read result metadata changed while reading")


def register_local_read_result(
    connection: sqlite3.Connection, draft: NarrativeArtifactDraft, *,
    object_key: str, content_sha256: str, byte_size: int,
) -> tuple[NarrativeReadResultVersion, bool]:
    def fetchone(sql: str, params: tuple[str, ...]) -> sqlite3.Row | None:
        return connection.execute(sql, params).fetchone()

    existing = find_local_read_result(fetchone, draft, content_sha256=content_sha256)
    if existing is not None:
        return existing, False
    version = NarrativeReadResultVersion(
        artifact_version_id=f"read-{uuid4().hex}",
        work_key=draft.work_key,
        document_id=draft.document_id,
        source_id=draft.source_id,
        source_sha256=draft.source_sha256,
        object_key=object_key,
        content_sha256=content_sha256,
        byte_size=byte_size,
        producer_name=draft.producer_name,
        producer_version=draft.producer_version,
        policy_sha256=draft.policy_sha256,
        selection_status=draft.selection_status,
        quality_status=draft.quality_status,
        metadata_json=draft.metadata_json,
        status="prepared",
        created_at=draft.created_at,
        activated_at=None,
    )
    _insert_local_read_result(connection, version)
    return version, True


def activate_local_read_result(
    connection: sqlite3.Connection, work_key: str, *,
    verified_after_hash: str, activated_at: str,
) -> NarrativeReadResultVersion:
    def fetchone(sql: str, params: tuple[str, ...]) -> sqlite3.Row | None:
        return connection.execute(sql, params).fetchone()

    row = fetchone("SELECT * FROM narrative_read_results WHERE work_key=?", (work_key,))
    if row is None:
        raise NarrativeArtifactNotVisibleError("prepared read result not found")
    version = NarrativeReadResultVersion.from_row(row)
    if version.content_sha256 != verified_after_hash:
        raise NarrativeArtifactConflictError("verified hash differs from the prepared read result")
    subject, _ = artifact_metadata_binding(version.metadata_json)
    require_current_narrative_parents(
        document_id=version.document_id, source_id=version.source_id,
        source_sha256=version.source_sha256, subject=subject, fetchone=fetchone,
    )
    if version.status == "visible":
        return version
    if version.status != "prepared":
        raise NarrativeArtifactNotVisibleError(f"read result cannot activate from {version.status!r}")
    changed = connection.execute(
        """UPDATE narrative_read_results
           SET status='visible', activated_at=?
           WHERE work_key=? AND status='prepared' AND content_sha256=?""",
        (activated_at, work_key, verified_after_hash),
    )
    if changed.rowcount != 1:
        raise NarrativeArtifactConflictError("prepared read result changed during activation")
    return replace(version, status="visible", activated_at=activated_at)
