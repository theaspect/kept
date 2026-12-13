"""Paths. Secrets are never here: they live in the vault (keystore.py), unlocked by Windows Hello."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = ROOT / "build" / "bin"            # tdjson.dll, hello_key.dll and their DLLs
TDLIB_DIR = ROOT / "tdlib-data"             # TDLib's encrypted database: the account's auth key (secret)
TDLIB_FILES_DIR = TDLIB_DIR / "files"       # TDLib's downloads (not encrypted by TDLib)
OUTPUT_DIR = ROOT / "output"                # the archive (private, not encrypted by design: D007)

APP_VERSION = "telegram-sync 0.1"
