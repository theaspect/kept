"""Where the program and its data are, and the Telegram environment. Secrets are never here: they live in the vault.

**The program** (D074): run from the source tree (`<repo>/src/tg_sync`, binaries in `<repo>/build`) or installed as
the Kept app (`<app>/app/tg_sync`, binaries in `<app>/bin`, Python in `<app>/python`).

**The data**, apart from the program, laid out by what it takes to get each part back (the user: "make sure the
layout clearly signals what is copyable, regeneratable and downloadable"):

    DATA_DIR/                 [data] folder in the program folder's settings.toml (Q83); else
                              %LOCALAPPDATA%/Kept for the app, <repo>/dev-data for the source tree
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
import tomllib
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


def program_settings_file() -> Path:
    """The first settings file of the chain (Q83): beside the program (the repo, or the app's folder; an upgrade
    keeps it). The data folder's settings.toml overrides it, the settings page overrides both."""
    return ROOT / "settings.toml"


def chosen_data_folder() -> str:
    """[data] folder from the program's settings.toml, or "" (the default)."""
    try:
        values = tomllib.loads(program_settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    folder = values.get("data", {}).get("folder", "") if isinstance(values.get("data"), dict) else ""
    return str(folder).strip()


def default_data_dir() -> Path:
    chosen = chosen_data_folder()
    if chosen:
        return Path(chosen)
    return home() if INSTALLED else ROOT / "dev-data"  # the source tree never opens the app's data by accident


def write_data_folder(folder: Path | None) -> None:
    """Note the data folder in the program's settings.toml ([data] folder; None removes it), keeping the rest of the
    file as it is."""
    path = program_settings_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, in_data, written = [], False, False
    entry = None if folder is None else f"folder = '{folder}'"  # a literal string: backslashes as they are
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if in_data and entry and not written:
                out.append(entry)
                written = True
            in_data = stripped == "[data]"
        elif in_data and stripped.split("=", 1)[0].strip() == "folder":
            if entry and not written:
                out.append(entry)
                written = True
            continue
        out.append(line)
    if in_data and entry and not written:
        out.append(entry)
        written = True
    if entry and not written:
        out += ([""] if out else []) + ["[data]", entry]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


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
    if not INSTALLED and not chosen_data_folder() and (ROOT / "third_party" / "models").is_dir():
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
