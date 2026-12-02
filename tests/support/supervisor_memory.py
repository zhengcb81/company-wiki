"""Resident memory measurement shared by the E6 and E7 worker benchmarks."""

from __future__ import annotations

import os
from pathlib import Path
import threading

from company_wiki.automation.supervisor import AutomationSupervisor


def _process_rss_bytes(pid: int) -> int:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        open_process = kernel.OpenProcess
        open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        open_process.restype = ctypes.c_void_p
        close_handle = kernel.CloseHandle
        close_handle.argtypes = (ctypes.c_void_p,)
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_memory = psapi.GetProcessMemoryInfo
        get_memory.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        )
        get_memory.restype = wintypes.BOOL
        handle = open_process(0x0400 | 0x0010, False, pid)
        if not handle:
            return 0
        try:
            return (
                int(counters.WorkingSetSize)
                if get_memory(handle, ctypes.byref(counters), counters.cb)
                else 0
            )
        finally:
            close_handle(handle)

    status = Path(os.sep) / "proc" / str(pid) / "status"
    for line in status.read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return 0


def sample_supervisor_rss(
    supervisor: AutomationSupervisor,
    stop: threading.Event,
    peak_values: list[int],
) -> None:
    """Keep sampling live workers when an enumerated PID exits before the OS read."""
    peak = 0
    while not stop.is_set():
        pids = {os.getpid()}
        pids.update(
            child.pid
            for child in supervisor.children()
            if child.alive and child.pid is not None
        )
        resident = 0
        for pid in pids:
            try:
                resident += _process_rss_bytes(pid)
            except (FileNotFoundError, ProcessLookupError):
                # The OS no longer owns memory for this PID; other sampled PIDs still count.
                continue
        peak = max(peak, resident)
        stop.wait(0.05)
    peak_values.append(peak)
