"""Health checks for the native offline endurance harness."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import sys


# These limits describe the owned test range's observed timings, including the
# runner's bounded transition wait and maximum reconnect backoff.
PROGRESS_LIMIT = {"Preconditions":8, "Loading":13, "Reconnecting":23, "InMatch":18, "Paused":8}


@dataclass
class Health:
    started: float
    previous: tuple | None = None
    progress_at: float | None = None
    last_frame: int = -1
    frame_at: float | None = None
    results_at: float | None = None
    results: int = 0
    failure: str | None = field(default=None, init=False)

    def check(self, now, *, worker, state, frame, captured, progress, results):
        if self.failure:
            return self.failure
        if not worker:
            if self.previous is not None or now-self.started > 8:
                self.failure = "Strategy worker is no longer alive or never started."
            return self.failure
        if self.frame_at is None:
            self.frame_at = now
        if frame > self.last_frame and captured is not None and 0 <= now-captured <= 2:
            self.frame_at, self.last_frame = now, frame
        if now-self.frame_at > 3:
            self.failure = "Fresh desktop captures stopped."
            return self.failure
        if self.results_at is None:
            self.results_at = now
        if results > self.results:
            self.results, self.results_at = results, now
        # A repeated transition or re-selection loop alone cannot pass an endurance run.
        if now-self.results_at > 65:
            self.failure = "No completed or interrupted match within the bounded offline cycle."
            return self.failure
        marker = (state, *progress)
        if marker != self.previous:
            self.previous, self.progress_at = marker, now
        if now-self.progress_at > PROGRESS_LIMIT.get(state, 9):
            self.failure = f"No meaningful progress in {state}."
        return self.failure


def resources():
    try:
        if sys.platform == "win32":
            return windows_resources()
        proc = Path("/proc/self")
        if proc.exists():
            rss = int((proc/"statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")//1024
            return {"resource_source":"Linux /proc","rss_kib":rss,"open_resources":len(list((proc/"fd").iterdir())),
                    "resource_unit":"file descriptors"}
    except (OSError, ValueError, IndexError):
        pass
    return {"resource_source":"unavailable","rss_kib":None,"open_resources":None,"resource_unit":None}


def windows_resources():
    import ctypes as C
    from ctypes import wintypes as W

    class Memory(C.Structure):
        _fields_ = [("size",W.DWORD),("faults",W.DWORD)] + [(name,C.c_size_t) for name in
            ("peak_working","working","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")]

    kernel = C.WinDLL("kernel32",use_last_error=True)
    kernel.GetCurrentProcess.argtypes, kernel.GetCurrentProcess.restype = [], W.HANDLE
    handles = kernel.GetProcessHandleCount
    handles.argtypes, handles.restype = [W.HANDLE,C.POINTER(W.DWORD)], W.BOOL
    memory = C.WinDLL("psapi",use_last_error=True).GetProcessMemoryInfo
    memory.argtypes, memory.restype = [W.HANDLE,C.POINTER(Memory),W.DWORD], W.BOOL
    process, counts, opened = kernel.GetCurrentProcess(), Memory(), W.DWORD()
    counts.size = C.sizeof(counts)
    if not memory(process,C.byref(counts),counts.size) or not handles(process,C.byref(opened)):
        raise OSError("Could not sample Windows working set and process handles.")
    return {"resource_source":"Win32","rss_kib":counts.working//1024,"open_resources":opened.value,
            "resource_unit":"handles"}


def resource_result(samples):
    available = [sample for sample in samples if sample["rss_kib"] is not None and sample["open_resources"] is not None]
    # Discard process startup, and report measurement availability explicitly.
    if len(available) != len(samples) or len(available) < 3:
        return "unavailable"
    first, last = available[1], available[-1]
    peak_handles = max(item["open_resources"] for item in available[1:])
    return ("passed" if last["rss_kib"]-first["rss_kib"] < 32768
            and peak_handles-first["open_resources"] <= 6 else "failed")
