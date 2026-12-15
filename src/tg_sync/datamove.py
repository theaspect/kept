"""Moving data into the layout of D074 (`kept move-data`): the repo's old layout (output/, tdlib-data/, secrets/,
settings.toml, logs/, third_party/models/ beside the code) into a data folder's backup/, rebuildable/ and
downloadable/ (Q80: moved, never copied: one copy of the login, ever).

Each piece is renamed (instant on the same disk; across disks it is copied, checked by size, then the source
removed). If anything fails half-way, what was moved is moved back. It refuses while serve runs (its agent answers)
or when the target already holds an archive.
"""

import logging
import os
import shutil
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path

from . import config

log = logging.getLogger(__name__)


class MoveError(Exception):
    pass


@dataclass(frozen=True)
class Move:
    source: Path
    target: Path
    what: str


def _sqlite(name: str) -> list[str]:
    return [name, name + "-wal", name + "-shm"]


def plan(old: Path, data: Path) -> list[Move]:
    """What moves where, for each environment (production, and the test servers' when present), and the shared
    pieces; only what exists."""
    moves: list[Move] = []

    def add(source: Path, target: Path, what: str) -> None:
        if source.exists():
            moves.append(Move(source, target, what))

    for suffix, base in (("", data), ("-test", data / "test")):
        output, tdlib = old / f"output{suffix}", old / f"tdlib-data{suffix}"
        backup, rebuild = base / "backup", base / "rebuildable"
        for name in _sqlite("archive.sqlite"):
            add(output / name, backup / name, "the archive")
        for name in _sqlite("media.sqlite"):
            add(output / name, backup / name, "small media")
        add(output / "media", backup / "media", "media files")
        for name in _sqlite("derived.sqlite"):
            add(output / name, rebuild / name, "the search index and other derived data")
        add(output / "viewer-cache.sqlite", rebuild / "viewer-cache.sqlite", "the viewer's cache")
        add(output / "backups", rebuild / "before-upgrade", "copies made before upgrades")
        add(output / "ocr-compare", rebuild / "ocr-compare", "the OCR comparison page")
        add(tdlib / "files", rebuild / "telegram-files", "TDLib's download cache")
        add(tdlib / "tdlib.log", data / "rebuildable" / "logs" / f"tdlib{suffix}-old.log", "TDLib's old log")
        if tdlib.exists():
            for item in sorted(tdlib.iterdir()):
                if item.name not in ("files", "tdlib.log"):
                    add(item, backup / "telegram" / item.name, "TDLib's database (the login)")
    add(old / "secrets" / "vault.json", data / "backup" / "secrets" / "vault.json", "the secret store")
    add(old / "settings.toml", data / "backup" / "settings.toml", "settings.toml")
    logs = old / "logs"
    if logs.exists():
        for item in sorted(logs.iterdir()):
            add(item, data / "rebuildable" / "logs" / item.name, "logs")
    models = old / "third_party" / "models"
    if models.exists():
        for item in sorted(models.iterdir()):
            add(item, data / "downloadable" / "models" / item.name, "models")
    return moves


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _move(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(source, target)  # the same disk: at once
        return
    except OSError as e:
        if getattr(e, "winerror", None) != 17 and e.errno != 18:  # 17 / EXDEV: another disk; anything else is real
            raise
    size = _size(source)
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)
    if _size(target) != size:
        raise MoveError(f"{source} was not copied whole to {target}")
    shutil.rmtree(source) if source.is_dir() else source.unlink()


def _messages(archive: Path) -> int:
    """How many messages an archive holds (0 for one Kept just made, or one that cannot be read as an archive)."""
    import sqlite3
    try:
        db = sqlite3.connect(f"file:{archive.as_posix()}?mode=ro", uri=True)
        try:
            return db.execute("SELECT count(*) FROM messages").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error:
        return 1  # unreadable: treated as holding something, never set aside


def _serve_running() -> bool:
    from . import agent
    return agent.client("move-data") is not None


def run(old: Path, data: Path, say=print) -> list[Move]:
    """Move everything; returns what moved. Raises MoveError (nothing changed) when it cannot start."""
    from . import units
    old, data = old.resolve(), data.resolve()
    if not config.legacy_layout(old):
        raise MoveError(f"{old} holds no data in the old layout (output\\archive.sqlite or tdlib-data\\td.binlog)")
    if _serve_running():
        raise MoveError("serve is running (its key agent answers): stop it, and any sync, first")
    if (data / "backup" / "archive.sqlite").exists():
        if _messages(data / "backup" / "archive.sqlite") or (data / "backup" / "telegram").exists():
            raise MoveError(f"{data} already holds an archive with messages, or a login: nothing was moved")
        aside = data.with_name(f"{data.name}.first-start-{datetime.now():%Y%m%d-%H%M%S}")
        os.rename(data, aside)  # Kept started once before the move: its empty folder kept aside, not deleted
        say(f"{data} held only the empty archive of a first start: set aside as {aside.name}")
    moves = plan(old, data)
    total = sum(_size(m.source) for m in moves)
    say(f"Moving {len(moves)} items ({units.size(total)}) from {old} to {data}")
    done: list[Move] = []
    try:
        for m in moves:
            _move(m.source, m.target)
            done.append(m)
            log.info("move-data: %s -> %s", m.source, m.target)
    except Exception as e:
        say(f"Stopped: {e}. Moving {len(done)} items back...")
        for m in reversed(done):
            try:
                _move(m.target, m.source)
            except Exception as back:  # left where it is, and said
                say(f"  could not move back {m.target}: {back}")
        raise MoveError(f"nothing is left half-moved unless listed above ({type(e).__name__}: {e})") from e
    for folder in (old / "output", old / "output-test", old / "tdlib-data", old / "tdlib-data-test", old / "secrets",
                   old / "logs"):
        _remove_if_empty(folder)
    write_readme(data)
    default = config.home().resolve() if config.INSTALLED else (config.ROOT / "dev-data").resolve()
    if data != default:  # noted where the program looks first (Q83)
        config.write_data_folder(data)
    groups: dict[str, int] = {}
    for m in done:
        groups[m.what] = groups.get(m.what, 0) + 1
    for what, count in groups.items():
        say(f"  {what}: {count} item{'s' if count != 1 else ''}")
    return done


def _remove_if_empty(folder: Path) -> None:
    if not folder.is_dir():
        return
    for sub in sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if sub.is_dir() and not any(sub.iterdir()):
            sub.rmdir()
    if not any(folder.iterdir()):
        folder.rmdir()


README = """Kept's data

backup\\        COPY THIS FOLDER to back up. It cannot be made again:
                 archive.sqlite      messages, their versions, your tags, notes and decisions
                 media.sqlite, media\\  pictures, videos and files (Telegram may have deleted them since)
                 telegram\\           TDLib's database: the account's login. A copy logs in as you; keep it private.
                 secrets\\vault.json  the secret store (sealed)
                 settings.toml       optional settings file
rebuildable\\   Kept makes these again on its own. Safe to delete (Kept must not be running):
                 the search index, OCR and descriptions, caches, TDLib's download cache, logs,
                 and copies of the archive made before upgrades.
downloadable\\  Fetched again when needed: the models (Whisper, embeddings, vision).
test\\          The same, for Telegram's test servers (--test), when used.

Kept chooses this folder in Settings (Data folder); the program itself lives elsewhere.
"""


def write_readme(data: Path) -> None:
    data.mkdir(parents=True, exist_ok=True)
    (data / "README.txt").write_text(README, encoding="utf-8")
