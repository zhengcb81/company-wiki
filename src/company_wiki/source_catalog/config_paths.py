"""Shared path and token semantics for CWP owner configuration."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys


_TOKEN = re.compile(r"\$\{([A-Z_]+)\}")


class ConfigPathTokenError(ValueError):
    """An explicitly requested configuration token cannot be resolved."""


def _resolve_user_home() -> Path:
    if os.name == "nt":
        for key in ("USERPROFILE", "HOME"):
            val = os.environ.get(key)
            if val is not None and val.strip():
                return Path(val)
        drive = os.environ.get("HOMEDRIVE", "").strip()
        homepath = os.environ.get("HOMEPATH", "").strip()
        if drive and homepath:
            return Path(drive + homepath)
        if any(
            key in os.environ and not os.environ[key].strip()
            for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH")
        ):
            raise ConfigPathTokenError("user profile directory is unavailable")
    elif "HOME" in os.environ and not os.environ["HOME"].strip():
        raise ConfigPathTokenError("user profile directory is unavailable")
    try:
        home = Path.home()
    except RuntimeError as exc:
        raise ConfigPathTokenError("user profile directory is unavailable") from exc
    if not os.fspath(home).strip() or not home.is_absolute():
        raise ConfigPathTokenError("user profile directory is unavailable")
    return home


def expand_tokens(text: str, *, project_root: Path, allow_python_executable: bool = False) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name == "PROJECT_ROOT":
            return str(project_root)
        if name == "USER_PROFILE":
            profile = os.environ.get("USERPROFILE")
            if profile is not None and profile.strip():
                return profile
            return str(_resolve_user_home())
        if name == "PYTHON_EXECUTABLE" and allow_python_executable:
            return str(Path(sys.executable).resolve())
        raise ConfigPathTokenError(f"unsupported path token: {name}")

    expanded = _TOKEN.sub(replace, text.strip())
    if _TOKEN.search(expanded):
        raise ConfigPathTokenError("unresolved path token")
    return expanded


def project_path(text: str, *, project_root: Path) -> Path:
    raw = text.strip()
    if raw == "~":
        path = _resolve_user_home()
    elif raw.startswith(("~/", "~\\")):
        path = _resolve_user_home() / raw[2:]
    elif raw.startswith("~"):
        try:
            path = Path(raw).expanduser()
        except RuntimeError as exc:
            raise ConfigPathTokenError("user profile directory is unavailable") from exc
        if not os.fspath(path).strip() or not path.is_absolute():
            raise ConfigPathTokenError("user profile directory is unavailable")
    else:
        path = Path(raw)
    return (path if path.is_absolute() else project_root / path).resolve(strict=False)
