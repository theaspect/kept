"""The data folder as the settings page shows it (D074, Q78): where it is, how much each part holds (backup,
rebuildable, downloadable), and two ways in: Explorer, and a terminal there with `kept` on its PATH. The models
beside it are the page's to ask for (steps/models.py `listing`)."""

import contextlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kept.core import config, registry

PARTS = (  # the levels (D254), most precious first: what losing each costs
    ("crucial", "cannot be made again: messages, your tags and notes, settings, the secret store, the login"),
    ("media", "the stored files: Telegram may have deleted them since"),
    ("costly", "days of the graphics card to make again: translations, text in pictures, speech"),
    ("rebuildable", "kept makes it again on its own in hours: the search index, facts, fingerprints"),
    ("downloadable", "fetched again when needed: the models and tools"),
    ("scratch", "kept's work, safe to delete while kept is stopped: temp files, logs, caches"),
)


# its point (D218): each module's caches, key -> Cache: files kept to save time, emptied on demand
CACHES = registry.declare(registry.Point("kept.caches", dict))


def _size(folder: Path) -> int:
    """The bytes of every file under `folder`. By scandir, whose entries carry each file's size on Windows: os.walk with
    a stat per file took 5 s for the backup's 18,000 files, this 1.3 s (87-SLOW-PLACES)."""
    total = 0
    waiting = [str(folder)]
    while waiting:
        try:
            entries = os.scandir(waiting.pop())
        except OSError:  # gone, or not readable: counted as nothing
            continue
        with entries:
            for entry in entries:
                with contextlib.suppress(OSError):
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
    return total


def _folder_key(path: Path | str) -> str:
    """A path as Windows names it in full, in one case: an 8.3 name (SOMEON~1) and the long one are one folder."""
    return os.path.normcase(os.path.abspath(Path(path).resolve()))


def kept_folders() -> list[str]:
    """kept's own folders, never compared, imported, listed or removed (85-BUG-PATTERNS #14): its data folder (the
    archive's media are kept's own copies, so every one matched kept: comparing the home folder offered 145 GB of the
    archive itself for the Recycle Bin, 2026-12-24), wherever it is configured, its folder in the profile (the
    default), and the folder it is moving to when kept starts next."""
    folders = [Path(config.DATA_DIR), config.home(), *(Path(f) for f in [config.pending_move()] if f)]
    return sorted({_folder_key(f) for f in folders})


def is_kept_own(path: Path | str, own: list[str] | None = None) -> bool:
    """Whether `path` is one of kept's own folders or inside one (`own`: kept_folders(), read once by a caller that
    asks for many paths)."""
    key = _folder_key(path)
    return any(key == f or key.startswith(f.rstrip(os.sep) + os.sep) for f in own or kept_folders())


def _media_size(db: Any) -> int:
    """media/'s bytes as kept holds them: media.sqlite with its -wal, and the stored files on this PC by the media's own
    record (the index `media_here`). Walking its 27,164 files took 2.8 s a request and said 0.07% more (files being
    written); the record, a few milliseconds (87-SLOW-PLACES)."""
    base = config.media_level_dir() / "media.sqlite"
    total = sum(f.stat().st_size for f in _cache_files(base) if f.exists())
    (files,) = db.execute(
        "SELECT coalesce(sum(size), 0) FROM media INDEXED BY media_here WHERE storage = 'file' AND place = ''"
    ).fetchone()
    return total + files


def summary(db: Any = None) -> dict[str, Any]:
    """The folder and each part's size; with the archive open (`db`), media/'s from its record, not a walk."""

    def size(name: str) -> int:
        if name == "media" and db is not None and config.OUTPUT_DIR == config.DATA_DIR:
            return _media_size(db)
        return _size(config.DATA_DIR / name)

    return {
        "folder": str(config.DATA_DIR),
        "chosen": bool(config.chosen_data_folder()),
        "pending": config.pending_move(),
        "parts": [{"name": name, "about": about, "bytes": size(name)} for name, about in PARTS],
        "caches": caches(),
    }


