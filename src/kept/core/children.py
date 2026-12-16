"""A job's helper processes end with it (D089). On Windows the process puts itself into a job object that kills every
process in it when its last handle closes: when this process ends, however it ends (Stop, an error, Task Manager), a
model server it started (llama-server, whisper-cli, llama-embedding) ends too instead of holding the GPU. Children
join the job by being started from this process. Elsewhere: nothing (a process group already reaches them)."""

import ctypes
import logging
import sys

log = logging.getLogger("kept.children")

_job = None  # the job object's handle, kept open for the life of the process


def tie_to_this_process() -> bool:
    """Put this process (and so every child it starts after) into a kill-on-close job object; True when done."""
    global _job
    if sys.platform != "win32" or _job is not None:
        return _job is not None
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount",
                                                          "OtherOperationCount", "ReadTransferCount",
                                                          "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        log.debug("children: no job object (error %d)", ctypes.get_last_error())
        return False
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    extended = 9  # JobObjectExtendedLimitInformation
    if not kernel32.SetInformationJobObject(job, extended, ctypes.byref(limits), ctypes.sizeof(limits)) or \
            not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        log.debug("children: not tied (error %d)", ctypes.get_last_error())
        kernel32.CloseHandle(job)
        return False
    _job = job
    return True
