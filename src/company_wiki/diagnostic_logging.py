"""Redacted local diagnostics with process-safe, durable rotation."""
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
import errno
import json
import logging
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

from .diagnostic_redaction import format_diagnostic_exception, redact_text
from .file_mutex import FileMutexLockedError, os_file_mutex, win32_filesystem_path

__all__ = [
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MUTEX_TIMEOUT_SECONDS",
    "RotatingJsonlWriter",
    "append_diagnostic",
    "append_diagnostic_routes",
    "diagnostic_log",
    "log_exception",
]

DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_MUTEX_TIMEOUT_SECONDS = 5.0
_MAX_WARNED_KEYS = 256

_WARN_LOCK = threading.Lock()
_MODULE_WARNED_KEYS: set[tuple[str, str]] = set()


def _is_transient_lock_error(exc: OSError) -> bool:
    """Distinguish transient file-sharing lock conflicts from permanent I/O errors."""
    if sys.platform == "win32":
        winerror = getattr(exc, "winerror", None)
        if winerror in (5, 32, 33):
            return True
    return exc.errno in (errno.EAGAIN, errno.EACCES, errno.EBUSY, errno.EWOULDBLOCK)


def _emit_stderr_warning(message: str) -> bool:
    if sys.stderr is None:
        return False
    try:
        print(message, file=sys.stderr)
        return True
    except (OSError, ValueError):
        return False


def _warn_once(
    warned: set[tuple[str, str]],
    lock: threading.Lock,
    key: tuple[str, str],
    message: str,
) -> bool:
    with lock:
        if key in warned:
            return False
        if len(warned) >= _MAX_WARNED_KEYS:
            warned.clear()
        warned.add(key)
    return _emit_stderr_warning(message)


def _rotate_files(path: Path, *, backup_count: int) -> OSError | None:
    """Shift active log to .1 (and older archives to .2..N) using os.replace."""
    if backup_count <= 0:
        return None
    first_backup = path.with_name(path.name + ".1")
    if backup_count == 1 or not first_backup.exists():
        try:
            os.replace(path, first_backup)
        except OSError as exc:
            return exc
        return None
    # Stage the active file first so a reader lock on the active file never
    # shifts or disturbs existing rotated archives.
    staging = path.with_name(path.name + ".rotating")
    try:
        os.replace(path, staging)
    except OSError as exc:
        return exc
    try:
        for idx in range(backup_count - 1, 0, -1):
            src = path.with_name(f"{path.name}.{idx}")
            dst = path.with_name(f"{path.name}.{idx + 1}")
            if src.exists():
                os.replace(src, dst)
        os.replace(staging, first_backup)
    except OSError as exc:
        try:
            if staging.exists() and not path.exists():
                os.replace(staging, path)
        except OSError:
            return exc
        return exc
    return None


def _append_bytes_durable(path: Path, payload: bytes) -> None:
    """Append payload on a fresh line without disturbing prior partial bytes, then fsync."""
    with path.open("a+b") as stream:
        needs_newline = False
        if stream.seek(0, os.SEEK_END) > 0:
            stream.seek(-1, os.SEEK_END)
            needs_newline = stream.read(1) != b"\n"
            stream.seek(0, os.SEEK_END)
        if needs_newline:
            stream.write(b"\n")
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def _write_payload_to_path(
    path: Path,
    payload: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = 1,
    mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
    on_permanent_rollover_error: Callable[[OSError], None] | None = None,
) -> tuple[bool, OSError | FileMutexLockedError | None]:
    fs_path = win32_filesystem_path(path)
    try:
        fs_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = fs_path.with_suffix(fs_path.suffix + ".lock")
        with os_file_mutex(lock_path, timeout_seconds=mutex_timeout_seconds):
            if max_bytes > 0 and fs_path.exists():
                try:
                    current_size = fs_path.stat().st_size
                except FileNotFoundError:
                    current_size = 0
                if current_size > 0 and current_size + len(payload) >= max_bytes:
                    rollover_exc = _rotate_files(fs_path, backup_count=backup_count)
                    if rollover_exc is not None and not _is_transient_lock_error(rollover_exc):
                        if on_permanent_rollover_error is not None:
                            on_permanent_rollover_error(rollover_exc)
            _append_bytes_durable(fs_path, payload)
    except (OSError, FileMutexLockedError) as exc:
        return False, exc
    return True, None