def _cache_files(path: Path) -> list[Path]:
    return [path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")]


def caches() -> list[dict[str, Any]]:
    """The modules' caches (registry.Cache): each with its size, 0 when empty."""
    from kept.core import registry

    found = []
    for theirs in registry.contributions(CACHES):
        for key, cache in theirs.items():
            size = sum(f.stat().st_size for f in _cache_files(cache.path()) if f.exists())
            found.append({"key": key, "title": cache.title, "about": cache.about, "bytes": size})
    return found


def empty(key: str) -> int:
    """Empty one cache: its file deleted, what its module holds in memory dropped; the bytes freed. ValueError for no
    such cache, OSError when a run holds its file (try again when it ends)."""
    from kept.core import registry

    cache = next((theirs[key] for theirs in registry.contributions(CACHES) if key in theirs), None)
    if cache is None:
        raise ValueError(f"no cache {key!r}: {', '.join(c['key'] for c in caches())}")
    freed = 0
    for f in _cache_files(cache.path()):
        if f.exists():
            size = f.stat().st_size
            try:
                f.unlink()
            except PermissionError as e:
                raise OSError(f"{cache.title}: in use by a run; empty it when the run ends") from e
            freed += size
    if cache.forget is not None:
        cache.forget()
    return freed


# What a move carries: the data's own parts (kept's home also holds run/, which stays with the program's user).
MOVED = (*config.LEVELS, "test", "README.txt")


class MoveError(Exception):
    pass


def check_target(target: Path) -> str:
    """Why the data cannot move there ("" when it can)."""
    if not target.is_absolute():
        return "a full path, with its drive (D:\\kept)"
    here = config.DATA_DIR.resolve()
    there = target.resolve()
    if there == here:
        return "the data is already there"
    if there.is_relative_to(here) or here.is_relative_to(there):
        return "not inside the data folder, nor one holding it"
    taken = [name for name in MOVED if (there / name).exists()]
    if taken:
        return f"{there} already holds {', '.join(taken)}: choose an empty or new folder"
    if there.exists() and not there.is_dir():
        return f"{there} is a file"
    return ""


def request_move(target: Path) -> None:
    """Note the move in the program's settings.toml; it happens when kept starts next (the archive is open now)."""
    problem = check_target(target)
    if problem:
        raise MoveError(problem)
    config.write_data_setting("move_to", target.resolve())


def cancel_move() -> None:
    config.write_data_setting("move_to", None)


def _move(source: Path, target: Path, say: Callable[[str], object]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(source, target)  # the same disk: at once
        return
    except OSError as e:
        if getattr(e, "winerror", None) != 17 and e.errno != 18:  # 17 / EXDEV: another disk; anything else is real
            raise
    say(f"  copying {source.name} to the other disk...")
    size = _size(source) if source.is_dir() else source.stat().st_size
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)
    if (_size(target) if target.is_dir() else target.stat().st_size) != size:
        raise MoveError(f"{source} was not copied whole to {target}")
    shutil.rmtree(source) if source.is_dir() else source.unlink()


def move_pending(say: Callable[[str], object] = print) -> bool:
    """Carry out a move asked for on the settings page, before anything opens the data; returns whether data moved.
    A failure moves back what was moved and leaves the request, with the reason said."""
    pending = config.pending_move()
    if not pending:
        return False
    source, target = config.DATA_DIR.resolve(), Path(pending)
    problem = check_target(target)
    if problem:
        say(f"Data not moved to {target}: {problem}. Change or cancel it in Settings, Data and models.")
        return False
    items = [name for name in MOVED if (source / name).exists()]
    say(f"Moving kept's data from {source} to {target}...")
    done: list[str] = []
    try:
        for name in items:
            _move(source / name, target / name, say)
            done.append(name)
    except Exception as e:
        for name in reversed(done):
            try:
                _move(target / name, source / name, say)
            except Exception as back:
                say(f"  could not move back {target / name}: {back}")
        say(f"Data not moved: {e}. It is where it was.")
        return False
    default = config.home().resolve() if config.INSTALLED else (config.ROOT / "dev-data").resolve()
    config.write_data_folder(None if target.resolve() == default else target.resolve())
    config.write_data_setting("move_to", None)
    config.DATA_DIR = target.resolve()
    say(f"Done: the data is in {config.DATA_DIR}.")
    return True


def open_folder(folder: Path | None = None) -> None:
    """A folder in Explorer (the file manager elsewhere): the data folder unless another is given."""
    folder = folder or config.DATA_DIR
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)  # noqa: S606 (a folder: Explorer opens it)
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def open_log() -> None:
    """kept's log in this PC's viewer for text files (Notepad, unless another is chosen); its folder when there is
    no log yet (D189)."""
    log_file = config.logs_dir() / "kept.log"
    if not log_file.exists():
        open_folder(config.logs_dir())
        return
    if sys.platform == "win32":
        os.startfile(log_file)  # noqa: S606 (a text file: its viewer opens it)
    else:
        subprocess.Popen(["xdg-open", str(log_file)])


PLACES = {"app": "the app folder", "data": "the data folder", "log": "the log"}  # what the page may open (D189)


def open_place(what: str) -> None:
    """One of PLACES, by its name: the page names a place, never a path."""
    if what == "app":
        open_folder(config.ROOT)
    elif what == "data":
        open_folder(config.DATA_DIR)
    elif what == "log":
        open_log()
    else:
        raise ValueError(f"nothing to open called {what!r}: {', '.join(PLACES)}")


def open_terminal() -> None:
    """A terminal in the data folder where `kept` works: the app's folder on its PATH (from the source tree,
    `python -m kept` with src on PYTHONPATH)."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    if config.INSTALLED:
        env["PATH"] = f"{config.ROOT}{os.pathsep}{env.get('PATH', '')}"
        hint = "kept help"
    else:
        env["PYTHONPATH"] = str(config.PACKAGE_PARENT)
        hint = "python -m kept help"
    if sys.platform == "win32":
        subprocess.Popen(
            ["cmd", "/k", f"title kept data & echo kept's data folder. Try: {hint}"],
            cwd=str(config.DATA_DIR),
            env=env,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    else:
        subprocess.Popen(["x-terminal-emulator"], cwd=str(config.DATA_DIR), env=env)
