"""Where the program and its data are, and the Telegram environment. Secrets are never here: they live in the vault.

**The program** (D074): run from the source tree (`<repo>/src/kept`, binaries in `<repo>/build`) or installed as
the kept app (`<app>/app/kept`, binaries in `<app>/bin`, Python in `<app>/python`).

**The data**, apart from the program, a folder for each level of what losing it costs (Q296, Q302, D254; the user
earlier: "make sure the layout clearly signals what is copyable, regeneratable and downloadable"):

    DATA_DIR/                 [data] folder in the program folder's settings.toml (Q83); else
                              %LOCALAPPDATA%/kept for the app, <repo>/dev-data for the source tree
      crucial/                cannot be made again: the archive, settings, the secret store, the login
      media/                  the stored files, which Telegram may have deleted since
      costly/                 days of the graphics card to make again (translations, readings, speech, vectors)
      rebuildable/            kept makes it again on its own: the word index, facts, fingerprints
      downloadable/models/    fetched again when needed
      scratch/                kept's work: temp files, live state, logs, caches, the copies before upgrades
      test/<the same>         for Telegram's test servers (--test, D012)

`OUTPUT_DIR` is the current environment's part of it (DATA_DIR, or DATA_DIR/test); tests point it, and DATA_DIR, at a
temporary folder.
"""

import os
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # importlib.resources is loaded where a file is asked for
    from importlib.resources.abc import Traversable

APP_NAME = "kept"  # the version is the build's (build.py: pyproject.toml, Semantic Versioning)

PACKAGE = Path(__file__).resolve().parents[1]  # kept/ (this file is kept/core/config.py); in the app, inside kept.zip
PACKAGE_PARENT = PACKAGE.parent  # src/, or the app's app\kept.zip: what a child process imports from
ARCHIVE = PACKAGE_PARENT if PACKAGE_PARENT.suffix == ".zip" else None  # the app's app\kept.zip (D125), or None
INSTALLED = (ARCHIVE.parent if ARCHIVE else PACKAGE_PARENT).name == "app"
ROOT = (ARCHIVE.parent if ARCHIVE else PACKAGE_PARENT).parent  # the repo, or the app's folder
BIN_DIR = ROOT / "bin" if INSTALLED else ROOT / "build" / "bin"  # tdjson.dll, hello_key.dll and the rest
LLAMA_DIR = BIN_DIR / "llama" if INSTALLED else ROOT / "build" / "llama" / "bin"


def package_file(relative: str) -> "Traversable":
    """One of kept's own files or folders ("viewer/web", "build.json") as an importlib.resources Traversable: a path in
    the source tree, a place inside app\\kept.zip in the app (D125). Read it with read_bytes/read_text, not open()."""
    from importlib import resources

    return resources.files("kept").joinpath(*relative.split("/"))


def _local() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def home() -> Path:
    """kept's own folder in the user's profile: the default data folder, and where the chosen one is noted."""
    return _local() / APP_NAME


LEVELS = ("crucial", "media", "costly", "rebuildable", "downloadable", "scratch")  # most precious first (D254)


def agent_info() -> Path:
    """The key agent's file: its process, port and token (keys/agent.py writes it; core/processes.py reads its pid).
    In the data folder whose secret store it holds, not the profile: a viewer of another data folder (the source
    tree's dev-data) starts its own agent, and took the installed one's file when they shared it (D160)."""
    return DATA_DIR / "scratch" / "run" / "agent.json"


def serve_info() -> Path:
    """Serve's file: its process, address and the page's write token (`kept stop` asks it to stop, D160). In its data
    folder, not the profile: a viewer of another data folder (the source tree's dev-data) has its own."""
    return scratch_dir() / "run" / "serve.json"


def program_settings_file() -> Path:
    """The first settings file of the chain (Q83): beside the program (the repo, or the app's folder; an upgrade
    keeps it). The data folder's settings.toml overrides it, the settings page overrides both."""
    return ROOT / "settings.toml"


