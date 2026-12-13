"""Windows-native process-tree Job Object governance & real WorkingSet RSS reader.

Additive cross-platform helper — does NOT modify frozen `execution_governance.py` or `pdf_compare/*`.
Enables native Windows 4C/8GB process-tree containment and real memory measurement without Unix `resource`.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProcessMemorySample:
    pid: int
    rss_bytes: int
    rss_mb: float
    platform: str
    source: str


def read_process_rss_bytes(pid: int | None = None) -> ProcessMemorySample:
    """Read real process WorkingSetSize on Windows via Win32 GetProcessMemoryInfo, or /proc/self/statm on Linux."""
    target_pid = int(pid or os.getpid())
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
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

        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        PROCESS_QUERY_INFORMATION = 0x0400
        PROCESS_VM_READ = 0x0010
        handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, target_pid)
        if not handle:
            return ProcessMemorySample(target_pid, 0, 0.0, "win32", "open_process_failed")
        try:
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
            rss = int(counters.WorkingSetSize) if ok else 0
            return ProcessMemorySample(target_pid, rss, round(rss / (1024 * 1024), 2), "win32", "win32_working_set")
        finally:
            kernel32.CloseHandle(handle)

    # Linux / POSIX fallback via /proc
    try:
        statm = open(f"/proc/{target_pid}/statm", encoding="utf-8").read().split()
        pages = int(statm[1]) if len(statm) > 1 else 0
        page_size = os.sysconf("SC_PAGE_SIZE")
        rss = pages * page_size
        return ProcessMemorySample(target_pid, rss, round(rss / (1024 * 1024), 2), sys.platform, "proc_statm")
    except Exception:
        return ProcessMemorySample(target_pid, 0, 0.0, sys.platform, "unavailable")


class WindowsJobObjectGuard:
    """Manage a Win32 Job Object with KILL_ON_JOB_CLOSE so child worker trees terminate cleanly on exit/timeout."""

    def __init__(self, *, name: str = "", memory_limit_mb: int | None = None) -> None:
        self._handle: Any = None
        self._name = name
        self._memory_limit_mb = memory_limit_mb

    def open(self) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        handle = kernel32.CreateJobObjectW(None, self._name or None)
        if not handle:
            return False
        self._handle = handle

        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
        JobObjectExtendedLimitInformation = 9

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(f, ctypes.c_ulonglong) for f in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if self._memory_limit_mb and self._memory_limit_mb > 0:
            flags |= JOB_OBJECT_LIMIT_JOB_MEMORY
            info.JobMemoryLimit = int(self._memory_limit_mb) * 1024 * 1024
        info.BasicLimitInformation.LimitFlags = flags
        kernel32.SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        return True

    def close(self) -> None:
        if self._handle and sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "WindowsJobObjectGuard":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
