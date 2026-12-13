"""Paths and the Telegram environment. Secrets are never here: they live in the vault (keystore.py).

Development runs against Telegram's **test servers** by default (D012); `--prod` on the command line switches to the
real account. Each environment has its own TDLib database and archive, since a TDLib database belongs to one.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = ROOT / "build" / "bin"            # tdjson.dll, hello_key.dll and their DLLs
APP_VERSION = "telegram-sync 0.1"

USE_TEST_DC = True                          # flips to False at release (D012)
TDLIB_DIR: Path                             # TDLib's encrypted database: the account's auth key (secret)
TDLIB_FILES_DIR: Path                       # TDLib's downloads (not encrypted by TDLib)
OUTPUT_DIR: Path                            # the archive (private, not encrypted by design: D007)


def use_environment(production: bool) -> None:
    global USE_TEST_DC, TDLIB_DIR, TDLIB_FILES_DIR, OUTPUT_DIR
    USE_TEST_DC = not production
    suffix = "" if production else "-test"
    TDLIB_DIR = ROOT / f"tdlib-data{suffix}"
    TDLIB_FILES_DIR = TDLIB_DIR / "files"
    OUTPUT_DIR = ROOT / f"output{suffix}"


def environment_name() -> str:
    return "Telegram TEST servers" if USE_TEST_DC else "Telegram PRODUCTION (your real account)"


use_environment(production=not USE_TEST_DC)
