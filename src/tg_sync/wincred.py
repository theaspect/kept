"""Windows Credential Manager (generic credentials) through ctypes: CredWriteW, CredReadW, CredDeleteW.

Windows encrypts these per user with DPAPI. We store only data already encrypted under the Windows Hello key, so
Credential Manager is a second lock, not the only one (.claude/specs/20-technical/20-KEY-STORAGE.md).
"""

import ctypes
from ctypes import wintypes

CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2  # this user on this machine; does not roam to other PCs
ERROR_NOT_FOUND = 1168
MAX_BLOB = 5 * 512  # CRED_MAX_CREDENTIAL_BLOB_SIZE


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


_advapi = ctypes.WinDLL("advapi32", use_last_error=True)
_advapi.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
_advapi.CredWriteW.restype = wintypes.BOOL
_advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
_advapi.CredReadW.restype = wintypes.BOOL
_advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_advapi.CredDeleteW.restype = wintypes.BOOL
_advapi.CredFree.argtypes = [ctypes.c_void_p]
_advapi.CredFree.restype = None


def write(target: str, blob: bytes, user: str = "telegram-sync", comment: str = "") -> None:
    if len(blob) > MAX_BLOB:
        raise ValueError(f"credential blob too large ({len(blob)} > {MAX_BLOB} bytes)")
    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = _CREDENTIALW(
        Type=CRED_TYPE_GENERIC, TargetName=target, Comment=comment or None,
        CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
        Persist=CRED_PERSIST_LOCAL_MACHINE, UserName=user,
    )
    if not _advapi.CredWriteW(ctypes.byref(cred), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def read(target: str) -> bytes | None:
    """The blob, or None if there is no such credential."""
    pcred = ctypes.POINTER(_CREDENTIALW)()
    if not _advapi.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        error = ctypes.get_last_error()
        if error == ERROR_NOT_FOUND:
            return None
        raise ctypes.WinError(error)
    try:
        cred = pcred.contents
        return ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
    finally:
        _advapi.CredFree(pcred)


def delete(target: str) -> bool:
    """True if deleted, False if it did not exist."""
    if _advapi.CredDeleteW(target, CRED_TYPE_GENERIC, 0):
        return True
    error = ctypes.get_last_error()
    if error == ERROR_NOT_FOUND:
        return False
    raise ctypes.WinError(error)
