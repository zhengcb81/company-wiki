"""Prepared/visible narrative artifact rows and their source identity guard.

A prepared bundle is immutable: activation flips ``status`` from ``prepared``
to ``visible`` only when the content hash, the effect and the current source
all still agree.  This module owns those statements; the identity comparison
and the failure taxonomy stay with the caller.
"""

from __future__ import annotations

import sqlite3
from typing import Any


__all__ = [
    "activate_artifact_version",
    "select_artifact_version_by_effect",
    "select_artifact_version_by_work_or_effect",
    "select_source_identity_for_document",
]


def select_artifact_version_by_work_or_effect(
    connection: sqlite3.Connection, *, work_key: str, effect_id: str,
) -> Any | None:
    """Return the row bound to this work key or effect id."""
    return connection.execute(
        """SELECT * FROM narrative_artifact_versions
           WHERE work_key=? OR effect_id=?""",
        (work_key, effect_id),
    ).fetchone()


def select_source_identity_for_document(
    connection: sqlite3.Connection, document_id: str,
) -> Any | None:
    """Return the document's primary source id, status and content hash."""
    return connection.execute(
        """SELECT d.primary_source_id, d.source_status, s.content_sha256
           FROM documents AS d
           LEFT JOIN sources AS s ON s.source_id=d.primary_source_id
           WHERE d.document_id=?""",
        (document_id,),
    ).fetchone()


def select_artifact_version_by_effect(
    connection: sqlite3.Connection, effect_id: str,
) -> Any | None:
    """Return the prepared or visible row for one effect."""
    return connection.execute(
        "SELECT * FROM narrative_artifact_versions WHERE effect_id=?",
        (effect_id,),
    ).fetchone()


def activate_artifact_version(
    connection: sqlite3.Connection,
    effect_id: str,
    *,
    activated_at: str,
    content_sha256: str,
) -> int:
    """Flip one prepared row to ``visible``; the row count proves the winner."""
    cursor = connection.execute(
        """UPDATE narrative_artifact_versions
           SET status='visible', activated_at=?
           WHERE effect_id=? AND status='prepared' AND content_sha256=?""",
        (activated_at, effect_id, content_sha256),
    )
    return cursor.rowcount
