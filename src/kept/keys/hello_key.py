"""Windows Hello binding: signatures from a TPM-held key that only the user's fingerprint unlocks (the secret
store's Hello unlock derives the key that opens it from one, vault.py). The key's name and the challenge's prefix
keep the project's first name: they decide the signature, so changing them would lock the store's Hello unlock out.

See .claude/specs/20-technical/20-KEY-STORAGE.md. The DLL is native/hello_key/hello_key.cpp, built by
scripts/build-hello-key.cmd into build/bin/hello_key.dll.

    python -m kept.hello_key check      # is Windows Hello available? (no prompt)
    python -m kept.hello_key status     # does the self-test key exist? (no prompt)
    python -m kept.hello_key selftest   # sign twice (two prompts), check the signature is deterministic
    python -m kept.hello_key delete     # remove the test key from the Windows Hello container
"""

import contextlib
import ctypes
import hmac
import sys
from collections.abc import Iterator

from kept.core import config

DLL_PATH = config.BIN_DIR / "hello_key.dll"
# Stored names keep the project's first name (telegram-sync): renaming them would lose the vault (D022).
KEY_NAME = "telegram-sync.vault.v1"
SELFTEST_KEY_NAME = "telegram-sync.selftest"

OK, NOT_SUPPORTED, NOT_FOUND, CANCELED, BUFFER_TOO_SMALL, FAILED, EXCEPTION = 0, -1, -2, -3, -4, -5, -6
_MESSAGES = {
    NOT_SUPPORTED: "Windows Hello is not set up for this user",
    NOT_FOUND: "no Windows Hello key with that name",
    CANCELED: "the Windows Hello prompt was dismissed",
    FAILED: "Windows Hello refused the request",
}


class HelloError(Exception):
    def __init__(self, code: int, hresult: int = 0) -> None:
        message = _MESSAGES.get(code, f"WinRT error HRESULT 0x{hresult & 0xFFFFFFFF:08X}")
        super().__init__(message)
        self.code = code
        self.hresult = hresult


def _load() -> ctypes.CDLL:
    if not DLL_PATH.exists():
        raise FileNotFoundError(f"{DLL_PATH} missing: run scripts\\build-hello-key.cmd")
    dll = ctypes.CDLL(str(DLL_PATH))
    dll.hk_is_supported.restype = ctypes.c_int32
    dll.hk_last_hresult.restype = ctypes.c_int32
    dll.hk_sign.restype = ctypes.c_int32
    dll.hk_sign.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_int32,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    dll.hk_delete.restype = ctypes.c_int32
    dll.hk_delete.argtypes = [ctypes.c_wchar_p]
    dll.hk_exists.restype = ctypes.c_int32
    dll.hk_exists.argtypes = [ctypes.c_wchar_p]
    return dll


def _check(dll: ctypes.CDLL, code: int) -> None:
    if code == OK:
        return
    raise HelloError(code, dll.hk_last_hresult())


def is_supported() -> bool:
    dll = _load()
    code = dll.hk_is_supported()
    if code < 0:
        _check(dll, code)
    return code == 1


@contextlib.contextmanager
def _in_front() -> Iterator[None]:
    """Kept in front while the prompt is asked for, the window that was there given back after (the user,
    2026-12-24: "why fingerprint doesn't show at a top anymore and i have to click it", "i unlock via browser").
    The prompt is asked for by serve, behind the browser the Unlock was clicked in, and Windows lets a process behind
    bring nothing forward: it opened behind. So a 1x1 window, invisible, is put in front first (its thread joined to
    the front window's input for the moment, as Windows allows), and the prompt allowed to come forward."""
    if sys.platform != "win32":
        yield
        return
    from ctypes import wintypes

    user32, kernel32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]  # fmt: skip
    user32.CreateWindowExW.restype = wintypes.HWND
    for name in ("SetForegroundWindow", "BringWindowToTop", "DestroyWindow"):
        getattr(user32, name).argtypes = [wintypes.HWND]
    user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_LAYERED, WS_POPUP = 0x80, 0x8, 0x80000, 0x80000000
    SW_SHOW, LWA_ALPHA, ASFW_ANY = 5, 0x2, 0xFFFFFFFF
    before = user32.GetForegroundWindow()
    window = user32.CreateWindowExW(
        WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_LAYERED, "Static", "kept", WS_POPUP, 0, 0, 1, 1, None, None, None, None
    )
    try:
        if window:
            user32.SetLayeredWindowAttributes(window, 0, 0, LWA_ALPHA)  # never seen
            user32.ShowWindow(window, SW_SHOW)
            mine, theirs = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(before, None) if before else 0
            joined = bool(theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True))
            try:
                user32.SetForegroundWindow(window)
                user32.BringWindowToTop(window)
            finally:
                if joined:
                    user32.AttachThreadInput(mine, theirs, False)
            user32.AllowSetForegroundWindow(ASFW_ANY)  # the prompt's own process may come forward
        yield
    finally:
        if window:
            if before:
                user32.SetForegroundWindow(before)  # the browser again, where the Unlock was clicked
            user32.DestroyWindow(window)


def sign(challenge: bytes, name: str = KEY_NAME, create: bool = False) -> bytes:
    """Sign `challenge` with the Hello key `name`; shows the Windows Hello prompt, in front."""
    dll = _load()
    size = ctypes.c_uint32(512)
    out = ctypes.create_string_buffer(size.value)
    with _in_front():
        code = dll.hk_sign(name, challenge, len(challenge), int(create), out, ctypes.byref(size))
        if code == BUFFER_TOO_SMALL:
            out = ctypes.create_string_buffer(size.value)
            code = dll.hk_sign(name, challenge, len(challenge), int(create), out, ctypes.byref(size))
    _check(dll, code)
    return out.raw[: size.value]


def exists(name: str = KEY_NAME) -> bool:
    """Whether the Hello key `name` exists; no prompt."""
    dll = _load()
    code = dll.hk_exists(name)
    if code < 0:
        _check(dll, code)
    return code == 1


def delete(name: str = KEY_NAME) -> None:
    dll = _load()
    _check(dll, dll.hk_delete(name))


def sign_salted(salt: bytes, name: str = KEY_NAME, create: bool = False) -> bytes:
    """Sign the store's challenge for `salt` (one prompt; two when the key is created). The store derives a key
    from this signature, so it must be deterministic: `selftest` checks that."""
    return sign(b"telegram-sync/vault/v1/" + salt, name=name, create=create)


def _main(argv: list[str]) -> int:
    import faulthandler

    faulthandler.enable()  # a crash inside the DLL prints a traceback instead of exiting silently

    command = argv[1] if len(argv) > 1 else "check"
    if command == "check":
        print("Windows Hello available:", is_supported(), flush=True)
        return 0
    if command == "status":
        print(f"{SELFTEST_KEY_NAME} exists:", exists(SELFTEST_KEY_NAME), flush=True)
        return 0
    if command == "selftest":
        challenge = b"telegram-sync selftest challenge"
        print("signing 1 of 2 (creates the key if missing)...", flush=True)
        first = sign(challenge, name=SELFTEST_KEY_NAME, create=True)
        print(f"  got {len(first)} bytes", flush=True)
        print("signing 2 of 2...", flush=True)
        second = sign(challenge, name=SELFTEST_KEY_NAME)
        print(f"  got {len(second)} bytes", flush=True)
        print("deterministic:", hmac.compare_digest(first, second), flush=True)
        return 0 if first == second else 1
    if command == "delete":
        delete(SELFTEST_KEY_NAME)
        print("deleted", SELFTEST_KEY_NAME)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
