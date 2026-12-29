"""Cross-process single-writer lock for source-catalog operations."""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Iterator, Any, cast
import uuid

from company_wiki.file_mutex import (
    FileMutexLockedError, os_file_mutex, win32_filesystem_path,
)
from .download_budget import AcquisitionBudget

DEFAULT_LOCK_WAIT_SECONDS = 15.0
_LOCK_BACKOFF_SCHEDULE = (0.05, 0.1, 0.25)


def local_lock_wait_seconds(
    budget: Any, *, default: float = DEFAULT_LOCK_WAIT_SECONDS,
) -> float:
    """Bound local-read lock wait by any LocalReadBudget deadline."""
    deadline = getattr(budget, "deadline", None)
    if isinstance(deadline, (int, float)) and not isinstance(deadline, bool):
        return max(0.0, min(default, float(deadline) - time.monotonic()))
    return default


class CatalogOperationLockedError(RuntimeError):
    """Raised when another live catalog writer owns the operation lock."""


@contextmanager
def acquisition_mutex(path: Path, *, timeout_seconds: float = 10.0) -> Iterator[None]:
    """Serialize lock-file create/takeover without introducing another PID lock."""

    try:
        with os_file_mutex(path.with_name(path.name + ".acquire"), timeout_seconds=timeout_seconds):
            yield
    except FileMutexLockedError as exc:
        raise CatalogOperationLockedError("timed out serializing catalog lock acquisition") from exc


def _process_identity(pid: int) -> dict[str, object]:
    if pid <= 0:
        return {
            "live": False,
            "creation_time": None,
            "executable": None,
            "verification": "not_live",
        }
    if os.name == "nt":
        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = cast(Any, ctypes).WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.GetProcessTimes.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        )
        kernel32.GetProcessTimes.restype = ctypes.c_int
        kernel32.QueryFullProcessImageNameW.argtypes = (
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        )
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            # ERROR_ACCESS_DENIED means the PID exists but belongs to another
            # integrity level. Treat it as live; never spawn a slow CIM probe.
            live = cast(Any, ctypes).get_last_error() == 5
            return {
                "live": live,
                "creation_time": None,
                "executable": None,
                "verification": "unavailable" if live else "not_live",
            }
        try:
            exit_code = ctypes.c_uint32()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return {
                    "live": True,
                    "creation_time": None,
                    "executable": None,
                    "verification": "unavailable",
                }
            if exit_code.value != still_active:
                return {
                    "live": False,
                    "creation_time": None,
                    "executable": None,
                    "verification": "not_live",
                }
            creation = wintypes.FILETIME()
            exit_time = wintypes.FILETIME()
            kernel_time = wintypes.FILETIME()
            user_time = wintypes.FILETIME()
            creation_time: float | None = None
            if kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_time),
                ctypes.byref(kernel_time),
                ctypes.byref(user_time),
            ):
                ticks = (int(creation.dwHighDateTime) << 32) | int(
                    creation.dwLowDateTime
                )
                creation_time = round(
                    (ticks - 116_444_736_000_000_000) / 10_000_000,
                    6,
                )
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            executable = None
            if kernel32.QueryFullProcessImageNameW(
                handle, 0, buffer, ctypes.byref(size)
            ):
                executable = os.path.normcase(os.path.abspath(buffer.value))
            return {
                "live": True,
                "creation_time": creation_time,
                "executable": executable,
                "verification": (
                    "verified" if creation_time is not None else "unavailable"
                ),
            }
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {
            "live": False,
            "creation_time": None,
            "executable": None,
            "verification": "not_live",
        }
    except PermissionError:
        return {
            "live": True,
            "creation_time": None,
            "executable": None,
            "verification": "unavailable",
        }
    creation_time = None
    executable = None
    try:
        stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        fields = stat_text[stat_text.rfind(")") + 2 :].split()
        start_ticks = int(fields[19])
        clock_ticks = int(os.sysconf("SC_CLK_TCK"))  # type: ignore[attr-defined]  # POSIX-only path
        boot_line = next(
            line
            for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines()
            if line.startswith("btime ")
        )
        creation_time = round(
            float(boot_line.split()[1]) + start_ticks / clock_ticks,
            6,
        )
        executable = os.path.normcase(os.path.abspath(os.readlink(f"/proc/{pid}/exe")))
    except (OSError, StopIteration, ValueError, IndexError):
        pass
    return {
        "live": True,
        "creation_time": creation_time,
        "executable": executable,
        "verification": "verified" if creation_time is not None else "unavailable",
    }


