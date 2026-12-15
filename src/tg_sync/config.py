"""Where the program and its data are, and the Telegram environment. Secrets are never here: they live in the vault.

**The program** (D074): run from the source tree (`<repo>/src/tg_sync`, binaries in `<repo>/build`) or installed as
the Kept app (`<app>/app/tg_sync`, binaries in `<app>/bin`, Python in `<app>/python`).

**The data**, apart from the program, laid out by what it takes to get each part back (the user: "make sure the
layout clearly signals what is copyable, regeneratable and downloadable"):

    DATA_DIR/                 %LOCALAPPDATA%/Kept by default (the app), <repo>/dev-data from the source tree;
                              KEPT_DATA overrides both; the app also reads a folder the user picked (location.txt)
      backup/                 copy it to back up: it cannot be made again (the archive, media, the login, secrets,
                              settings)
      rebuildable/            Kept makes it again on its own: safe to delete (indexes, caches, logs)
      downloadable/models/    fetched again when needed
      test/backup, test/rebuildable   the same for Telegram's test servers (--test, D012)

`OUTPUT_DIR` is the current environment's part of it (DATA_DIR, or DATA_DIR/test); tests point it, and DATA_DIR, at a
temporary folder.
"""

import os
import sys
from pathlib import Path

APP_NAME = "Kept"
APP_VERSION = "Kept 0.1"

ROOT = Path(__file__).resolve().parents[2]  # the repo, or the app's folder
PACKAGE_PARENT = Path(__file__).resolve().parents[1]  # src/, or the app's app/: what a child process imports from
INSTALLED = Path(__file__).resolve().parent.parent.name == "app"
BIN_DIR = ROOT / "bin" if INSTALLED else ROOT / "build" / "bin"          # tdjson.dll, hello_key.dll and the rest
LLAMA_DIR = BIN_DIR / "llama" if INSTALLED else ROOT / "build" / "llama" / "bin"


def _local() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def home() -> Path:
    """Kept's own folder in the user's profile: the default data folder, and where the chosen one is noted."""
    return _local() / APP_NAME


def location_file() -> Path:
    return home() / "location.txt"


def default_data_dir() -> Path:
    env = os.environ.get("KEPT_DATA", "").strip()
    if env:
        return Path(env)
    if not INSTALLED:
        return ROOT / "dev-data"  # the source tree never opens the app's data by accident
    try:
        chosen = location_file().read_text(encoding="utf-8").strip()
    except OSError:
        chosen = ""
    return Path(chosen) if chosen else home()


DATA_DIR: Path = default_data_dir()

USE_TEST_DC = False                         # --test sets it (D012)
OUTPUT_DIR: Path                            # this environment's data: backup/ and rebuildable/ (D007: not encrypted)
TDLIB_DIR: Path                             # TDLib's encrypted database: the account's auth key (secret)
TDLIB_FILES_DIR: Path                       # TDLib's downloads (not encrypted by TDLib; a cache)


def backup_dir() -> Path:
    """What cannot be made again: the archive, the media, TDLib's database (the login)."""
    return OUTPUT_DIR / "backup"


def rebuild_dir() -> Path:
    """What Kept makes again on its own: safe to delete."""
    return OUTPUT_DIR / "rebuildable"


def shared_backup_dir() -> Path:
    """Kept for both environments, backed up: the settings and the secret store."""
    return DATA_DIR / "backup"


def logs_dir() -> Path:
    return DATA_DIR / "rebuildable" / "logs"


def models_dir() -> Path:
    """Downloaded models (D074: never in the app; fetched by SHA-256). From the source tree, the repo's own
    third_party/models while it has them, so a developer does not download 7 GB again."""
    if not INSTALLED and not os.environ.get("KEPT_DATA") and (ROOT / "third_party" / "models").is_dir():
        return ROOT / "third_party" / "models"
    return DATA_DIR / "downloadable" / "models"


def temp_dir() -> Path:
    """Scratch space for a step's work files (frames, pictures for a model): on the data's disk, rebuildable."""
    folder = rebuild_dir() / "temp"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def model_path(value: str) -> Path:
    """A model setting as a file: an absolute path as it is, else a file in models_dir() (an older setting that
    still says third_party/models/... means the same file)."""
    path = Path(value)
    if path.is_absolute():
        return path
    if path.parts[:2] == ("third_party", "models"):
        path = Path(*path.parts[2:])
    return models_dir() / path


def use_environment(production: bool) -> None:
    global USE_TEST_DC, TDLIB_DIR, TDLIB_FILES_DIR, OUTPUT_DIR
    USE_TEST_DC = not production
    OUTPUT_DIR = DATA_DIR if production else DATA_DIR / "test"
    TDLIB_DIR = OUTPUT_DIR / "backup" / "telegram"
    TDLIB_FILES_DIR = OUTPUT_DIR / "rebuildable" / "telegram-files"


def use_data_dir(folder: Path) -> None:
    """Point everything at another data folder (tests, and `move-data` once it moved the data)."""
    global DATA_DIR
    DATA_DIR = Path(folder)
    use_environment(production=not USE_TEST_DC)


def legacy_layout(folder: Path) -> bool:
    """The repo's layout before D074 (output/, tdlib-data/ beside the code): `move-data` moves it."""
    return (folder / "output" / "archive.sqlite").exists() or (folder / "tdlib-data" / "td.binlog").exists()


def environment_name() -> str:
    return "Telegram TEST servers" if USE_TEST_DC else "Telegram PRODUCTION (your real account)"


use_environment(production=not USE_TEST_DC)
