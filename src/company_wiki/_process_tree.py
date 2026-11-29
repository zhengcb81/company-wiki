"""OS ownership for exactly one subprocess tree; no external utilities/dependencies."""

from __future__ import annotations

import ctypes
import errno
import os
import signal
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Any, cast


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class _IOCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in (
            "read_ops",
            "write_ops",
            "other_ops",
            "read_bytes",
            "write_bytes",
            "other_bytes",
        )
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io", _IOCounters),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]


def _kernel():
    kernel = cast(Any, ctypes).WinDLL("kernel32", use_last_error=True)
    declarations = {
        "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
        "SetInformationJobObject": (
            [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
            wintypes.BOOL,
        ),
        "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
        "QueryInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                       wintypes.DWORD, ctypes.c_void_p], wintypes.BOOL),
        "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
        "GetExitCodeProcess": ([wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
        "IsProcessInJob": (
            [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)], wintypes.BOOL
        ),
        "WaitForSingleObject": ([wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
    }
    for name, (arguments, result) in declarations.items():
        function = getattr(kernel, name)
        function.argtypes, function.restype = arguments, result
    return kernel


def _win_error() -> OSError:
    # Typeshed exposes these only for Windows; this function is Windows-only at runtime.
    if sys.platform == "win32":
        return ctypes.WinError(cast(Any, ctypes).get_last_error())
    return OSError("Windows Job API unavailable on this platform")


class WindowsJob:
    """The waiting bootstrap is assigned before it can launch the user's command."""

    def __init__(self, process_handle: int, *, memory_limit_bytes: int | None = None) -> None:
        if memory_limit_bytes is not None and (type(memory_limit_bytes) is not int or memory_limit_bytes <= 0):
            raise ValueError("job memory limit must be a positive byte count")
        self.kernel = _kernel()
        self._terminating: dict[int, int] = {}
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise _win_error()
        try:
            info = _ExtendedLimits()
            info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if memory_limit_bytes is not None:
                info.basic.flags |= 0x200  # JOB_OBJECT_LIMIT_JOB_MEMORY
                info.job_memory = memory_limit_bytes
            if not self.kernel.SetInformationJobObject(
                self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)
            ):
                raise _win_error()
            if not self.kernel.AssignProcessToJobObject(self.handle, process_handle):
                raise _win_error()
        except BaseException:
            self.close()
            raise

    def terminate(self) -> None:
        if self.handle and not self.kernel.TerminateJobObject(self.handle, 1):
            raise _win_error()

    def _member_ids(self, deadline: float) -> tuple[int, ...]:
        capacity = 16
        while True:
            class _ProcessIds(ctypes.Structure):
                _fields_ = [
                    ("assigned", wintypes.DWORD),
                    ("used", wintypes.DWORD),
                    ("identifiers", ctypes.c_size_t * capacity),
                ]

            members = _ProcessIds()
            complete = self.kernel.QueryInformationJobObject(
                self.handle, 3, ctypes.byref(members), ctypes.sizeof(members), None
            )  # JobObjectBasicProcessIdList includes nested jobs.
            if complete and members.used == members.assigned:
                return tuple(members.identifiers[:members.used])
            if not complete and cast(Any, ctypes).get_last_error() != 234:  # ERROR_MORE_DATA
                raise _win_error()
            if time.monotonic() >= deadline:
                raise TimeoutError("owned job membership did not stabilize before cleanup deadline")
            capacity = max(capacity * 2, members.assigned)

    def _retain_member_handles(self, deadline: float) -> bool:
        added = False
        for pid in self._member_ids(deadline):
            if pid in self._terminating:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError("owned job member could not be observed before cleanup deadline")
            # SYNCHRONIZE proves final exit; query rights verify association after OpenProcess.
            process = self.kernel.OpenProcess(0x00101000, False, pid)
            if not process:
                if cast(Any, ctypes).get_last_error() == 87:  # Process disappeared after the list read.
                    continue
                raise _win_error()
            try:
                inside = wintypes.BOOL()
                if not self.kernel.IsProcessInJob(process, self.handle, ctypes.byref(inside)):
                    raise _win_error()
                if inside:
                    self._terminating[pid] = process
                    added = True
                    process = None  # The job owner now retains this exact process object.
            finally:
                if process:
                    self.kernel.CloseHandle(process)
        return added

    def request_stop(self, deadline: float) -> None:
        """Keep a waitable handle before requesting asynchronous job termination."""
        try:
            self._retain_member_handles(deadline)
        finally:
            self.terminate()

    def wait_stopped(self, deadline: float) -> None:
        """Wait for member handles, including any newly associated during termination."""
        waited: set[int] = set()
        while True:
            for pid, handle in self._terminating.items():
                if pid in waited:
                    continue
                milliseconds = max(0, int((deadline - time.monotonic()) * 1000))
                result = self.kernel.WaitForSingleObject(handle, milliseconds)
                if result == 258:  # WAIT_TIMEOUT
                    raise TimeoutError("owned job process did not exit before cleanup deadline")
                if result != 0:  # WAIT_OBJECT_0
                    raise _win_error()
                waited.add(pid)
            if not self._retain_member_handles(deadline):
                return
            self.terminate()

    def peak_commit_bytes(self) -> int:
        info = _ExtendedLimits()
        if not self.kernel.QueryInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info), None):
            raise _win_error()
        return int(info.peak_job_memory)

    def close(self) -> None:
        handle, self.handle = self.handle, None
        processes, self._terminating = self._terminating, {}
        try:
            if handle and not self.kernel.CloseHandle(handle):
                raise _win_error()
        finally:
            for process in processes.values():
                self.kernel.CloseHandle(process)


def kill_owned_group(group_id: int) -> None:
    # start_new_session makes proc.pid the PGID. Save it; the leader may be gone.
    try:
        os.killpg(group_id, signal.SIGKILL)  # type: ignore[attr-defined] # POSIX only
    except OSError as error:
        if error.errno != errno.ESRCH:
            raise


def pid_is_alive(pid: int) -> bool:
    """Diagnostic only; a Windows handle can exist after the process has exited."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except OSError:
            return True
    kernel = _kernel()
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def assign_windows_job(proc: subprocess.Popen) -> WindowsJob:
    # Popen already owns the process handle created with the required rights.
    # Do not reopen by PID or request extra PROCESS_ALL_ACCESS privileges.
    return WindowsJob(int(proc._handle))  # type: ignore[attr-defined] # Windows Popen handle
