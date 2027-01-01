"""Does the data need an upgrade? The plan, and running it (70-RELEASES, D076, D064).

kept compares each data format of the data folder with the version this build writes (`formats()`):

- the same: nothing to do;
- the data's is older: the transitions from `kept.transitional` that lead to this build's, each after a backup;
- the data's is newer, or no transition leads from it: refused untouched, with what to do.

Every command makes the plan first (`__main__`); `kept upgrade --check` prints it and changes nothing. After a run
the data's record, crucial/kept.json, says which build wrote it last and in which formats. This module is the only one
that imports `kept.transitional`.
"""

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kept import transitional
from kept.core import build, config
from kept.keys import vault
from kept.store import archive

log = logging.getLogger("kept.upgrade")
RECORD_NAME = "kept.json"


class UpgradeRefused(Exception):
    """The data cannot be brought to this build's formats: why, and what to do. Nothing was changed."""


@dataclass(frozen=True)
class Step:
    format: str
    have: Any  # the data's version (None: there is no such data yet)
    want: Any  # this build's
    action: str  # "none", "create", "migrate", "note", "refuse"
    detail: str

    def line(self) -> str:
        return f"{self.format}: {self.detail}"


def record_path() -> Path:
    return config.crucial_dir() / RECORD_NAME


def read_record() -> dict[str, Any]:
    try:
        return json.loads(record_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _archive_version() -> int | None:
    if not archive.path().exists():
        return None
    db = sqlite3.connect(f"file:{archive.path().as_posix()}?mode=ro", uri=True)
    try:
        return db.execute("PRAGMA user_version").fetchone()[0]
    finally:
        db.close()


def _vault_version() -> int | None:
    try:
        return int(json.loads(vault.path().read_text(encoding="utf-8")).get("version", 0))
    except (OSError, ValueError):
        return None


def _numbered(name: str, have: int | None, want: int, steps: dict[int, Any], what: str) -> Step:
    if have is None:
        return Step(name, None, want, "create", f"none yet: made at {want} when first needed")
    if have == want:
        return Step(name, have, want, "none", f"{have}, current")
    if have > want:
        return Step(name, have, want, "refuse", f"{have} is newer than this kept's {want}: update kept to open it")
    missing = [n for n in range(have + 1, want + 1) if n not in steps]
    if missing:
        return Step(
            name,
            have,
            want,
            "refuse",
            f"{have} cannot be upgraded to {want} by this version (no "
            f"transition to {missing[0]}): upgrade through an earlier kept first",
        )
    return Step(name, have, want, "migrate", f"{have} -> {want}: {what}")


def formats() -> dict[str, Any]:
    """The version of each data format this build writes (and reads; older ones it upgrades): the archive's and the
    secret store's, then each module's own (its `formats` service: Telegram's TDLib database, say). Here, not in
    core/build.py: the upgrade is what knows the store and the vault (lean core item 19, D157)."""
    from kept.core import registry
    from kept.keys import vault
    from kept.store import archive

    found: dict[str, Any] = {"archive": archive.SCHEMA_VERSION, "vault": vault.FORMAT}
    for own in registry.services("formats"):
        found.update(own())
    return found


def plan() -> list[Step]:
    """One step per data format, from what the data folder holds now (read only). A data folder still in its old
    layout says so alone: its formats are read once it is moved (prepare_folders)."""
    transitional.load()
    from kept.transitional import folders_levels

    if folders_levels.roots(config.DATA_DIR):
        return [
            Step("data folder", "backup, rebuildable", "levels", "migrate", "laid out by level: crucial, media, "
                 "costly, rebuildable, downloadable, scratch; its formats are checked after it")
        ]  # fmt: skip
    wanted = formats()
    steps = [
        _numbered(
            "archive",
            _archive_version(),
            wanted["archive"],
            transitional.ARCHIVE,
            "the archive is copied to scratch/before-upgrade first",
        ),
        _numbered("vault", _vault_version(), wanted["vault"], transitional.VAULT, "the secret store's format"),
    ]
    had = read_record().get("formats", {}).get("tdlib")
    if had and wanted["tdlib"] and had != wanted["tdlib"] and config.TDLIB_DIR.exists():
        steps.append(
            Step(
                "tdlib",
                had,
                wanted["tdlib"],
                "note",
                f"{had} -> {wanted['tdlib']}: TDLib upgrades its database itself when it opens it (one way)",
            )
        )
    else:
        steps.append(Step("tdlib", had, wanted["tdlib"], "none", wanted["tdlib"] or "not loaded here"))
    return steps


def _migrate_archive(have: int, want: int) -> None:
    """The archive's transitions, each once and in its own transaction, after a backup; two processes starting at
    once do not apply one twice."""
    db = sqlite3.connect(f"file:{archive.path().as_posix()}", uri=True)
    try:
        db.execute("PRAGMA busy_timeout = 30000")
        archive._attach(db, readonly=False)
        archive.backup(db, f"upgrading it from schema {have} to {want}")
        db.isolation_level = None
        for number in range(have + 1, want + 1):
            if archive._schema(db) >= number:  # another process applied it while we were starting
                continue
            step = transitional.ARCHIVE[number]
            try:
                if callable(step):
                    db.execute("BEGIN IMMEDIATE")
                    step(db)
                    db.execute(f"PRAGMA user_version = {number}")
                    db.execute("COMMIT")
                else:
                    db.executescript(f"BEGIN IMMEDIATE; {step}; PRAGMA user_version = {number}; COMMIT;")
            except Exception:  # a function's own error (bad JSON) as well as SQLite's: nothing of it stays
                if db.in_transaction:
                    db.rollback()
                if archive._schema(db) >= number:  # it raced us and won: the transition is there
                    continue
                raise
            log.info("archive upgraded to schema %d", number)
        _compact(db)
    finally:
        db.close()


def _compact(db: sqlite3.Connection) -> None:
    """The archive's file, and derived.sqlite's, shrunk when an upgrade freed a fifth of it or more (archive 62 moved
    the projections, 340 MB, to costly/; archive 66 the vectors and faces, about 2 GB: the levels' sizes say so at
    once). VACUUM rewrites the file: a minute for 2 GB."""
    for schema, name in (("main", "archive"), ("derived", "derived.sqlite")):
        pages, free = (db.execute(f"PRAGMA {schema}.{p}").fetchone()[0] for p in ("page_count", "freelist_count"))
        if not pages or free * 5 < pages:
            continue
        log.info("%s: %d of its %d pages freed by the upgrade; the file is made smaller", name, free, pages)
        try:
            db.execute(f"VACUUM {schema}")
        except sqlite3.Error as e:  # derived.sqlite holding a vec1 table without vec1 loaded: left as it is
            log.warning("%s not made smaller: %s", name, e)


def _migrate_vault(have: int, want: int) -> None:
    data = json.loads(vault.path().read_text(encoding="utf-8"))
    for number in range(have + 1, want + 1):
        data = transitional.VAULT[number](data)
        data["version"] = number
    temp = vault.path().with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, vault.path())
    log.info("secret store upgraded to format %d", want)


