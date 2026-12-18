"""The data folder as the settings page shows it (D074, Q78): where it is, how much each part holds (backup,
rebuildable, downloadable), the models, and two ways in: Explorer, and a terminal there with `kept` on its PATH."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from kept.core import config, settings
from kept.steps import models

PARTS = (("backup", "copy it to back up: it cannot be made again"),
         ("rebuildable", "kept makes it again on its own"),
         ("downloadable", "fetched again when needed"))


def _size(folder: Path) -> int:
    total = 0
    for root, _, files in os.walk(folder):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def summary() -> dict[str, Any]:
    """The folder, each part's size, and each model's state and whether the settings need it."""
    need = models.needed(settings.load())
    return {
        "folder": str(config.DATA_DIR),
        "chosen": bool(config.chosen_data_folder()),
        "pending": config.pending_move(),
        "parts": [{"name": name, "about": about, "bytes": _size(config.DATA_DIR / name)} for name, about in PARTS],
        "models": [{"key": key, "title": m.title, "what": m.what, "bytes_total": m.size(), **models.state(m),
                    "needed": need.get(key, "")} for key, m in models.MODELS.items()],
    }


# What a move carries: the data's own parts (kept's home also holds run/, which stays with the program's user).
MOVED = ("backup", "rebuildable", "downloadable", "test", "README.txt")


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


def _move(source: Path, target: Path, say) -> None:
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


def move_pending(say=print) -> bool:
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
        subprocess.Popen(["cmd", "/k", f"title kept data & echo kept's data folder. Try: {hint}"],
                         cwd=str(config.DATA_DIR), env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        subprocess.Popen(["x-terminal-emulator"], cwd=str(config.DATA_DIR), env=env)
