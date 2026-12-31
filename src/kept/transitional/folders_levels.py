"""The data folder by level (45-TRANSLATION step 5b, Q302 "a", D254): `backup/` and `rebuildable/` become a folder
for each level of what losing it costs, `crucial/` (the archive, the record, settings, the secret store, the login,
the relink log), `media/` (media.sqlite, the stored files in `files/`), `rebuildable/` (derived.sqlite, the search
caches, Compare's), and `scratch/` (temp files, live state, logs, the viewer's cache, Telegram's downloads, the copies
before upgrades); `costly/` starts empty. Moved once, by renames on the same disk (seconds, whatever the size), when
kept starts and before anything opens the data: in the data folder and in `test/`. An older kept still running holds
the archive, and the move is refused untouched; one stopped half way finishes at the next start.

- From: `backup/` and `rebuildable/` (1.3.0). To: the six levels' folders.
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import os
from collections.abc import Callable
from pathlib import Path

from kept.transitional import FOLDERS

_SIDES = ("", "-wal", "-shm")

# (old, new) under an environment's folder, the archive first: a kept still running holds it open and refuses the
# rename, so nothing else moves
MOVES: tuple[tuple[str, str], ...] = (
    *((f"backup/archive.sqlite{s}", f"crucial/archive.sqlite{s}") for s in _SIDES),
    *((f"backup/media.sqlite{s}", f"media/media.sqlite{s}") for s in _SIDES),
    *((f"rebuildable/viewer-cache.sqlite{s}", f"scratch/viewer-cache.sqlite{s}") for s in _SIDES),
    ("backup/kept.json", "crucial/kept.json"),
    ("backup/telegram", "crucial/telegram"),
    ("backup/relink", "crucial/relink"),
    ("backup/secrets", "crucial/secrets"),
    ("backup/settings.toml", "crucial/settings.toml"),
    ("backup/media", "media/files"),
    *(
        (f"rebuildable/{name}", f"scratch/{name}")
        for name in (
            "before-upgrade",
            "logs",
            "run",
            "live",
            "temp",
            "tmp",
            "telegram-files",
            "ocr-compare",
            "doctor.json",
            "failures.json",
            "failures.lock",
            "limits.json",
            "limits.lock",
            "users.json",
            "users.lock",
        )
    ),
)


class StillRunning(Exception):
    """An older kept has the data open: stop it, then start kept again. Nothing was moved."""


def roots(data: Path) -> list[Path]:
    """The environments' folders still in the old layout: the data folder, and test/ for the test servers."""
    return [root for root in (data, data / "test") if (root / "backup").is_dir()]


def _alive(info: Path) -> bool:
    from kept.core import processes

    try:
        return processes.running(int(json.loads(info.read_text(encoding="utf-8"))["pid"]))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _move(root: Path, old: str, new: str) -> bool:
    source, target = root / old, root / new
    if not source.exists():
        return False
    if target.exists():
        raise FileExistsError(
            f"both {source} and {target} exist: kept moves neither; keep the right one and start again"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(source, target)
    except PermissionError as e:
        raise StillRunning(f"{source} is open in another program (an older kept?)") from e
    return True


def move(data: Path, say: Callable[[str], object]) -> bool:
    """Every environment's folder into its levels; whether anything moved. StillRunning when an older kept runs."""
    pending = roots(data)
    if not pending:
        return False
    for root in pending:
        for info in (root / "rebuildable" / "run" / "agent.json", root / "rebuildable" / "run" / "serve.json"):
            if _alive(info):
                raise StillRunning("an older kept is running")
    for root in pending:
        say(f"The data folder {root} is laid out by level (crucial, media, costly, rebuildable, downloadable, scratch)")
        for old, new in MOVES:
            _move(root, old, new)
        for left in sorted((root / "backup").iterdir()):  # whatever else it held: backed up, so crucial
            _move(root, f"backup/{left.name}", f"crucial/{left.name}")
        (root / "backup").rmdir()
        for level in ("crucial", "media", "costly", "rebuildable", "scratch"):
            (root / level).mkdir(exist_ok=True)
    return True


FOLDERS.append(move)
