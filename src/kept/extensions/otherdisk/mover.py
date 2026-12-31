"""Moving the stored files to the other disk and back (D256): one file at a time, the biggest first.

Each file goes where Settings, Media storage puts it: the other disk's folder when it is chosen and the file is among
those that move (every file beside the archive, those over a size, or videos), else this PC. A move copies the file
to `<name>.part` there (at the speed cap, if any), checks it (its SHA-256 worked out on the other disk over SSH, else
read back and worked out here), renames it into place, records the file's new place, and only then deletes the old
copy. Stopped anywhere, the next run goes on: a file already in place and checked is not copied again. A folder that
does not answer leaves its files for later, never failed.
"""

import hashlib
import logging
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.store import media, otherdisk

if TYPE_CHECKING:
    from kept.core.settings import MediaSettings
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.otherdisk")

CHUNK = 4 << 20


def wanted(rules: "MediaSettings", size: int, mime: str) -> str:
    """Where a file beside the archive belongs now: the other disk's folder, or '' for this PC."""
    if not rules.elsewhere:
        return ""
    if rules.elsewhere_files == "videos" and not (mime or "").lower().startswith("video/"):
        return ""
    if rules.elsewhere_files == "bigger" and size <= rules.elsewhere_bigger_mb * 1_000_000:
        return ""
    return rules.elsewhere


