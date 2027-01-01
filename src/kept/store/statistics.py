"""The Statistics page's numbers (Q303 "a", D261): what kept holds, what is left, where it lies, what it saved.

Two kinds. **Live**, read at each request and cheap: each source's chats, messages, versions and files (from the
status numbers, store/status.py), where the stored files are (this PC and the other disk, by the media's indexes,
with each disk's free space), the levels' folders and each database file, and what is left (the Doctor's last
count, with its time). **Counted**, too slow for a request (the media's rows, every projection, every file's
messages: 0.3 to 1.7 s each on the user's archive): counted in the background into `scratch/statistics.json` with its
time, again on the page's Recount or when it is an hour old; the page says when it was counted.
"""

import json
import logging
import shutil
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from kept.core import config

log = logging.getLogger("kept.statistics")

STALE = timedelta(hours=1)  # a count older than this is made again when the page asks


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------- live


def sources(chats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each source's chats, messages, versions, pictures, videos, files and stored bytes, from the status numbers'
    chats (their source by their id's band, D217), the busiest first."""
    from kept.core import registry
    from kept.store import items

    titles = {p.name: p.title for p, _ in registry.contributors(items.CHATS)}
    found: dict[str, dict[str, Any]] = {}
    for c in chats:
        name = items.source_of_chat(c["chat_id"])
        s = found.setdefault(name, {"source": name, "title": titles.get(name, name.title()), "chats": 0,
                                    "messages": 0, "versions": 0, "images": 0, "videos": 0, "files": 0,
                                    "stored_mb": 0.0})  # fmt: skip
        s["chats"] += 1
        for key in ("messages", "versions", "images", "videos", "files", "stored_mb"):
            s[key] += c.get(key) or 0
    return sorted(found.values(), key=lambda s: -s["messages"])


def _free(folder: str | Path) -> int | None:
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def places(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Where the stored files beside the database are: this PC, and each other disk (D256), count and bytes, with the
    disk's free space when it answers (an away share is never asked: it can hang for seconds)."""
    from kept.store import otherdisk

    here = db.execute(
        "SELECT count(*), coalesce(sum(size), 0) FROM media INDEXED BY media_here WHERE storage = 'file' AND place = ''"
    ).fetchone()
    found = [{"place": "", "title": "This PC", "files": here[0], "bytes": here[1], "free": _free(config.DATA_DIR),
              "reachable": True}]  # fmt: skip
    for place, files, size in db.execute(
        "SELECT place, count(*), coalesce(sum(size), 0) FROM media INDEXED BY media_by_place WHERE place != '' "
        "GROUP BY place"
    ):
        reachable = otherdisk.reachable(place)
        found.append({"place": place, "title": place, "files": files, "bytes": size,
                      "free": _free(place) if reachable else None, "reachable": reachable})  # fmt: skip
    return found


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def databases() -> list[dict[str, Any]]:
    """Each database file kept has, with its -wal: its level, its path under the level, its bytes. The levels holding
    databases, subfolders too (the search queries, Compare's files), and the viewer's cache in scratch."""
    found = []
    levels = {"crucial": config.crucial_dir(), "media": config.media_level_dir(), "costly": config.costly_dir(),
              "rebuildable": config.rebuild_dir(), "scratch": config.scratch_dir()}  # fmt: skip
    for level, folder in levels.items():
        # a level's own files and its subfolders' (the search queries, Compare's), never deeper: media's files/ holds
        # tens of thousands of stored files, and walking them made the page wait 14 s (2027-01-01, 87-SLOW-PLACES)
        deeper = level in ("costly", "rebuildable")
        paths = [*folder.glob("*.sqlite"), *(folder.glob("*/*.sqlite") if deeper else [])]
        for path in sorted(paths):
            if level == "scratch" and path.name != "viewer-cache.sqlite":
                continue  # the copies before upgrades are not kept's databases
            wal = _size(path.with_name(path.name + "-wal"))
            found.append(
                {"level": level, "name": path.relative_to(folder).as_posix(), "bytes": _size(path), "wal": wal}
            )
    return found


def left() -> dict[str, Any]:
    """What is left, from the Doctor's last count (runs/doctor.py, scratch/doctor.json): each kind with its count or
    why it waits; {} before the Doctor ever counted."""
    from kept.runs import doctor

    report = doctor.load()
    if not report:
        return {}
    kinds = [
        {key: k.get(key) for key in ("key", "what", "unit", "plural", "total", "note", "fix")}
        for k in report.get("kinds", [])
        if k.get("total") or k.get("note")
    ]
    return {"checked_at": report.get("checked_at"), "kinds": kinds}


# ---------------------------------------------------------------- counted


def counted_path() -> Path:
    return config.scratch_dir() / "statistics.json"


def count(db: sqlite3.Connection) -> dict[str, Any]:
    """The slow numbers: the stored files by how they are kept, the projections by kind and producer (the vectors
    and the faces beside them), and what deduplication saved: a file kept once however many messages hold it, each
    further message saving its size."""
    started = time.monotonic()
    storage = [
        {"storage": s, "files": n, "bytes": b or 0}
        for s, n, b in db.execute("SELECT storage, count(*), sum(size) FROM media GROUP BY storage ORDER BY storage")
    ]
    projections = [
        {"kind": k, "producer": p, "count": n}
        for k, p, n in db.execute(
            "SELECT kind, producer, count(*) FROM projections WHERE status = 'ok' GROUP BY kind, producer "
            "ORDER BY kind, count(*) DESC"
        )
    ]
    from kept.core import registry

    made = []  # what each module made, as it counts it (only a module reads its own tables, Q117)
    for counts in registry.services("statistics-counts"):
        try:
            made += counts(db)
        except sqlite3.Error as e:  # its file is not there (a reader attaches only what exists)
            log.info("statistics: a module's counts were not read: %s", e)
    (pages,) = db.execute(
        "SELECT count(DISTINCT resource_key) FROM projections WHERE resource_kind = 'page'"
    ).fetchone()
    shared, extra, across, saved = db.execute(
        "SELECT count(*), coalesce(sum(d.n - 1), 0), coalesce(sum(d.chats > 1), 0), coalesce(sum(m.size * (d.n - 1)), 0) "
        "FROM (SELECT sha256, count(*) n, count(DISTINCT chat_id) chats FROM (SELECT DISTINCT sha256, chat_id, "
        "message_id FROM message_files WHERE status = 'stored') GROUP BY sha256 HAVING n > 1) d "
        "JOIN media m USING (sha256)"
    ).fetchone()
    return {
        "counted_at": _now(),
        "seconds": round(time.monotonic() - started, 1),
        "storage": storage,
        "projections": projections,
        "made": made,
        "pages": pages,
        "dedup": {"files": shared, "messages": extra, "across_chats": across, "bytes": saved},
    }


def save(found: dict[str, Any]) -> None:
    path = counted_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(found, indent=1), encoding="utf-8")
    temp.replace(path)


def load() -> dict[str, Any] | None:
    try:
        return json.loads(counted_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_counting = threading.Lock()  # one count at a time, whoever asks


def counting() -> bool:
    return _counting.locked()


def recount() -> bool:
    """Count again in the background, on a connection of its own; False when a count is running already. A failure
    is logged and kept in the file (its `error`), never raised into the page."""
    if not _counting.acquire(blocking=False):
        return False

    def run() -> None:
        from kept.store import archive

        try:
            db = archive.connect_readonly()
            try:
                save(count(db))
            finally:
                db.close()
        except Exception as e:  # the page says so; the log has the whole of it (85-BUG-PATTERNS 1)
            log.exception("statistics: the count failed")
            save({**(load() or {}), "error": f"the count failed: {e}", "failed_at": _now()})
        finally:
            _counting.release()

    threading.Thread(target=run, name="statistics-count", daemon=True).start()
    return True


def stale(found: dict[str, Any] | None) -> bool:
    if not found or not found.get("counted_at"):
        return True
    try:
        return datetime.now(UTC) - datetime.fromisoformat(found["counted_at"]) > STALE
    except ValueError:
        return True


def page(db: sqlite3.Connection, chats: list[dict[str, Any]]) -> dict[str, Any]:
    """Everything the page draws: the live numbers, and the last count (a new one started when it is stale)."""
    from kept.store import datafolder

    counted = load()
    if stale(counted) and not counting():
        recount()
    return {
        "sources": sources(chats),
        "places": places(db),
        "levels": datafolder.summary(db)["parts"],
        "databases": databases(),
        "left": left(),
        "counted": counted,
        "counting": counting(),
    }
