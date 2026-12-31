"""Whether a process still runs, without importing anything heavy (the viewer, jobs, a restart's wait)."""

import os


def agent_running() -> bool:
    """Whether serve's key agent runs: the process its file names (core/install.py waits for it to end, without
    knowing the agent's code: lean core item 19)."""
    import json

    from kept.core import config

    try:
        pid = int(json.loads(config.agent_info().read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return running(pid)


# how much later than the moment it was seen holding something a process may have started (clocks, rounding)
STARTED_SLACK = 5.0


def running(pid: int, since: float | None = None) -> bool:
    """Is this process still running? (Windows: OpenProcess and its exit code; elsewhere: signal 0.) With `since` (the
    epoch time it was seen holding something: a lease, a run's start), only if it started before then: Windows gives a
    process's number again, and a dead run's lease kept Telegram's session for two days under Steam's number
    (2026-12-30, 85-BUG-PATTERNS 2)."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: it exists
    try:
        code = wintypes.DWORD()
        if not (kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259):  # STILL_ACTIVE
            return False
        if since is None:
            return True
        times = [wintypes.FILETIME() for _ in range(4)]  # creation, exit, kernel, user
        kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return True  # its start unknown: as before
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime  # 100 ns since 1601
        started = ticks / 10_000_000 - 11_644_473_600
        return started <= since + STARTED_SLACK
    finally:
        kernel32.CloseHandle(handle)
