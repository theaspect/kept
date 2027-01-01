"""Backup (45-TRANSLATION step 5b.4, Q300 "a", Q301 "a", D260): the levels chosen in Settings > Backup copied into one
mirror folder, laid out as the data folder is, and updated in place at each run.

- **What:** `crucial` (the archive, settings, the secret store sealed as it is, kept's record and logs of what it
  changed in Telegram; never Telegram's login, `crucial/telegram/`: a copy of it logs in as the user, Q85), `media`
  (media.sqlite and the stored files on this PC; those on the other disk are that disk's to back up), `costly` (the
  projections, the vectors, the faces). Never the rebuildable, downloadable or scratch levels: kept makes or fetches
  them again.
- **A database** is copied by SQLite's backup, consistent while kept runs, into a `.tmp` beside its copy, which it then
  replaces; one unchanged since the last run (its file and its `-wal` the same size and time) is not copied again.
- **A stored file** is copied when the mirror lacks it (or holds another size), its SHA-256 checked as it is copied
  against its name: a copy that does not match is not kept, and said. A file kept no longer holds stays in the mirror
  and is counted.
- **When:** on demand (`kept backup run`, the job Back up) and on the Jobs page's schedule when the user sets one
  (Q301: off by default); `kept-backup.json` in the mirror says when each part was copied.
"""

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core import config

log = logging.getLogger("kept.backup")

MANIFEST = "kept-backup.json"
LEVELS = ("crucial", "media", "costly")
LOGIN = "telegram"  # crucial/telegram/: TDLib's database, the account's login: never copied (Q85)
CHUNK = 1 << 20
README = """A copy of kept's data folder: its precious levels, made by kept's Backup (Settings > Backup).

crucial\\   the archive, settings, the secret store (sealed as it is)
media\\     the stored pictures, videos and files on that PC
costly\\    translations, text in pictures, speech, the search index by meaning, the faces

To restore: stop kept, copy these folders into the data folder (Settings > Data and models shows where), start kept.
Telegram's login is never copied: log in again. kept-backup.json says when each part was copied.
"""


@dataclass(frozen=True)
class BackupSettings:
    """Backup (backup.py)."""

    folder: str = ""  # the mirror: "" none yet
    crucial: bool = True
    media: bool = True
    costly: bool = True


def parse_settings(values: dict[str, Any]) -> BackupSettings:
    d = BackupSettings()
    return BackupSettings(
        folder=str(values.get("folder", d.folder)).strip().rstrip("\\/"),
        **{level: bool(values.get(level, getattr(d, level))) for level in LEVELS},
    )


def levels(rules: BackupSettings) -> list[str]:
    return [level for level in LEVELS if getattr(rules, level)]


# ---------------------------------------------------------------- what is copied


@dataclass(frozen=True)
class Item:
    rel: str  # its path under the data folder, with forward slashes: the same under the mirror
    source: Path
    kind: str  # "db" (SQLite's backup), "file" (copied, small), "stored" (a stored file: its hash checked)
    size: int
    sha256: str = ""


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _rel(path: Path) -> str:
    return path.relative_to(config.DATA_DIR).as_posix()


def _walk(folder: Path, skip: tuple[str, ...] = ()) -> Iterator[Path]:
    if not folder.is_dir():
        return
    for root, dirs, files in os.walk(folder):
        here = Path(root)
        dirs[:] = [d for d in dirs if here / d not in {folder / s for s in skip}]
        for name in files:
            yield here / name


def _plain(path: Path) -> bool:
    return not path.name.endswith(("-wal", "-shm", "-journal", ".tmp"))


