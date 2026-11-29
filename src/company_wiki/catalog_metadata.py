"""Tolerant decoding of persisted catalog metadata, independent of SQLite."""

from __future__ import annotations

import json
from typing import Any


def metadata_state(raw: Any) -> tuple[dict[str, Any], str | None]:
    """The reporting half of the single chain: the column as ``(object, state)``.

    ``metadata_object`` is the plain half; this adds WHY the content is not a usable object,
    so the callers that report state (``service.metadata_problem``, the resolver's conflict
    reasons) can share the ONE parse implementation instead of keeping their own guards
    (B10-3).  ``state`` is ``None`` when the content parsed into a JSON object, otherwise:

    * ``"unreadable"`` - not valid JSON, not decodable, too deeply nested, or not a string;
    * ``"not_object"`` - valid JSON that is not an object (an array, a number, a string).

    FALSY contract (measured, and stated here because the first version left it implicit):
    ``None``, ``""``, ``0``, ``[]`` and ``False`` all take the ``raw or "{}"`` path, so they
    come back as ``({}, None)`` - "no metadata", NOT "unreadable metadata".  A caller that
    must distinguish "absent" from "broken" has to test the raw value itself, which is what
    ``normalizer._frontmatter`` does for its quality flag (B-VR-B10R2-03).
    """
    try:
        value = json.loads(raw or "{}")
    except (json.JSONDecodeError, TypeError, RecursionError, UnicodeDecodeError):
        return {}, "unreadable"
    if isinstance(value, dict):
        return value, None
    return {}, "not_object"


def metadata_object(raw: Any) -> dict[str, Any]:
    """The shared ``documents.metadata_json`` column as an object, never raising.

    One implementation for every reader of that column (B-VR05M2-02/-03, work package
    b05-read-side-malformed-columns): a JSON array used to raise AttributeError, deep
    nesting RecursionError, an unreadable value JSONDecodeError, and each caller carried
    its own partial guard.  Malformed content means "no readable metadata" - the caller
    that also REPORTS state (``metadata_status``/``metadata_problem``) is the one that
    says so.  A function rather than inline branches because the FC-1204 complexity
    ratchet is frozen per file and inline copies pushed two modules over it (26 > 25 and
    22 > 21), which is the sanctioned "new judgement, new function" split.

    B10: this is the plain half of the single chain - the reporting half is
    ``metadata_state`` (same parse, one implementation).
    """
    return metadata_state(raw)[0]


__all__ = ["metadata_object", "metadata_state"]