def write_record() -> None:
    """crucial/kept.json: the build that last opened the data, and its formats."""
    if not config.crucial_dir().exists():
        return
    record = {"written_by": build.identity()["build"], "formats": formats()}
    if read_record() == record:
        return
    temp = record_path().with_suffix(".tmp")
    temp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(temp, record_path())


def prepare_folders(say: Callable[[str], object] = print) -> bool:
    """The data folder's layout brought to this build's, before anything opens the data or the log (D254): whether
    anything moved. UpgradeRefused when an older kept still has it open: nothing was moved."""
    transitional.load()
    moved = False
    for move in transitional.FOLDERS:
        try:
            moved = move(config.DATA_DIR, say) or moved
        except Exception as e:  # StillRunning, or a file in the way: what to do
            raise UpgradeRefused(f"the data folder was not laid out by level: {e}; stop kept from its tray icon "
                                 "and start it again") from e  # fmt: skip
    return moved


def prepare(say: Callable[[str], object] = print) -> list[Step]:
    """Make the plan and run it: refused steps raise UpgradeRefused (nothing changed); migrations run; the record
    is written. Returns the plan."""
    steps = plan()
    refused = [s for s in steps if s.action == "refuse"]
    if refused:
        raise UpgradeRefused("; ".join(s.line() for s in refused))
    for step in steps:
        if step.action == "migrate":
            say(f"Upgrading the {step.format}: {step.detail}")
            if step.format == "archive":
                _migrate_archive(step.have, step.want)
            elif step.format == "vault":
                _migrate_vault(step.have, step.want)
        elif step.action == "note":
            log.info("upgrade: %s", step.line())
    write_record()
    return steps
