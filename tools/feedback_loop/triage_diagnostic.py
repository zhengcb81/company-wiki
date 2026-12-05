"""Project a bound native diagnostic into the small facts Codex triage can use."""

from __future__ import annotations

import builtins
from collections.abc import Iterable
from errno import errorcode
from hashlib import sha256
from http import client
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
from stat import S_ISREG
import subprocess
from typing import Any
from urllib import error as url_error

from company_wiki.diagnostic_redaction import redact_text

from .observations import decode_observation, unique_fields

_NATIVE_DETAILS = re.compile(r"feedback-[0-9a-f]{32}\.diagnostic\.json")
_CLASS_LABEL = re.compile(r"[A-Z][A-Za-z0-9_]{0,79}")
_SAFE_TAIL_FRAMES = 8
_VALID_RELATIONS = frozenset({"cause", "context"})
_EXCEPTION_TYPES = {
    name: value
    for module in (builtins, sqlite3, json, subprocess, client, url_error)
    for name, value in vars(module).items()
    if isinstance(value, type) and issubclass(value, BaseException) and value.__name__ == name
}
_PUBLISHED_CWP_ERRORS = {"CatalogConfigError", "CatalogReaderUnavailable", "SourceReadError"}


def _safe_module(module: object) -> str | None:
    if not isinstance(module, str) or not module:
        return None
    parts = module.split(".")
    if not all(part.isascii() and part.isidentifier() for part in parts):
        return None
    if redact_text(module) != module:
        return None
    return module


def _class_label(value: object, module: object, origin: str) -> str | None:
    del module, origin
    if not isinstance(value, str) or not value:
        return None
    if redact_text(value) != value:
        return None
    parts = value.split(".")
    if not all(part.isascii() and part.isidentifier() for part in parts):
        return None
    name = parts[-1]
    if redact_text(name) != name:
        return None
    if name in _EXCEPTION_TYPES or name in _PUBLISHED_CWP_ERRORS:
        return name
    if _CLASS_LABEL.fullmatch(name) and not name.isupper():
        return name
    return None


def _safe_tail_locations(value: object) -> list[list[Any]]:
    if not isinstance(value, list):
        return []
    frames: list[list[Any]] = []
    for frame in value[-_SAFE_TAIL_FRAMES:]:
        if not isinstance(frame, list) or len(frame) != 3:
            continue
        raw_file, raw_func, raw_line = frame
        if not isinstance(raw_file, str) or not isinstance(raw_func, str) or type(raw_line) is not int:
            continue
        if raw_line <= 0:
            continue
        basename = PurePosixPath(raw_file.replace("\\", "/")).name
        if not basename:
            continue
        safe_file = str(redact_text(basename))
        safe_func = str(redact_text(raw_func))
        frames.append([safe_file, safe_func, raw_line])
    return frames


def _read_candidate(path: Path) -> bytes | None:
    try:
        original = path.lstat()
    except FileNotFoundError:
        return None
    if not S_ISREG(original.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("native diagnostic must be a regular file directly in the inbox")
    with path.open("rb") as stream:
        if not os.path.samestat(original, os.fstat(stream.fileno())):
            raise ValueError("native diagnostic changed before reading")
        return stream.read()


def _project_exception(
    exception: dict[str, Any],
    origin: str,
    facts: list[dict[str, Any]],
    index_map: dict[int, int],
    *,
    source_index: int | None = None,
    relation_override: str | None = None,
    parent_override: int | None = None,
) -> None:
    name = _class_label(exception.get("type"), exception.get("module"), origin)
    if name is None:
        return
    exception_type = _EXCEPTION_TYPES.get(name)
    fact: dict[str, Any] = {"type": name}
    safe_mod = _safe_module(exception.get("module"))
    if safe_mod is not None:
        fact["module"] = safe_mod
    errno = exception.get("errno")
    if (type(errno) is int and errno in errorcode
            and (exception_type is None or issubclass(exception_type, OSError))):
        fact["errno"] = errno
    relation = relation_override if relation_override is not None else exception.get("relation")
    if isinstance(relation, str) and relation in _VALID_RELATIONS:
        fact["relation"] = relation
    raw_parent = parent_override if parent_override is not None else exception.get("parent_index")
    if type(raw_parent) is int and raw_parent >= 0:
        mapped_parent = raw_parent if parent_override is not None else index_map.get(raw_parent)
        if mapped_parent is not None:
            fact["parent_index"] = mapped_parent
    tail = _safe_tail_locations(exception.get("locations"))
    if tail:
        fact["locations"] = tail
    out_index = len(facts)
    if source_index is not None:
        index_map[source_index] = out_index
    facts.append(fact)
    for rel_key in ("cause", "context"):
        nested = exception.get(rel_key)
        if isinstance(nested, dict):
            _project_exception(
                nested,
                origin,
                facts,
                index_map,
                relation_override=rel_key,
                parent_override=out_index,
            )


def _exceptions(value: list, origin: str) -> list[dict]:
    facts: list[dict[str, Any]] = []
    index_map: dict[int, int] = {}
    for idx, exception in enumerate(value):
        if not isinstance(exception, dict):
            continue
        _project_exception(exception, origin, facts, index_map, source_index=idx)
    return facts


def native_diagnostic_facts(observation: dict, origin: str, roots: Iterable[Path]) -> dict:
    """Use only an unambiguous copy owned by the observation's publisher."""
    reference = observation.get("details_ref")
    unavailable = {"status": "unavailable"}
    if not isinstance(reference, str) or not _NATIVE_DETAILS.fullmatch(reference):
        return unavailable
    identity = {"owner": origin, **{key: observation.get(key) for key in ("run_id", "attempt_id", "step_id")}}
    if not all(isinstance(value, str) and value for value in identity.values()):
        return unavailable
    packet_name = reference.removesuffix(".diagnostic.json") + ".jsonl"
    seen = set()
    original = None
    try:
        for root in roots:
            try:
                directory = root.resolve(strict=True)
            except FileNotFoundError:
                continue
            if directory in seen:
                continue
            seen.add(directory)
            raw = _read_candidate(directory / reference)
            if raw is None:
                continue
            # A supervised stream lacks this one-to-one packet. Its diagnostic
            # remains at the owner, available through the existing local route.
            packet = _read_candidate(directory / packet_name)
            if packet is None or decode_observation(packet) != observation:
                return unavailable
            if original is not None and raw != original:
                return unavailable
            original = raw
        if original is None:
            return unavailable
        diagnostic = json.loads(original, object_pairs_hook=unique_fields)
    except (OSError, ValueError, RuntimeError):
        return unavailable
    if not isinstance(diagnostic, dict) or any(diagnostic.get(key) != value for key, value in identity.items()):
        return unavailable
    exceptions = diagnostic.get("exceptions")
    if not isinstance(exceptions, list):
        return unavailable
    return {"status": "available", "sha256": sha256(original).hexdigest(), "exceptions": _exceptions(exceptions, origin)}