def _pid_is_live(pid: int) -> bool:
    return bool(_process_identity(pid)["live"])


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _owner_status(path: Path, payload: dict[str, object]) -> dict[str, object]:
    raw_pid = payload.get("pid", 0)
    try:
        pid = int(raw_pid) if isinstance(raw_pid, (int, str)) and not isinstance(raw_pid, bool) else 0
    except (TypeError, ValueError):
        pid = 0
    identity = _process_identity(pid)
    if not identity["live"]:
        state = "stale"
        verification = "not_live"
    elif "process_creation_time" in payload:
        recorded_creation = _as_float(payload["process_creation_time"])
        observed_creation = _as_float(identity.get("creation_time"))
        if recorded_creation is None:
            state = "live"
            verification = "invalid_recorded_identity"
        elif observed_creation is None:
            state = "live"
            verification = "unavailable"
        elif abs(recorded_creation - observed_creation) <= 0.001:
            state = "live"
            verification = "matched"
        else:
            state = "stale"
            verification = "mismatch"
    else:
        observed_creation = _as_float(identity.get("creation_time"))
        try:
            lock_created_at = path.stat().st_mtime
        except OSError:
            lock_created_at = None
        if observed_creation is None or lock_created_at is None:
            state = "live"
            verification = "legacy_unverified"
        elif observed_creation > float(lock_created_at) + 0.001:
            state = "stale"
            verification = "legacy_pid_reused"
        else:
            state = "live"
            verification = "legacy_consistent"
    return {
        "state": state,
        "pid": pid or None,
        "identity_verification": verification,
        "process_creation_time": payload.get("process_creation_time"),
        "observed_process_creation_time": identity.get("creation_time"),
    }


def _remove_if_unchanged(path: Path, expected_text: str) -> bool:
    try:
        if path.read_text(encoding="utf-8") != expected_text:
            return False
        path.unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _lock_path(catalog_dir: Path, scope_key: str | None = None) -> Path:
    if scope_key is None:
        return win32_filesystem_path(catalog_dir / "operation.lock")
    digest = hashlib.sha256(scope_key.encode("utf-8")).hexdigest()[:24]
    return win32_filesystem_path(catalog_dir / "locks" / f"scope-{digest}.lock")


