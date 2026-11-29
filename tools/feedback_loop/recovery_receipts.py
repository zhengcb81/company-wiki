"""Persist the recovery outcome for an unattended local feedback run."""

from contextlib import suppress
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

from .host_paths import host_path


def save_recovery(config: Path, result: dict) -> None:
    """Keep the last unattended outcome even when Windows provides no console."""
    path = host_path(config.resolve().with_name("last-native-recovery.json"))
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write((json.dumps({"finished_at": time.time(), **result}, ensure_ascii=True) + "\n").encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_recovery_error(config: Path, exc: Exception) -> None:
    with suppress(OSError):
        save_recovery(config, {"error_type": type(exc).__name__,
                                "errno": OSError.errno.__get__(exc) if isinstance(exc, OSError) else None})
