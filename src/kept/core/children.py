"""A job's helper processes end with it (D089). On Windows the process puts itself into a job object that kills every
process in it when its last handle closes: when this process ends, however it ends (Stop, an error, Task Manager), a
model server it started (llama-server, whisper-cli, llama-embedding) ends too instead of holding the GPU. Children
join the job by being started from this process. Elsewhere: nothing (a process group already reaches them)."""

import ctypes
import logging
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # a caller's process, started by the caller
    import subprocess

log = logging.getLogger("kept.children")

_job = None  # the job object's handle, kept open for the life of the process
_helpers = None  # serve's: the job object its own helpers are put in, one by one (end_with_this_process)


def tie_to_this_process() -> bool:
    """Put this process (and so every child it starts after) into a kill-on-close job object; True when done."""
    global _job
    if sys.platform != "win32" or _job is not None:
        return _job is not None
    kernel32 = _kernel32()
    job = _kill_on_close_job()
    if job is None:
        return False
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        log.debug("children: not tied (error %d)", ctypes.get_last_error())
        kernel32.CloseHandle(job)
        return False
    _job = job
    return True


def end_with_this_process(process: "subprocess.Popen[Any]") -> bool:
    """One helper (a subprocess.Popen) killed when this process ends, however it ends, while this process and its
    other children are left as they are: serve's search model (D177), where tying serve itself would kill the jobs it
    started instead of letting them stop and save. True when done."""
    global _helpers
    if sys.platform != "win32":
        return False
    kernel32 = _kernel32()
    if _helpers is None:
        _helpers = _kill_on_close_job()
        if _helpers is None:
            return False
    handle = process._handle  # ty: ignore[missing-attribute]  # Windows' Popen keeps its process handle there, private
    if not kernel32.AssignProcessToJobObject(_helpers, int(handle)):
        log.debug("children: helper %s not tied (error %d)", process.pid, ctypes.get_last_error())
        return False
    return True


_k32 = None


def _kernel32() -> ctypes.CDLL:
    """kernel32 with the functions used here typed (a handle is 64 bits: untyped, ctypes would pass 32)."""
    global _k32
    if _k32 is None:
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        _k32 = k
    return _k32


def _kill_on_close_job() -> int | None:
    """A new job object whose processes are killed when its last handle closes (this process ending), or None."""
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        log.debug("children: no job object (error %d)", ctypes.get_last_error())
        return None
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    extended = 9  # JobObjectExtendedLimitInformation
    if not kernel32.SetInformationJobObject(job, extended, ctypes.byref(limits), ctypes.sizeof(limits)):
        log.debug("children: no kill-on-close job object (error %d)", ctypes.get_last_error())
        kernel32.CloseHandle(job)
        return None
    return job
