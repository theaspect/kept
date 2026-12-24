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

import ctypes
import hmac
import sys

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


def sign(challenge: bytes, name: str = KEY_NAME, create: bool = False) -> bytes:
    """Sign `challenge` with the Hello key `name`; shows the Windows Hello prompt."""
    dll = _load()
    size = ctypes.c_uint32(512)
    out = ctypes.create_string_buffer(size.value)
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
