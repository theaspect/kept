"""The pictures of chats and people, checked again (Q171, D159): each stored one downloaded again from Telegram and
replaced when it was another file's. Before D159 a picture could be downloaded by a file id saved in an earlier
TDLib session, which named another file after a new login: a group showed someone else's picture.

A check is resumable: it notes when it began (`meta` pictures_check_from); a picture whose row was written after
that is done. Stopped, the next run goes on from there; finished, the note goes and a later run checks all again.
"""

import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any

from kept.core.progress import Progress
from kept.core.settings import Settings
from kept.core.throttle import Throttle
from kept.sources.telegram.sync import store_small_photo
from kept.sources.telegram.tdjson import TdClient, TdError

log = logging.getLogger("kept.pictures")
STARTED = "pictures_check_from"
# (table, its key, TDLib's request for the owner, the request's id field, where the owner object keeps its photo)
OWNERS = (("chat_photos", "chat_id", "getChat", "chat_id", "photo"),
          ("user_photos", "user_id", "getUser", "user_id", "profile_photo"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _started(db: sqlite3.Connection) -> str:
    """When this check began: an unfinished one's time, or now for a new one."""
    row = db.execute("SELECT value FROM meta WHERE key = ?", (STARTED,)).fetchone()
    if row:
        return row[0]
    began = _now()
    db.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (STARTED, began))
    db.commit()
    return began


def check(td: TdClient, db: sqlite3.Connection, throttle: Throttle, settings: Settings) -> dict[str, int]:
    """Every stored picture of a chat or a person, downloaded again and replaced when it differs. Returns how many
    were checked, replaced, and could not be checked (the chat or person, or its picture, out of reach)."""
    began = _started(db)
    left = [(table, key, request, field, where, owner, sha)
            for table, key, request, field, where in OWNERS
            for owner, sha in db.execute(f"SELECT {key}, sha256 FROM {table} WHERE updated_at < ? ORDER BY {key}",
                                         (began,))]
    counts = {"checked": 0, "replaced": 0, "unreachable": 0}
    progress = Progress("pictures of chats and people", total=len(left), unit="pictures", phase="checking pictures")
    for table, key, request, field, where, owner, sha in left:
        found = _picture(td, db, throttle, settings, request, field, where, owner)
        if found is None:
            counts["unreachable"] += 1
            db.execute(f"UPDATE {table} SET updated_at = ? WHERE {key} = ?", (_now(), owner))
        else:
            unique_id, new_sha = found
            counts["checked"] += 1
            if new_sha != sha:
                counts["replaced"] += 1
                log.info("%s %s: its picture was another file's; replaced", key.removesuffix("_id"), owner)
            db.execute(f"UPDATE {table} SET unique_id = ?, sha256 = ?, updated_at = ? WHERE {key} = ?",
                       (unique_id, new_sha, _now(), owner))
        db.commit()
        progress.update(1, replaced=int(found is not None and found[1] != sha))
    progress.finish()
    db.execute("DELETE FROM meta WHERE key = ?", (STARTED,))
    db.commit()
    return counts


def _picture(td: TdClient, db: sqlite3.Connection, throttle: Throttle, settings: Settings, request: str, field: str,
             where: str, owner: int) -> tuple[str, str] | None:
    """(unique id, sha256) of the owner's small picture as Telegram has it now, stored; None if out of reach."""
    try:
        found: dict[str, Any] = throttle.request(td, {"@type": request, field: owner},
                                                 expected_errors=frozenset({400, 404}))
    except TdError as e:
        log.debug("%s %s: %s", field, owner, e.message)
        return None
    small = (found.get(where) or {}).get("small")
    unique_id = ((small or {}).get("remote") or {}).get("unique_id")
    if not unique_id:  # no picture now: the stored one stays (as a sync leaves it)
        return None
    sha = store_small_photo(td, db, small, throttle, settings)
    return (unique_id, sha) if sha else None
