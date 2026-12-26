"""Windows' Recycle Bin: a file moved there, never deleted outright, and checked gone after (bug pattern 13). The
Compare page's files and a picture's removed original go this way (D224)."""

from pathlib import Path

# SHFileOperationW's flags: to the Recycle Bin (undo), no progress window, and Windows' own warning when a file is
# too big for the Recycle Bin. With "no confirmation" Windows deleted such a file outright and still reported success:
# 80 files, 3.3 GB, were lost from a Downloads folder that way (2026-12-24; kept held them all). Never add
# FOF_NOCONFIRMATION (0x10) here: it silences that warning.
FO_DELETE, FOF_SILENT, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 3, 0x4, 0x40, 0x400, 0x4000
RECYCLE_FLAGS = FOF_ALLOWUNDO | FOF_WANTNUKEWARNING | FOF_SILENT | FOF_NOERRORUI


def to_recycle_bin(path: Path) -> bool:
    """Windows' own move to the Recycle Bin (SHFileOperationW with undo), without dialogs."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    operation = SHFILEOPSTRUCTW(
        None,
        FO_DELETE,
        str(path) + "\0",
        None,
        RECYCLE_FLAGS,
        False,
        None,
        None,
    )
    return (
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation)) == 0
        and not operation.fAnyOperationsAborted
        and not path.exists()
    )
