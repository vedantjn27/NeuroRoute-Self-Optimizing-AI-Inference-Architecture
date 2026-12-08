"""Bounded process metrics and memory-pressure admission control without heavy dependencies."""

import asyncio
import ctypes
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from app.db.models import RuntimeSettings


def read_rss_bytes() -> int | None:
    if os.name == "nt":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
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
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(Counters),
            wintypes.DWORD,
        ]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            return int(counters.WorkingSetSize)
        return None
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        return None
    return None


def read_socket_count() -> int | None:
    if os.name != "posix":
        return None
    try:
        return sum(
            os.readlink(entry).startswith("socket:") for entry in Path("/proc/self/fd").iterdir()
        )
    except OSError:
        return None


class Runtime:
    def __init__(self, settings: RuntimeSettings) -> None:
        self.settings = settings
        self.started = time.monotonic()
        self.rss_bytes: int | None = None
        self.socket_count: int | None = None
        self.loop_lag_ms: float | None = None
        self.inflight = 0
        self.active_requests = 0
        self.running_jobs = 0
        self.memory_pressure = False
        self.jobs_allowed = asyncio.Event()
        self.sample()

    def sample(self) -> None:
        self.rss_bytes = read_rss_bytes()
        self.socket_count = read_socket_count()
        if self.rss_bytes is None:
            self.memory_pressure = True  # fail closed for heavy work if measurement fails
        elif self.rss_bytes >= self.settings.memory_soft_limit_mb * 1024**2:
            self.memory_pressure = True
        elif self.rss_bytes < self.settings.memory_resume_mb * 1024**2:
            self.memory_pressure = False
        if self.memory_pressure:
            self.jobs_allowed.clear()
        else:
            self.jobs_allowed.set()

    async def monitor(self) -> None:
        while True:
            interval = self.settings.monitor_interval_seconds
            expected = asyncio.get_running_loop().time() + interval
            await asyncio.sleep(interval)
            self.loop_lag_ms = max(0, (asyncio.get_running_loop().time() - expected) * 1000)
            self.sample()

    @asynccontextmanager
    async def job_slot(self) -> AsyncIterator[None]:
        # Single event loop; no await between checking and claiming the slot.
        while True:
            await self.jobs_allowed.wait()
            if not self.memory_pressure and self.running_jobs == 0:
                self.running_jobs += 1
                break
            await asyncio.sleep(self.settings.monitor_interval_seconds)
        try:
            yield
        finally:
            self.running_jobs -= 1

    async def job_checkpoint(self) -> None:
        # Future resumable handlers must call this between bounded work units.
        await self.jobs_allowed.wait()

    def snapshot(self) -> dict[str, Any]:
        self.sample()
        return {
            "rss_bytes": self.rss_bytes,
            "rss_reason": None if self.rss_bytes is not None else "measurement_unavailable",
            "open_connections": self.socket_count,
            "open_connections_reason": None
            if self.socket_count is not None
            else "process_socket_count_unavailable_on_this_platform",
            "open_connections_scope": "process_socket_descriptors",
            "inflight_requests": self.inflight,
            "running_jobs": self.running_jobs,
            "event_loop_lag_ms": self.loop_lag_ms,
            "event_loop_lag_reason": None if self.loop_lag_ms is not None else "not_sampled_yet",
            "uptime_seconds": time.monotonic() - self.started,
            "memory_pressure": self.memory_pressure,
            "jobs_paused": not self.jobs_allowed.is_set(),
            "memory_soft_limit_mb": self.settings.memory_soft_limit_mb,
            "memory_resume_mb": self.settings.memory_resume_mb,
        }
