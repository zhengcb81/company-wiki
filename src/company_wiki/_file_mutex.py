"""A byte-range OS mutex shared by catalog and finite runtime owners."""

from contextlib import contextmanager
import math
import os
from pathlib import Path
import sys
import time
from typing import Iterator


class FileMutexLockedError(RuntimeError):
    """Another process holds this mutex; process death releases it automatically."""


def win32_filesystem_path(path: Path) -> Path:
    """Return a path usable by Win32 file APIs beyond legacy MAX_PATH."""
    if sys.platform != "win32":
        return path
    absolute = os.path.abspath(os.fspath(path))
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    utf16_units = len(absolute.encode("utf-16-le", errors="surrogatepass")) // 2
    if utf16_units < 248:
        return path
    if absolute.startswith("\\\\"):
        absolute = "\\\\?\\UNC\\" + absolute[2:]
    else:
        absolute = "\\\\?\\" + absolute
    return Path(absolute)


@contextmanager
def os_file_mutex(path: Path, *, timeout_seconds: float = 10.0, create: bool = True) -> Iterator[None]:
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("mutex timeout must be finite and positive")
    flags = os.O_RDWR | (os.O_CREAT if create else 0)
    descriptor = os.open(win32_filesystem_path(path), flags, 0o600)
    acquired = False
    try:
        if create and os.fstat(descriptor).st_size < 1:
            os.write(descriptor, b"\0")
            os.fsync(descriptor)
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise FileMutexLockedError("runtime mutex is held") from exc
                time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        yield
    finally:
        if acquired:
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(descriptor)


__all__ = ["FileMutexLockedError", "os_file_mutex", "win32_filesystem_path"]
