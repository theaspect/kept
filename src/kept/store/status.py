"""The archive's numbers and what failed (lean core item 17b, D162): the totals and each chat's (messages, files by
kind, downloads waiting or failed, links to retry, whether it syncs now), and the failed downloads and link captures
with the log's recent warnings. The Status page, the status bar and the Errors page draw them (viewer.py);
`kept status` and `kept errors list` print them."""

import json
import sqlite3
import time
from datetime import datetime
from typing import Any, Protocol

from kept.core import log, progress, render, units
from kept.store import archive, captures, items
from kept.store.reader import Reader

SYNCING_WINDOW = 30  # seconds: the archive changed this recently -> "syncing now"


def synced(chat_id: int) -> bool:
    """Is the chat's history read by syncs (coverage tracked), not an import's (D115)? Its source says (D217)."""
    return items.synced(chat_id)


def live_word(chat_id: int) -> str:
    """What a chat's "now" mark says, as its source words it (D217): a Telegram chat is synced, an X export's imported."""
    from kept.core import registry

    return f"● {registry.chat_source(chat_id)[1].live}"


_aggregates: dict[tuple[str, str], tuple[tuple, list[tuple], float]] = {}


AGGREGATE_HOLD_SECONDS = 10.0  # the numbers may be this old: the pages ask again every few seconds


# What tells, cheaply, that an aggregate's table changed: the versions, captures and messages only grow. The files: a
# new row (its rowid), the failed ones (by the status index), and the chats' change counters (D171: a file stored,
# failed or gone counts one in its chat's `noise`). Counting the files themselves took 87 ms, twice a status poll
# (2026-12-24, 87-SLOW-PLACES); these take a tenth of a millisecond.
GROWS = "SELECT max(rowid) FROM {}"


FILES_CHANGED = (
    "SELECT (SELECT max(rowid) FROM message_files), "
    "(SELECT count(*) FROM message_files WHERE status = 'failed'), (SELECT total(noise) FROM chat_changes)"
)


class _HasDb(Protocol):  # what _aggregate reads of a Reader: its connection
    db: sqlite3.Connection


def _aggregate(a: _HasDb, name: str, stamp_sql: str, sql: str) -> list[tuple]:
    """The rows of an aggregate query, made again only when its table changed (`stamp_sql`, a look of a millisecond
    or ten): every open page asks for the status every few seconds, and nothing changed most times (0.2 to 0.6 s
    each, 2026-12-17)."""
    key, now = (str(archive.path()), name), time.monotonic()
    held = _aggregates.get(key)
    stamp = tuple(a.db.execute(stamp_sql).fetchone())
    if held is not None and held[0] == stamp:
        return held[1]
    # While a sync runs, files are stored every second, and each recount took 0.25 s of every page: a file stored or
    # gone shows within AGGREGATE_HOLD_SECONDS; a new file, or one that failed, at once
    if (
        held is not None
        and stamp_sql is FILES_CHANGED
        and held[0][:2] == stamp[:2]
        and now - held[2] < AGGREGATE_HOLD_SECONDS
    ):
        return held[1]
    rows = [tuple(r) for r in a.db.execute(sql)]
    _aggregates[key] = (stamp, rows, now)
    return rows


CHAT_DATES = "SELECT chat_id, count(*), min(date), max(date) FROM messages GROUP BY chat_id ORDER BY max(date) DESC"


STORED = (
    "SELECT f.chat_id, sum(m.mime LIKE 'image/%'), sum(m.mime LIKE 'video/%'), "
    "sum(m.mime NOT LIKE 'image/%' AND m.mime NOT LIKE 'video/%'), sum(m.size) "
    "FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' GROUP BY f.chat_id"
)


def held_counts(db: sqlite3.Connection) -> dict[int, tuple[int, int]]:
    """Each chat's messages in kept and its newest message's date, from the held aggregate (the Jobs page, polled every
    2 s, counted each chat it named anew: 600 ms, 2026-12-25)."""

    class _Held:  # a connection as _aggregate reads it
        def __init__(self, connection: sqlite3.Connection) -> None:
            self.db = connection

    rows = _aggregate(_Held(db), "chat-dates", GROWS.format("messages"), CHAT_DATES)
    return {chat: (count, last) for chat, count, _, last in rows}


