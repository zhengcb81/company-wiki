"""Relocate over-deep pytest basetemp on Windows to avoid WinError 206."""

from __future__ import annotations

import gc
import getpass
import os
import shutil
import stat
import tempfile
import uuid
from pathlib import Path

from tools.pytest_scratch import PARENT_BASETEMP_ENV, short_scratch_root

BASETEMP_MAX_CHARS = 60
FALLBACK_DIR_PREFIX = ".cwpt-"
DISABLE_ENV = "CW_SHORT_BASETEMP_DISABLE"


def _resolve_basetemp(cwd: str | Path, requested: str | Path | None) -> Path:
    if requested is None:
        return Path(tempfile.gettempdir()) / f"pytest-of-{getpass.getuser()}" / "pytest-999999999999"
    path = Path(requested)
    return path if path.is_absolute() else Path(cwd) / path


def _extended_length_path(path: Path) -> str:
    text = os.path.abspath(str(path))
    if os.name == "nt" and not text.startswith("\\\\?\\"):
        return "\\\\?\\" + text
    return text


def _remove_readonly(function, path, exc_info) -> None:
    error = exc_info[1]
    if not isinstance(error, PermissionError):
        raise error
    metadata = os.lstat(path)
    reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if stat.S_ISLNK(metadata.st_mode) or (
        getattr(metadata, "st_file_attributes", 0) & reparse_point
    ):
        raise PermissionError(f"refusing to change permissions on link/reparse point: {path}")
    mode = stat.S_IREAD | stat.S_IWRITE | (stat.S_IEXEC if os.path.isdir(path) else 0)
    os.chmod(path, mode)
    function(path)


def pytest_configure(config) -> None:
    if os.environ.get(DISABLE_ENV):
        return
    requested = getattr(config.option, "basetemp", None)
    effective = _resolve_basetemp(os.getcwd(), requested)
    if requested is not None and str(effective) == os.environ.get(PARENT_BASETEMP_ENV):
        return
    if len(str(effective)) <= BASETEMP_MAX_CHARS:
        return
    base = short_scratch_root(Path(__file__).resolve().parent)
    fallback = base / f"{FALLBACK_DIR_PREFIX}{uuid.uuid4().hex[:12]}"
    fallback.mkdir()
    config.option.basetemp = str(fallback)
    config._cw_basetemp_fallback = fallback


def pytest_unconfigure(config) -> None:
    fallback = getattr(config, "_cw_basetemp_fallback", None)
    if fallback is None:
        return
    gc.collect()
    shutil.rmtree(_extended_length_path(Path(fallback)), onerror=_remove_readonly)
