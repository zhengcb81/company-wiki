"""One local replacement boundary for derived files and validated metadata.

Callers own immutable-content checks and concurrency scope. This primitive only
owns its exclusive same-directory staging file, closes it before replacement,
and cleans that file on failure; it never deletes another operation's staging.
The staging name is short, random and independent of the destination basename,
and Windows paths beyond the native limit are opened through
_atomic_path.openable, so neither the staging shape nor any extended-length
form is visible to callers.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
from typing import IO, Iterator, Literal

from company_wiki._atomic_path import openable, stage_dir


def _is_existing_directory(path: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _replace_closed_stage(source: Path | str, destination: Path | str) -> None:
    """Windows can reject simultaneous renames even when all files are closed.

    Retry only known Windows contention codes, on this same owned staging file.
    Four attempts and 35ms total backoff bound persistent access/sharing errors;
    ordinary permission failures (including POSIX EACCES or WinError 5 targeting
    an existing directory) propagate immediately without sleeping. This does not
    arbitrate immutable writes or change a caller's transaction/lock
    responsibility.
    """
    delays = (0.0, 0.005, 0.010, 0.020)
    src = openable(source)
    dst = openable(destination)
    for attempt, delay in enumerate(delays):
        if delay:
            time.sleep(delay)
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            if winerror not in {5, 32, 33} or attempt == len(delays) - 1:
                raise
            if winerror == 5 and _is_existing_directory(dst):
                raise


def atomic_replace(source: Path | str, target: Path | str) -> None:
    """Atomically replace target with a pre-staged, closed temporary file."""
    _replace_closed_stage(source, target)


@contextmanager
def atomic_output(
    path: Path, *, mode: Literal["w", "wb"] = "wb",
    encoding: str | None = None, newline: str | None = None, sync: bool = False,
) -> Iterator[IO]:
    """Write one complete replacement; the caller must create the parent.

    No new lock or default fsync: a higher-level immutable writer keeps its
    existing transaction/lock and requests sync where it already required it.
    """
    if mode not in {"w", "wb"}:
        raise ValueError("atomic output mode must be w or wb")
    stage: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode=mode, encoding=encoding, newline=newline,
            dir=stage_dir(path.parent), prefix=".atomic-", suffix=".tmp", delete=False,
        ) as stream:
            stage = stream.name
            yield stream
            stream.flush()
            if sync:
                os.fsync(stream.fileno())
        _replace_closed_stage(stage, path)
    finally:
        if stage is not None:
            # A stage that another handle keeps open must not replace the
            # fault that got us here: the inert leftover file stays visible,
            # the original failure stays raised, and the cleanup problem is
            # attached as a note. Only a genuinely unexpected cleanup failure
            # with nothing in flight propagates on its own.
            original = sys.exc_info()[1]
            try:
                os.unlink(openable(stage))
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                if original is None:
                    raise
                # Python 3.10 lacks BaseException.add_note. Diagnostics must
                # never replace the original error on a supported runtime.
                add_note = getattr(original, "add_note", None)
                if add_note is not None:
                    add_note(
                        f"atomic stage cleanup failed "
                        f"({type(cleanup_error).__name__}: {cleanup_error})")


__all__ = ["atomic_output", "atomic_replace"]
