"""The data folder as the settings page shows it (D074, Q78): where it is, how much each part holds (backup,
rebuildable, downloadable), the models, and two ways in: Explorer, and a terminal there with `kept` on its PATH."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import config, models, settings

PARTS = (("backup", "copy it to back up: it cannot be made again"),
         ("rebuildable", "Kept makes it again on its own"),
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
        "parts": [{"name": name, "about": about, "bytes": _size(config.DATA_DIR / name)} for name, about in PARTS],
        "models": [{"key": key, "title": m.title, "what": m.what, "bytes_total": m.size(), **models.state(m),
                    "needed": need.get(key, "")} for key, m in models.MODELS.items()],
    }


def open_folder() -> None:
    """The data folder in Explorer (the file manager elsewhere)."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(config.DATA_DIR)  # noqa: S606 (a folder: Explorer opens it)
    else:
        subprocess.Popen(["xdg-open", str(config.DATA_DIR)])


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
        subprocess.Popen(["cmd", "/k", f"title Kept data & echo Kept's data folder. Try: {hint}"],
                         cwd=str(config.DATA_DIR), env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        subprocess.Popen(["x-terminal-emulator"], cwd=str(config.DATA_DIR), env=env)
