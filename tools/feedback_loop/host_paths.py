"""Filesystem addressing for the local feedback host."""

import os
from pathlib import Path
from urllib.parse import quote


def host_path(path: Path) -> Path:
    """Use the native Windows file namespace, including for children of a short directory."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(absolute)
    return Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)


def sqlite_read_uri(path: Path) -> str:
    """Encode the native absolute name before adding the read-only URI option."""
    native_path = host_path(path.resolve())
    return "file:" + quote(str(native_path), safe=":/") + "?mode=ro"