def items(db: sqlite3.Connection, chosen: list[str]) -> tuple[list[Item], int]:
    """What the levels chosen hold, and how many stored files are on the other disk (not copied here)."""
    found: list[Item] = []
    if "crucial" in chosen:
        for base in dict.fromkeys([config.shared_crucial_dir(), config.crucial_dir()]):  # the test servers' too
            for path in _walk(base, skip=(LOGIN,)):
                if _plain(path):
                    kind = "db" if path.suffix == ".sqlite" else "file"
                    found.append(Item(_rel(path), path, kind, _size(path)))
    away = 0
    if "media" in chosen:
        media_db = config.media_level_dir() / "media.sqlite"
        found.append(Item(_rel(media_db), media_db, "db", _size(media_db)))
        from kept.store import media

        for sha, ext, size, place in db.execute(
            "SELECT sha256, extension, size, place FROM media WHERE storage = 'file'"
        ):
            if place:
                away += 1
                continue
            path = media.external_path(sha, ext)
            found.append(Item(_rel(path), path, "stored", size, sha))
    if "costly" in chosen:
        for path in sorted(config.costly_dir().glob("*.sqlite")):
            found.append(Item(_rel(path), path, "db", _size(path)))
    return found, away


# ---------------------------------------------------------------- the mirror


class Refused(ValueError):
    """The mirror cannot be used: why, in words."""


def mirror(rules: BackupSettings) -> Path:
    """The mirror folder, made when missing; Refused when there is none, or it is inside the data folder or holds it."""
    if not rules.folder:
        raise Refused("no backup folder yet: Settings > Backup")
    target = Path(rules.folder)
    data = config.DATA_DIR.resolve()
    there = target.resolve()
    if there == data or data in there.parents or there in data.parents:
        raise Refused(f"{target} is the data folder, inside it or around it: choose a folder apart (another disk)")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Refused(f"{target} cannot be made or reached: {e}") from None
    return target


def manifest(target: Path) -> dict[str, Any]:
    try:
        return json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(target: Path, record: dict[str, Any]) -> None:
    temp = target / (MANIFEST + ".tmp")
    temp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(temp, target / MANIFEST)


def _signature(path: Path) -> list[int]:
    """A database's state as its files show it: changed when it or its -wal was written."""
    out = []
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            st = p.stat()
            out += [st.st_size, st.st_mtime_ns]
        except OSError:
            out += [0, 0]
    return out


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def copy_db(source: Path, destination: Path, said: Callable[[int, int], None] = lambda got, of: None) -> None:
    """A consistent copy of a database while others write it, put in place whole. SQLite's backup in one step: one
    read of one snapshot (writers go on; the -wal grows meanwhile). In parts, a write by another connection between two
    parts starts it again from the first page: media.sqlite's 7.4 GB never finished while the move and a sync wrote it
    (2027-01-01). Its bytes so far are said from the copy's size, every second, by a watcher ended with the copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".tmp")
    temp.unlink(missing_ok=True)
    total = _size(source)
    done = threading.Event()

    def watch() -> None:
        while not done.wait(1.0):
            said(min(_size(temp), total), total)

    watcher = threading.Thread(target=watch, name="backup-progress", daemon=True)
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(temp)
    watcher.start()
    try:
        src.backup(dst)  # pages=-1: every page in one step
    finally:
        done.set()
        watcher.join(timeout=5)
        dst.close()
        src.close()
    os.replace(temp, destination)


def copy_checked(source: Path, destination: Path, sha256: str, said: Callable[[int], None]) -> bool:
    """A stored file copied, hashed as it goes: kept only when its hash is its name's. False when it differs."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".tmp")
    digest = hashlib.sha256()
    got = 0
    with source.open("rb") as inp, temp.open("wb") as out:
        while chunk := inp.read(CHUNK):
            digest.update(chunk)
            out.write(chunk)
            got += len(chunk)
            said(got)
    if sha256 and digest.hexdigest() != sha256:
        temp.unlink(missing_ok=True)
        return False
    os.replace(temp, destination)
    return True


def _present(target: Path, rels: list[str]) -> dict[str, int]:
    """The mirror's files under the folders these paths are in, by path: one listing, not a look per file."""
    tops = {rel.split("/files/")[0] + "/files" for rel in rels if "/files/" in rel}
    found: dict[str, int] = {}
    for top in tops:
        for path in _walk(target / top):
            if _plain(path):
                found[path.relative_to(target).as_posix()] = _size(path)
    return found


@dataclass
class Result:
    counts: Counter[str] = field(default_factory=Counter)
    bytes: int = 0
    away: int = 0
    extra: int = 0  # stored files in the mirror kept holds no longer
    mismatched: list[str] = field(default_factory=list)