def hash_here(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


Runner = otherdisk.Runner
_run = otherdisk._run
ssh_client = otherdisk.ssh_client


def check(
    rules: "MediaSettings", place: str, sha256: str, extension: str, path: Path, size: int, run: Runner = _run
) -> str:
    """Why the copy at `path` (under `place`'s folder) is not the file, or "" when it is: its size, then its SHA-256,
    worked out on the other disk when SSH is set up and the copy is there, else read here."""
    try:
        if path.stat().st_size != size:
            return f"the copy has {path.stat().st_size} bytes, the file {size}"
    except OSError as e:
        return f"the copy cannot be read: {e}"
    rel = media.place_relative(sha256, extension) + path.name[len(sha256 + extension.lower()) :]  # a .part
    digest = otherdisk.hashes_over_ssh(rules, [(rel, size)], run).get(rel, "") if place else ""
    if not digest:
        digest = hash_here(path)
    return "" if digest == sha256 else "the copy's SHA-256 is not the file's"


BUSY_SECONDS = 600.0


class MoveStep:
    """Each stored file beside the archive moved to where Settings, Media storage puts it (D256), checked before the
    old copy goes."""

    name, phase, unit, batch = "other-disk", "moving files to the other disk", "files", 1
    uses: tuple[str, ...] = ()
    power = "low"
    # alongside the other steps (pipeline): it uses no graphics card nor processors, so it neither waits for a step
    # going first nor holds one back; a file a step still works on waits for that step alone (elsewhere_after_steps)
    alongside = True
    doctor = "Stored files not yet where Settings, Media storage puts them"
    accepts, produces = (), ()

    def __init__(
        self,
        rules: "MediaSettings",
        run: Runner = _run,
        sleep: Callable[[float], None] = time.sleep,
        busy: "Callable[[sqlite3.Connection], set[str]] | None" = None,
    ) -> None:
        self.rules, self.run, self.sleep = rules, run, sleep
        self.busy = busy  # the files (sha256) a step still has work for: they wait (elsewhere_after_steps)
        self._busy: tuple[float, set[str]] | None = None

    def waiting(self, db: sqlite3.Connection) -> set[str]:
        """The files that wait on this PC for a step's work, worked out at most every BUSY_SECONDS (each step's own
        look at what it has left)."""
        if not (self.busy and self.rules.elsewhere_after_steps):
            return set()
        now = time.monotonic()
        if self._busy is None or now - self._busy[0] > BUSY_SECONDS:
            self._busy = (now, self.busy(db))
        return self._busy[1]

    def pending(self, db: sqlite3.Connection) -> list["Work"]:
        from kept.steps.pipeline import Work

        found = []
        waiting = self.waiting(db)
        for sha256, extension, size, mime, place in db.execute(
            "SELECT sha256, extension, size, mime, place FROM media WHERE storage = 'file' ORDER BY size DESC"
        ):
            to = wanted(self.rules, size, mime)
            if to == place or not (otherdisk.reachable(place) and otherdisk.reachable(to)):
                continue
            if to and sha256 in waiting:  # a step still works on it here (coming back, it never waits)
                continue
            found.append(Work(sha256, (extension, place, to, size)))
        return found

    def message_share(self, db: sqlite3.Connection) -> float | None:
        """The ring (Q118): of the bytes that belong on the other disk, the share there already; None when none
        does (named as the other steps' share in messages, its unit the byte)."""
        due = there = 0
        for size, mime, place in db.execute("SELECT size, mime, place FROM media WHERE storage = 'file'"):
            to = wanted(self.rules, size, mime)
            if not to:
                continue
            due += size
            there += size if place == to else 0
        return there / due if due else None

    def _copy(self, source: Path, target: Path) -> None:
        """`source` to `target` in chunks, at most elsewhere_max_mbps a second."""
        cap = self.rules.elsewhere_max_mbps * 1_000_000
        target.parent.mkdir(parents=True, exist_ok=True)
        began, sent = time.monotonic(), 0
        with source.open("rb") as src, target.open("wb") as dst:
            while chunk := src.read(CHUNK):
                dst.write(chunk)
                sent += len(chunk)
                if cap:
                    ahead = sent / cap - (time.monotonic() - began)
                    if ahead > 0:
                        self.sleep(ahead)

    def move(self, sha256: str, extension: str, place: str, to: str, size: int) -> str:
        """One file copied to its new place and checked there: "" when it is in place, else why not."""
        source = media.file_path(sha256, extension, place)
        target = media.file_path(sha256, extension, to)
        if target.is_file() and not check(self.rules, to, sha256, extension, target, size, self.run):
            return ""  # in place already, checked: an earlier run stopped before recording it
        if not source.is_file():
            return f"{source} is not there"
        part = target.with_name(target.name + ".part")
        try:
            self._copy(source, part)
            if problem := check(self.rules, to, sha256, extension, part, size, self.run):
                part.unlink(missing_ok=True)
                return problem
            os.replace(part, target)
        except OSError as e:
            part.unlink(missing_ok=True)
            return f"copying it failed: {e}"
        return ""

    def process(self, db: sqlite3.Connection, batch: list["Work"]) -> list["Done"]:
        from kept.steps.pipeline import Done

        found = []
        for work in batch:
            extension, place, to, size = work.payload
            problem = self.move(work.key, extension, place, to, size)
            if problem and not (otherdisk.reachable(place, fresh=True) and otherdisk.reachable(to, fresh=True)):
                log.info("other disk: a folder stopped answering; %s waits for it", work.key[:12])
                found.append(Done(work.key))  # away: left for later, not failed
                continue
            found.append(Done(work.key, error=problem) if problem else Done(work.key, (place, to, extension)))
        return found

    def keep(self, db: sqlite3.Connection, done: list["Done"]) -> None:
        """Each moved file's new place recorded, then its old copy deleted (only once the record holds)."""
        moved: list[tuple[str, Any]] = [(d.key, d.result) for d in done if d.result and not d.error]
        for sha256, (place, to, _) in moved:
            db.execute("UPDATE media SET place = ? WHERE sha256 = ? AND place = ?", (to, sha256, place))
        db.commit()
        for sha256, (place, to, extension) in moved:
            if media.place_of(db, sha256) != to:  # moved again meanwhile, or gone: its copies stay
                continue
            try:
                media.file_path(sha256, extension, place).unlink(missing_ok=True)
            except OSError as e:  # held open (a viewer playing it): it stays; moving the file back reuses it
                log.warning("other disk: the old copy of %s stays for now: %s", sha256[:12], e)
