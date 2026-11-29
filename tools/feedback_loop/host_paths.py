"""Filesystem addressing for the local feedback host."""

import os
from pathlib import Path


def host_path(path: Path) -> Path:
    """Use the native Windows file namespace, including for children of a short directory."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return Path(absolute)
    return Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)