def _redact_json_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(k): _redact_json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_json_value(item) for item in value]
    return value


class RotatingJsonlWriter:
    """Process-safe, durable rotating JSONL writer with transient lock deferral."""

    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        backup_count: int = 10,
        mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
        on_loss: Callable[[], None] | None = None,
    ) -> None:
        self.path = win32_filesystem_path(Path(path))
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.mutex_timeout_seconds = max(float(mutex_timeout_seconds), 2.0)
        self._on_loss = on_loss
        self._lock = threading.Lock()
        self._warned: set[tuple[str, str]] = set()

    def _warn_error(self, stage: str, exc: BaseException) -> None:
        error_name = type(exc).__name__
        _warn_once(
            self._warned,
            self._lock,
            (stage, error_name),
            f"company-wiki local diagnostic could not be written ({stage}: {error_name})",
        )

    def write(self, record: Mapping[str, Any]) -> bool:
        sanitized = _redact_json_value(record)
        payload = (json.dumps(sanitized, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")
        ok, exc = _write_payload_to_path(
            self.path,
            payload,
            max_bytes=self.max_bytes,
            backup_count=self.backup_count,
            mutex_timeout_seconds=self.mutex_timeout_seconds,
            on_permanent_rollover_error=lambda err: self._warn_error("rollover", err),
        )
        if ok:
            return True
        if self._on_loss is not None:
            self._on_loss()
        elif exc is not None:
            self._warn_error("write", exc)
        return False

    def __call__(self, record: Mapping[str, Any]) -> bool:
        return self.write(record)


class _Formatter(logging.Formatter):
    @staticmethod
    def converter(seconds: float | None) -> time.struct_time:
        return time.gmtime(seconds)

    def format(self, record: logging.LogRecord) -> str:
        return str(redact_text(super().format(record)))


_DEFAULT_FORMATTER = _Formatter(
    "%(asctime)sZ %(levelname)s %(name)s %(message)s",
    "%Y-%m-%dT%H:%M:%S",
)


class _LockedLog(logging.Handler):
    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        backup_count: int = 1,
        mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
        on_loss: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.path = win32_filesystem_path(path)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.mutex_timeout_seconds = mutex_timeout_seconds
        self._on_loss = on_loss
        self.failed = False
        self._warn_lock = threading.Lock()
        self._warned: set[tuple[str, str]] = set()
        self.setFormatter(_DEFAULT_FORMATTER)

    def _warn_error(self, stage: str, exc: BaseException) -> None:
        error_name = type(exc).__name__
        _warn_once(
            self._warned,
            self._warn_lock,
            (stage, error_name),
            f"company-wiki local diagnostic could not be written ({stage}: {error_name})",
        )

    def emit(self, record: logging.LogRecord) -> None:
        payload = (self.format(record) + "\n").encode("utf-8", errors="replace")
        ok, exc = _write_payload_to_path(
            self.path,
            payload,
            max_bytes=self.max_bytes,
            backup_count=self.backup_count,
            mutex_timeout_seconds=self.mutex_timeout_seconds,
            on_permanent_rollover_error=lambda err: self._warn_error("rollover", err),
        )
        if not ok:
            self.failed = True
            if self._on_loss is not None:
                self._on_loss()
            else:
                self._warn_error("write", exc if exc is not None else OSError("diagnostic write failed"))


class _LogRoute(logging.Handler):
    def __init__(self, paths: Callable[[], tuple[Path, ...]], on_loss: Callable[[], None] | None) -> None:
        super().__init__()
        self._paths = paths
        self._on_loss = on_loss
        self._loss_recorded = False
        self._warn_lock = threading.Lock()
        self._warned: set[tuple[str, str]] = set()
        self.setFormatter(_DEFAULT_FORMATTER)

    def emit(self, record: logging.LogRecord) -> None:
        payload = (self.format(record) + "\n").encode("utf-8", errors="replace")
        last_exc: BaseException | None = None
        for path in self._paths():
            def _on_rollover_err(err: OSError, target: Path = path) -> None:
                _warn_once(
                    self._warned,
                    self._warn_lock,
                    (f"rollover:{target}", type(err).__name__),
                    f"company-wiki local diagnostic could not be rotated ({type(err).__name__})",
                )

            ok, exc = _write_payload_to_path(
                path,
                payload,
                on_permanent_rollover_error=_on_rollover_err,
            )
            if ok:
                return
            last_exc = exc
        if self._on_loss is not None:
            if not self._loss_recorded:
                self._loss_recorded = True
                self._on_loss()
        else:
            error_name = type(last_exc).__name__ if last_exc is not None else "OSError"
            _warn_once(
                self._warned,
                self._warn_lock,
                ("route", error_name),
                f"company-wiki local diagnostic could not be written ({error_name})",
            )


@contextmanager
def diagnostic_log(
    logger: logging.Logger,
    path: Path | Callable[[], tuple[Path, ...]],
    *,
    in_scope: Callable[[], bool] | None = None,
    on_loss: Callable[[], None] | None = None,
) -> Iterator[None]:
    """Route a scoped logger to the owner destinations without retaining open files."""
    handler: logging.Handler = (
        _LogRoute(path, on_loss) if callable(path) else _LockedLog(path, on_loss=on_loss)
    )
    if in_scope is not None:
        handler.addFilter(lambda _record: in_scope())
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        handler.close()


def log_exception(logger: logging.Logger, level: int, message: str, error: BaseException) -> None:
    """Deliver one safe original traceback through the logger's owned channel."""
    logger.log(level, "%s\n%s", redact_text(message), format_diagnostic_exception(error))


def _format_diagnostic_payload(text: str) -> bytes:
    record = logging.makeLogRecord({
        "name": "company_wiki.feedback_host",
        "levelno": logging.ERROR,
        "levelname": "ERROR",
        "msg": text,
    })
    return (_DEFAULT_FORMATTER.format(record) + "\n").encode("utf-8", errors="replace")


def append_diagnostic_routes(
    paths: Sequence[Path],
    text: str,
    *,
    on_loss: Callable[[], None] | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = 1,
    mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
) -> bool:
    """Attempt one redacted record across fallback destinations; warn only on total failure."""
    payload = _format_diagnostic_payload(text)
    last_exc: BaseException | None = None
    for path in paths:
        def _on_route_rollover_err(err: OSError, target: Path = path) -> None:
            _warn_once(
                _MODULE_WARNED_KEYS,
                _WARN_LOCK,
                (f"rollover:{target}", type(err).__name__),
                f"company-wiki local diagnostic could not be rotated ({type(err).__name__})",
            )

        exc: BaseException | None = None
        try:
            ok, exc = _write_payload_to_path(
                path,
                payload,
                max_bytes=max_bytes,
                backup_count=backup_count,
                mutex_timeout_seconds=mutex_timeout_seconds,
                on_permanent_rollover_error=_on_route_rollover_err,
            )
        except ValueError as val_exc:
            ok = False
            exc = val_exc
        if ok:
            return True
        last_exc = exc
    if on_loss is not None:
        on_loss()
    else:
        error_name = type(last_exc).__name__ if last_exc is not None else "OSError"
        key_scope = str(paths[0]) if paths else "<empty>"
        _warn_once(
            _MODULE_WARNED_KEYS,
            _WARN_LOCK,
            (key_scope, error_name),
            f"company-wiki local diagnostic could not be written ({error_name})",
        )
    return False


def append_diagnostic(
    path: Path,
    text: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backup_count: int = 1,
    mutex_timeout_seconds: float = DEFAULT_MUTEX_TIMEOUT_SECONDS,
) -> bool:
    """Attempt one redacted record without changing the calling logger."""
    return append_diagnostic_routes(
        (path,),
        text,
        max_bytes=max_bytes,
        backup_count=backup_count,
        mutex_timeout_seconds=mutex_timeout_seconds,
    )
