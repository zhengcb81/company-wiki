"""Lightweight, user-scoped background LLM model switchboard reader.

Reads an optional atomic JSON file (``%LOCALAPPDATA%/investment-dashboard/llm_model_switches.json``
on Windows, ``~/.local/share/investment-dashboard/llm_model_switches.json`` on POSIX, or the
path given by ``LLM_MODEL_SWITCHES_FILE``) so the user can temporarily pause background worker
access to any provider (e.g. ``glm`` or ``minimax`` when using that quota interactively for
coding) and re-enable it afterward.

Per R7 (representation/optional control files never hard-block healthy work), a missing,
unreadable, or malformed switch file is treated as "all providers enabled".
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any

__all__ = [
    "SWITCHES_ENV_VAR",
    "SWITCHES_SCHEMA_VERSION",
    "default_switches_path",
    "is_provider_disabled",
    "read_model_switches",
]

SWITCHES_SCHEMA_VERSION = "llm-model-switches/1"
SWITCHES_ENV_VAR = "LLM_MODEL_SWITCHES_FILE"

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[tuple[int, int] | None, dict[str, Any]]] = {}


def default_switches_path() -> Path:
    """Resolve the user-scoped switchboard file path without creating it."""
    env_override = os.environ.get(SWITCHES_ENV_VAR, "").strip()
    if env_override:
        return Path(env_override)
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "investment-dashboard" / "llm_model_switches.json"


def _parse_utc_iso(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _load_raw_document(path: Path) -> dict[str, Any]:
    key = str(path)
    try:
        st = os.stat(path)
        sig: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None

    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return cached[1]

    doc: dict[str, Any] = {}
    if sig is not None:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
        except (OSError, ValueError):
            doc = {}

    with _CACHE_LOCK:
        if len(_CACHE) >= 32:
            _CACHE.clear()
        _CACHE[key] = (sig, doc)
    return doc


def read_model_switches(
    *,
    switches_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Return normalized provider switch entries with expired auto-reenables resolved."""
    path = switches_path if switches_path is not None else default_switches_path()
    doc = _load_raw_document(path)
    raw_providers = doc.get("providers")
    if not isinstance(raw_providers, dict):
        return {}
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result: dict[str, dict[str, Any]] = {}
    for raw_name, raw_entry in raw_providers.items():
        if not isinstance(raw_name, str) or not raw_name.strip() or not isinstance(raw_entry, dict):
            continue
        provider = raw_name.strip().lower()
        disabled = bool(raw_entry.get("disabled"))
        auto_reenable_raw = raw_entry.get("auto_reenable_at")
        auto_dt = _parse_utc_iso(auto_reenable_raw)
        if disabled and auto_dt is not None and ref_now >= auto_dt:
            disabled = False
        raw_scopes = raw_entry.get("scopes")
        scopes: list[str] = []
        if isinstance(raw_scopes, list):
            for s in raw_scopes:
                if isinstance(s, str) and s.strip():
                    scopes.append(s.strip().lower())
        if not scopes:
            scopes = ["all"]
        reason = raw_entry.get("reason")
        updated_at = raw_entry.get("updated_at")
        result[provider] = {
            "disabled": disabled,
            "scopes": scopes,
            "reason": str(reason).strip() if isinstance(reason, str) and reason.strip() else None,
            "updated_at": str(updated_at).strip() if isinstance(updated_at, str) and updated_at.strip() else None,
            "auto_reenable_at": (
                auto_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if (disabled and auto_dt is not None) else None
            ),
        }
    return result


def is_provider_disabled(
    provider: str,
    *,
    worker: str = "company_wiki",
    switches_path: Path | None = None,
    now: datetime | None = None,
) -> bool:
    """Return True iff ``provider`` is currently disabled for ``worker``."""
    norm_provider = (provider or "").strip().lower()
    if not norm_provider:
        return False
    switches = read_model_switches(switches_path=switches_path, now=now)
    entry = switches.get(norm_provider)
    if not entry or not entry.get("disabled"):
        return False
    scopes = set(entry.get("scopes") or ("all",))
    norm_worker = (worker or "company_wiki").strip().lower()
    return "all" in scopes or norm_worker in scopes