def operation_lock_status(catalog_dir: Path, *, scope_key: str | None = None) -> dict[str, object]:
    """Describe the operation lock without changing or exposing its token."""

    path = _lock_path(catalog_dir, scope_key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {
            "state": "absent",
            "pid": None,
            "operation": None,
            "identity_verification": "absent",
            "process_creation_time": None,
            "observed_process_creation_time": None,
        }
    except (OSError, json.JSONDecodeError):
        return {
            "state": "invalid",
            "pid": None,
            "operation": None,
            "identity_verification": "invalid",
            "process_creation_time": None,
            "observed_process_creation_time": None,
        }
    operation = payload.get("operation")
    if not isinstance(operation, str) or not operation:
        operation = None
    return {**_owner_status(path, payload), "operation": operation}


class CatalogOperationLock(AbstractContextManager["CatalogOperationLock"]):
    def __init__(
        self,
        catalog_dir: Path,
        *,
        operation: str,
        budget: AcquisitionBudget | None = None,
        scope_key: str | None = None,
        wait_timeout_seconds: float | None = None,
    ):
        if budget is not None and not isinstance(budget, AcquisitionBudget):
            raise TypeError("budget must be AcquisitionBudget")
        if wait_timeout_seconds is not None:
            if (
                isinstance(wait_timeout_seconds, bool)
                or not isinstance(wait_timeout_seconds, (int, float))
                or not math.isfinite(wait_timeout_seconds)
                or wait_timeout_seconds < 0
            ):
                raise ValueError(
                    "wait_timeout_seconds must be a finite non-negative number"
                )
            wait_timeout_seconds = float(wait_timeout_seconds)
        self.catalog_dir = catalog_dir
        self.scope_key = scope_key.strip() if isinstance(scope_key, str) and scope_key.strip() else None
        self.path = _lock_path(catalog_dir, self.scope_key)
        self.global_path = _lock_path(catalog_dir, None)
        self.operation = operation
        self.budget = budget
        self.wait_timeout_seconds = wait_timeout_seconds
        self.token = uuid.uuid4().hex
        self._owned = False
        self._last_conflict_owner: dict[str, object] | None = None

    def _is_self_contention(self) -> bool:
        owner = self._last_conflict_owner
        if owner is None or owner.get("pid") != os.getpid():
            return False
        owner_thread = owner.get("thread_id")
        if isinstance(owner_thread, int) and not isinstance(owner_thread, bool):
            return owner_thread == threading.get_ident()
        return threading.active_count() <= 1

    def __enter__(self) -> "CatalogOperationLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        identity = _process_identity(os.getpid())
        payload = {
            "pid": os.getpid(),
            "thread_id": threading.get_ident(),
            "operation": self.operation,
            "token": self.token,
        }
        if self.scope_key is not None:
            payload["scope_key"] = self.scope_key
        if identity.get("creation_time") is not None:
            payload["process_creation_time"] = identity["creation_time"]
        if identity.get("executable"):
            payload["executable"] = identity["executable"]
        wait_deadline = (
            time.monotonic() + self.wait_timeout_seconds
            if self.wait_timeout_seconds is not None and self.wait_timeout_seconds > 0
            else None
        )
        retry_index = 0
        while True:
            if self.budget is not None:
                self.budget.ensure_open()
            try:
                return self._acquire_once(payload, wait_deadline=wait_deadline)
            except CatalogOperationLockedError:
                if self._is_self_contention():
                    raise
                if self.budget is None and wait_deadline is None:
                    raise
                if self.budget is not None:
                    self.budget.ensure_open()
                remaining_candidates: list[float] = []
                if self.budget is not None:
                    remaining_candidates.append(self.budget.remaining_seconds)
                if wait_deadline is not None:
                    remaining_candidates.append(max(0.0, wait_deadline - time.monotonic()))
                remaining = min(remaining_candidates)
                if remaining <= 0:
                    if self.budget is not None and self.budget.remaining_seconds <= 0:
                        self.budget.ensure_open()
                    raise
                delay = _LOCK_BACKOFF_SCHEDULE[
                    min(retry_index, len(_LOCK_BACKOFF_SCHEDULE) - 1)
                ]
                retry_index += 1
                time.sleep(min(delay, remaining))

    def _check_global_lock_clear(self) -> None:
        if self.scope_key is None or not self.global_path.exists():
            return
        try:
            existing = json.loads(self.global_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            existing = {}
        owner = _owner_status(self.global_path, existing)
        if owner["state"] == "live":
            self._last_conflict_owner = {
                **owner,
                "thread_id": existing.get("thread_id") if isinstance(existing, dict) else None,
            }
            raise CatalogOperationLockedError(
                f"catalog operation already running: pid={owner['pid']}"
            )

    def _acquire_once(self, payload, *, wait_deadline: float | None = None):
        self._last_conflict_owner = None
        self._check_global_lock_clear()
        timeout_candidates = [10.0]
        if self.budget is not None:
            timeout_candidates.append(self.budget.remaining_seconds)
        if wait_deadline is not None:
            timeout_candidates.append(wait_deadline - time.monotonic())
        timeout = max(0.001, min(timeout_candidates))
        with acquisition_mutex(self.path, timeout_seconds=timeout):
            for attempt in range(3):
                try:
                    descriptor = os.open(
                        self.path,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    )
                except FileExistsError as original_error:
                    try:
                        existing_text = self.path.read_text(encoding="utf-8")
                        existing = json.loads(existing_text)
                    except (OSError, ValueError, TypeError, json.JSONDecodeError):
                        try:
                            existing_text = self.path.read_text(encoding="utf-8")
                        except OSError:
                            existing_text = ""
                        existing = {}
                    owner = _owner_status(self.path, existing)
                    if owner["state"] == "live":
                        self._last_conflict_owner = {
                            **owner,
                            "thread_id": existing.get("thread_id") if isinstance(existing, dict) else None,
                        }
                        raise CatalogOperationLockedError(
                            f"catalog operation already running: pid={owner['pid']}"
                        ) from original_error
                    if attempt < 2 and _remove_if_unchanged(
                        self.path, existing_text
                    ):
                        continue
                    raise CatalogOperationLockedError(
                        "unable to replace stale catalog lock"
                    ) from original_error
                else:
                    with os.fdopen(
                        descriptor, "w", encoding="utf-8", newline="\n"
                    ) as stream:
                        json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
                        stream.write("\n")
                    self._owned = True
                    return self
        raise CatalogOperationLockedError("unable to acquire catalog lock")

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if not self._owned:
            return None
        with acquisition_mutex(self.path):
            try:
                existing = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing = {}
            if existing.get("token") == self.token:
                self.path.unlink(missing_ok=True)
        self._owned = False
        return None


__all__ = [
    "CatalogOperationLock",
    "CatalogOperationLockedError",
    "DEFAULT_LOCK_WAIT_SECONDS",
    "acquisition_mutex",
    "local_lock_wait_seconds",
    "operation_lock_status",
]
