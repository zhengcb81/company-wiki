"""Document diagnostic metadata rows used by the prompt-injection record.

The optional review receipt is stored in ``documents.metadata_json`` and
written with a compare-and-swap on the previously observed value so a
concurrent writer cannot silently lose either update.  Only the SQL lives
here; the receipt schema and the scanner cross-check stay with the caller.
"""

from __future__ import annotations

from typing import Any


__all__ = [
    "read_document_metadata_json",
    "read_document_metadata_json_row",
    "swap_document_metadata_json",
]


def read_document_metadata_json_row(connection: Any, document_id: str) -> Any | None:
    """Return the raw ``metadata_json`` row for one document, or ``None``."""
    return connection.execute(
        "SELECT metadata_json FROM documents WHERE document_id=?",
        (document_id,),
    ).fetchone()


def read_document_metadata_json(store: Any, document_id: str) -> Any | None:
    """Return the raw ``metadata_json`` row through a read-only query port."""
    return store.fetchone(
        "SELECT metadata_json FROM documents WHERE document_id=?",
        (document_id,),
    )


def swap_document_metadata_json(
    connection: Any,
    document_id: str,
    *,
    new_raw: str,
    old_raw: str | None,
) -> int:
    """Replace ``metadata_json`` only when it still holds ``old_raw``.

    ``old_raw`` of ``None`` matches the SQL NULL that a document without any
    diagnostic metadata has; the returned row count is the caller's proof
    that this writer won the compare-and-swap.
    """
    if old_raw is None:
        cursor = connection.execute(
            "UPDATE documents SET metadata_json=? WHERE document_id=? "
            "AND metadata_json IS NULL",
            (new_raw, document_id),
        )
    else:
        cursor = connection.execute(
            "UPDATE documents SET metadata_json=? WHERE document_id=? "
            "AND metadata_json=?",
            (new_raw, document_id, old_raw),
        )
    return cursor.rowcount