def _data_setting(key: str) -> str:
    """A value of [data] in the program's settings.toml, or ""."""
    try:
        values = tomllib.loads(program_settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    data = values.get("data")
    return str(data.get(key, "")).strip() if isinstance(data, dict) else ""


def chosen_data_folder() -> str:
    """[data] folder from the program's settings.toml, or "" (the default)."""
    return _data_setting("folder")


def pending_move() -> str:
    """[data] move_to: where the data moves when kept starts next (the settings page's Move to...), or ""."""
    return _data_setting("move_to")


def default_data_dir() -> Path:
    chosen = chosen_data_folder()
    if chosen:
        return Path(chosen)
    return home() if INSTALLED else ROOT / "dev-data"  # the source tree never opens the app's data by accident


def write_data_setting(key: str, value: Path | None) -> None:
    """Set (or, with None, remove) one value of [data] in the program's settings.toml, keeping the rest of the file
    as it is."""
    path = program_settings_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, in_data, written = [], False, False
    entry = None if value is None else f"{key} = '{value}'"  # a literal string: backslashes as they are
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if in_data and entry and not written:
                out.append(entry)
                written = True
            in_data = stripped == "[data]"
        elif in_data and stripped.split("=", 1)[0].strip() == key:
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


def write_data_folder(folder: Path | None) -> None:
    """[data] folder: where the data is (None: the default)."""
    write_data_setting("folder", folder)


DATA_DIR: Path = default_data_dir()

USE_TEST_DC = False  # --test sets it (D012)
OUTPUT_DIR: Path  # this environment's data: its levels' folders (D007: not encrypted)
TDLIB_DIR: Path  # TDLib's encrypted database: the account's auth key (secret)
TDLIB_FILES_DIR: Path  # TDLib's downloads (not encrypted by TDLib; a cache)


def crucial_dir() -> Path:
    """What cannot be made again: the archive, TDLib's database (the login)."""
    return OUTPUT_DIR / "crucial"


def media_level_dir() -> Path:
    """The stored files and media.sqlite: Telegram may have deleted them since."""
    return OUTPUT_DIR / "media"


def costly_dir() -> Path:
    """What takes days of the graphics card to make again (projections, vectors, faces)."""
    return OUTPUT_DIR / "costly"


def rebuild_dir() -> Path:
    """What kept makes again on its own: safe to delete."""
    return OUTPUT_DIR / "rebuildable"


def scratch_dir() -> Path:
    """kept's work: temp files, live state, caches, the copies before upgrades. Safe to delete while kept is stopped."""
    return OUTPUT_DIR / "scratch"


def shared_crucial_dir() -> Path:
    """kept for both environments, crucial: the settings and the secret store."""
    return DATA_DIR / "crucial"


def logs_dir() -> Path:
    return DATA_DIR / "scratch" / "logs"


def models_dir() -> Path:
    """Downloaded models (D074: never in the app; fetched by SHA-256)."""
    return DATA_DIR / "downloadable" / "models"


def temp_dir() -> Path:
    """Scratch space for a step's work files (frames, pictures for a model): on the data's disk, rebuildable."""
    folder = scratch_dir() / "temp"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


TEMP_LEFT_SECONDS = 24 * 3600  # a step's work folder lives minutes, a video's download three hours at most


def clean_temp(older_than: float = TEMP_LEFT_SECONDS) -> int:
    """The work folders and files a run left in temp/ when it was stopped before it could remove them (6.2 GB in two
    weeks, Q275): those untouched for a day. Returns how many were removed; one in use is never that old."""
    import shutil
    import time

    folder = scratch_dir() / "temp"
    if not folder.is_dir():
        return 0
    cutoff, removed = time.time() - older_than, 0
    for entry in folder.iterdir():
        try:
            if entry.stat().st_mtime > cutoff:
                continue
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            removed += 1
        except OSError:  # held open by a run after all: next time
            continue
    return removed


def model_path(value: str) -> Path:
    """A model setting as a file: an absolute path as it is, else a file in models_dir()."""
    path = Path(value)
    return path if path.is_absolute() else models_dir() / path


def use_environment(production: bool) -> None:
    global USE_TEST_DC, TDLIB_DIR, TDLIB_FILES_DIR, OUTPUT_DIR
    USE_TEST_DC = not production
    OUTPUT_DIR = DATA_DIR if production else DATA_DIR / "test"
    TDLIB_DIR = OUTPUT_DIR / "crucial" / "telegram"
    TDLIB_FILES_DIR = OUTPUT_DIR / "scratch" / "telegram-files"


README = """kept's data, a folder for each level of what losing it costs, the most precious first

crucial\\       BACK IT UP. It cannot be made again.
                 archive.sqlite      messages, their versions, your tags, notes and decisions
                 telegram\\           TDLib's database: YOUR TELEGRAM LOGIN (see the warning below)
                 secrets\\vault.json  the secret store (sealed)
                 settings.toml       optional settings, over the program's own settings.toml
media\\         BACK IT UP. Pictures, videos and files: Telegram may have deleted them since.
costly\\        Worth backing up: days of the graphics card to make again (translations, text in
                 pictures, speech).
rebuildable\\   kept makes these again on its own in hours: the search index, facts, fingerprints.
downloadable\\  Fetched again when needed: the models (Whisper, embeddings, vision).
scratch\\       kept's work: temp files, live state, logs, caches, TDLib's download cache, and copies
                 of the archive made before upgrades. Safe to delete while kept is stopped.
test\\          The same, for Telegram's test servers (--test), when used.

The program lives elsewhere; its settings.toml names this folder ([data] folder) when it is not the default.

WARNING: crucial\\telegram\\ is your Telegram account. With a copy of it and of the secret store (and any way to
open the store), anyone is signed in as you, with no login code. kept never copies it, `kept backup` neither. If you
copy crucial\\ yourself, keep the copy as private as this PC; if one is ever lost, end kept's session in Telegram >
Settings > Devices. Losing the folder itself loses nothing archived: log in again with `kept telegram login`.
"""


def write_readme() -> None:
    """README.txt beside the levels' folders (the data folder; test/ for the test servers): what each part is,
    what to back up, the login folder's warning. Written when missing, and brought up to date while it is still
    kept's own (it starts with kept's heading); a file the user made their own is left alone."""
    path = OUTPUT_DIR / "README.txt"
    try:
        current = path.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current == README or (current is not None and not current.lower().startswith("kept's data")):
        return
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(README, encoding="utf-8")


def environment_name() -> str:
    return "Telegram TEST servers" if USE_TEST_DC else "Telegram PRODUCTION (your real account)"


use_environment(production=not USE_TEST_DC)