def archived_chats(a: Reader) -> list[dict[str, Any]]:
    """archive.archived_chats from the status's held aggregates: the main page asked for them anew every time (0.38 s,
    2026-12-19)."""
    files = {r[0]: r[1:] for r in _aggregate(a, "stored", FILES_CHANGED, STORED)}
    found = []
    for chat_id, count, first, last in _aggregate(a, "chat-dates", GROWS.format("messages"), CHAT_DATES):
        images, videos, others, size = files.get(chat_id, (0, 0, 0, 0))
        found.append(
            {
                "chat_id": chat_id,
                "messages": count,
                "first": first,
                "last": last,
                "images": images or 0,
                "videos": videos or 0,
                "files": others or 0,
                "bytes": size or 0,
            }
        )
    return found


def status_data(a: Reader, live: dict[int | None, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Totals and per-chat numbers: messages, versions, stored media by kind, pending and failed downloads, link
    captures, last change, and whether each syncs now (its numbers changed lately, or a step runs on it: `live`, as
    progress.live_states() has them). Aggregates made again only when their tables changed; safe while a sync
    writes (WAL)."""
    per_chat: dict[int, dict[str, Any]] = {}

    def chat(chat_id: int) -> dict[str, Any]:
        return per_chat.setdefault(
            chat_id,
            {
                "chat_id": chat_id,
                "title": a.chat_title(chat_id) or str(chat_id),
                "messages": 0,
                "versions": 0,
                "images": 0,
                "videos": 0,
                "files": 0,
                "stored_mb": 0.0,
                "pending": 0,
                "pending_mb": 0.0,
                "failed": 0,
                "captures_ok": 0,
                "captures_none": 0,
                "captures_error": 0,
                "last_change": "",
            },
        )

    for r in _aggregate(a, "chat-dates", GROWS.format("messages"), CHAT_DATES):
        chat(r[0])["messages"] = r[1]
    for r in _aggregate(
        a,
        "versions",
        GROWS.format("message_versions"),
        "SELECT chat_id, count(*), max(captured_at) FROM message_versions GROUP BY chat_id",
    ):
        c = chat(r[0])
        c["versions"] = r[1]
        c["last_change"] = max(c["last_change"], r[2] or "")
    for r in _aggregate(a, "stored", FILES_CHANGED, STORED):
        c = chat(r[0])
        c["images"], c["videos"], c["files"], c["stored_mb"] = r[1] or 0, r[2] or 0, r[3] or 0, (r[4] or 0) / 1e6
    for r in _aggregate(
        a,
        "files",
        FILES_CHANGED,
        "SELECT chat_id, status, count(*), sum(size), max(updated_at) FROM message_files "
        "WHERE status IN ('pending', 'failed') OR updated_at IS NOT NULL GROUP BY chat_id, status",
    ):
        c = chat(r[0])
        if r[1] == "pending":
            c["pending"], c["pending_mb"] = r[2], (r[3] or 0) / 1e6
        elif r[1] == "failed":
            c["failed"] = r[2]
        c["last_change"] = max(c["last_change"], r[4] or "")
    for r in _aggregate(
        a,
        "captures",
        GROWS.format("link_captures"),
        "SELECT chat_id, status, count(*), max(captured_at) FROM link_captures c WHERE id = (SELECT "
        "max(id) FROM link_captures x WHERE x.url = c.url AND x.kind = c.kind) GROUP BY chat_id, "
        "status",
    ):  # each link by its newest attempt: an error since fixed or settled is not one
        c = chat(r[0])
        c[{"ok": "captures_ok", "unavailable": "captures_none"}.get(r[1], "captures_error")] += r[2]
        c["last_change"] = max(c["last_change"], r[3] or "")
    totals = {
        k: sum(c[k] for c in per_chat.values())
        for k in (
            "messages",
            "versions",
            "images",
            "videos",
            "files",
            "stored_mb",
            "pending",
            "pending_mb",
            "failed",
            "captures_ok",
            "captures_none",
            "captures_error",
        )
    }

    def recent(stamp: str) -> bool:
        try:
            return time.time() - datetime.fromisoformat(stamp).timestamp() < SYNCING_WINDOW
        except ValueError:
            return False

    live = progress.live_states() if live is None else live  # a long Whisper batch writes nothing for minutes: its
    for c in per_chat.values():  # running process still counts
        c["syncing"] = recent(c["last_change"]) or c["chat_id"] in live
        c["live_word"] = live_word(c["chat_id"])
    totals["last_change"] = max((c["last_change"] for c in per_chat.values()), default="")
    totals["syncing"] = any(c["syncing"] for c in per_chat.values()) or bool(live)
    return {"totals": totals, "chats": sorted(per_chat.values(), key=lambda c: c["last_change"], reverse=True)}


def status_line(t: dict[str, Any], failed: bool = True, counts: bool = True, brief: bool = False) -> str:
    """`failed=False` for a chat's own line: there the failed count is a link of its own (status-bar.js). `counts=False`
    for the home page's bar: only what is under way or to retry (the chats and the Timeline row show the counts).
    `brief`: the counts at a glance, 38k (the pages' lines; the exact line in their tip), not 38,883."""
    said = units.brief if brief else units.count
    parts = (
        [
            said(t["messages"], "message"),
            said(t["images"], "image"),
            said(t["videos"], "video"),
            said(t["files"], "file"),
            f"{units.size(t['stored_mb'] * 1e6)} stored",
        ]
        if counts
        else []
    )
    if t["pending"]:
        parts.append(f"{said(t['pending'], 'file')} to download ({units.size(t['pending_mb'] * 1e6)})")
    if t["failed"] and failed:
        parts.append(f"{units.short(t['failed']) if brief else units.count(t['failed'])} failed")
    if t["captures_error"]:
        parts.append(said(t["captures_error"], "link to retry", "links to retry"))
    # Each figure stays on one line ("1 failed", not "1" and "failed"); lines break only between figures.
    return " · ".join(part.replace(" ", " ") for part in parts)


def errors_data(a: Reader, show_all: bool = False) -> dict[str, Any]:
    """What /errors shows (D095), for its component and `kept errors list`: the failed downloads and link captures
    (retried by the next sync), with show_all also what failed earlier and has since recovered, and the log's recent
    warnings and errors. Each message's date, text and mirror read in one query for all (2,870 queries for 2,124
    failures, one per message: 85-BUG-PATTERNS 10)."""
    failed_rows = a.db.execute(
        "SELECT chat_id, message_id, role, error, updated_at, size FROM message_files "
        "WHERE status = 'failed' ORDER BY updated_at DESC"
    ).fetchall()
    skipped_rows = a.db.execute(
        "SELECT chat_id, message_id, unique_id, role, error, updated_at, size FROM message_files "
        f"WHERE {captures.SKIPPED_FILES} ORDER BY updated_at DESC"
    ).fetchall()
    capture_rows = a.db.execute(
        "SELECT c.chat_id, c.message_id, c.kind, c.url, c.detail, c.captured_at FROM link_captures c "
        "WHERE c.status = 'error' AND c.id = (SELECT max(id) FROM link_captures x WHERE x.url = c.url "
        "AND x.kind = c.kind) ORDER BY c.captured_at DESC"
    ).fetchall()
    recovered_files = a.db.execute(
        "SELECT chat_id, message_id, role, error, failed_at, recovered_at FROM "
        "download_recoveries ORDER BY recovered_at DESC LIMIT 200"
    ).fetchall()
    recovered_links = a.db.execute(
        "SELECT e.chat_id, e.message_id, e.kind, e.url, e.detail, e.captured_at AS failed_at, "
        "min(o.captured_at) AS recovered_at FROM link_captures e JOIN link_captures o ON o.url = e.url "
        "AND o.kind = e.kind AND o.status IN ('ok', 'unavailable') AND o.id > e.id WHERE e.status = "
        "'error' GROUP BY e.id ORDER BY recovered_at DESC LIMIT 200"
    ).fetchall()
    pairs = json.dumps(
        sorted(
            {
                (r["chat_id"], r["message_id"])
                for r in [*failed_rows, *skipped_rows, *capture_rows, *recovered_files, *recovered_links]
            }
        )
    )
    known = {
        (r["chat_id"], r["message_id"]): r
        for r in a.db.execute(
            "SELECT m.chat_id, m.message_id, m.date, l.text FROM json_each(?) j JOIN messages m "
            "ON m.chat_id = json_extract(j.value, '$[0]') AND m.message_id = json_extract(j.value, '$[1]') "
            "LEFT JOIN latest_versions l ON l.chat_id = m.chat_id AND l.message_id = m.message_id",
            (pairs,),
        )
    }
    mirrors = {  # the newest mirror of each, for the file's name (a tweet's video, say)
        (r["chat_id"], r["message_id"]): r["detail"] or ""
        for r in a.db.execute(
            "SELECT c.chat_id, c.message_id, c.detail FROM json_each(?) j JOIN link_captures c "
            "ON c.chat_id = json_extract(j.value, '$[0]') AND c.message_id = json_extract(j.value, '$[1]') "
            "WHERE c.kind = 'mirror_preview' AND c.status = 'ok' ORDER BY c.id",
            (pairs,),
        )
    }

    def message(chat_id: int, message_id: int) -> dict[str, Any]:
        """The message as a reader recognizes it: chat, date and time, number, the start of its text."""
        row = known.get((chat_id, message_id))
        text = " ".join((row["text"] or "").split()) if row else ""
        return {
            "chat_id": chat_id,
            "message_id": message_id,
            "number": message_id >> 20,
            "chat": a.chat_title(chat_id) or str(chat_id),
            "date": render.when(row["date"]) if row else "",
            "snippet": (text[:60] + "…") if len(text) > 60 else text,
        }

    def mirror_of(chat_id: int, message_id: int) -> str:
        return mirrors.get((chat_id, message_id), "")

    def when(stamp: str | None) -> str:
        return render.local(stamp)  # local time, as every time shown

    failed = [
        {
            **message(r["chat_id"], r["message_id"]),
            "at": when(r["updated_at"]),
            "role": r["role"],
            "file": items.file_role(r["role"], mirror_of(r["chat_id"], r["message_id"])),
            "bytes": r["size"] or 0,
            "error": r["error"] or "",
        }
        for r in failed_rows
    ]
    skipped = [  # tried on TRIES days; Try again (kept errors retry) makes them pending again
        {
            **message(r["chat_id"], r["message_id"]),
            "unique_id": r["unique_id"],
            "at": when(r["updated_at"]),
            "role": r["role"],
            "file": items.file_role(r["role"], mirror_of(r["chat_id"], r["message_id"])),
            "bytes": r["size"] or 0,
            "error": r["error"] or "",
        }
        for r in skipped_rows
    ]
    links = [
        {
            **message(r["chat_id"], r["message_id"]),
            "at": when(r["captured_at"]),
            "kind": r["kind"],
            "url": r["url"],
            "error": r["detail"] or "",
        }
        for r in capture_rows
    ]
    recovered = [
        {
            **message(r["chat_id"], r["message_id"]),
            "recovered": when(r["recovered_at"]),
            "failed": when(r["failed_at"]),
            "what": items.file_role(r["role"], mirror_of(r["chat_id"], r["message_id"])),
            "url": "",
            "was": r["error"] or "",
        }
        for r in recovered_files
    ]
    recovered += [
        {
            **message(r["chat_id"], r["message_id"]),
            "recovered": when(r["recovered_at"]),
            "failed": when(r["failed_at"]),
            "what": r["kind"].replace("_", " "),
            "url": r["url"],
            "was": r["detail"] or "",
        }
        for r in recovered_links
    ]
    retry = sorted({e["chat_id"] for e in failed + links if synced(e["chat_id"])})  # a sync retries them
    return {
        "failed": failed,
        "skipped": skipped,
        "captures": links,
        "retry_chats": retry,
        "recovered_count": len(recovered),
        "recovered": recovered if show_all else [],
        "all": show_all,
        "log": [{"when": w, "level": level, "text": text} for w, level, text in log.problems()],
    }