def run(db: sqlite3.Connection, rules: BackupSettings, say: Callable[[str], object] = print) -> Result:
    """The backup, as the module's docstring says."""
    from kept.core import build
    from kept.core.progress import Progress

    target = mirror(rules)
    chosen = levels(rules)
    if not chosen:
        raise Refused("no level chosen: Settings > Backup")
    found, away = items(db, chosen)
    record = manifest(target)
    copied = record.get("databases", {})
    present = _present(target, [i.rel for i in found if i.kind == "stored"])
    todo = [
        i
        for i in found
        if i.kind == "file"
        or (i.kind == "db" and copied.get(i.rel, {}).get("signature") != _signature(i.source))
        or (i.kind == "stored" and present.get(i.rel) != i.size)
    ]
    result = Result(away=away)
    result.counts["unchanged"] = len(found) - len(todo)
    wanted = {i.rel for i in found if i.kind == "stored"}
    result.extra = sum(1 for rel in present if rel not in wanted)
    (target / "README.txt").write_text(README, encoding="utf-8")
    progress = Progress("backup", total=len(todo), unit="files", phase="copying",
                        total_bytes=sum(i.size for i in todo))  # fmt: skip
    started = time.monotonic()
    for item in todo:
        destination = target / item.rel
        try:
            if item.kind == "db":
                signature = _signature(item.source)  # before the copy: a write during it copies it again next time
                copy_db(item.source, destination, lambda got, of, i=item: progress.current_file(i.rel, got, of))
                copied[item.rel] = {"signature": signature, "copied_at": _now()}
                _save(target, {**record, "databases": copied})
            elif item.kind == "stored":
                if not copy_checked(item.source, destination, item.sha256,
                                    lambda got, i=item: progress.current_file(i.rel, got, i.size)):  # fmt: skip
                    result.mismatched.append(item.rel)
                    say(f"not copied, its contents differ from its name (damaged on this PC?): {item.rel}")
                    progress.update(1, failed=1)
                    continue
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                temp = destination.with_name(destination.name + ".tmp")
                temp.write_bytes(item.source.read_bytes())
                os.replace(temp, destination)
        except OSError as e:
            log.warning("backup: %s not copied: %s", item.rel, e)
            say(f"not copied ({e}): {item.rel}")
            result.counts["failed"] += 1
            progress.update(1, failed=1)
            continue
        result.counts[item.kind] += 1
        result.bytes += item.size
        progress.update(1, kept=1, bytes=item.size)
    progress.finish()
    _save(
        target,
        {
            **record,
            "databases": copied,
            "made_by": build.identity()["build"],
            "at": _now(),
            "levels": chosen,
            "took_seconds": round(time.monotonic() - started),
        },
    )
    return result


def status(db: sqlite3.Connection, rules: BackupSettings) -> dict[str, Any]:
    """When the mirror was last brought up to date, and what changed here since: the databases written since their
    copy, the stored files kept since (by the media's times, without a look at the mirror)."""
    if not rules.folder:
        return {"state": "off"}
    target = Path(rules.folder)
    record = manifest(target) if target.exists() else {}
    if not record.get("at"):
        return {"state": "never", "folder": rules.folder}
    copied = record.get("databases", {})
    changed = []
    for level in levels(rules):
        bases = {
            "crucial": [config.crucial_dir() / "archive.sqlite"],
            "media": [config.media_level_dir() / "media.sqlite"],
            "costly": sorted(config.costly_dir().glob("*.sqlite")),
        }[level]
        changed += [_rel(p) for p in bases if copied.get(_rel(p), {}).get("signature") != _signature(p)]
    newer = 0
    if rules.media:
        newer = db.execute(
            "SELECT count(*) FROM media WHERE storage = 'file' AND place = '' AND created_at > ?", (record["at"],)
        ).fetchone()[0]
    return {"state": "done", "folder": rules.folder, "at": record["at"], "changed": changed, "new_files": newer,
            "levels": record.get("levels", [])}  # fmt: skip
