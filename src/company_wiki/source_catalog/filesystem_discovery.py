"""Shared filesystem traversal policy owned by the source-catalog boundary."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from .models import DOCUMENT_EXTENSIONS

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        "node_modules",
        ".venv",
        "venv",
    }
)


def walk_document_files(root: Path, *, allowed_root: Path | None = None) -> Iterable[Path]:
    """Enumerate each real directory once and keep all paths in the owner root."""
    boundary = Path(os.path.realpath(allowed_root or root))
    if not Path(os.path.realpath(root)).is_relative_to(boundary):
        return
    visited = set()
    for current, directories, files in os.walk(root):
        current_path = Path(current)
        real_directory = Path(os.path.realpath(current_path))
        if real_directory in visited or not real_directory.is_relative_to(boundary):
            directories.clear()
            continue
        visited.add(real_directory)
        retained = []
        for name in sorted(directories):
            if name in SKIP_DIRS:
                continue
            target = Path(os.path.realpath(current_path / name))
            if target not in visited and target.is_relative_to(boundary):
                retained.append(name)
        directories[:] = retained
        for name in files:
            path = current_path / name
            if (path.suffix.lower() in DOCUMENT_EXTENSIONS
                    and Path(os.path.realpath(path)).is_relative_to(boundary)):
                yield path


__all__ = ["SKIP_DIRS", "walk_document_files"]
