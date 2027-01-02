"""Local web viewer (PLAN phase 5): search first, chat timelines, message versions, media. Standard library only.

Listens on 127.0.0.1 only and loads nothing from the internet: images and videos come from the archive. Read-only:
each request opens its own read-only connection, so a sync can write at the same time (WAL).
"""

import contextvars
import functools
import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
import sqlite3
import threading
import time
import webbrowser
from collections.abc import Callable, Sequence
from datetime import UTC
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources.abc import Traversable
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlencode, urlsplit

from kept.core import build, config, dataflow, dates, events, message_data, progress, registry, render, units
from kept.core import settings as settings_file
from kept.core.log import TRACE
from kept.core.render import esc
from kept.core.urls import clean_url
from kept.store import (
    archive,
    blocks,
    captures,
    coverage,
    duplicates,
    facts,
    ids,
    items,
    media,
    originals,
    picture,
    places,
    probe,
    smart,
    status,
    tags,
)
from kept.store import elsewhere as other_chats  # not `elsewhere`: a page's originals are
from kept.store.captures import Capture
from kept.store.reader import Reader
from kept.store.status import archived_chats, errors_data, live_word, status_line, synced  # noqa: F401
from kept.viewer import settings_page
from kept.viewer.icon import State as IconState

log = logging.getLogger("kept.viewer")

# A message's row: read from the database, or made as one (the Timeline's latest versions: _latest_of)
MessageRow = sqlite3.Row | dict[str, Any]

PAGE_SIZE = 50
SEARCH_PAGE = 50  # results drawn as full cards on one search page
# Telegram's seven name colours (accent_color_id 0-6), for avatars without a photo
AVATAR_COLOURS = ("#e17076", "#faa774", "#a695e7", "#7bc862", "#6ec9cb", "#65aadd", "#ee7aae")


def fts_query(text: str) -> str:
    """User text to a safe FTS5 query: every word must appear; the last one may be a prefix."""
    words = [w.strip('"').replace('"', '""') for w in text.split() if w.strip('"')]
    if not words:
        return ""
    quoted = [f'"{w}"' for w in words]
    quoted[-1] += "*"
    return " ".join(quoted)


# Derived results (duplicate groups, copies, similar pictures, tag counts) cost ~0.5 s per chat page on 1,300
# messages; they are kept here until the chat's own data or the settings change. The signal is per chat: a sync
# writing to another chat, or a status poll, recalculates nothing.
_memo: dict[tuple, Any] = {}


def chat_stamp(db: sqlite3.Connection, chat_id: int) -> tuple[tuple, tuple]:
    """Everything a chat's derived results depend on, as (firm, sync noise), in a few one-row reads (D171: the
    triggers of store/changes.py count each change as it is written; counting the chat's rows here cost as the chat
    is big). Firm: new or edited messages, deletions, the user's tags, fingerprints, block changes (the user's own),
    settings. Sync noise: downloads finishing and link captures, which change every second or so while a sync runs."""
    from kept.store import changes, ids

    firm, noise, fingerprints = changes.of(db, chat_id)
    blocks = db.execute(
        "SELECT max(id) FROM overlay_block_log WHERE container_id = ?", (ids.container_of(db, chat_id),)
    ).fetchone()[0]
    try:
        settings_changed = settings_file.SETTINGS_FILE.stat().st_mtime_ns
    except OSError:
        settings_changed = None
    try:  # a change in the settings page counts like a change of the file
        page_changed = db.execute("SELECT max(id) FROM overlay_settings").fetchone()[0]
    except sqlite3.Error:
        page_changed = None
    return (firm, fingerprints, blocks, settings_changed, page_changed), (noise,)


NOISE_HOLD_SECONDS = 30.0  # a sync's downloads and captures recalculate a chat's derived results at most this often
# The Timeline, an overview of every chat: a chat's derived results younger than this are used as they are, without
# looking at the chat's state (0.1 s a big chat) nor recalculating (a duplicate scan: 2 s). While the background run
# stores pictures, every chat's state changes, and a page of 30 chats took 5 to 19 s (2026-12-20). A chat's own page
# stays exact.
TIMELINE_HOLD_SECONDS = 600.0
_hold: contextvars.ContextVar[float] = contextvars.ContextVar("hold", default=0.0)
# a request's chat stamps (Archive sets it): each chat looked at once per request, not once per result
_request_stamps: contextvars.ContextVar[dict | None] = contextvars.ContextVar("request_stamps", default=None)


def _stamp_once(db: sqlite3.Connection, chat_id: int) -> tuple[tuple, tuple]:
    """chat_stamp, looked at once per request: its results each asked it, and the Timeline's page asks for a dozen
    chats (16 ms each, twice, 2026-12-19). Outside a request, every time."""
    held = _request_stamps.get()
    if held is None:
        return chat_stamp(db, chat_id)
    key = (id(db), chat_id)
    if key not in held:
        held[key] = chat_stamp(db, chat_id)
    return held[key]


SLOW_MS = 100  # anything slower is logged with its time
# The code that computes derived results: a new version recalculates what a persisted cache holds


def _stop_own_jobs() -> None:
    """The jobs this viewer started stop with it (Q136), each saving what it did; never a reason to hang."""
    from kept.runs import jobs

    if not jobs.started_here:
        return
    try:
        db = archive.connect()
        try:
            asked = jobs.stop_with_serve(db)
        finally:
            db.close()
    except Exception as e:  # the archive gone or locked: the jobs see no flag, but serve still ends
        log.warning("viewer: its jobs could not be asked to stop: %s", e)
        return
    if asked:
        print(f"Stopped with kept: run {', '.join(map(str, asked))} (each continues where it stopped next time)")


def _code_stamp() -> int:
    """When kept's code last changed: the app's kept.zip (D125, written anew by every build), or the newest .py of the
    source tree."""
    if config.ARCHIVE:
        return config.ARCHIVE.stat().st_mtime_ns
    return max(p.stat().st_mtime_ns for p in config.PACKAGE.rglob("*.py"))


CODE_STAMP = _code_stamp()


def _cache_db() -> sqlite3.Connection:
    """rebuildable/viewer-cache.sqlite: derived results only (rebuilt if deleted)."""
    db = sqlite3.connect(config.scratch_dir() / "viewer-cache.sqlite", timeout=5)
    db.execute(
        "CREATE TABLE IF NOT EXISTS memo (name TEXT NOT NULL, chat_id INTEGER NOT NULL, code INTEGER NOT NULL, "
        "firm TEXT NOT NULL, noise TEXT NOT NULL, value TEXT NOT NULL, computed_at REAL NOT NULL, "
        "PRIMARY KEY (name, chat_id))"
    )
    return db


def _encode(value: Any) -> Any:
    """JSON keeps lists and string keys: a dict keyed by message ids is kept as pairs."""
    if isinstance(value, dict) and value and all(isinstance(k, int) for k in value):
        return {"__int_keyed__": [[k, _encode(v)] for k, v in value.items()]}
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict) and "__int_keyed__" in value:
        return {k: _decode(v) for k, v in value["__int_keyed__"]}
    if isinstance(value, dict):
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def _persisted(name: str, chat_id: int) -> tuple | None:
    """(firm, noise, computed at, value) from the cache file, if this code wrote it."""
    try:
        db = _cache_db()
        try:
            row = db.execute(
                "SELECT firm, noise, computed_at, value FROM memo WHERE name = ? AND chat_id = ? AND code = ?",
                (name, chat_id, CODE_STAMP),
            ).fetchone()
        finally:
            db.close()
    except sqlite3.Error as e:
        log.debug("viewer: cache file unreadable: %s", e)
        return None
    if row is None:
        return None
    return tuple(json.loads(row[0])), tuple(json.loads(row[1])), row[2], _decode(json.loads(row[3]))


def _persist(name: str, chat_id: int, held: tuple) -> None:
    firm, noise, at, value = held
    try:
        db = _cache_db()
        try:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO memo (name, chat_id, code, firm, noise, value, computed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (name, chat_id, CODE_STAMP, json.dumps(firm), json.dumps(noise), json.dumps(_encode(value)), at),
                )
        finally:
            db.close()
    except sqlite3.Error as e:  # a cache: the page is served all the same
        log.debug("viewer: cache file not written: %s", e)


_computing: dict[tuple, threading.Lock] = {}  # one lock per result: whoever computes it now holds it
_computing_guard = threading.Lock()
computed = 0  # results computed since serve started (the warmer counts its own)


def _one_at_a_time(key: tuple) -> threading.Lock:
    with _computing_guard:
        return _computing.setdefault(key, threading.Lock())


def remembered(db: sqlite3.Connection, chat_id: int, name: str, compute: Callable[[], Any]) -> Any:
    """compute() once per state of the chat, kept across restarts (output/viewer-cache.sqlite). A firm change
    recalculates at once; sync noise only when the result is older than NOISE_HOLD_SECONDS (a running sync would
    otherwise make every page and scroll recalculate). One computation of a result at a time: a request finding it
    under way waits for it (D161: four requests computed one chat's tags at once, 10 to 15 s each instead of 1)."""
    where = str(archive.path())  # tests (and --test) use other archives with the same chat ids
    key = (name, where, chat_id)
    stamp = functools.cache(lambda: _stamp_once(db, chat_id))  # the chat's state, looked at once (if at all)
    held = _still_good(chat_id, name, key, stamp)
    if held is not None:
        return held[3]
    with _one_at_a_time(key):
        held = _still_good(chat_id, name, key, stamp)  # made meanwhile by the request this one waited for
        return held[3] if held is not None else _compute(chat_id, name, key, stamp, compute)


def _still_good(chat_id: int, name: str, key: tuple, stamp: Callable[[], tuple]) -> tuple | None:
    """The result kept (in memory, or in the cache file), if the chat's state still allows it; else None."""
    held = _memo.get(key) or _persisted(name, chat_id)
    if held is None:
        return None
    if time.time() - held[2] < _hold.get():  # the Timeline: recent enough as it is
        _memo[key] = held
        return held
    firm, noise = stamp()
    if held[0] == firm and (held[1] == noise or time.time() - held[2] < NOISE_HOLD_SECONDS):
        _memo[key] = held
        return held
    return None


def _compute(chat_id: int, name: str, key: tuple, stamp: Callable[[], tuple], compute: Callable[[], Any]) -> Any:
    global computed
    held = _memo.get(key) or _persisted(name, chat_id)
    firm, noise = stamp()
    computed += 1
    started = time.perf_counter()
    value = compute()
    took = (time.perf_counter() - started) * 1000
    if took >= SLOW_MS:
        why = (
            "first time"
            if held is None
            else "messages, blocks or settings changed"
            if held[0] != firm
            else "downloads or link captures changed"
        )
        log.info("viewer: %s of chat %s recalculated in %.0f ms (%s)", name, chat_id, took, why)
    _memo[key] = (firm, noise, time.time(), value)
    _persist(name, chat_id, _memo[key])
    return value


# Set per request: chat id -> its container id (D111), for chat_path() anywhere in the request.
_BOXES: contextvars.ContextVar[Callable[[int], int | None]] = contextvars.ContextVar(
    "boxes", default=lambda chat_id: None
)


def chat_path(chat_id: int) -> str:
    """A chat's page: /chat/<its container id> (D111). Only archived chats have one."""
    box = _BOXES.get()(chat_id)
    if box is None:
        log.warning("viewer: chat %s has no container id: its link goes home", chat_id)
        return "/"
    return f"/chat/{box}"


def with_containers(a: "Archive", found: Any) -> Any:
    """`found` with a "container" beside every "chat_id": the browser links chats by it (D111)."""
    if isinstance(found, dict):
        if isinstance(found.get("chat_id"), int):
            found["container"] = a.box(found["chat_id"])
        for value in found.values():
            with_containers(a, value)
    elif isinstance(found, list):
        for value in found:
            with_containers(a, value)
    return found


SHOWS_SENDER = ("private", "group", "supergroup", "secret")  # chats where a card names who sent it (D163)


class Archive(Reader):
    """Read-only queries for one request: the store's reader (store/reader.py), with what the pages draw of it."""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self._kinds: dict[int, str] | None = None
        self._looks: dict[int, sqlite3.Row] | None = None
        self._originals: dict[str, dict[str, Any]] | None = None
        self._stored: dict[str, str | None] = {}  # a file's id -> its address, for stored_file
        self._runs: list[tuple[int, set[int] | None, str, str]] | None = (
            None  # the runs with a log (run_log)  # every chat's title, kind, colour and photo, when preloaded
        )

    def picture_originals(self) -> dict[str, dict[str, Any]]:
        """Every picture's original (D224), read once a request: a handful the user approved, against one query per
        card a page draws otherwise (bug pattern 10)."""
        if self._originals is None:
            self._originals = originals.all_of(self.db)
        return self._originals

    LOOK = (
        "SELECT c.chat_id, c.title, c.kind, json_extract(c.raw, '$.accent_color_id') AS accent, "
        "p.sha256 FROM chats c LEFT JOIN chat_photos p USING (chat_id)"
    )

    def preload_looks(self, rows: list[sqlite3.Row] | None = None) -> None:
        """Every chat's look at once (`rows` read already, with the LOOK's columns), for a page drawing them all:
        All chats asked twice per chat, 6,416 queries for 3,205 chats (the user, 2026-12-23: "why all chats are so
        slow?")."""
        self._looks = {r["chat_id"]: r for r in (rows if rows is not None else self.db.execute(self.LOOK))}

    def _look(self, chat_id: int) -> sqlite3.Row | None:
        if self._looks is not None:
            return self._looks.get(chat_id)
        return self.db.execute(self.LOOK + " WHERE c.chat_id = ?", (chat_id,)).fetchone()

    def run_log(self, chat_id: int, when: str) -> str:
        """The log of the run that read the chat at `when` (a UTC ISO time): the newest one running then that names
        it or every chat; '' when none (a sync typed in a terminal keeps no log). Every run read once a request."""
        if self._runs is None:
            from kept.viewer.viewer import chats_of_run

            self._runs = [
                (run, chats_of_run(json.loads(argv or "[]")), started, finished or "9999")
                for run, argv, started, finished in self.db.execute(
                    "SELECT id, argv, started_at, finished_at FROM job_runs WHERE log != '' ORDER BY id DESC"
                )
            ]
        found = next(
            (run for run, chats, started, finished in self._runs
             if started <= when <= finished and (chats is None or chat_id in chats)),
            None,
        )  # fmt: skip
        return f"/jobs/{found}/log" if found else ""

    def avatar(self, chat_id: int, size: int = 40) -> str:
        """The chat's photo in a circle, or Telegram-style initials on the chat's accent colour."""
        row = self._look(chat_id)
        title, kind, accent, sha = (
            (row["title"], row["kind"], row["accent"], row["sha256"]) if row else (str(chat_id), "", None, None)
        )
        style = f"width:{size}px;height:{size}px;font-size:{size * 0.42:.0f}px"
        if sha:
            return f'<img class="avatar" src="/media/{sha}" alt="" style="{style}">'
        if kind == "saved":
            return f'<span class="avatar" style="{style};background:#65aadd">🔖</span>'
        colour = AVATAR_COLOURS[(accent if isinstance(accent, int) else abs(chat_id)) % len(AVATAR_COLOURS)]
        initials = "".join(w[0] for w in [w for w in title.split() if w[0].isalnum()][:2]).upper() or "?"
        return f'<span class="avatar" style="{style};background:{colour}">{esc(initials)}</span>'

    def avatar_marked(self, chat_id: int, size: int = 40) -> str:
        """The chat's picture with its source's mark in the corner: where its messages come from (Telegram, X, a
        Telegram export), so a list of chats from several sources tells them apart (the user, 2026-12-19)."""
        css, words, drawn = items.chat_source(chat_id)[1].mark  # its source's (D217)
        mark = (css, words, drawn)
        return (
            f'<span class="avatar-marked" style="width:{size}px;height:{size}px">{self.avatar(chat_id, size)}'
            f'<span class="source-mark {mark[0]}" title="{esc(mark[1])}" aria-label="{esc(mark[1])}">{mark[2]}'
            f"</span></span>"
        )

    @staticmethod
    def timeline_avatar(size: int = 40) -> str:
        """The Timeline's picture: Σ, the sum of every chat, on the accent colour."""
        return (
            f'<span class="avatar timeline-avatar" style="width:{size}px;height:{size}px;'
            f'font-size:{size * 0.55:.0f}px">Σ</span>'
        )

    def user_avatar(self, user_id: int, size: int = 20) -> str:
        row = self.db.execute(
            "SELECT u.first_name, u.last_name, json_extract(u.raw, '$.accent_color_id') AS accent, "
            "p.sha256 FROM users u LEFT JOIN user_photos p USING (user_id) WHERE u.user_id = ?",
            (user_id,),
        ).fetchone()
        style = f"width:{size}px;height:{size}px;font-size:{size * 0.45:.0f}px"
        if row and row["sha256"]:
            return f'<img class="avatar" src="/media/{row["sha256"]}" alt="" style="{style}">'
        name = f"{row['first_name']} {row['last_name']}" if row else "?"
        accent = row["accent"] if row and isinstance(row["accent"], int) else abs(user_id or 0)
        initials = "".join(w[0] for w in name.split()[:2] if w).upper() or "?"
        return (
            f'<span class="avatar" style="{style};background:{AVATAR_COLOURS[accent % len(AVATAR_COLOURS)]}">'
            f"{esc(initials)}</span>"
        )

    def original(self, message: dict[str, Any]) -> dict[str, Any]:
        """The original of a forwarded message: `local` (its place in the archive, when archived), `telegram` (its
        link while it still existed at the last check; unchecked: computed from the ids for channels), `deleted`
        (where, and when the last check found it gone), `stats` (its numbers as of that check)."""
        found = items.origin_of(message)
        if not found:
            return {}
        chat_id, message_id = found
        archived = self.db.execute(
            "SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
        ).fetchone()
        local = f"{chat_path(chat_id)}?before={message_id + 1}#m{message_id}" if archived else ""
        check = self.db.execute(
            "SELECT status, link, checked_at, state FROM forward_origins WHERE origin_chat_id = ? AND "
            "origin_message_id = ? ORDER BY id DESC LIMIT 1",
            (chat_id, message_id),
        ).fetchone()
        if check and check["status"] == "deleted":
            return {
                "local": local,
                "deleted": {
                    "source": self.chat_title(chat_id) or "the source chat",
                    "day": render.local(check["checked_at"], day=True),
                },
            }
        if check and check["status"] == "inaccessible":
            return {"local": local}
        telegram = (check["link"] if check else "") or items.web_link(chat_id, message_id) or ""
        numbers = render.stats_parts(items.numbers(render.raw_json(check["state"]))) if check else []
        return {
            "local": local,
            "telegram": telegram,
            "stats": {"parts": numbers, "day": render.local(check["checked_at"], day=True)} if numbers else None,
        }

    def origin_avatar(self, kind: str, owner_id: int) -> str:
        return self.user_avatar(owner_id) if kind == "user" else self.avatar(owner_id, 20)

    def chat_kind(self, chat_id: int) -> str:
        """private, group, supergroup, channel, secret, saved (an import's: its own word, D115)."""
        if self._kinds is None:
            self._kinds = {r["chat_id"]: r["kind"] for r in self.db.execute("SELECT chat_id, kind FROM chats")}
        return self._kinds.get(chat_id, "")

    def sender(self, item: items.Item) -> dict[str, Any] | None:
        """Who sent it, as the card's head names it: in a group or a private chat, where it tells who said what;
        not in a channel (it is the channel) nor in Saved Messages (it is you) (D163)."""
        if not item.sender or self.chat_kind(item.chat) not in SHOWS_SENDER:
            return None
        kind, _, number = item.sender.partition(":")
        owner = int(number)
        if kind == "user":
            return {
                "t": "sender",
                "key": item.sender,
                "name": self.user_name(owner) or f"user {owner}",
                "avatar": self.user_avatar(owner, 16),
            }
        if owner == item.chat:  # an admin posting as the group itself
            return {"t": "sender", "key": item.sender, "name": self.chat_title(owner) or str(owner), "avatar": ""}
        return {
            "t": "sender",
            "key": item.sender,
            "name": self.chat_title(owner) or f"chat {owner}",
            "avatar": self.avatar(owner, 16),
        }

    def kind_icon(self, chat_id: int) -> str:
        row = self._look(chat_id)
        if row is None:
            return ""
        icon = {"channel": "📢", "supergroup": "👥", "group": "👥", "secret": "🔒"}.get(row["kind"])
        return f'<span class="kind" title="{esc(row["kind"])}">{icon}</span> ' if icon else ""

    def media_urls(self, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT f.message_id, f.unique_id, f.sha256, coalesce(m.place, '') FROM message_files f "
            f"LEFT JOIN media m USING (sha256) WHERE f.chat_id = ? AND f.message_id IN ({marks}) AND f.status = 'stored'",
            (chat_id, *message_ids),
        )
        return {(r[0], r[1]): message_data.stored_url(r[2], r[3]) for r in rows}

    def stored_file(self, unique_id: str) -> str | None:
        """A stored file's address by its id, whichever message downloaded it (D252: a page's file shows on every card
        linking the page); read once a request."""
        if unique_id not in self._stored:
            row = self.db.execute(
                "SELECT f.sha256, coalesce(m.place, '') FROM message_files f LEFT JOIN media m USING (sha256) "
                "WHERE f.unique_id = ? AND f.status = 'stored' LIMIT 1",
                (unique_id,),
            ).fetchone()
            self._stored[unique_id] = message_data.stored_url(row[0], row[1]) if row else None
        return self._stored[unique_id]

    def failures(self, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
        """(message id, unique id) -> message_data.FAILED or GONE and the error, for files that failed or are
        gone."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT message_id, unique_id, status, error FROM message_files WHERE chat_id = ? AND "
            f"message_id IN ({marks}) AND status IN ('failed', 'gone')",
            (chat_id, *message_ids),
        )
        return {
            (r[0], r[1]): (message_data.GONE if r[2] == "gone" else message_data.FAILED)
            + (r[3] or "unknown error").removeprefix("TDLib error ")
            for r in rows
        }

    def downloads(self, chat_id: int, message_ids: list[int]) -> dict[int, str]:
        """message id -> 'failed' or 'pending' for messages with such a file; a failure outweighs a pending one."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT message_id, max(status = 'failed') FROM message_files WHERE chat_id = ? AND "
            f"message_id IN ({marks}) AND status IN ('pending', 'failed') GROUP BY message_id",
            (chat_id, *message_ids),
        )
        return {r[0]: "failed" if r[1] else "pending" for r in rows}

    def captures(self, chat_id: int, message_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        """The newest capture attempt per (kind, url) for each message, a page kind's answer from the page (D252), and
        the page rows of its links it never captured itself (another message did)."""
        from kept.store import captures as capture_log

        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = capture_log.answers(
            self.db,
            self.db.execute(
                f"SELECT * FROM link_captures WHERE id IN (SELECT max(id) FROM link_captures WHERE chat_id = ? AND "
                f"message_id IN ({marks}) GROUP BY message_id, kind, url) ORDER BY id",
                (chat_id, *message_ids),
            ),
        )
        links: dict[int, list[str]] = {
            m: str(found or "").split()
            for m, found in self.db.execute(
                f"SELECT message_id, links FROM message_facts WHERE chat_id = ? AND message_id IN ({marks})",
                (chat_id, *message_ids),
            )
        }
        rows += capture_log.answers(self.db, capture_log.for_messages(self.db, chat_id, links, rows))
        self._threads_elsewhere(chat_id, rows)
        found: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            found.setdefault(row["message_id"], []).append(row)
        return found

    def _threads_elsewhere(self, chat_id: int, rows: list[dict[str, Any]]) -> None:
        """Each thread row's posts archived apart (Q298), its page -> the link to that message: an X item of the
        post (`posts-archived`), or another message that captured something of it. Put on the row (`elsewhere`)."""
        posts_of = next(iter(registry.services("thread-posts")), None)
        archived = next(iter(registry.services("posts-archived")), None)
        for c in rows:
            if c["kind"] != "thread" or c["status"] != "ok" or not c.get("raw") or posts_of is None:
                continue
            pages = [page for page, _ in posts_of(c["raw"])]
            where: dict[str, tuple[int, int]] = {}
            if archived is not None:
                ids = {page.rsplit("/", 1)[-1]: page for page in pages}
                where.update({ids[x_id]: at for x_id, at in archived(self.db, list(ids)).items()})
            marks = ",".join("?" * len(pages))
            for url, source, chat, message in self.db.execute(
                f"SELECT url, source_url, chat_id, message_id FROM link_captures WHERE kind IN ('link_preview', "
                f"'mirror_preview') AND (url IN ({marks}) OR source_url IN ({marks})) ORDER BY id",
                (*pages, *pages),
            ):
                for page in (url, source):
                    if page in pages and page not in where:
                        where[page] = (chat, message)
            c["elsewhere"] = {
                page: f"{chat_path(chat)}?before={message + 1}#m{message}"
                for page, (chat, message) in where.items()
                if (chat, message) != (c["chat_id"], c["message_id"])
            }

    def states(self, chat_id: int, message_ids: list[int]) -> dict[int, tuple[dict[str, Any], str]]:
        """message id -> (latest state: views, forwards, replies, reactions, pinned; when it was captured)."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT message_id, state, captured_at FROM message_states WHERE id IN (SELECT max(id) FROM message_states "
            f"WHERE chat_id = ? AND message_id IN ({marks}) GROUP BY message_id)",
            (chat_id, *message_ids),
        )
        return {r[0]: (render.raw_json(r[1]), r[2]) for r in rows}

    def histories(self, chat_id: int, message_ids: list[int]) -> dict[int, list[sqlite3.Row]]:
        """Every version of those messages that have more than one, oldest first. Those messages' versions alone: a
        count over the whole chat's took 29 ms a chat (2026-12-20)."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        found: dict[int, list[sqlite3.Row]] = {}
        for row in self.db.execute(
            f"SELECT * FROM message_versions WHERE chat_id = ? AND message_id IN ({marks}) "
            f"ORDER BY message_id, version_no",
            (chat_id, *message_ids),
        ):
            found.setdefault(row["message_id"], []).append(row)
        return {m: rows for m, rows in found.items() if len(rows) > 1}

    def preview_score(self, preview: dict[str, Any] | None, media_url: Callable[[str], str | None]) -> tuple[int, int]:
        """(has a playable video, largest pixel count) over the stored media of a link preview."""
        best = (0, 0)
        for ref in items.files_in(preview or {}):
            url = media_url(ref.unique_id)
            if not url:
                continue
            row = self.db.execute(
                "SELECT format, codec, width, height FROM media_info WHERE sha256 = ?", (url.rsplit("/", 1)[-1],)
            ).fetchone()
            if row is None:
                continue
            is_video = int(row["format"] in ("MP4", "MOV", "WebM") or bool(row["codec"]))
            best = max(best, (is_video, (row["width"] or 0) * (row["height"] or 0)))
        return best

    def media_caption(self, url: str) -> str:
        """'H.264 · 720×1280 · 2:10 · 11.8 MB' for a /media/<sha256> URL."""
        sha = url.rsplit("/", 1)[-1]
        row = self.db.execute(
            "SELECT m.size, i.format, i.codec, i.width, i.height, i.seconds FROM media m "
            "LEFT JOIN media_info i USING (sha256) WHERE m.sha256 = ?",
            (sha,),
        ).fetchone()
        if row is None:
            return ""
        info = (
            probe.Info(
                row["format"] or "", row["codec"] or "", row["width"] or 0, row["height"] or 0, row["seconds"] or 0.0
            )
            if row["format"] is not None
            else None
        )
        return probe.caption(info, row["size"])

    def deleted(self, chat_id: int, message_ids: list[int]) -> dict[int, tuple[str, str, tuple[int, int] | None]]:
        """message id -> (event, when, the copy that stays), for deleted messages among these. Our own cleanup wins
        over a deletion seen from Telegram: it explains it. The copy: a copy removed by Remove copies names the
        primary chat's message it is a copy of (D258); else None."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        found: dict[int, tuple[str, str, tuple[int, int] | None]] = {}
        for message_id, event, at, details in self.db.execute(
            f"SELECT message_id, event, min(at), max(details) FROM message_events WHERE chat_id = ? "
            f"AND message_id IN ({marks}) AND event IN ('deleted', 'deleted_by_cleanup') GROUP BY message_id, event",
            (chat_id, *message_ids),
        ):
            if message_id not in found or event == "deleted_by_cleanup":
                copy = (json.loads(details or "{}") or {}).get("copy_in") if event == "deleted_by_cleanup" else None
                found[message_id] = (event, at, (int(copy[0]), int(copy[1])) if copy else None)
        return found


# CSS: web/viewer.css, a static file (D095)

# SCRIPT: web/chat.js, a static file (D095)


# Changes (blocks) need this token, which only pages served by this viewer carry; with the Host check, other sites
# and DNS-rebinding pages can neither read the archive nor change it.
WRITE_TOKEN = secrets.token_urlsafe(24)


# The frontend's modules (60-FRONTEND, Q74): vendored Lit and Web Awesome and our components, served from the package
# at /static/; one import map names them, so a component imports "lit" or "@kept/..." and every page reuses them.
STATIC_DIR = config.package_file("viewer/web")  # a folder, or a place inside the app's kept.zip (D125)
ASSET_VERSION = build.version()  # in the stylesheet's and script's address: a new build is fetched again


def static_file(base: Traversable, relative: str) -> Traversable | None:
    """The file `relative` (a/b.js) under `base`, or None: no step out of it ("..", a drive, a backslash), and only a
    file. By name parts, not resolve(): `base` may be a place inside the app's kept.zip (D125)."""
    parts = relative.split("/")
    if any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts):
        return None
    target = base.joinpath(*parts)
    return target if target.is_file() else None


STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".json": "application/json; charset=utf-8",
}
IMPORT_MAP = {
    "imports": {
        "lit": "/static/vendor/lit/index.js",
        "lit/": "/static/vendor/lit/",
        "lit-html": "/static/vendor/lit-html/lit-html.js",
        "lit-html/": "/static/vendor/lit-html/",
        "lit-element/": "/static/vendor/lit-element/",
        "@lit/reactive-element": "/static/vendor/@lit/reactive-element/reactive-element.js",
        "@lit/reactive-element/": "/static/vendor/@lit/reactive-element/",
        "webawesome/": "/static/vendor/webawesome/",
        "@kept/": "/static/components/",
    }
}
# Pages load nothing from elsewhere: scripts, styles, pictures, fonts and requests stay on this viewer (data: for the
# icons Web Awesome draws inline; inline scripts and styles because the older pages are built that way).
# The chat header folded (its button, remembered in this browser): set before the first paint, so it never jumps
HEAD_FOLD = (
    "<script>try{if(localStorage.getItem('kept.headFolded')==='1')document.currentScript"
    ".previousElementSibling.classList.add('folded')}catch(e){}</script>"
)  # <kept-chat-head> reads it

CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self' data:; "
    "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def user_styles() -> bytes:
    """Settings > Viewer > Your own look (Q317, Q318): each rule that is on, as `selector { its CSS }`, in their
    order. Checked when saved (catalog: braces paired, no <); a wrong rule only changes the look."""
    rules = settings_file.load().viewer.styles
    said = [f"/* {r.name.replace('*/', '* /')} */\n{r.selector} {{\n{r.css}\n}}\n" for r in rules if r.on]
    return "".join(said).encode("utf-8")


def _components_head() -> str:
    """What a page built from components needs in its head: the import map, Web Awesome's theme, the shared setup."""
    return (
        f'<script type="importmap">{json.dumps(IMPORT_MAP)}</script>'
        '<link rel="stylesheet" href="/static/vendor/webawesome/styles/themes/default.css">'
        '<script type="module" src="/static/components/base.js"></script>'
    )


def menu_view() -> dict[str, Any]:
    """What <kept-menu> draws (web/components/menu.js): the pages, the modules' among them (D116), each its icon and
    name; the background work's three levels (D132: "both in the tray and on the site") and the one in force; last,
    kept's repository on GitHub (the user, 2026-12-20: "I want here a link to GitHub")."""
    from kept.core import power, updates

    try:
        now = power.level()
    except Exception:  # unreadable settings: the levels are still offered, none marked
        now = ""
    links = [
        _menu_link("/settings", "Settings", "⚙ Settings"),
        _menu_link("/jobs", "start, follow and stop jobs: sync, links, offline steps, verify", "🏃 Jobs"),
        _menu_link("/doctor", "what is missing in the archive, and fix it", "🩺 Doctor"),
        _menu_link(
            "/status", "what kept holds, what is left, where the files are, what deduplication saved", "📊 Statistics"
        ),
        _menu_link("/import", "bring in an export: X (Twitter) data archives", "📥 Import"),
        *(_menu_link(path, p.tip, p.link) for path, (_, p) in module_pages().items()),
        _menu_link("/secrets", "passwords, keys and cookies of the accounts kept uses, sealed", "🔐 Secrets"),
    ]
    return {
        "links": links,
        "level": now,
        "levels": [{"level": level, "label": label, "tip": power.TIPS[level]} for level, label in power.LEVELS.items()],
        "source": _menu_link(
            f"https://github.com/{updates.REPOSITORY}",
            "kept's code, releases and issues on GitHub (a new tab)",
            "🐙 kept on GitHub",
        ),
    }


def _warm_search() -> None:
    """The search's model loaded before the query comes (D177); a failure is the search's to say, not this."""
    try:
        for warm in registry.services("search-warm"):
            warm()
    except Exception as e:  # noqa: BLE001 (a warm-up: never an error of its own)
        log.debug("viewer: the search's model did not load ahead: %s", e)


def icon_state(db: sqlite3.Connection | None = None) -> IconState:
    """What kept's icon shows now (D172, viewer/icon.py): the background work's level, whether a job runs, whether
    the secret store is locked. Read only: a run whose process died is closed by jobs.running, not here."""
    from kept.core import power
    from kept.runs import jobs
    from kept.viewer import icon, vault_page

    try:
        level = power.level()
    except Exception:  # unreadable settings: drawn as Full power
        level = "full"
    store = vault_page.open_json()
    own = db is None
    try:
        db = archive.connect_readonly() if own else db
        pids = [r[0] for r in db.execute("SELECT pid FROM job_runs WHERE finished_at IS NULL")]
    except sqlite3.Error:
        pids = []
    finally:
        if own and db is not None:
            db.close()
    return icon.State(level, any(jobs.alive(pid) for pid in pids), store["exists"] and not store["open"])


def _page_icon() -> str:
    """The tab's icon a page starts with: as things are now (menu.js follows the changes); the plain one if that
    cannot be read."""
    try:
        return icon_href(icon_state())
    except Exception:
        return "/favicon.png?level=full&running=0&locked=0"


def icon_href(state: IconState) -> str:
    """The tab's icon for a state: /favicon.png with the state in its query (each state cached as its own file)."""
    return f"/favicon.png?level={state.level}&running={int(state.running)}&locked={int(state.locked)}"


def glance_json(db: sqlite3.Connection) -> dict[str, Any]:
    """/api/glance, what the header looks at every 10 s (menu.js): the store (its padlock, D142), the level, a job
    running, and the tab's icon for them (D172)."""
    from kept.viewer import vault_page

    state = icon_state(db)
    return {
        "store": vault_page.open_json(),
        "level": state.level,
        "running": state.running,
        "icon": icon_href(state),
        "words": state.words(),
    }


# its point (D214, D218): each module's file drawing its parts of a message card, in its own `resources` folder; the
# file exports parts(kit) -> {type: (part, card) => template}, loaded by message-body.js
CARD_PARTS = registry.declare(registry.Point("kept.card-parts", str))


# its points (D101, D116, D218): each module's pages, "/path" -> Page (its component and header link), and its routes,
# "GET /api/x" or "POST /api/x" -> fn(db, request) -> JSON (Refused: 400)
PAGES = registry.declare(registry.Point("kept.pages", dict))
ROUTES = registry.declare(registry.Point("kept.routes", dict))


def module_pages() -> dict[str, tuple[registry.Plugin, registry.Page]]:
    """Every module's page by its path, in the build's order."""
    return {path: (m, page) for m, pages in registry.contributors(PAGES) for path, page in pages.items()}


def module_route(method: str, path: str) -> Callable | None:
    """The module's function answering a viewer request ("GET", "/api/telegram"), or None: called with the archive
    and the request (the query's parameters, or the posted JSON), it answers what is sent back as JSON."""
    key = f"{method} {path}"
    return next((routes[key] for routes in registry.contributions(ROUTES) if key in routes), None)


# its point (D216, D218): each module's kind of text in words, for the search help's seen: ("text in its pictures")
TEXT_WORDS = registry.declare(registry.Point("kept.text-words", str, many=True))


def seen_kinds() -> list[tuple[str, str]]:
    """(kind, its words) for the search's seen: filter: the message's own text, then each module's kind of text, in
    the build's order."""
    words = {m.name: w for m, w in registry.contributors(TEXT_WORDS)}
    found = [("text", "the message's own text")]
    for kind, service in dataflow.text_kinds():
        module = next((m for m in registry.modules() if registry.published(m, "texts-of-message") is service), None)
        found.append((kind, words.get(module.name, "") if module else ""))
    return found


def card_part_scripts() -> list[str]:
    """Each module's card-parts file, as the page loads it, in the build's order."""
    return [f"/static/modules/{m.name}/{file}" for m, file in registry.contributors(CARD_PARTS) if m.resources]


def places_view() -> dict[str, dict[str, str]]:
    """The places a text may name, for places.js (D213): every Settings section by its title, the core's and the
    modules' (catalog.SECTIONS, their anchors), and every module's page by its title and by its menu's words ("the
    Compare page", whose title is "Compare a folder")."""
    from kept.core import catalog

    pages = {}
    for path, (_, page) in module_pages().items():
        words = page.link.lstrip("".join(c for c in page.link if not c.isalnum())).strip()  # "🔍 Compare": "Compare"
        pages.update({f"{page.title} page": path, f"{words} page": path})
    return {"settings": {section[1]: key for key, section in catalog.SECTIONS.items()}, "pages": pages}


def page(title: str, body: str, query: str = "", components: bool = True) -> bytes:
    root = ' data-webawesome="/static/vendor/webawesome"' if components else ""
    return f"""<!doctype html><html lang="en"{root}><head><meta charset="utf-8"><meta name="kept-token" content="{WRITE_TOKEN}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · kept</title>
<link rel="icon" type="image/png" href="{esc(_page_icon())}">
{_components_head() if components else ""}<link rel="stylesheet" href="/static/viewer.css?v={ASSET_VERSION}"><link rel="stylesheet" href="/api/styles.css"></head><body>
<header><a class="home" href="/">kept</a>
<form action="/search"><input name="q" value="{esc(query)}" placeholder="Search messages, captions, link previews"
 autocomplete="off" autofocus><button>Search</button><kept-search-tips></kept-search-tips></form>
<kept-menu data-view="{esc(json.dumps(menu_view(), ensure_ascii=False))}"></kept-menu></header>
<main>{body}</main><script>const BADGE_TIPS = {json.dumps(BADGE_TIPS)};
window.KEPT_STAGES = {json.dumps(progress.stage_looks(), ensure_ascii=False)};
window.KEPT_PLACES = {json.dumps(places_view(), ensure_ascii=False)};
window.KEPT_CARD_PARTS = {json.dumps(card_part_scripts())};
window.KEPT_SEEN = {json.dumps(seen_kinds(), ensure_ascii=False)};</script>
<script src="/static/chat.js?v={ASSET_VERSION}"></script></body></html>""".encode()


def dead_mark(dead: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """The header's mark on a message linking to deleted posts: its words, and the why for its tooltip."""
    return {
        "t": "dead",
        "n": len(dead),
        "posts": [{"post": post, "host": host, "day": day} for post, (host, day) in dead.items()],
    }


def nothing_left(message: dict[str, Any], caps: "Sequence[Capture]") -> bool:
    """Every link of the message is to a deleted post, and nothing else is there: no text besides the links, no
    preview of its own (a historical preview keeps it open), nothing captured. Such a card starts collapsed."""
    item = items.item(message)
    if item.kind != "text" or item.previewed:
        return False
    urls = items.links_of(message)
    dead = captures.dead_posts(caps)
    if not urls or any(clean_url(u) not in dead for u in urls):
        return False
    if any(c["status"] == "ok" for c in caps):  # an old cached preview of the link as shared, say
        return False
    text = item.text
    for url in urls:
        text = text.replace(url, "")
    return not text.strip()


def drawn_files(found: Any) -> list[str]:
    """The addresses of every file a card's data draws: each "file" with a "url", and each of "files" (an album
    preview's), at any depth."""
    urls: list[str] = []
    if isinstance(found, dict):
        if isinstance(found.get("file"), dict) and found["file"].get("url"):
            urls.append(found["file"]["url"])
        urls += [f["url"] for f in found.get("files") or [] if isinstance(f, dict) and f.get("url")]
        for value in found.values():
            urls += drawn_files(value)
    elif isinstance(found, list):
        for value in found:
            urls += drawn_files(value)
    return urls


def message_card(*args: Any, **kwargs: Any) -> str:
    """One message as its <kept-message> tag, for the pages still made on the server (one card, its versions)."""
    return card_html(message_part(*args, **kwargs))


def card_html(part: dict[str, Any]) -> str:
    """A message's part as the tag <kept-message> draws itself from (its view model in data-card)."""
    attrs = "".join(f' {name}="{esc(str(value))}"' for name, value in part["attrs"].items())
    return f'<kept-message{attrs} data-card="{esc(json.dumps(part["card"], ensure_ascii=False))}"></kept-message>'


def fetchable(found: Any) -> list[str]:
    """The files of a card's body not here that Telegram still has (their `fetch`, card.placed), in order, once each:
    what its Download all asks for."""
    keys: list[str] = []
    stack = [found]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if isinstance(value.get("fetch"), str) and value["fetch"] not in keys:
                keys.append(value["fetch"])
            stack.extend(reversed(list(value.values())))
        elif isinstance(value, list):
            stack.extend(reversed(value))
    return keys


def message_part(
    a: Archive,
    row: MessageRow,
    urls: dict[tuple[int, str], str],
    deleted: dict[int, tuple[str, str, tuple[int, int] | None]],
    caps: "Sequence[Capture] | None" = None,
    history: list[sqlite3.Row] | None = None,
    state: tuple[dict[str, Any], str] | None = None,
    download: str | None = None,
    handle: bool = False,
    day: str | None = None,
    pos: int | None = None,
    collapsed: bool = False,
    in_group: bool = False,
    hidden: bool = False,
    separated: bool = False,
    copy_of: int | None = None,
    reply_to: int | None = None,
    similar_to: int | None = None,
    chat_id: int | None = None,
    copy_why: str = "",
    why_here: str = "",
    original: tuple[int, int] | None = None,
    in_chat: bool = False,
    picture_texts: dict[str, tuple] | None = None,
    speech_texts: list[tuple[str, str]] | None = None,
    tag_keys: list[str] | None = None,
    also: list[tuple[int, int]] | None = None,
    translations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One message, as the list draws it: {"t": "message", "attrs": the card element's (class, id, its day, its
    block's place, a download's tip), "card": its view model}. With `history` (all its versions), the body becomes version tabs, the newest selected.
    `tag_keys`: its tags, shown as chips at the bottom right with a way to add one (None: no tag row).
    `download` ('pending' or 'failed') tints the card. `collapsed`: one line until opened; `hidden`: hidden inside
    its group; `separated`: the user split it off a group (a flag with ways back)."""
    message = render.raw_json(row["raw"])
    item = items.item(message)
    message_id = row["message_id"]

    def media_url(unique_id: str) -> str | None:
        # its own file, else one a page shows that another message downloaded: found by its id (D252)
        return urls.get((message_id, unique_id)) or a.stored_file(unique_id)

    texts, drawn = picture_texts or {}, set()  # sha256 -> what was read in it; the files drawn with their text

    def text_under(url: str) -> dict[str, Any] | str:  # each file's text under it, in the tab that shows it (D094)
        sha = url.rsplit("/", 1)[-1]
        if sha not in texts:
            return ""
        drawn.add(sha)
        return picture_text(*texts[sha])

    def archived(chat: int, number: int) -> int | None:
        return (
            a.box(chat)
            if a.db.execute(  # its container: the "go to it" link (D111)
                "SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat, number)
            ).fetchone()
            else None
        )

    iv_href, variants, notes, best, more = items.capture_parts(
        message, caps or [], media_url, a.preview_score, archived
    )
    translated = [n for n in notes if n.get("type") == "capture:translation"]  # tabs beside its text (D141)
    if translations is None:  # this PC's translations, any source's (D237); a page asks for all its cards' at once
        translations = page_translations(a, {0: message}).get(0, [])
    translated += [t for t in translations if "preview" not in t]
    # a preview translated here: a tab beside the preview, after the link's other renderings (never opened first)
    variants = [*variants, *((t["name"], items.preview(t["preview"], media_url) or {}, t["tip"]) for t in translations if "preview" in t)]  # fmt: skip
    notes = [n for n in notes if n.get("type") != "capture:translation"]

    def shaped(
        m: dict[str, Any],
    ) -> dict[str, Any]:  # what the message holds (message_data, as the command line has it)
        found = items.body(m, media_url)
        if found["kind"] == "Text" and found.get("preview") and iv_href:
            found["preview"]["iv_href"] = iv_href  # its Instant View, archived here
        if found["kind"] == "Text" and variants:  # the link's other renderings: tabs beside Telegram's preview
            found["variants"] = [{"name": n, "preview": v, "tip": t} for n, v, t in variants]
            found["best"] = best
        if translated and (found.get("text") or {}).get("text"):
            found["translations"] = [{k: t[k] for k in ("name", "text", "tip")} for t in translated]
        return found

    shown_versions, body = None, None
    if history and len(history) > 1:  # every version as a tab, the newest selected
        shown_versions = []
        for i, v in enumerate(history):
            this, before = render.raw_json(v["raw"]), render.raw_json(history[i - 1]["raw"]) if i else None
            shown_versions.append(
                {
                    "label": f"v{v['version_no']}",
                    "body": shaped(this),
                    "tip": f"captured {render.local(v['captured_at'])} · {items.change(this, before)}",
                }
            )
    else:
        body = shaped(message)
    files: dict[str, dict[str, Any]] = {}  # under each file the card draws: its codec line, the text read in it,
    on_card = list(dict.fromkeys(drawn_files([shown_versions or body, more, notes])))  # a picture's original (D224)
    bigger = a.picture_originals()
    for url in on_card:
        extra = {
            "meta": render.MEDIA_CAPTION.get()(url),
            "read": text_under(url),
            "original": bigger.get(url.removeprefix("/media/")),
        }
        if any(extra.values()):
            files[url] = {k: v for k, v in extra.items() if v}
    chat = row["chat_id"]
    head: list[dict[str, Any]] = [
        {
            "t": "date",
            "href": f"/message/{a.item_id(chat, message_id)}",
            "when": render.when(item.time),
            "moved": places.moved(row),
        }
    ]
    if (sender := a.sender(item)) is not None:  # who said it, in a group or a private chat (D163)
        head.insert(0, sender)
    if in_chat:  # the timeline: which chat this message is in, a link to it there
        head.insert(
            0,
            {
                "t": "in_chat",
                "chat": chat,
                "container": a.box(chat),
                "where": a.chat_title(chat) or str(chat),
                "avatar": a.avatar(chat, 16),
            },
        )
    own = items.message_link(message) or {"number": "", "href": "", "site": ""}  # each source its own target
    href = own["href"] if message_id not in deleted else ""  # gone from its source: nothing to open there
    head[-1].update(no=own["number"], no_href=href, site=own["site"])
    if href:
        head.append({"t": "web", "href": href, "site": own["site"]})
    if href and (
        public := items.public_link(a.username(chat), chat, message_id)
    ):  # both (Q196: "for publish show both")
        head.append({"t": "web", "href": public, "site": own["site"], "label": public.split("://", 1)[-1],
                     "tip": "the public post: opens for anyone, not only the channel's members"})  # fmt: skip
    if item.edited:
        head.append({"t": "edited", "when": render.when(item.edited)})
    if dead := captures.dead_posts(caps or []):
        head.append(dead_mark(dead))
    if any(c["kind"] == "story" and c["status"] == "unavailable" and not captures.skipped(c["detail"])
           for c in caps or []):  # fmt: skip
        head.append({"t": "story_gone"})
    if row["version_no"] > 1:
        head.append({"t": "versions", "n": row["version_no"]})
    if original is not None:  # forwarded from a post archived in another chat (the timeline)
        head.append(
            {
                "t": "original",
                "chat": original[0],
                "container": a.box(original[0]),
                "id": original[1],
                "where": a.chat_title(original[0]) or str(original[0]),
            }
        )
    if also:  # the same post in other chats (D235): a published copy, another forward of it
        head.append(
            {
                "t": "also",
                "where": [
                    {"container": a.box(c), "id": m, "where": a.chat_title(c) or str(c)}
                    for c, m in also[: other_chats.SHOWN]
                ],
                "more": max(0, len(also) - other_chats.SHOWN),
            }
        )
    if reply_to is not None:  # a reply within this chat: it stands with the message it answers
        head.append({"t": "reply_to", "id": reply_to})
    elif (answered := reply_elsewhere(a, item)) is not None:
        head.append({"t": "reply_elsewhere", "where": answered})
    if copy_of is not None:  # the same thing earlier in this block or group
        head.append({"t": "copy_of", "id": copy_of, "why": copy_why})
    if similar_to is not None:  # looks like another picture, not close enough to join on its own
        head.append({"t": "similar_to", "id": similar_to})
    gone = deleted.get(message_id)
    classes = f"msg deleted {'cleanup' if gone[0] == 'deleted_by_cleanup' else 'elsewhere'}" if gone else "msg"
    classes += " collapsed" * collapsed + " hidden-part" * hidden
    day = day or render.when(item.time)[:10]  # a block member: its block's day, for the rail
    attrs: dict[str, Any] = {"class": classes, "id": f"m{message_id}", "data-day": day}
    if download:
        attrs["class"] += f" download-{download}"
        attrs["title"] = (
            "a file of this message failed to download"
            if download == "failed"
            else "a file of this message is waiting to download"
        )
    if pos is not None:  # a block member: the block's place, for the address bar
        attrs["data-pos"] = pos
    read = [picture_text(*found) for sha, found in texts.items() if sha not in drawn]  # files the card does not show
    card = {  # what <kept-message> (web/components/message.js) draws (D100)
        "id": message_id,
        "chat": chat,
        "container": a.box(chat),
        "item": a.item_id(chat, message_id),
        "head": head,
        "tools": {"collapsed": collapsed, "in_group": in_group, "hidden": hidden, "separated": separated}
        if handle
        else None,
        "grip": {"why": why_here} if handle else None,
        "deletion": deletion_of(a, gone) if gone else None,
        "collapsed": collapsed_summary(item) if collapsed else None,
        "stats": {"parts": render.stats_parts(items.numbers(state[0])), "at": state[1]}
        if state and render.stats_parts(items.numbers(state[0]))
        else None,
        "tags": tag_chips(chat, tag_keys) if tag_keys is not None else None,
        # still HTML, until their slices: the reply's quote and the forward line, the body, what was read and noted
        "quote": item.reply.quote if item.reply else None,
        "forward": forward(a, message),
        "body": body,
        "versions": shown_versions,
        "files": files,
        "fetch": fetchable(body),  # its files not here that Telegram has: the card's Download all (30-TODO)
        "hashtag": render.HASHTAG_LINK.get()(""),  # a hashtag's link, the tag to be added at its end
        "more": more,  # the post's further links, each with its tabs
        "notes": notes,  # what was captured about its links, typed parts (D101)
        "read": read,  # the text read in files the card does not draw
        "heard": [{"language": lang, "text": t} for lang, t in speech_texts or []],  # Whisper's transcripts
    }
    return {"t": "message", "attrs": attrs, "card": card}


def tag_chips(chat_id: int, keys: list[str]) -> list[dict[str, str]]:
    """A card's tags (D056): each filters the chat by itself; the user's own (kind "custom") can be removed."""
    return [
        {
            "key": key,
            "label": tags.label_of(key),
            "href": _link(chat_path(chat_id), {"tags": key}),
            "kind": {"tag": "custom", "hashtag": "hashtag"}.get(key.partition(":")[0] if ":" in key else "", "fixed"),
        }
        for key in keys
    ]


def reply_elsewhere(a: Archive, item: items.Item) -> str | None:
    """'↩ reply to a message in <chat>' for a reply to another chat's message (it cannot join it), else None."""
    if item.reply is None or item.reply.chat in (0, item.chat):
        return None
    return a.chat_title(item.reply.chat) or "another chat"


def picture_text(where: str, text: str, by: str = "", others: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """The text read in a picture or a video's frames: its best reading (`by` which engine), and the other engines'
    folded inside (D090: kept, not shown by default). Drawn under the file it was read in, in whichever tab shows it
    (D094); at the card's bottom only for a file the card does not show."""
    return {
        "where": "video" if where == "video" else "picture",
        "text": text,
        "by": by,
        "others": [{"by": name, "text": other} for name, other in others or []],
    }


def forward(a: Archive, message: dict[str, Any]) -> dict[str, Any] | None:
    """Where a forwarded message comes from: `key` (the same for every message from that chat or person, so a run of
    them can say it once), `name`, `avatar`, `when` (sent there), and its original (Archive.original)."""
    origin = items.item(message).forward
    if origin is None:
        return None
    avatar = ""
    if origin.kind == "chat":
        name, avatar = a.chat_title(origin.chat) or f"chat {origin.chat}", a.avatar(origin.chat, 20)
        name += f" ({origin.signature})" if origin.signature else ""
    elif origin.kind == "user":
        name, avatar = a.user_name(origin.user) or f"user {origin.user}", a.user_avatar(origin.user)
    else:
        name = origin.name or "unknown"
    return {"key": origin.key, "name": name, "avatar": avatar, "when": render.when(origin.time), **a.original(message)}


KIND_WORDS = {"round": "round video", "voice": "voice message", "self-destructing": "self-destructing message"}


def deletion_of(a: Any, gone: tuple[str, str, tuple[int, int] | None]) -> list[Any]:
    """A card's deletion note: [event, when, the copy that stays as {where, href} or None] (message.js)."""
    event, at, copy = gone
    if copy is None:
        return [event, at, None]
    item = a.item_id(*copy)
    return [event, at, {"where": a.chat_title(copy[0]) or str(copy[0]), "href": f"/message/{item}" if item else ""}]


def collapsed_summary(item: items.Item) -> str:
    """A collapsed message in one line: its own text, else its link preview's title, else what it holds."""
    text = " ".join(item.text.split()) or item.title.strip() or f"[{KIND_WORDS.get(item.kind, item.kind)}]"
    return text if len(text) <= 160 else text[:157] + "…"


def block_part(
    kind: str,
    parts: list[dict[str, Any]],
    member_ids: list[int],
    first: int,
    last: int,
    hashtags: list[str] | None = None,
    hidden: int = 0,
    why: str | tuple[str, str] = "",
) -> dict[str, Any]:
    """A block (web/components/message-parts.js draws it): its parts stacked under a bar with why it was made (a
    short label, the whole of it in the tip), its parts' hashtags together (each with its link), how many parts are
    hidden. first/last: the timeline positions it occupies (for paging)."""
    label, full = why if isinstance(why, tuple) else (why, why)
    link = render.HASHTAG_LINK.get()
    return {
        "t": "block",
        "kind": kind,
        "members": member_ids,
        "first": first,
        "last": last,
        "why": label,
        "full": full,
        "tags": [{"tag": t, "href": link(t)} for t in hashtags or []],
        "hidden": hidden,
        "parts": parts,
    }


def joined_hashtags(seq: list[MessageRow]) -> list[str]:
    """Every part's hashtags, once each, in reading order: a block carries them all."""
    return list(dict.fromkeys(t for r in seq for t in items.item(render.raw_json(r["raw"])).hashtags))


def placeholder(a: Archive, chat_id: int, row: MessageRow, anchor: int, kind: str = "manual") -> dict[str, Any]:
    """Where a message moved into a block used to stand (`kind`: the block's): the line opens the message right here
    (and closes it); the link beside it goes to the block, at `anchor`, shown `there` (its date)."""
    found = a.db.execute("SELECT date FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, anchor)).fetchone()
    return {
        "t": "moved",
        "id": row["message_id"],
        "chat": chat_id,
        "container": a.box(chat_id),
        "kind": kind,
        "anchor": anchor,
        "when": render.when(items.item(render.raw_json(row["raw"])).time),
        "there": render.when(found[0]) if found else "?",
    }


def similar_pictures(
    a: Archive, chat_id: int, rules: settings_file.DuplicateSettings, copies: list[list[int]]
) -> dict[int, int]:
    """message id -> the closest other picture that looks similar but was not joined (for a look), in this chat."""
    if rules.picture_similar_distance <= max(rules.picture_join_distance, -1):
        return {}
    together = {m: i for i, g in enumerate(copies) for m in g}
    best: dict[int, tuple[int, int]] = {}
    for x, y, d in picture.chat_pairs(a.db, chat_id, rules.picture_similar_distance, rules.picture_aspect_tolerance):
        if d <= rules.picture_join_distance or (x in together and together.get(y) == together[x]):
            continue  # joined already
        for m, other in ((x, y), (y, x)):
            if m not in best or d < best[m][1]:
                best[m] = (other, d)
    return {m: other for m, (other, _) in best.items()}


def gap_note(a: Archive, chat_id: int, older: int | None, newer: int, oldest: bool = False) -> dict[str, Any]:
    """A marker where the archive has a hole: a sync stopped before reading what lies between two messages (`from`
    and `to`, their dates), or before reaching the chat's first message (`from` None)."""

    def when(m: int) -> sqlite3.Row | None:
        return a.db.execute("SELECT date FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, m)).fetchone()

    upper = when(newer)
    lower = None if oldest or older is None else when(older)
    return {
        "t": "gap",
        "first": newer,
        "chat": chat_id,
        "from": None if oldest or older is None else (render.when(lower[0]) if lower else "?"),
        "to": render.when(upper[0]) if upper else "?",
    }


def cards(
    a: Archive,
    chat_id: int,
    rows: Sequence[MessageRow],
    state: blocks.State | None = None,
    groups: list[list[int]] | None = None,
    spans: list[coverage.Span] | None = None,
    dups: list[list[int]] | None = None,
    copies: list[list[int]] | None = None,
    similar: dict[int, int] | None = None,
    replies: dict[int, int] | None = None,
    editable: bool = True,
    timeline: bool = False,
    also_in: dict[tuple[int, int], list[tuple[int, int]]] | None = None,
    translations_in: dict[tuple[int, int], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Messages in order, as the list's parts (D100 slice 7): consecutive album members grouped; manual blocks at
    their anchors, with placeholders at their members' own places; automatic groups (`groups`) joined; a gap note
    where the archive has a hole."""
    state = state or blocks.empty()
    members = blocks.member_of(state)
    replies = replies or {}
    a.preload_items(chat_id, [r["message_id"] for r in rows])  # each card's link, in one query for the page
    # Only the duplicate groups this page's messages are in (their order kept: a message in two keeps the first): every
    # group of the chat was looked at for each chat on a Timeline page, 30,000 in the biggest (0.25 s, 2026-12-20)
    shown_ids = {r["message_id"] for r in rows}
    for group in [g for g in dups or [] if not shown_ids.isdisjoint(g)]:  # duplicate groups stand at their oldest
        # copy, like manual blocks at their anchor
        inside = set(group)  # a set: a list made this quadratic, 8.5 s of a Timeline page on big groups (2026-12-20)
        kind = "reply" if any(replies.get(m) in inside for m in group) else "dup"  # a reply keeps a group open
        members.update((m, {"anchor": group[0], "members": group, "kind": kind}) for m in group if m not in members)
    choices, hidden_ids = state.get("collapsed", {}), set(state.get("hidden", []))
    separated_ids = blocks.separated_by_user(state)
    copy_of: dict[int, int] = {}  # a later copy inside a block or group -> its first copy there
    copy_why: dict[int, str] = {}  # ... and why it counts as one
    part_why: dict[int, str] = {}  # why each part is in its block or group: the tooltip of its tab
    stored = {m: set(s) for m, s in stored_files(a, chat_id).items()} if copies or dups else {}

    def note_copies(ids_in: list[int]) -> list[str]:
        """Mark later copies among these parts; returns every reason found (for the group's bar)."""
        reasons: list[str] = []
        for group in copies or []:
            inside = [m for m in ids_in if m in group]
            for m in inside[1:]:
                copy_of[m] = inside[0]
                found = (
                    duplicates.why(
                        render.raw_json(by_id[inside[0]]["raw"]), render.raw_json(by_id[m]["raw"]), prints, stored
                    )
                    if inside[0] in by_id and m in by_id
                    else []
                )
                copy_why[m] = ", ".join(found)
                reasons += found
        return list(dict.fromkeys(reasons))

    by_id = {r["message_id"]: r for r in rows}
    group_by_id: dict[int, list[int]] = {}
    for group in groups or []:
        shown = [m for m in group if m in by_id and m not in members]
        if len(shown) > 1:
            group_by_id.update((m, shown) for m in shown)
    wanted = [
        m
        for r in rows
        if (b := members.get(r["message_id"])) and b["anchor"] == r["message_id"]
        for m in b["members"]
        if m not in by_id
    ]
    if wanted:
        marks = ",".join("?" * len(wanted))
        for r in a.db.execute(
            f"SELECT chat_id, message_id, version_no, raw FROM latest_versions WHERE chat_id = ? "
            f"AND message_id IN ({marks})",
            (chat_id, *wanted),
        ):
            by_id[r["message_id"]] = r
    message_ids = list(by_id)
    prints = picture.load(a.db, chat_id, message_ids) if copies or dups else {}  # the page's own: `why` asks no other
    urls, deleted, caps = (
        a.media_urls(chat_id, message_ids),
        a.deleted(chat_id, message_ids),
        a.captures(chat_id, message_ids),
    )
    for key, error in a.failures(chat_id, message_ids).items():  # failed or gone files: why, where the media would be
        urls.setdefault(key, error)
    histories, states, downloads = (
        a.histories(chat_id, message_ids),
        a.states(chat_id, message_ids),
        a.downloads(chat_id, message_ids),
    )
    read_texts = registry.ask(
        "texts-by-file", a.db, chat_id, message_ids, missing={}
    )  # each picture's text, and by what
    tagged = message_tags(a, chat_id)
    heard = registry.ask("transcripts-of", a.db, chat_id, message_ids, missing={})  # what is said in the videos
    # The timeline: forwards of posts archived in another chat (the originals are on the timeline too), and the groups
    # made only of such forwards whose originals are one group there as well (the same, or a part of it)
    elsewhere = archived_originals(a, list(by_id.values())) if timeline else {}
    also = also_in if also_in is not None else copies_elsewhere(a, list(by_id.values()))  # elsewhere too (D235)
    translated = (  # this PC's translations as tabs (D237), for the page at once
        translations_in
        if translations_in is not None
        else page_translations(a, {(chat_id, m): render.raw_json(r["raw"]) for m, r in by_id.items()})
    )
    hidden_parts: set[int] = set()
    if elsewhere:
        albums: dict[int, list[int]] = {}
        for m, r in by_id.items():
            if album := items.item(render.raw_json(r["raw"])).group:
                albums.setdefault(album, []).append(m)
        candidates = (
            {tuple(b["members"]) for b in members.values()}
            | {tuple(g) for g in group_by_id.values()}
            | {tuple(g) for g in albums.values() if len(g) > 1}
        )
        for group in candidates:
            if all(m in elsewhere for m in group) and originals_together(a, [elsewhere[m] for m in group]):
                hidden_parts.update(group)

    def card(row: MessageRow, day: str | None, pos: int | None, kind: str | None = None) -> dict[str, Any]:
        mid = row["message_id"]
        day = day or day_of(row)
        # later copies start collapsed, and so do links to deleted posts with nothing of them left, and (the
        # timeline) a lone forward of a post archived in another chat: the original is on the timeline too
        message = render.raw_json(row["raw"])
        alone = kind is None and not items.item(message).group
        default = (
            (kind == "dup" and mid != pos)
            or mid in copy_of
            or nothing_left(message, caps.get(mid) or [])
            or (alone and mid in elsewhere)
            or mid in hidden_parts
            or bool((gone := deleted.get(mid)) and gone[2])  # a copy removed from Telegram (D258, Q314)
        )
        collapsed = choices.get(str(mid), default)
        return message_part(
            a,
            row,
            urls,
            deleted,
            caps.get(mid),
            histories.get(mid),
            states.get(mid),
            downloads.get(mid),
            handle=editable,
            day=day,
            pos=pos,
            collapsed=collapsed,
            in_group=kind is not None,
            hidden=kind is not None and mid in hidden_ids,
            separated=mid in separated_ids,
            copy_of=copy_of.get(mid),
            reply_to=replies.get(mid),
            similar_to=(similar or {}).get(mid),
            chat_id=chat_id,
            copy_why=copy_why.get(mid, ""),
            why_here=part_why.get(mid, ""),
            original=elsewhere.get(mid),
            in_chat=timeline,
            picture_texts=read_texts.get(mid),
            speech_texts=heard.get(mid),
            tag_keys=tagged.get(mid, []),
            also=also.get((chat_id, mid)),
            translations=translated.get((chat_id, mid), []),
        )

    def plain(
        seq: list[MessageRow], day: str | None = None, pos: int | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        album: list[dict[str, Any]] = []
        album_id = 0
        for row in seq:
            # TDLib's JSON carries 64-bit numbers as strings: "0" means no album (and is truthy as a string)
            current = items.item(render.raw_json(row["raw"])).group
            if album and (not current or current != album_id):
                out.append({"t": "album", "parts": album} if len(album) > 1 else album[0])
                album = []
            if current:
                album.append(card(row, day, pos, kind))
                album_id = current
            else:
                out.append(card(row, day, pos, kind))
        if album:
            out.append({"t": "album", "parts": album} if len(album) > 1 else album[0])
        return out

    out: list[dict[str, Any]] = []
    loose: list[MessageRow] = []
    shown_groups: set[int] = set()  # an automatic group's members, drawn whole at its first one (D165)
    previous = None  # the last message at its own time: a hole in the history lies between two such (by number)
    i = 0
    while i < len(rows):
        row = rows[i]
        mid = row["message_id"]
        if mid in shown_groups:
            i += 1
            continue
        if spans and not places.moved(row):
            if previous is not None and coverage.gap_between(spans, previous, mid):
                out += plain(loose)
                loose = []
                out.append(gap_note(a, chat_id, previous, mid))
            previous = mid
        block, group = members.get(mid), group_by_id.get(mid)
        if not block and not group:
            loose.append(row)
            i += 1
            continue
        out += plain(loose)
        loose = []
        if block and block["anchor"] == mid:
            kind = block.get("kind", "manual")
            day = day_of(row)
            seq = [by_id[m] for m in block["members"] if m in by_id]
            ids_in = [r["message_id"] for r in seq]
            reasons = note_copies(ids_in)
            answers = [m for m in ids_in if replies.get(m) in ids_in]
            why = (
                "copies: " + ", ".join(reasons)
                if kind == "dup"
                else "replies: "
                + ", ".join(f"#{m >> 20} answers #{replies[m] >> 20}" for m in answers)
                + ("; copies: " + ", ".join(reasons) if reasons else "")
                if kind == "reply"
                else "joined by you"
            )
            if kind == "reply":  # the label says how many answer what; the tip lists each (8 replies ran off the card)
                answered = sorted({replies[m] for m in answers})
                short = (
                    f"{units.count(len(answers), 'reply', 'replies')} to "
                    + ", ".join(f"#{m >> 20}" for m in answered[:3])
                    + (" …" if len(answered) > 3 else "")
                )
                why = (short + (f" · {units.count(len(reasons), 'copy', 'copies')}" if reasons else ""), why)
            for m in ids_in:
                if kind == "reply":
                    part_why[m] = (
                        f"Why here: it answers #{replies[m] >> 20}"
                        if m in answers
                        else f"Why here: a copy of #{copy_of[m] >> 20}: {copy_why.get(m)}"
                        if m in copy_of
                        else "Why here: the message the replies answer"
                    )
                elif kind == "dup":
                    part_why[m] = (
                        "Why here: the first copy"
                        if m == mid
                        else f"Why here: a copy of #{mid >> 20}: {copy_why.get(m) or 'the same content'}"
                    )
                else:
                    part_why[m] = "Why here: you joined it" + (
                        f" (and it is a copy of #{copy_of[m] >> 20}: {copy_why.get(m)})" if m in copy_of else ""
                    )
            out.append(
                block_part(
                    kind,
                    plain(seq, day, mid, kind),
                    ids_in,
                    mid,
                    mid,
                    joined_hashtags(seq),
                    sum(m in hidden_ids for m in ids_in),
                    why,
                )
            )
            i += 1
        elif block:
            out.append(placeholder(a, chat_id, row, block["anchor"], block.get("kind", "manual")))
            i += 1
        else:  # an automatic group, whole here: a forward at its original's time may stand between its members
            if group is None:
                raise RuntimeError("a message in neither a block nor a group was drawn as loose above")
            seq = [by_id[m] for m in group if m in by_id]
            shown_groups.update(group)
            i += 1
            ids_in = [r["message_id"] for r in seq]
            note_copies(ids_in)
            first, end = items.item(render.raw_json(seq[0]["raw"])), items.item(render.raw_json(seq[-1]["raw"]))
            together = first.time == end.time
            why = (
                f"sent together at {render.when(first.time)[11:]} · same sender"
                if together
                else f"forwarded one by one, {render.when(first.time)[11:16]}–"
                f"{render.when(end.time)[11:16]} · same sender, same source"
            )
            for m in ids_in:
                part_why[m] = (
                    f"Why here: {why} (automatic: consecutive messages sent in the same second by the "
                    f"same sender, such as a batch forwarded at once)"
                    if together
                    else f"Why here: {why} (automatic: consecutive forwards from the same source, close in time "
                    f"both when forwarded and when first posted; Settings, Copies)"
                )
            out.append(
                block_part(
                    "auto",
                    plain(seq, kind="auto"),
                    ids_in,
                    seq[0]["message_id"],
                    seq[-1]["message_id"],
                    joined_hashtags(seq),
                    sum(m in hidden_ids for m in ids_in),
                    why,
                )
            )
    out += plain(loose)
    return out


def day_of(row: Any) -> str | None:
    """The day a message stands at (its place: a forward at its original's, D165), for the rail; None when the row
    does not say (its own time is used)."""
    return render.when(row["place"])[:10] if "place" in row and row["place"] else None


def whole_groups(
    a: Archive,
    chat_id: int,
    rows: list[sqlite3.Row],
    select: str,
    args: list[Any],
    state: blocks.State,
    exclude: set[int] | None = None,
) -> tuple[list[sqlite3.Row], list[list[int]]]:
    """The page's automatic groups, with the page widened so a group at either end is not cut in two."""
    if not rows:
        return rows, []
    groups = blocks.runs(blocks.around(a.db, chat_id, [r["message_id"] for r in rows]), state, exclude=exclude)
    present = {r["message_id"] for r in rows}
    ends = {rows[0]["message_id"], rows[-1]["message_id"]}
    missing = [m for g in groups if ends & set(g) for m in g if m not in present]
    if missing:
        marks = ",".join("?" * len(missing))
        extra = a.db.execute(select + f" AND l.message_id IN ({marks})", [*args, *missing]).fetchall()
        rows = sorted([*rows, *extra], key=lambda r: (r["place"], r["message_id"]))
    return rows, groups


def _clock(seconds: float) -> str:
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def progress_view(state: dict[str, Any] | None, archived: int = 0) -> dict[str, Any] | None:
    """A live state as the page shows it: percent (None when the end is unknown) and one plain sentence.
    `archived`: the chat's archived messages, the reading's expected total when the sync sent none (a sync
    started before it did)."""
    if not state:
        return None
    current = state.get("current") or {}
    got = (state.get("bytes") or 0) + (current.get("got") or 0)
    done, total, total_bytes = state.get("done") or 0, state.get("total"), state.get("total_bytes") or 0
    estimate, fraction, unit = state.get("estimate") or 0, state.get("fraction"), state.get("unit", "")
    earlier = state.get("earlier") or {}
    if earlier and total:  # against the whole chat: what was stored before this run counts too
        done, total = done + earlier.get("done", 0), total + earlier.get("done", 0)
        got, total_bytes = got + earlier.get("bytes", 0), total_bytes + earlier.get("bytes", 0)
        unit = f"{unit} of {earlier.get('of', 'this chat')}"
    if state.get("phase") == "reading messages" and not total and not estimate and fraction is None:
        estimate = archived
    phase = (state.get("phase") or "working").capitalize()
    step = f"Step {state['step']} of {state['steps']} · " if state.get("step") and state.get("steps", 0) > 1 else ""
    percent = None
    if total_bytes:
        percent = min(100.0, 100 * got / total_bytes)
        parts = [
            f"{step}{phase}: {done:,} of {total:,} {unit}".strip(),
            f"{units.size(got)} of {units.size(total_bytes)} ({percent:.0f}%)",
        ]
    elif total:
        percent = min(100.0, 100 * done / total)
        parts = [f"{step}{phase}: {done:,} of {total:,} {unit} ({percent:.0f}%)"]
    elif estimate:  # an expected total: never shown as finished while it runs
        percent = min(99.0, 100 * done / estimate)
        parts = [f"{step}{phase}: {done:,} of about {max(estimate, done):,} {unit} ({percent:.0f}%)"]
    elif fraction is not None:
        percent = 100 * fraction
        parts = [f"{step}{phase}: {done:,} {unit}, about {percent:.0f}% of the history"]
    elif state.get("reached"):  # history no sync has read, of unknown length: how far back, no made-up share
        parts = [f"{step}{phase}: {done:,} {unit} so far, back to {state['reached']}".strip()]
    elif not done and state.get("activity"):  # a note, nothing counted: why a part of the run waits
        parts = [f"{step}{phase}: {state['activity']}"]
    else:  # nothing to measure against: the sentence only, no bar
        parts = [f"{step}{phase}: {done:,} {unit} so far".strip()]
    if state.get("left_seconds") is not None and done:
        parts.append(f"about {_clock(state['left_seconds'])} left")
    if current.get("of"):
        parts.append(
            f"now {current.get('what', 'a file')}: {units.size(current.get('got') or 0)} of {units.size(current['of'])}"
        )
    if state.get("activity") and (done or total or estimate or fraction is not None):
        parts.append(f"now {state['activity']}")
    # the whole program, as a washing machine shows it: from the state written last that has one (steps run at once).
    # A job of no stages (a folder comparison) written later left the Timeline with no circles, its bar and sentence
    # instead (2026-12-24: "no bubbles and i see the long text instead").
    staged = [s for s in [state, *(state.get("others") or [])] if s.get("pipeline")]
    latest = max(staged, key=lambda s: s.get("updated") or 0) if staged else state
    for other in state.get("others") or []:  # steps running at the same time (D061): one short clause each
        if other.get("activity") and not other.get("done") and not other.get("total"):  # a note, nothing counted
            parts.append(f"also {other.get('phase') or 'working'}: {other['activity']}")
            continue
        earlier = (other.get("earlier") or {}).get("done", 0) if other.get("total") else 0  # the whole, as above
        count = f"{(other.get('done') or 0) + earlier:,}" + (
            f" of {other['total'] + earlier:,}" if other.get("total") else ""
        )
        scope = f" of {(other.get('earlier') or {}).get('of', 'this chat')}" if earlier else ""
        if other.get("total") and (other.get("done") or 0) >= other["total"]:  # its work done, the step still waiting
            # for what the steps before it may bring: "7,335 of 7,335 videos", said as transcribing, read as stuck
            whole = f"{other['total'] + earlier:,} {other.get('unit', '')}{scope}".strip()
            parts.append(f"also {(other.get('phase') or 'working')}: done for all {whole}; waits for new ones")
            continue
        parts.append(f"also {(other.get('phase') or 'working')}: {count} {other.get('unit', '')}{scope}".strip())
    return {"percent": percent, "text": " · ".join(parts), "pipeline": stage_shares(latest.get("pipeline"), state)}


STAGE_SAID = {  # a stage's state in its tip (D197: "running or blocked or sleeping")
    "running": "running",
    "blocked": "waits its turn",  # behind another job's card or lock: contention
    "held": "held",  # it has work and something other than the user holds it (the disk's floor): drawn apart
    "sleeping": "sleeping",
    "done": "done",
    "waiting": "not started yet",
    "off": "off",
}


def stage_shares(pipeline: list[dict[str, Any]] | None, state: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Each stage as its circle shows it (D197; the user: "i want to see just how much left without details under each
    circle", "on hover you can show in tooltip detailed info", "running or blocked or sleeping 1234 out of 1234123 5%",
    "how much time left estimated", "keep the progress disc", "render failed sector too"): `percent` and
    `failed_percent` for its ring, `left` under it, `tip` with the rest. Its figures are its track's (the background
    run's), else its own live state's."""
    if not pipeline:
        return pipeline
    states = [state, *(state.get("others") or [])]
    return [_stage({k: v for k, v in stage.items() if k != "chats"}, states) for stage in pipeline]


def chat_progress(
    own: dict[str, Any] | None, run: dict[str, Any] | None, chat: dict[str, Any]
) -> dict[str, Any] | None:
    """A chat's card: its own steps' sentence, and the strip of what the runs do for this chat alone (D201, Q197: "we
    should tell truth to users"). The background run's strip, under every chat it worked on, lit OCR on a chat whose
    pictures it was not reading, and said the whole run's "2.7k left" and "68.2 GB left" under each. None when no
    step works on this chat now."""
    here = [own, *(own.get("others") or [])] if own else []
    everywhere = [run, *(run.get("others") or [])] if run else []
    on_it = [s for s in everywhere if not s.get("mode") and chat["chat_id"] in (s.get("on") or [])]
    if not here and not on_it:
        return None
    latest = max([*here, *everywhere], key=lambda s: s.get("updated") or 0)
    strip = [_chat_stage(stage, here, everywhere, chat) for stage in latest.get("pipeline") or []] or None
    if own:
        return {**(progress_view(own, chat["messages"]) or {}), "pipeline": strip}
    said = [f"{(s.get('phase') or 'working').capitalize()}: this chat's {s.get('unit') or 'items'}" for s in on_it]
    return {"percent": None, "text": " · ".join(said), "pipeline": strip}


def _chat_stage(
    stage: dict[str, Any], here: list[dict[str, Any]], everywhere: list[dict[str, Any]], chat: dict[str, Any]
) -> dict[str, Any]:
    """One circle of a chat's strip (D201): lit while a step works on this chat (its own sync's, or a batch of a step
    over every chat), with this chat's figures; grey while this chat waits its turn, with what it has left; ticked
    when nothing is left for it."""
    name, run_state = stage["stage"], stage["state"]
    shown: dict[str, Any] = {"stage": name, "state": run_state, "why": stage.get("why") or ""}
    if run_state == "off":
        return _stage(shown, [])
    if run_state == "held":  # held for every chat: this one's work left, and why
        if name == "downloading files" and chat.get("pending"):
            shown.update(left=_files_left(chat), link="pending")
        shown["tip"] = _stage_tip(shown)
        return shown
    if any((s.get("phase") or "").startswith(name) for s in here):  # its own sync's step: its figures
        shown.update(state="running", why="")
        found = _stage(shown, here)
        if name == "downloading files" and chat.get("pending") and found["state"] != "done":
            # a size, as every Files circle says (the user, 2026-12-23: "some files bubble report size and another
            # report count"): its sync counted files ("4 left"), the others the bytes left ("286 KB left")
            found["left"] = _files_left(chat)
            found["link"] = "pending"  # it stands for the badge's "to download", which opened these (Q290)
        return found
    steps = [s for s in everywhere if (s.get("phase") or "").startswith(name)]
    key = str(chat["chat_id"])
    # whether the run knows this chat's share of the stage: a step that cannot tell an item's chat never ticks one
    known = name == "downloading files" or "chats" in stage or any(s.get("chats") is not None for s in steps)
    left = sum((s.get("chats") or {}).get(key, 0) for s in steps) + (stage.get("chats") or {}).get(key, 0)
    unit = next((s.get("unit") for s in steps if s.get("unit")), "messages" if name == "checking links" else "")
    label = f"{units.short(left)} left" if left else ""
    said = f"{left:,} {unit} of this chat left".replace("  ", " ") if left else ""
    if name == "reading messages" and left:  # the pass reads a chat at a time: no count to give
        label, said = "", "in line to be read"
    if name == "downloading files" and chat.get("pending"):  # the archive's own count of its files
        label = _files_left(chat)
        size = f" ({units.size(chat['pending_mb'] * 1e6)})" if chat.get("pending_mb") else ""
        said = f"{units.count(chat['pending'], 'file')} of this chat{size} to download"
        shown["link"] = "pending"  # it stands for the badge's "to download", which opened these (Q290)
    if any(not s.get("mode") and chat["chat_id"] in (s.get("on") or []) for s in steps):
        shown.update(state="running", left=label, why=f"now on this chat · {said}" if said else "now on this chat")
    elif said:
        shown.update(state="waiting", left=label, why=f"{said} · the run is on other chats now"
                     if run_state in ("running", "blocked") else said)  # fmt: skip
    elif run_state == "done" or (known and run_state in ("running", "blocked", "sleeping")):
        shown.update(state="done", left="done", why="nothing left in this chat")
    else:
        shown["left"] = ""
    shown["tip"] = _stage_tip(shown)
    if shown["state"] == "waiting" and said:  # begun, only not on this chat yet: "not started yet" would mislead
        shown["tip"] = f"waits its turn · {shown['why']}"
    return shown


def _files_left(chat: dict[str, Any]) -> str:
    """A chat's Files circle: the size left, or the files when their sizes are not known yet (X's liked posts:
    "0 B left" for 38,066 files, once the badge's "38k to download" left for the circle, Q290)."""
    if chat.get("pending_mb"):
        return f"{units.size(chat['pending_mb'] * 1e6)} left"
    return f"{units.short(chat['pending'])} left"


def _stage(stage: dict[str, Any], states: list[dict[str, Any]]) -> dict[str, Any]:
    own = next((s for s in states if (s.get("phase") or "").startswith(stage["stage"])), None)
    tracked = "total" in stage
    if own is not None and not tracked:  # its figures from its live state, against the whole as the bar counts
        earlier = (own.get("earlier") or {}).get("done", 0) if own.get("total") else 0
        stage.update(
            done=(own.get("done") or 0) + earlier,
            total=own["total"] + earlier if own.get("total") else None,
            unit=own.get("unit", ""),
            failed=(own.get("counters") or {}).get("failed", 0),
            seconds_left=own.get("left_seconds"),
        )
        if own.get("mode") and stage["state"] == "running":  # waiting for the card, or resting its turn
            stage["state"] = own["mode"]
        if own.get("activity") and not stage.get("why"):
            stage["why"] = own["activity"]
    done, total, failed = stage.get("done") or 0, stage.get("total"), stage.get("failed") or 0
    if total and done >= total and stage["state"] in ("running", "sleeping", "blocked"):
        # nothing left now, only waiting for new work: done, as the messages between two looks ("why done are
        # different?": Transcripts at 7,653 of 7,653 showed grey, "about 0:00 left")
        stage["state"] = "done"
        stage["why"] = stage.get("why") or "waits for new ones"
    if stage["state"] == "done":
        stage["percent"] = 100.0
    elif total:
        stage["percent"] = min(100.0, 100 * done / total)
    elif own is not None and own.get("share") is not None:  # in messages (Q118), as the job counted them
        stage["percent"] = 100 * own["share"]
    elif own is not None:  # its own figures only (bytes, an estimate)
        alone = {k: v for k, v in own.items() if k not in ("others", "pipeline")}
        view = progress_view(alone)
        stage["percent"] = view["percent"] if view else None
    if total and failed:
        stage["failed_percent"] = min(100.0 - (stage.get("percent") or 0), 100 * failed / total)
    if "left" not in stage:
        stage["left"] = (
            "done"
            if stage["state"] == "done"
            else f"{units.short(total - done)} left"
            if total and total > done
            else ""
        )
    stage["tip"] = _stage_tip(stage)
    return stage


def _stage_tip(stage: dict[str, Any]) -> str:
    """'running · 1,234 of 1,234,123 pictures (5%) · 12 failed · about 3:10:00 left · ...'"""
    parts = [STAGE_SAID.get(stage["state"], stage["state"])]
    done, total, unit = stage.get("done") or 0, stage.get("total"), stage.get("unit") or ""
    if total:
        parts.append(
            f"{done:,} of {total:,} {unit} ({100 * done // total}%)".replace("  ", " ").strip()
        )  # rounded down: 100% only when done
    elif done:
        parts.append(f"{done:,} {unit}".strip())
    if stage.get("failed"):
        parts.append(f"{stage['failed']:,} failed")
    if stage.get("seconds_left") is not None and stage["state"] not in ("done", "off", "held"):
        parts.append(f"about {_clock(stage['seconds_left'])} left")
    parts += [text for text in (stage.get("detail"), stage.get("why")) if text]
    return " · ".join(parts)


def status_data(a: Archive) -> dict[str, Any]:
    """The archive's numbers (store/status.py), each with its live progress as the pages draw it."""
    live = progress.live_states()
    data = status.status_data(a, live)
    for c in data["chats"]:  # what the runs do for this chat alone (D201)
        c["progress"] = chat_progress(live.get(c["chat_id"]), live.get(None), c)
    data["totals"]["progress"] = progress_view(live.get(None))  # the whole run's
    return data


def status_json(a: Archive) -> dict[str, Any]:
    """/status.json: the archive's numbers, all and by chat (status_data), each with its line as the pages show it,
    what can still be retried, and the running jobs working on it (their logs' links): what <kept-status-bar> draws
    and says to the page each reading."""
    data = status_data(a)
    t, running = data["totals"], running_jobs(a)
    t["line"] = status_line(t)
    t["short"] = status_line(t, counts=False, brief=True) or "nothing pending"  # at a glance: 38k
    t["exact"] = status_line(t, counts=False)  # its tip: 38,883
    t["problems"] = t["failed"] + t["captures_error"]  # only what can still be fixed: retried by the next sync
    t["runs"] = [{"run": r["run"], "title": r["title"], "what": r["what"]} for r in running]
    for c in data["chats"]:
        c["line"] = status_line(c, failed=False, brief=True)  # a chat page shows its failed count as a link
        c["badge"] = chat_badge(a, c)
        c["runs"] = chat_runs(running, c["chat_id"])
    return with_containers(a, data)


def chat_runs(running: list[dict[str, Any]], chat_id: int) -> list[dict[str, Any]]:
    """The runs working on a chat, for its "syncing now" mark, which opens the first one's log (the user,
    2026-12-23: "make syncing now opens log instead of separate log link"): a run of this chat first, then one of
    every chat (`own` says which)."""
    found = [
        {"run": r["run"], "title": r["title"], "what": r["what"], "own": r["chats"] is not None}
        for r in running
        if r["chats"] is None or chat_id in r["chats"]
    ]
    return sorted(found, key=lambda r: not r["own"])


def chats_of_run(words: list[str]) -> set[int] | None:
    """The chats a run's command line names (--chat ID ...), None when it names none (every chat)."""
    if "--chat" not in words:
        return None
    return {int(words[i + 1]) for i, w in enumerate(words[:-1]) if w == "--chat" and words[i + 1].lstrip("-").isdigit()}


def running_jobs(a: Archive) -> list[dict[str, Any]]:
    """Each running job with a log: its run, title, the chats it works on (None: every chat, no --chat), and what tells
    it apart (several syncs run at once since D150): its chats' names, and whether it still asks Telegram or only
    finishes its offline steps."""
    from kept.core import limits
    from kept.runs import jobs

    asking = {e.get("run") for e in limits.users() if e["name"] == "source:telegram" and e["state"] == "holds"}
    found = []
    for run, job, argv, pid in a.db.execute(
        "SELECT id, job, argv, pid FROM job_runs WHERE finished_at IS NULL AND log IS NOT NULL ORDER BY id"
    ).fetchall():
        if not jobs.alive(pid):
            continue
        words = json.loads(argv or "[]")
        chats = chats_of_run(words)
        names = [a.chat_title(c) or str(c) for c in sorted(chats)][:2] if chats else []
        what = ", ".join(names) + (f" and {len(chats) - 2} more" if chats and len(chats) > 2 else "")
        if job in ("sync", "links"):  # a Telegram job: asking Telegram, or its offline steps after (D150)
            what += (" · " if what else "") + ("asking Telegram" if run in asking else "offline steps")
        found.append(
            {"run": run, "title": jobs.JOBS[job].title if job in jobs.JOBS else job, "chats": chats, "what": what}
        )
    return found


def stopping_with_serve(a: Archive) -> dict[str, Any]:
    """What Stop kept ends (D160): the runs this serve started (each saves what it did, Q136), and how many queued jobs
    wait for the next start. A run typed in a terminal goes on."""
    from kept.runs import jobs

    pid = lambda run: (a.db.execute("SELECT pid FROM job_runs WHERE id = ?", (run,)).fetchone() or (None,))[0]  # noqa: E731
    runs = [
        {"run": r["run"], "title": r["title"], "what": r["what"], "pid": pid(r["run"])}
        for r in running_jobs(a)
        if r["run"] in jobs.started_here
    ]  # each run's process: `kept stop` waits for it to end too
    queued = a.db.execute("SELECT count(*) FROM job_queue").fetchone()[0]
    return {"runs": runs, "queued": queued}


def _status_tag(view: dict[str, Any], attrs: str = "", cls: str = "status-bar") -> str:
    """<kept-status-bar> with the server's reading for its first paint (web/components/status-bar.js)."""
    return (
        f'<kept-status-bar class="{cls}"{attrs} data-view="{esc(json.dumps(view, ensure_ascii=False))}">'
        f"</kept-status-bar>"
    )


def status_bar(a: Archive) -> str:
    """The main page's line: the archive's numbers, what syncs, what to retry, the running jobs; the whole run's
    strip too when there is no Timeline row to carry it (Q204: "yes do with timeline strip": every chat in one, the
    archive's own row, shows the archive's circles as each chat's row shows its own)."""
    timeline = sum(1 for _ in archived_chats(a)) > 1
    return _status_tag(status_json(a)["totals"], ' strip="timeline"' if timeline else "")


def chat_head(a: Archive, chat_id: int, active: list[str], keep: dict[str, Any]) -> str:
    """A chat page's head (<kept-chat-head>, web/components/chat-head.js) with what it draws: its picture and name,
    whether it syncs from Telegram (an X export's chats come by import, D115), its own status line's first reading
    (refreshed live while a sync writes to it), the coverage line and the filter in force."""
    status = next((c for c in status_json(a)["chats"] if c["chat_id"] == chat_id), None)
    view = {
        "chat": chat_id,
        "container": a.box(chat_id),
        "title": a.chat_title(chat_id) or str(chat_id),
        "avatar": a.avatar_marked(chat_id, 36),
        "icon": a.kind_icon(chat_id),
        "sync": synced(chat_id),
        "status": status,
        "coverage": coverage_line(a, chat_id),
        "filter": active_filter(a, chat_id, active, keep),
    }
    return (
        f'<kept-chat-head class="chat-head" data-view="{esc(json.dumps(view, ensure_ascii=False))}">'
        f"</kept-chat-head>{HEAD_FOLD}"
    )


def coverage_line(a: Archive, chat_id: int) -> str:
    """How much of the chat's history is loaded: complete, gaps, how far back, messages from before tracking."""
    if not synced(chat_id):  # an export's chat: no history to read
        return '<div class="coverage"></div>'
    c = coverage.summary(a.db, chat_id)
    if not c["tracked"]:
        return (
            '<div class="coverage muted">History coverage unknown: synced before it was tracked; the next sync '
            "records it.</div>"
        )
    if c["complete"]:
        return (
            f'<div class="coverage ok">✓ Complete history, checked {esc(render.local(c["checked_at"], day=True))}</div>'
        )
    parts = []
    if c["gaps"]:
        parts.append(f"⚠ {c['gaps']} gap{'s' if c['gaps'] != 1 else ''} (marked in the timeline)")
    if not c["to_start"]:
        found = a.db.execute(
            "SELECT date FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, c["low"])
        ).fetchone()
        parts.append(f"older than {esc(render.when(found[0])[:10]) if found else '?'} not loaded")
    if c["untracked"]:
        parts.append(f"{c['untracked']} message{'s' if c['untracked'] != 1 else ''} from before tracking")
    return f'<div class="coverage warn">{" · ".join(parts)}</div>'


def errors_page(a: Archive) -> bytes:
    """/errors: a component drawing /api/errors (D095; `kept errors list` prints the same)."""
    return page(
        "Errors",
        '<kept-errors></kept-errors><script type="module" src="/static/components/errors.js"></script>',
        components=True,
    )


def _menu_link(href: str, tip: str, label: str) -> dict[str, str]:
    """A link of the ☰ menu: its icon apart from its name (drawn in a box of one width, so every name starts in one
    column: emoji differ in width, the names stepped about, 2026-12-19)."""
    icon, _, name = label.partition(" ")
    if not name or icon[:1].isalnum():  # no icon of its own
        icon, name = "", label
    return {"href": href, "tip": tip, "icon": icon, "name": name}


def module_page(module: str, spec: registry.Page) -> bytes:
    """A module's page: its component, from its own static folder."""
    return page(
        spec.title,
        f'<{spec.component}></{spec.component}><script type="module" '
        f'src="/static/modules/{esc(module)}/{esc(spec.script)}"></script>',
        components=True,
    )


def import_page(a: Archive) -> bytes:
    """/import: bring in exports (D115): a component drawing /api/x/exports and /api/x/preview."""
    return page(
        "Import",
        '<kept-import></kept-import><script type="module" src="/static/components/import.js"></script>',
        components=True,
    )


def status_page(a: Archive) -> bytes:
    """/status: Statistics (Q303, D261): what kept holds, what is left, where it lies, what it saved, then the numbers by
    chat; a component drawing /api/statistics and /status.json (D095; `kept status` prints the latter)."""
    return page(
        "Statistics",
        f'<kept-status></kept-status><kept-update-check build="{esc(build.identity()["build"])}">'
        "</kept-update-check>"
        '<script type="module" src="/static/components/update-check.js"></script>'
        '<script type="module" src="/static/components/status.js">'
        "</script>",
        components=True,
    )


BADGE_TIPS = {  # what each part of a home row's state means
    "syncing": "kept is adding to this chat right now: a sync reading its messages or downloading its files, or an "
    "import",
    "pending": "files found in messages and not downloaded yet; the next sync (or the running one) gets them",
    "failed": "show the messages whose files failed to download (tried again by the next syncs, on 3 days, then skipped)",
    "complete": "every message from the chat's first to its newest is archived, without gaps; files may still be "
    "downloading",
    "gaps": "stretches of the history no sync has read yet (marked in the chat's timeline)",
    "partial": "messages older than the oldest archived one were never read",
    "unknown": "synced before history coverage was recorded; the next sync records it",
}


def chat_badge(a: Archive, c: dict[str, Any] | None) -> list[tuple[str, ...]]:
    """A chat's state in a few words for its row on the home page: (css class, text) pairs, some with a tooltip."""
    if c is None:
        return []
    parts: list[tuple[str, ...]] = []
    if c.get("syncing"):
        parts.append(("syncing", live_word(c["chat_id"])))
    strip = (c.get("progress") or {}).get("pipeline") or []
    files_circle = any(s["stage"] == "downloading files" and s["state"] != "off" for s in strip)
    # at a glance, 1.1k; the exact count in its tip. Not while the strip's Files circle says it and opens those
    # messages (Q290: "1 to download (44.6 KB)" over "44.6 KB left")
    if c.get("pending") and not files_circle:
        size = units.size(c["pending_mb"] * 1e6)
        parts.append(
            (
                "pending",
                f"{units.short(c['pending'])} to download ({size})".replace(" ", "\u00a0"),
                f"{units.count(c['pending'], 'file')} ({size})",  # the general tip joined by the page
            )
        )
    if c.get("failed"):
        parts.append(
            (
                "failed",
                f"{units.short(c['failed'])}\u00a0failed",
                f"{units.count(c['failed'], 'file')} failed",
            )
        )
    if not synced(c["chat_id"]):  # an export holds what it holds: no history to read, no coverage
        return parts
    cov = coverage.summary(a.db, c["chat_id"], c.get("messages"))  # its count known: held
    if not cov["tracked"]:
        parts.append(("unknown", "coverage unknown"))
        return parts
    last_read = f"\n\nLast synced {_local_time(cov['checked_at'])}"  # on hover: when a sync last read the chat
    # each opens the log of the run that read the chat then (the user, 2026-12-23: "all messages isn't clickable to
    # go to logs")
    log = a.run_log(c["chat_id"], cov["checked_at"])
    read = _read_ago(cov["checked_at"], log)  # and how long ago, on the row (the user: "like 2d ago")
    if cov["complete"]:
        parts.append(("complete", "✓\u00a0all\u00a0messages", BADGE_TIPS["complete"] + last_read, log))
        return parts + read
    if cov["gaps"]:
        parts.append(
            (
                "gaps",
                f"⚠\u00a0{cov['gaps']}\u00a0gap{'s' if cov['gaps'] != 1 else ''}",
                BADGE_TIPS["gaps"] + last_read,
                log,
            )
        )
    if not cov["to_start"]:
        parts.append(("partial", "older not loaded", BADGE_TIPS["partial"] + last_read, log))
    return parts + read


def _read_ago(stamp: str, log: str = "") -> list[tuple[str, ...]]:
    """The badge's last part: how long ago a sync last read the chat ('read 2d ago'), the time itself on hover."""
    from datetime import datetime

    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return []
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    seconds = (datetime.now(UTC) - then).total_seconds()
    return [
        (
            "read",
            "read" + chr(0xA0) + units.ago(seconds).replace(" ", chr(0xA0)),
            f"Last synced {_local_time(stamp)}: when a sync last read this chat from Telegram",
            log,
        )
    ]


def _local_time(stamp: str) -> str:
    """An ISO time (UTC) as this PC's clock shows it: 2026-12-17 23:10."""
    return render.local(stamp) or "never"


def badge_html(chat_id: int, parts: list[tuple]) -> str:
    """The failed part opens the chat's failed messages: a span acting as a link, the row itself being one. A part may
    carry its own tip (cls, text, tip): the chat's last sync on its coverage."""

    def part(cls: str, text: str, own: str = "", href: str = "") -> str:
        target = f"{chat_path(chat_id)}?tags=failed" if cls == "failed" else href  # the coverage: its sync's log
        link = f' role="link" tabindex="0" data-href="{target}"' if target else ""
        tip = f"{own}: {BADGE_TIPS[cls]}" if own and cls in ("pending", "failed") else own or BADGE_TIPS.get(cls, "")
        return f'<span class="badge-part {cls}"{link}{f" title={chr(34)}{esc(tip)}{chr(34)}" if tip else ""}>{esc(text)}</span>'

    return " ".join(part(*p) for p in parts)


def home_data(a: Archive) -> dict[str, Any]:
    """What the home page's list draws (D095): every archived chat, the most recently active first, with the
    numbers `kept chats list` prints (archive.archived_chats), its state (the parts of its badge, their tips) and the
    running work's progress; the Timeline's row when there are several; whether the setup guide is unfinished; how
    many chats Telegram has in all. Avatars and kind icons come as HTML, made on the server like the cards."""
    from kept import guide
    from kept.store import chat_settings

    now = status_data(a)
    states = {c["chat_id"]: c for c in now["chats"]}
    running = running_jobs(a)  # each row's "syncing now" opens its run's log
    found = {c["chat_id"]: c for c in archived_chats(a)}
    starred, hidden = chat_settings.home_lists(a.db, list(found))
    ids = list(found) + [c for c in starred + hidden if c not in found]  # the page's chats alone, not all 3,000
    telegram = {
        r[0]: (r[1], json.loads(r[2] or "[]"), r[3])
        for r in a.db.execute(
            f"SELECT chat_id, kind, lists, title FROM chats WHERE chat_id IN ({','.join('?' * len(ids))})", ids
        )
    }
    chats: list[dict[str, Any]] = []
    for chat_id in starred + hidden:
        c = found.get(chat_id)
        base = {
            "chat_id": chat_id,
            "title": a.chat_title(chat_id) or str(chat_id),
            "avatar": a.avatar_marked(chat_id),
            "icon": a.kind_icon(chat_id),
            "favourite": chat_id not in hidden,
            "archived": c is not None,
            "telegram": telegram_place(
                chat_id,
                *telegram.get(chat_id, ("", [], "-"))[:2],
                c is not None,
                telegram.get(chat_id, ("", [], "-"))[2],
            ),  # fmt: skip
            "folders": [n for n in telegram.get(chat_id, ("", [], ""))[1] if n not in TELEGRAM_LISTS],
        }
        if c is None:  # starred in All chats before it was archived: its Archive button on the main page
            chats.append(
                {
                    **base,
                    "container": "",
                    "messages": 0,
                    "images": 0,
                    "videos": 0,
                    "files": 0,
                    "bytes": 0,
                    "from": "",
                    "to": "",
                    "size": "",
                    "badge": [],
                    "progress": None,
                }
            )
            continue
        state = states.get(chat_id) or {}
        chats.append(
            {
                **c,
                **base,
                "from": render.when(c["first"])[:10],
                "to": render.when(c["last"])[:10],
                "size": units.size(c["bytes"]) if c["bytes"] else "",
                "badge": chat_badge(a, states.get(chat_id)),
                "runs": chat_runs(running, chat_id),
                "progress": state.get("progress"),
                "app_link": items.chat_link(a.db, chat_id),
            }
        )
    timeline = None
    kept_chats = [c for c in chats if c["archived"]]
    if len(kept_chats) > 1:  # the Timeline: every chat in one, as the first row (a chat of chats)
        total = {k: sum(c[k] for c in kept_chats) for k in ("messages", "images", "videos", "files", "bytes")}
        timeline = {
            **total,
            "chats": len(kept_chats),
            "avatar": a.timeline_avatar(),
            "size": units.size(total["bytes"]) if total["bytes"] else "",
            "from": min((c["from"] for c in kept_chats if c["from"]), default=""),  # not a chat with no date
            "to": max((c["to"] for c in kept_chats if c["to"]), default=""),
            "progress": now["totals"]["progress"],  # the whole run's strip (Q204), live from the status poll
            # what the main page's bar said, at the row's top right (the user, 2026-12-23: "do we need this row? we
            # can move syncing to the top right and all counts are already under circles")
            "status": {
                "syncing": now["totals"]["syncing"],
                "problems": now["totals"]["failed"] + now["totals"]["captures_error"],
                "runs": [{"run": r["run"], "title": r["title"], "what": r["what"]} for r in running],
            },
        }
    return {
        "chats": chats,
        "timeline": timeline,
        "setup_needed": guide.needed(),
        "tips": BADGE_TIPS,
        "known": a.db.execute("SELECT count(*) FROM chats").fetchone()[0],
    }


def home(a: Archive) -> bytes:
    """/: the status bar (live while a sync runs, as on a chat's page), then the archived chats (<kept-home>, drawing
    /api/home; D095)."""
    return page(
        "Archive",
        f'{status_bar(a)}<kept-home></kept-home><script type="module" src="/static/components/home.js"></script>',
    )


KIND_NAMES = {
    "saved": "Saved Messages",
    "private": "private",
    "group": "group",
    "supergroup": "supergroup",
    "channel": "channel",
    "secret": "secret chat",
}


TELEGRAM_LISTS = ("main", "archive")  # Telegram's own lists; any other name in `chats.lists` is a folder of the user's


def telegram_place(chat_id: int, kind: str, lists: list[str], in_kept: bool, title: str = "-") -> str:
    """Where a chat stands in the user's Telegram (Q215; the user: "mark somehow reference level: active, archived,
    deleted, not in telegram"): "active" in the main list, "archived" in Telegram's Archived, "deleted" when kept
    holds it but it is in none of the lists (Telegram drops a deleted private chat from them), "none" when it never was
    in them as far as kept can tell (a channel seen in a forward: left and never joined look alike), "" for a chat
    that is not Telegram's (an import); "gone" for a private chat whose account was deleted (Telegram gives it no
    name: 118 of them, all left in Telegram's Archived; the user: "have a separate group and hide by default")."""
    if items.source_of_chat(chat_id) != items.TELEGRAM:  # its place in your Telegram: Telegram's chats only
        return ""
    if kind == "private" and not title:
        return "gone"
    if "main" in lists:
        return "active"
    if "archive" in lists:
        return "archived"
    return "deleted" if in_kept or kind in ("private", "group", "secret") else "none"


def all_chats_data(a: Archive) -> dict[str, Any]:
    """Every chat the archive knows (the chat list from `chats --refresh`, plus chats seen as forward sources), as
    <kept-all-chats> draws them (/api/chats/all): archived ones with their numbers, archived first, then your main
    list, the archive, the rest; the kinds and folders to filter by."""
    # the counts the main page holds (a count of every message on each visit took a quarter second)
    held = archived_chats(a)  # the most recently active first
    archived = {c["chat_id"]: (c["messages"], c["last"]) for c in held}
    # each chat's raw record read once, its look (the avatars' colour and photo) with the rest (the user, 2026-12-23:
    # "why all chats are so slow?": 6,416 queries for 3,205 chats, the raw records read twice)
    rows = a.db.execute(
        "SELECT c.chat_id, c.kind, c.title, c.lists, coalesce(json_extract(c.raw, '$.last_message.date'), 0) "
        "AS last, coalesce(json_extract(c.raw, '$.message_auto_delete_time'), 0) AS timer, "
        "json_extract(c.raw, '$.accent_color_id') AS accent, p.sha256, "
        "coalesce(json_extract(c.raw, '$.last_message.id'), 0) AS last_id "
        "FROM chats c LEFT JOIN chat_photos p USING (chat_id)"
    ).fetchall()
    a.preload_looks(rows)

    def order(r: sqlite3.Row) -> tuple:
        lists = json.loads(r["lists"] or "[]")
        place = 0 if r["chat_id"] in archived else 1 if "main" in lists else 2 if "archive" in lists else 3
        gone = r["kind"] == "private" and not r["title"]  # a deleted account: last (the user: "rate in the bottom")
        return gone, place, -(archived.get(r["chat_id"], (0, 0))[1]), r["title"].lower()

    from kept.store import chat_settings

    starred = set(chat_settings.home_lists(a.db, [c["chat_id"] for c in held])[0])
    removed = chat_settings.removed(a.db)  # removed from kept (Q217): its messages stay, hidden
    # two chats with one name (the same person's two accounts, two contacts saved alike): each says which it is
    names: dict[str, int] = {}
    for r in rows:
        names[(r["title"] or "").casefold()] = names.get((r["title"] or "").casefold(), 0) + 1
    usernames = dict(a.db.execute("SELECT user_id, username FROM users WHERE username != ''").fetchall())
    lists_seen: dict[str, int] = {}
    chats = []
    for r in sorted(rows, key=order):
        chat_id, lists = r["chat_id"], json.loads(r["lists"] or "[]")
        for name in lists:
            lists_seen[name] = lists_seen.get(name, 0) + 1
        shown = r["title"] or ("Deleted account" if r["kind"] == "private" else str(chat_id))
        title = f"{a.kind_icon(chat_id)}{esc(shown)}"
        if not r["title"] and r["kind"] == "private":  # Telegram gives a deleted account's chat no title
            title = (
                f'<span class="faint-name" title="Telegram gives this chat no name: its account was deleted '
                f'(chat {chat_id})">{title}</span>'
            )
        if r["title"] and names.get(r["title"].casefold(), 0) > 1:
            who = f"@{usernames[chat_id]}" if chat_id in usernames else f"id {chat_id}"
            title += (
                f' <span class="same-name" title="another chat has this name too: this one is {esc(who)}">'
                f"{esc(who)}</span>"
            )
        count, last = archived.get(chat_id, (0, 0))
        active = max(r["last"] or 0, last or 0)  # newest message, archived or not
        chats.append(
            {
                "chat_id": chat_id,
                "title": shown.lower(),
                "name_html": title,
                "avatar": a.avatar_marked(chat_id, 32),
                "href": chat_path(chat_id) if chat_id in archived else "",
                "starred": chat_id in starred,
                "kind": r["kind"],
                "kind_name": KIND_NAMES.get(r["kind"], r["kind"]),
                "lists": lists,
                "archived": chat_id in archived,
                "removed": chat_id in removed,
                "count": count,
                # not archived: about how many messages a channel or group ever had, its last message's number
                # (theirs are numbered per chat; a private chat's are not: no guess). The user, deciding which
                # chats to archive: "i want to estimate the need for the chat"
                "posted": (r["last_id"] >> 20) if r["kind"] in ("channel", "supergroup") else 0,
                "last": render.when(last)[:10] if last else "",
                # Telegram deletes its messages after a while: not to be kept (API terms 1.4)
                "timer": render.duration(r["timer"]) if r["timer"] and chat_id not in archived else "",
                "active": active,
                "active_day": render.when(active)[:10] if active else "",
                "telegram": telegram_place(chat_id, r["kind"], lists, chat_id in archived, r["title"]),
                "folders": [n for n in lists if n not in TELEGRAM_LISTS],  # the user's own folders
                "order": len(chats),
            }
        )
    kinds = sorted({r["kind"] for r in rows}, key=lambda k: list(KIND_NAMES).index(k) if k in KIND_NAMES else 99)
    return {
        "chats": chats,
        "kinds": [{"kind": k, "name": KIND_NAMES.get(k, k)} for k in kinds],
        "folders": [  # the user's own Telegram folders, to filter by ("my chats are in custom ... folders")
            {"name": n, "count": c} for n, c in sorted(lists_seen.items()) if n not in TELEGRAM_LISTS
        ],
        "places": {
            p: sum(1 for c in chats if c["telegram"] == p) for p in ("active", "archived", "deleted", "none", "gone")
        },
    }


def all_chats(a: Archive) -> bytes:
    """/chats: every chat kept knows (<kept-all-chats>, drawing /api/chats/all), filtered and sorted in the page."""
    known = a.db.execute("SELECT count(*) FROM chats").fetchone()[0]
    empty = (
        "<p><b>No chats yet:</b> kept has not asked Telegram for your chat list. Get it here (Telegram must be "
        "connected).</p>"
        if not known
        else ""
    )
    note = (
        f'{empty}<p class="muted">From your chat list and the chats messages were forwarded from. Keep starts '
        "the Sync job for a chat; press it on several: one sync runs at a time, the others wait in the queue (Jobs) "
        "and start by themselves.</p><p><kept-chats-refresh reload></kept-chats-refresh></p>"
    )
    body = (
        f'<a class="back" href="/">← Chats in kept</a><h1 title="{known:,} chats">All your chats ({units.short(known)})</h1>{note}'
        f"<kept-all-chats></kept-all-chats>"
        f'<script type="module" src="/static/components/chats-refresh.js"></script>'
        f'<script type="module" src="/static/components/all-chats.js"></script>'
    )
    return page("All chats", body)


def _date_filter(params: dict[str, str]) -> tuple[str, list[Any], str]:
    """SQL condition on m.place (the time a message stands at: its own, or a forward's original's, D165) for the
    optional from/to dates, its parameters, and a description."""
    sql, args, words = "", [], []
    if (since := dates.day_start(params.get("from"))) is not None:
        sql += " AND m.place >= ?"
        args.append(since)
        words.append(f"from {params['from']}")
    if (until := dates.day_end(params.get("to"))) is not None:
        sql += " AND m.place <= ?"
        args.append(until)
        words.append(f"to {params['to']}")
    return sql, args, " ".join(words)


def _link(path: str, params: dict[str, Any]) -> str:
    kept = {k: v for k, v in params.items() if v is not None and v != "" and not (k == "skip" and v == 0)}
    return path + ("?" + urlencode(kept) if kept else "")


def filter_form(path: str, params: dict[str, str], with_limit: bool) -> str:
    hidden = f'<input type="hidden" name="q" value="{esc(params["q"])}">' if "q" in params else ""
    limit = (
        (
            f'<label>show <input type="number" name="limit" min="1" max="1000" value="{esc(params.get("limit", ""))}"'
            f' placeholder="{PAGE_SIZE}"></label>'
        )
        if with_limit
        else ""
    )
    return (
        f'<form class="filters" action="{esc(path)}">{hidden}'
        f'<label>from <input type="date" name="from" value="{esc(params.get("from", ""))}"></label>'
        f'<label>to <input type="date" name="to" value="{esc(params.get("to", ""))}"></label>{limit}'
        f'<button>Apply</button> <a href="{esc(_link(path, {"q": params.get("q")}))}">clear</a></form>'
    )


# More periods than this are merged: days into weeks, then months, quarters, years. Each tick keeps some 12 px or
# more in a window: 120 months of a long chat made ticks of 6 px, too small to hit or to label (2026-12-17).
RAIL_MAX_TICKS = 48


# The Timeline's place before every message of a second: the next page starts at that second's first message
TIMELINE_EVERY = 9223372036854775807


def date_rail(
    a: Archive,
    chat_id: int | None,
    date_sql: str,
    date_args: list[Any],
    keep: dict[str, Any],
    tag_sql: str = "",
    tag_args: list[Any] | None = None,
) -> str:
    """The date rail (<kept-rail>, web/components/rail.js) with its ticks for the first paint; "" when there are no
    messages."""
    view = rail_view(a, chat_id, date_sql, date_args, keep, tag_sql, tag_args)
    if view is None:
        return ""
    chat = f' chat="{chat_id}"' if chat_id is not None else ""
    return f'<kept-rail{chat} data-view="{esc(json.dumps(view, ensure_ascii=False))}"></kept-rail>'


def rail_view(
    a: Archive,
    chat_id: int | None,
    date_sql: str,
    date_args: list[Any],
    keep: dict[str, Any],
    tag_sql: str = "",
    tag_args: list[Any] | None = None,
) -> dict[str, Any] | None:
    """Time-Machine-style timeline on the right edge: a tick per day with messages, oldest at the top, "Now" at the
    bottom; days merge into weeks, then months, when there are too many. A tick opens the chat at its first message,
    reading downward. With no chat, the Timeline's (every chat's messages; `tag_sql` then leaves chats out).
    {ticks: [{start, end, when, label, n, pending, failed, failed_names, month (its label at a month's first tick),
    href}], now: the newest messages' address}; None when there are no messages."""
    scope, scope_args = ("m.chat_id = ?", [chat_id]) if chat_id is not None else ("1 = 1", [])
    # a chat's tick opens at the message standing first that day (its place, then its number: D165); SQLite gives the
    # other columns of the row holding the min() (`m.message_id`)
    first_of = "min(m.place) AS first_place, m.message_id" if chat_id is not None else "min(m.place)"
    # a chat's files are counted over the whole chat; the Timeline's over the chats it shows
    files_sql, files_args = ("", []) if chat_id is not None else (tag_sql, tag_args or [])
    days = a.db.execute(
        f"SELECT date(m.place, 'unixepoch', 'localtime') AS day, count(*) AS n, "
        f"{first_of} AS first FROM messages m WHERE {scope}{date_sql}{tag_sql} "
        f"GROUP BY day ORDER BY day",
        [*scope_args, *date_args, *(tag_args or [])],
    ).fetchall()
    if not days:
        return None
    import datetime as _dt

    # Only the files waiting or failed, read from their own index (`message_files_pending`) and then their messages
    # (CROSS JOIN: that order): every file of the chat was read and summed, and with SQLite's statistics it started from
    # the chat's every message instead (0.2 to 0.5 s a big chat, scripts/benchmark.py, 2026-12-20)
    files = (
        f"FROM message_files f CROSS JOIN messages m ON m.chat_id = f.chat_id AND m.message_id = f.message_id "
        f"WHERE {scope.replace('m.chat_id', 'f.chat_id')}"
    )
    failed_names: dict[str, list[str]] = {}
    for r in a.db.execute(
        f"SELECT date(m.place, 'unixepoch', 'localtime') AS day, f.role, f.message_id {files} "
        f"AND f.status = 'failed'{date_sql}{files_sql}",
        [*scope_args, *date_args, *files_args],
    ):
        failed_names.setdefault(r[0], []).append(f"{items.file_role(r[1])} #{r[2] >> 20}")
    files_by_day = {
        r[0]: (r[1] or 0, r[2] or 0)
        for r in a.db.execute(
            f"SELECT date(m.place, 'unixepoch', 'localtime') AS day, sum(f.status = 'pending'), sum(f.status = 'failed') "
            f"{files} AND f.status IN ('pending', 'failed'){date_sql}{files_sql} GROUP BY day",
            [*scope_args, *date_args, *files_args],
        )
    }

    def week_of(day: str) -> str:
        d = _dt.date.fromisoformat(day)
        return (d - _dt.timedelta(days=d.weekday())).isoformat()  # Monday

    # (start, end, messages, first message id, files pending, files failed)
    first = (lambda d: (d["first_place"], d["first"])) if chat_id is not None else (lambda d: d["first"])
    periods = [(d["day"], d["day"], d["n"], first(d), *files_by_day.get(d["day"], (0, 0))) for d in days]
    level = "day"

    def quarter_of(day: str) -> str:
        return f"{day[:4]}-{(int(day[5:7]) - 1) // 3 * 3 + 1:02d}-01"

    for level_name, key in (
        ("week", week_of),
        ("month", lambda day: day[:7] + "-01"),
        ("quarter", quarter_of),
        ("year", lambda day: day[:4] + "-01-01"),
    ):
        if len(periods) <= RAIL_MAX_TICKS:
            break
        level = level_name
        merged: dict[str, list] = {}
        for begin, finish, n, first, pending, failed in periods:
            k = key(begin)
            if k in merged:
                m = merged[k]
                m[1], m[2], m[3], m[4], m[5] = finish, m[2] + n, min(m[3], first), m[4] + pending, m[5] + failed
            else:
                merged[k] = [begin, finish, n, first, pending, failed]
        periods = [tuple(v) for v in merged.values()]

    # Every tick of one rail spans a whole period of the same kind, named the same way: a tick of one busy day
    # beside one of three quiet ones read as a jumble of single dates and ranges (2026-12-14).
    def bounds(begin: str) -> tuple[str, str, str]:
        d = _dt.date.fromisoformat(begin)
        if level == "week":
            monday = d - _dt.timedelta(days=d.weekday())
            return monday.isoformat(), (monday + _dt.timedelta(days=6)).isoformat(), f"week of {monday.isoformat()}"
        if level == "month":
            first_day = d.replace(day=1)
            last_day = (first_day + _dt.timedelta(days=32)).replace(day=1) - _dt.timedelta(days=1)
            return first_day.isoformat(), last_day.isoformat(), first_day.strftime("%B %Y")
        if level == "quarter":
            first_day = _dt.date(d.year, (d.month - 1) // 3 * 3 + 1, 1)
            after = _dt.date(d.year + (first_day.month == 10), (first_day.month + 2) % 12 + 1, 1)
            last_day = after - _dt.timedelta(days=1)
            return (
                first_day.isoformat(),
                last_day.isoformat(),
                f"{first_day.strftime('%B')} to {last_day.strftime('%B %Y')}",
            )
        if level == "year":
            return f"{d.year}-01-01", f"{d.year}-12-31", str(d.year)
        return begin, begin, begin

    path, ticks, month = chat_path(chat_id) if chat_id is not None else "/all", [], None

    # a chat's page opens after a message id (`first` its (place, id)); the Timeline's after a place (`first` an int)
    def place(first: Any) -> int | str:
        return first[1] - 1 if chat_id is not None else f"{first - 1}_{TIMELINE_EVERY}_{TIMELINE_EVERY}"

    for begin, finish, n, first, pending, failed in periods:
        new_month = begin[:7] != month
        month = begin[:7]
        active = begin  # the first day with messages: names the month (a week may start in the one before)
        begin, finish, when = bounds(begin)
        label = f"{when} · {n} message{'s' if n != 1 else ''}"
        label += f" · {pending} file{'s' if pending != 1 else ''} to download" if pending else ""
        names: list[str] = []
        if failed:
            names = [n for day, ns in failed_names.items() if begin <= day <= finish for n in ns]
            label += f" · {failed} failed: " + ", ".join(names[:3]) + (" …" if len(names) > 3 else "")
        named = {"quarter": _dt.date.fromisoformat(begin).strftime("%b %Y"), "year": begin[:4]}.get(
            level, _dt.date.fromisoformat(active).strftime("%b %Y")
        )  # a quarter, a year: by its own start
        href = _link(path, {**keep, "after": place(first)})
        shown_names = ", ".join(names[:3]) + (" …" if len(names) > 3 else "") if failed else ""
        ticks.append(
            {
                "start": begin,
                "end": finish,
                "when": when,
                "label": label,
                "n": n,
                "pending": pending,
                "failed": failed,
                "failed_names": shown_names,
                "month": named if new_month else "",
                "href": href,
            }
        )
    return {"ticks": ticks, "now": _link(path, keep)}


def _tag_text(a: Archive, tag: dict[str, Any]) -> str:
    """The tag's name as plain text, for its tooltip."""
    if tag["label"]:
        return tag["label"]
    kind, value = tag["who"]
    if kind == "chat":
        return a.chat_title(int(value)) or f"chat {value}"
    if kind == "user":
        return a.user_name(int(value)) or f"user {value}"
    return str(value)


def _tag_label(a: Archive, tag: dict[str, Any]) -> str:
    """An icon in a fixed-width box, then the name: emoji differ in width, and the names should line up."""

    def icon(inner: str) -> str:
        return f'<span class="tag-icon">{inner}</span>'

    if tag["label"]:
        first, _, rest = tag["label"].partition(" ")
        if rest and not first[:1].isalnum() and not first.startswith("#"):  # "🎬 video": the emoji is the icon
            return f'{icon(esc(first))}<span class="tag-text">{esc(rest)}</span>'
        if tag["label"].startswith("#"):  # a hashtag: # is its icon, so it shows when only icons do
            return f'{icon("#")}<span class="tag-text">{esc(tag["label"][1:])}</span>'
        return f'{icon("")}<span class="tag-text">{esc(tag["label"])}</span>'
    kind, value = tag["who"]
    if kind == "chat":
        return f'{icon(a.avatar(int(value), 16))}<span class="tag-text">{esc(a.chat_title(int(value)) or f"chat {value}")}</span>'
    if kind == "user":
        return f'{icon(a.user_avatar(int(value), 16))}<span class="tag-text">{esc(a.user_name(int(value)) or f"user {value}")}</span>'
    return f'{icon("👤")}<span class="tag-text">{esc(value)}</span>'


def search_term(a: Archive, key: str) -> str:
    """The smart-search term a sidebar tag stands for."""
    if key in smart.TERM_OF_TAG:
        return smart.TERM_OF_TAG[key]
    kind, _, value = key.partition(":")
    if kind == "hashtag":
        return f"#{value}"
    if kind == "tag":
        return f"tag:{smart.quote(value)}"
    if kind == "from":
        return f"from:{smart.quote(a.chat_title(int(value)) or value)}"
    if kind == "from-user":
        return f"from:{smart.quote(a.user_name(int(value)) or value)}"
    return f"from:{smart.quote(value)}"


def tag_sidebar(a: Archive, chat_id: int, active: list[str], keep: dict[str, Any]) -> str:
    """Generated tags as quick filters, with counts within the current filter; click to add or remove one."""
    path = chat_path(chat_id)
    sections: dict[str, list[dict[str, Any]]] = {}
    for tag in tag_counts(a, chat_id):  # whole chat: stays put
        on = tag["key"] in active
        if not tag["count"]:
            continue
        chosen = [] if on else [tag["key"]]  # one tag at a time: a click switches, a second click clears
        sections.setdefault(tag["section"], []).append(
            {
                "key": tag["key"],
                "href": _link(path, {**keep, "tags": ",".join(chosen) or None}),
                "tip": f"{_tag_text(a, tag)} · {tag['count']:,} · {'remove' if on else 'add'} this filter",
                "name": _tag_text(a, tag).lower(),
                "label": _tag_label(a, tag),
                "count": tag["count"],
                "on": on,
            }
        )
    view = {
        "sections": [{"title": name, "tags": found} for name, found in sections.items()],
        "clear": _link(path, {**keep, "tags": None}) if active else "",
    }
    # Collapsed to icons or not, remembered in this browser; set before the sidebar is drawn, so it never jumps
    early = (
        "<script>try{if(localStorage.getItem('kept-tags-narrow')==='1')"
        "document.documentElement.classList.add('tags-narrow')}catch(e){}</script>"
    )
    return f'{early}<kept-tags data-view="{esc(json.dumps(view, ensure_ascii=False))}"></kept-tags>'


def active_filter(a: Archive, chat_id: int, active: list[str], keep: dict[str, Any]) -> str:
    if not active:
        return ""
    labels = {t["key"]: _tag_label(a, t) for t in tag_counts(a, chat_id)}
    chips = " ".join(f'<span class="chip">{labels.get(k, esc(k))}</span>' for k in active)
    return (
        f'<div class="active-filter">filtered: {chips} <a href="{esc(_link(chat_path(chat_id), {**keep, "tags": None}))}">'
        f"clear</a></div>"
    )


def stored_files(a: Archive, chat_id: int) -> dict[int, list]:
    """message id -> its stored files' hashes (copies are told by them), remembered per the chat's state."""
    return remembered(
        a.db, chat_id, "stored_files", lambda: {m: sorted(s) for m, s in duplicates.stored_files(a.db, chat_id).items()}
    )


def message_tags(a: Archive, chat_id: int) -> Any:
    """Each message's generated tags, remembered per the chat's state."""
    return remembered(a.db, chat_id, "message_tags", lambda: tags.of_messages(a.db, chat_id))


def tag_counts(a: Archive, chat_id: int) -> Any:
    """The whole chat's tag counts (its tag bar), remembered per the chat's state."""
    return remembered(a.db, chat_id, "counts", lambda: tags.counts(a.db, chat_id, []))


def warm(a: Archive, chat_id: int) -> None:
    """A chat's derived results made now, if its next visit (the Timeline, its page) would have to make them."""
    stamps = _request_stamps.set({})  # its state looked at once for the four
    try:
        dups, copies, _, _ = chat_grouping(a, chat_id, blocks.load(a.db, chat_id))
        if copies or dups:
            stored_files(a, chat_id)
        message_tags(a, chat_id)
        tag_counts(a, chat_id)
    finally:
        _request_stamps.reset(stamps)


WARM_FIRST, WARM_EVERY = 20.0, 300.0  # serve's warmer: a first round soon after it starts, then every 5 minutes


class Warmer:
    """Serve's own thread making the chats' derived results ahead of their visit (D161): after an install (a new
    build makes its results again) and after the background run changed a chat, the Timeline's first visit found
    them missing and made them while the user waited (6 to 19 s). The most recent chats first; a round that finds
    nothing to make costs a fifth of a second (57 chats). Not while the background work is off."""

    def __init__(self) -> None:
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.run, name="warmer", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()

    def run(self) -> None:
        wait = WARM_FIRST
        while not self.stopping.wait(wait):
            wait = WARM_EVERY
            try:
                self.round()
            except Exception as e:  # the archive busy or moving: the next round
                log.warning("viewer: the chats' results were not made ahead: %s", e)

    def round(self) -> int:
        """One pass over the chats, the most recent first; returns how many had results to make."""
        from kept.core import power

        if power.level() == "off":
            return 0
        a = Archive(archive.path())
        made, started = 0, time.perf_counter()
        try:
            order = a.db.execute("SELECT chat_id FROM messages GROUP BY chat_id ORDER BY max(date) DESC").fetchall()
            for (chat_id,) in order:
                if self.stopping.is_set():
                    break
                before = computed
                warm(a, chat_id)
                made += computed > before
        finally:
            a.close()
        if made:
            log.info(
                "viewer: made %s ahead of their visit in %.1f s",
                units.count(made, "chat's results", "chats' results"),
                time.perf_counter() - started,
            )
        return made


def chat_grouping(a: Archive, chat_id: int, state: blocks.State) -> tuple:
    """(duplicate and reply groups, copies, similar pictures, replies) of one chat, remembered per its state."""
    rules = settings_file.load().duplicates

    def grouping() -> tuple:
        scanned, prints = duplicates.scan(a.db, chat_id), picture.load(a.db, chat_id)  # read once, used twice
        replies = duplicates.reply_links(a.db, chat_id)
        dups = duplicates.groups(a.db, chat_id, state, rules=rules, scanned=scanned, prints=prints, replies=replies)
        copies = duplicates.groups(
            a.db, chat_id, state, include_manual=True, rules=rules, scanned=scanned, prints=prints, with_replies=False
        )  # also inside blocks, for "copy of #N"
        return dups, copies, similar_pictures(a, chat_id, rules, copies), replies

    return tuple(remembered(a.db, chat_id, "grouping", grouping))


def page_translations(a: Archive, messages: dict[Any, dict[str, Any]]) -> dict[Any, list[dict[str, Any]]]:
    """Each message's translations as tabs, by the key it is given under ((chat, message) on a page), from every
    module that makes them (`translations-of-messages`): a page's cards in a query each."""
    found: dict[Any, list[dict[str, Any]]] = {}
    for of_page in registry.services("translations-of-messages"):
        for m, tabs in of_page(a.db, messages).items():
            found.setdefault(m, []).extend(tabs)
    return found


def rows_translations(a: Archive, rows: Sequence[MessageRow]) -> dict[Any, list[dict[str, Any]]]:
    """(chat, message) -> its translations as tabs, for a page of several chats at once (the timeline, the search)."""
    return page_translations(a, {(r["chat_id"], r["message_id"]): render.raw_json(r["raw"]) for r in rows})


def copies_elsewhere(a: Archive, rows: Sequence[MessageRow]) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """(chat, message) -> the same post in other chats (store/elsewhere.py, D235): a card's "also in", for a whole
    page at once (the timeline and the search draw theirs a chat or a hit at a time)."""
    return other_chats.copies(a.db, list(rows))


def archived_originals(a: Archive, rows: list[MessageRow]) -> dict[int, tuple[int, int]]:
    """message id -> (chat, message) of the post it was forwarded from, for posts archived in another chat."""
    wanted: dict[int, tuple[int, int]] = {}
    for r in rows:
        origin = items.item(render.raw_json(r["raw"])).forward
        if origin and origin.original and origin.original[0] != r["chat_id"]:
            wanted[r["message_id"]] = origin.original
    if not wanted:
        return {}
    keys = sorted(set(wanted.values()))
    found = set()
    for i in range(0, len(keys), 400):  # SQLite's parameter limit
        part = keys[i : i + 400]
        marks = " OR ".join("(chat_id = ? AND message_id = ?)" for _ in part)
        found |= {
            (r[0], r[1])
            for r in a.db.execute(
                f"SELECT chat_id, message_id FROM messages WHERE {marks}", [x for k in part for x in k]
            )
        }
    return {m: origin for m, origin in wanted.items() if origin in found}


def originals_together(a: Archive, originals: list[tuple[int, int]]) -> bool:
    """Whether these originals are one post, or parts of one group in their chat: an album, a sent-together batch, or
    one block there. Posts the forwarding chat put together from separate ones are not."""
    chats, numbers = {c for c, _ in originals}, sorted({m for _, m in originals})
    if len(chats) != 1:
        return False
    if len(numbers) == 1:
        return True
    chat_id = chats.pop()
    marks = ",".join("?" * len(numbers))
    albums = {
        items.item(render.raw_json(r[0])).group
        for r in a.db.execute(
            f"SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id IN ({marks})", (chat_id, *numbers)
        )
    }
    if len(albums) == 1 and 0 not in albums:
        return True
    state = blocks.load(a.db, chat_id)
    wanted = set(numbers)
    if any(wanted <= set(g) for g in blocks.runs(blocks.around(a.db, chat_id, numbers), state)):
        return True
    return any(wanted <= set(b["members"]) for b in state["blocks"])


def _timeline_cursor(value: str | None) -> tuple[int, int, int] | None:
    """'date_chat_message' -> the three numbers of a place in the timeline, else None."""
    parts = (value or "").split("_")
    if len(parts) != 3 or not all(p.lstrip("-").isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def message_list(src: str, kind: str, chat_id: int | None = None) -> str:
    """The list of cards on a page (D099): <kept-message-list> loads its pages from `src` (JSON) and more while
    scrolling."""
    chat = f' chat="{chat_id}"' if chat_id is not None else ""
    return (
        f'<kept-message-list kind="{kind}"{chat} src="{esc(src)}"></kept-message-list>'
        '<script type="module" src="/static/components/message-list.js"></script>'
    )


def _query(params: dict[str, str], *drop: str) -> dict[str, str]:
    """The page's own parameters, for its list's address."""
    return {k: v for k, v in params.items() if k not in drop}


def timeline_list(a: Archive, params: dict[str, str]) -> dict[str, Any]:
    """One page of the Timeline (D099): every archived message by date, across chats (Q38), each chat's own groups
    kept (blocks, copies, replies), never across chats (Q26); read-only, joining and cutting stay on the chat's page.
    Every card names its chat. Pages by (date, chat, message); `older` and `newer` are the next pages' addresses."""
    hold = _hold.set(TIMELINE_HOLD_SECONDS)  # its chats' derived results as they are, when recent (see there)
    try:
        return _timeline_page(a, params)
    finally:
        _hold.reset(hold)


def _timeline_page(a: Archive, params: dict[str, str]) -> dict[str, Any]:
    limit = min(int(params["limit"]) if params.get("limit", "").isdigit() else PAGE_SIZE, 1000)
    date_sql, date_args, _ = _date_filter(params)
    # The messages in time order first (their index, schema 37), then the latest version of those alone: joining
    # every version before sorting read the whole archive for a page of 50 (0.65 s, 2026-12-19)
    base = "FROM messages m WHERE 1 = 1" + date_sql + _without_hidden(a.db, params, "m.chat_id")
    select = "SELECT m.chat_id, m.message_id, m.place, m.date " + base  # by place (D165)
    before, after = _timeline_cursor(params.get("before")), _timeline_cursor(params.get("after"))
    if after is not None:
        found = a.db.execute(
            select + " AND (m.place, m.chat_id, m.message_id) > (?, ?, ?) "
            "ORDER BY m.place, m.chat_id, m.message_id LIMIT ?",
            [*date_args, *after, limit],
        ).fetchall()
    else:
        cursor = " AND (m.place, m.chat_id, m.message_id) < (?, ?, ?)" if before is not None else ""
        found = a.db.execute(
            select + cursor + " ORDER BY m.place DESC, m.chat_id DESC, m.message_id DESC LIMIT ?",
            [*date_args, *(before or ()), limit],
        ).fetchall()
        found = list(reversed(found))
    rows = _latest_of(a, found)

    def place(r: dict[str, Any]) -> str:
        return f"{r['place']}_{r['chat_id']}_{r['message_id']}"

    def exists(op: str, r: dict[str, Any]) -> sqlite3.Row | None:
        return a.db.execute(
            f"SELECT 1 {base} AND (m.place, m.chat_id, m.message_id) {op} (?, ?, ?) LIMIT 1",
            [*date_args, r["place"], r["chat_id"], r["message_id"]],
        ).fetchone()

    keep = {
        "from": params.get("from"),
        "to": params.get("to"),
        "limit": limit if limit != PAGE_SIZE else None,
        "hidden": params.get("hidden"),
    }
    older = _link("/api/list/all", {**keep, "before": place(rows[0])}) if rows and exists("<", rows[0]) else ""
    newer = _link("/api/list/all", {**keep, "after": place(rows[-1])}) if rows and exists(">", rows[-1]) else ""
    out: list[dict[str, Any]] = []
    also = copies_elsewhere(a, rows)  # the same posts in other chats, for the whole page at once (D235)
    translated = rows_translations(a, rows)
    start = 0
    for i in range(1, len(rows) + 1):  # runs of one chat: its own groups, under a label naming it
        if i < len(rows) and rows[i]["chat_id"] == rows[start]["chat_id"]:
            continue
        run, chat_id = rows[start:i], rows[start]["chat_id"]
        state = blocks.load(a.db, chat_id)
        dups, copies, similar, replies = chat_grouping(a, chat_id, state)
        groups = blocks.runs(
            blocks.around(a.db, chat_id, [r["message_id"] for r in run]), state, exclude={m for g in dups for m in g}
        )
        out += cards(
            a,
            chat_id,
            run,
            state,
            groups,
            None,
            dups,
            copies,
            similar,
            replies,
            editable=False,
            timeline=True,
            also_in=also,
            translations_in=translated,
        )
        start = i
    mode = "after" if after is not None else ("jump" if before is not None else "newest")
    return {"items": [{"parts": out}], "older": older, "newer": newer, "mode": mode}


def _latest_of(a: Archive, found: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """The latest version of each of these messages (chat, message, date), in their order: chat_id, message_id,
    version_no, raw, date. A message with no version is left out (as the join with latest_versions did)."""
    by_chat: dict[int, list[int]] = {}
    for r in found:
        by_chat.setdefault(r["chat_id"], []).append(r["message_id"])
    latest: dict[tuple[int, int], sqlite3.Row] = {}
    for chat_id, message_ids in by_chat.items():
        marks = ",".join("?" * len(message_ids))
        for v in a.db.execute(
            f"SELECT chat_id, message_id, version_no, raw FROM message_versions v WHERE chat_id = ? "
            f"AND message_id IN ({marks}) AND version_no = (SELECT max(version_no) FROM "
            f"message_versions WHERE chat_id = v.chat_id AND message_id = v.message_id)",
            [chat_id, *message_ids],
        ):
            latest[(v["chat_id"], v["message_id"])] = v
    return [
        {
            "chat_id": r["chat_id"],
            "message_id": r["message_id"],
            "version_no": v["version_no"],
            "raw": v["raw"],
            "date": r["date"],
            "place": r["place"],
        }
        for r in found
        if (v := latest.get((r["chat_id"], r["message_id"]))) is not None
    ]


def _without_hidden(db: sqlite3.Connection, params: dict[str, str], column: str = "l.chat_id") -> str:
    """The Timeline's ?hidden=0: the ★ chats only, those without ★ left out (Q139: shown unless asked; D130). A chat
    removed from kept is never in it (Q217)."""
    from kept.store import chat_settings

    unstarred = f" AND {column} NOT IN ({chat_settings.UNSTARRED_SQL})" if params.get("hidden") == "0" else ""
    return unstarred + chat_settings.not_removed_sql(column, db)


def timeline(a: Archive, params: dict[str, str]) -> bytes:
    """/all: the Timeline's header, and its list (D099), which loads timeline_list's pages."""
    from kept.store import chat_settings

    date_sql, date_args, date_words = _date_filter(params)
    without = _without_hidden(a.db, params)
    total = a.db.execute(
        "SELECT count(*) FROM messages m WHERE 1 = 1" + date_sql + _without_hidden(a.db, params, "m.chat_id"), date_args
    ).fetchone()[0]
    chats = a.db.execute("SELECT count(DISTINCT chat_id) FROM messages l WHERE 1 = 1" + without).fetchone()[0]
    hidden = len(chat_settings.home_lists(a.db)[1])
    switch = None
    if hidden:  # a link flipping ?hidden=0, the other parameters kept
        out = params.get("hidden") == "0"  # the ★ chats only (a chat removed from kept is never in it)
        switch = {
            "href": _link("/all", {**_query(params, "hidden"), **({} if out else {"hidden": "0"})}),
            "text": f"{'show the' if out else 'leave out the'} {hidden} chat{'s' if hidden != 1 else ''} without ★",
        }
    view = {"avatar": a.timeline_avatar(36), "total": total, "chats": chats, "dates": date_words, "switch": switch}
    body = (
        f'<kept-timeline-head class="chat-head" data-view="{esc(json.dumps(view, ensure_ascii=False))}">'
        f"</kept-timeline-head>"
        f"{date_rail(a, None, date_sql, date_args, _query(params, 'before', 'after'), _without_hidden(a.db, params, 'm.chat_id'))}"
        f"{message_list(_link('/api/list/all', _query(params)), 'all')}"
    )
    return page("Timeline", body)


def _chat_filters(
    a: Archive, chat_id: int, params: dict[str, str]
) -> tuple[str, list[Any], str, list[str], dict[str, Any], int]:
    """What narrows a chat's messages: (the FROM ... WHERE part, its arguments, the dates in words, the active tag,
    the parameters a page keeps in its links, the page size)."""
    limit = min(int(params["limit"]) if params.get("limit", "").isdigit() else PAGE_SIZE, 1000)
    date_sql, date_args, date_words = _date_filter(params)
    active = tags.parse(params.get("tags"))[:1]  # one tag at a time (2026-12-14: several made the list jump)
    tag_filter, tag_args = tags.filter_sql(active, chat_id)
    # from the messages in place order (their index), each joined to its newest version: SQLite otherwise read the
    # whole chat's versions and sorted them for a page of 50 (0.4 s on 58,000 messages, 0.3 ms this way; D165)
    base = (
        "FROM messages m CROSS JOIN latest_versions l ON l.chat_id = m.chat_id AND l.message_id = m.message_id "
        "WHERE m.chat_id = ?" + date_sql + tag_filter
    )
    keep = {
        "from": params.get("from"),
        "to": params.get("to"),
        "limit": limit if limit != PAGE_SIZE else None,
        "tags": ",".join(active) or None,
    }
    return base, [chat_id, *date_args, *tag_args], date_words, active, keep, limit


def _cursor(a: Archive, chat_id: int, message_id: int, older: bool) -> tuple[tuple[int, int], bool] | None:
    """Where a page reaches from (D165): ((place, number) of the message, True: itself left out). A number that is no
    message (links open "before" a message's number + 1) stands for its neighbour by number on that side, kept in
    (False); None when there is none."""
    row = a.db.execute(
        "SELECT place, message_id FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()
    if row is not None:
        return (row[0], row[1]), True
    row = a.db.execute(
        f"SELECT place, message_id FROM messages WHERE chat_id = ? AND message_id {'<' if older else '>'} "
        f"? ORDER BY message_id {'DESC' if older else 'ASC'} LIMIT 1",
        (chat_id, message_id),
    ).fetchone()
    return ((row[0], row[1]), False) if row is not None else None


def chat_list(a: Archive, chat_id: int, params: dict[str, str]) -> dict[str, Any]:
    """One page of a chat's messages (D099), oldest at the top (read top-down), optionally within from/to dates and
    a tag: the newest by default; `before=<id>` the page just older than that message; `after=<id>` the page just
    newer; `skip` = OFFSET counted newest first; `first` and `last` the stretch already shown, after a block change.
    `older` and `newer` are the next pages' addresses ("" at an end)."""

    def number(key: str) -> int | None:
        return int(params[key]) if params.get(key, "").isdigit() else None

    skip, before, after = number("skip") or 0, number("before"), number("after")
    base, args, _, _, keep, limit = _chat_filters(a, chat_id, params)
    select = "SELECT l.chat_id, l.message_id, l.version_no, l.raw, m.place, m.date " + base
    first, last = number("first"), number("last")
    at = "(m.place, m.message_id)"  # the order: where each message stands (D165), then its number
    if first is not None and last is not None:  # the stretch already on the page, after a block change
        low, high = sorted(c[0] for c in (_cursor(a, chat_id, first, True), _cursor(a, chat_id, last, True)) if c)
        rows = a.db.execute(
            select + f" AND {at} >= (?, ?) AND {at} <= (?, ?) ORDER BY m.place, m.message_id LIMIT 3000",
            [*args, *low, *high],
        ).fetchall()
    elif after is not None:
        found = _cursor(a, chat_id, after, False)
        rows = (
            a.db.execute(
                select + f" AND {at} {'>' if found[1] else '>='} (?, ?) ORDER BY m.place, m.message_id LIMIT ?",
                [*args, *found[0], limit],
            ).fetchall()
            if found
            else []
        )
    else:
        found = _cursor(a, chat_id, before, True) if before is not None else None
        cursor = f" AND {at} {'<' if found[1] else '<='} (?, ?)" if found else ""
        rows = (
            []
            if before is not None and found is None
            else a.db.execute(
                select + cursor + " ORDER BY m.place DESC, m.message_id DESC LIMIT ? OFFSET ?",
                [*args, *(found[0] if found else ()), limit, skip],
            ).fetchall()
        )
        rows = list(reversed(rows))
    state = blocks.load(a.db, chat_id)
    dups, copies, similar, replies = chat_grouping(a, chat_id, state)
    rows, groups = whole_groups(a, chat_id, rows, select, args, state, {m for g in dups for m in g})
    spans = coverage.spans(a.db, chat_id)
    lead: list[dict[str, Any]] = []
    if rows and spans and not places.moved(rows[0]):  # the hole may sit right above this page: between its first
        # message and the one before (by number: a forward at its original's time has no such neighbour, D165)
        first_id = rows[0]["message_id"]
        previous = a.db.execute(
            "SELECT max(message_id) FROM messages WHERE chat_id = ? AND message_id < ?", (chat_id, first_id)
        ).fetchone()[0]
        if previous is not None and coverage.gap_between(spans, previous, first_id):
            lead = [gap_note(a, chat_id, previous, first_id)]
        elif previous is None and (span := coverage.span_of(spans, first_id)) and not span.to_start:
            lead = [gap_note(a, chat_id, None, first_id, oldest=True)]
    path = "/api/list" + chat_path(chat_id)

    def exists(op: str, row: sqlite3.Row) -> bool:
        return (
            a.db.execute(
                f"SELECT 1 {base} AND {at} {op} (?, ?) LIMIT 1", [*args, row["place"], row["message_id"]]
            ).fetchone()
            is not None
        )

    older = _link(path, {**keep, "before": rows[0]["message_id"]}) if rows and exists("<", rows[0]) else ""
    newer = _link(path, {**keep, "after": rows[-1]["message_id"]}) if rows and exists(">", rows[-1]) else ""
    hashtag_link = render.HASHTAG_LINK.set(
        lambda tag: _link(
            chat_path(chat_id), {"from": params.get("from"), "to": params.get("to"), "tags": f"hashtag:{tag}"}
        )
    )
    try:
        parts = lead + cards(a, chat_id, rows, state, groups, spans, dups, copies, similar, replies)
    finally:
        render.HASHTAG_LINK.reset(hashtag_link)
    mode = "after" if after is not None else ("jump" if before is not None or skip else "newest")
    return {"items": [{"parts": parts}], "older": older, "newer": newer, "mode": mode}


def chat(a: Archive, chat_id: int, params: dict[str, str]) -> bytes:
    """A chat's page: its header, tags, date rail, and its list (D099), which loads chat_list's pages."""
    title = a.chat_title(chat_id) or str(chat_id)
    base, args, date_words, active, keep, _ = _chat_filters(a, chat_id, params)
    date_sql, date_args, _ = _date_filter(params)
    tag_args = args[1 + len(date_args) :]
    if params.get("part") == "rail":  # the live refresh while a sync runs: the rail's ticks and the coverage line
        return json.dumps(
            {
                "rail": rail_view(
                    a, chat_id, date_sql, date_args, keep, tags.filter_sql(active, chat_id, "m.message_id")[0], tag_args
                ),
                "coverage": coverage_line(a, chat_id),
            },
            ensure_ascii=False,
        ).encode("utf-8")
    # No filter form: the date rail navigates; ?from=, ?to= and ?limit= still work in the URL.
    body = (
        f"{chat_head(a, chat_id, active, keep)}"
        f"{tag_sidebar(a, chat_id, active, keep)}"
        f"{date_rail(a, chat_id, date_sql, date_args, keep, tags.filter_sql(active, chat_id, 'm.message_id')[0], tag_args)}"
        f"{message_list(_link('/api/list' + chat_path(chat_id), _query(params, 'part')), 'chat', chat_id)}"
    )
    # The search box starts at this chat, the sidebar's filter after it: words typed search here (the user,
    # 2026-12-23: "when i inside chat search bar should automatically put" the chat); a space ends it, for the words
    query = " ".join([f"in:{smart.quote(title)}", *(search_term(a, k) for k in active)]) + " "
    return page(title, body, query)


SEARCH_LIMIT = 200  # results found at most; drawn SEARCH_PAGE at a time


def search_data(a: Archive, params: dict[str, str]) -> dict[str, Any]:
    """search_page, its results' chats' derived results taken as they are when recent: results from many chats are an
    overview, as the Timeline (each chat's state looked at took 35 ms a big chat, 1.7 s for a page, 2026-12-20)."""
    hold = _hold.set(TIMELINE_HOLD_SECONDS)
    try:
        return search_page(a, params)
    finally:
        _hold.reset(hold)


def search_page(a: Archive, params: dict[str, str]) -> dict[str, Any]:
    """One page of search results, as the message list loads them (D099): the query's problems, how many matched,
    and the results in rank order, each its message's card (as in the chat) with how it matched and the snippet
    around the matched words; `newer` is the next page's address, `highlight` the words to mark in the cards. The same
    search as `kept messages search` (smart.find)."""
    text, sort = params.get("q", ""), params.get("sort", "")
    q = smart.parse(text)
    page_no = int(params["page"]) if params.get("page", "").isdigit() else 0
    found: dict[str, Any] = {
        "query": text,
        "problems": q.problems,
        "empty": q.empty,
        "error": "",
        "date_words": "",
        "count": 0,
        "capped": False,
        "words": bool(q.words),
        "meaning_note": "",
        "page": page_no,
        "page_size": SEARCH_PAGE,
        "items": [],
        "older": "",
        "newer": "",
        "mode": "top",
        "sort": sort if sort in smart.ORDERS else "relevance",
        "highlight": smart.highlights(q)._asdict(),  # starts marked to the word's end, words whole (D184)
        # by meaning: the nearest buckets first, every one when asked (Q213: "do a immediately and then run b in
        # background"); `approximate` tells the page to ask for the whole answer after
        "exhaustive": params.get("exhaustive") == "1",
        "approximate": False,
    }
    if q.empty:  # nothing to search for: what was wrong with the query, if anything
        return found
    date_sql, date_args, found["date_words"] = _date_filter(params)  # ?from= and ?to= still work
    from kept.store import chat_settings

    date_sql += chat_settings.not_removed_sql("m.chat_id", a.db)  # a chat removed from kept is not searched (Q217)
    try:
        hits = smart.find(
            a.db, q, date_sql, date_args, limit=SEARCH_LIMIT, meaning_limit=100, order=found["sort"],
            exhaustive=found["exhaustive"],
        )  # fmt: skip
    except sqlite3.OperationalError as e:
        log.info("viewer: search %r failed: %s", text, e)
        found["error"] = str(e)
        return found
    keys, copies_of = _join_copies(a, hits.keys)  # the same post in several chats: one result, the oldest (D253)
    count = len(keys)
    log.info(
        "viewer: search %r: %s result%s",
        text,
        f"{count}+" if count == SEARCH_LIMIT else count,
        "" if count == 1 else "s",
    )
    found.update(count=count, capped=count == SEARCH_LIMIT, meaning_note=hits.meaning_note)
    found["approximate"] = bool(
        q.words
        and not found["exhaustive"]
        and not hits.meaning_note  # meaning took part
        and any(
            registry.published(m, "search-approximate", lambda db: False)(a.db) for m in dataflow.publishing("search")
        )
    )
    shown = keys[page_no * SEARCH_PAGE : (page_no + 1) * SEARCH_PAGE]
    rows_of = {
        key: a.db.execute(
            "SELECT l.chat_id, l.message_id, l.version_no, l.raw, m.date FROM latest_versions l "
            "JOIN messages m USING (chat_id, message_id) WHERE l.chat_id = ? AND l.message_id = ?",
            key,
        ).fetchone()
        for key in [*shown, *(c for key in shown for c in copies_of.get(key, []))]
    }
    also = copies_elsewhere(a, [r for r in rows_of.values() if r])  # for the whole page at once (D235)
    translated = rows_translations(a, [r for r in rows_of.values() if r])
    for chat_id, message_id in shown:
        row = rows_of[(chat_id, message_id)]
        snip = hits.snippets.get((chat_id, message_id)) or ""
        kind_of_text = ""
        if not snip and (chat_id, message_id) in hits.passages:  # found by meaning: the passage that matched (D184)
            kind_of_text, passage = hits.passages[(chat_id, message_id)]
            snip = smart.passage_snippet(passage, smart.Marks(**found["highlight"]))
        found["items"].append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "how": hits.how.get((chat_id, message_id), ""),
                "seen": [smart.SEEN_LABELS.get(k, k) for k in hits.seen.get((chat_id, message_id), [])]
                + ([kind_of_text] if kind_of_text else []),
                # the snippet as (text, matched) parts: the page marks the matched words
                "snippet": [
                    [part, i % 2 == 1]
                    for i, part in enumerate(re.split(f"[{smart.MARK_START}{smart.MARK_END}]", snip))
                    if part
                ],
                "parts": cards(
                    a,
                    chat_id,
                    [row],
                    blocks.empty(),
                    editable=False,
                    timeline=True,
                    also_in=also,
                    translations_in=translated,
                )
                if row
                else [],
                # the same post found in other chats too: folded under it, each with its own card (D253)
                "copies": [
                    {
                        "chat": a.chat_title(c[0]) or str(c[0]),
                        "parts": cards(
                            a,
                            c[0],
                            [rows_of[c]],
                            blocks.empty(),
                            editable=False,
                            timeline=True,
                            also_in=also,
                            translations_in=translated,
                        ),  # fmt: skip
                    }
                    for c in copies_of.get((chat_id, message_id), [])
                    if rows_of.get(c)
                ],
            }
        )
    if (page_no + 1) * SEARCH_PAGE < count:
        found["newer"] = _link("/api/search", {**_query(params, "page"), "page": page_no + 1})
    return found


def _join_copies(
    a: Archive, keys: list[tuple[int, int]]
) -> tuple[list[tuple[int, int]], dict[tuple[int, int], list[tuple[int, int]]]]:
    """Search results that are the same post (D253, the user: "there are could be several messages redirected from
    different chats, show only one and remaining as collapsed also in section", "show the first one, or the oldest
    one"): a forward and its original, or forwards of one post, share the original's address (the facts' origin).
    Each group is one result, at its best-ranked copy's place, shown as its oldest copy; the others under it."""
    if len(keys) < 2:
        return list(keys), {}
    origin: dict[tuple[int, int], tuple[int, int]] = {}
    date: dict[tuple[int, int], int] = {}
    for start in range(0, len(keys), 400):
        part = keys[start : start + 400]
        pairs = " OR ".join("(f.chat_id = ? AND f.message_id = ?)" for _ in part)
        for chat, message, from_chat, from_post, when in a.db.execute(
            "SELECT f.chat_id, f.message_id, f.origin_chat, f.origin_post, m.date FROM message_facts f JOIN messages m "
            f"USING (chat_id, message_id) WHERE {pairs}",
            [n for key in part for n in key],
        ):
            origin[(chat, message)] = (from_chat, from_post) if from_chat and from_post else (chat, message)
            date[(chat, message)] = when or 0
    groups: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for key in keys:  # in rank order: a group is placed by its best-ranked copy
        groups.setdefault(origin.get(key, key), []).append(key)
    shown, copies_of = [], {}
    for members in groups.values():
        oldest = min(members, key=lambda k: (date.get(k, 0), members.index(k)))
        shown.append(oldest)
        others = sorted((k for k in members if k != oldest), key=lambda k: date.get(k, 0))
        if others:
            copies_of[oldest] = others
    return shown, copies_of


def search(a: Archive, params: dict[str, str]) -> bytes:
    """/search: the results' heading (<kept-search>) over their list (D099), which loads search_data's pages; the
    query stays in the top bar's box."""
    text = params.get("q", "")
    return page(
        f"Search: {text}" if text else "Search",
        '<kept-search></kept-search><script type="module" src="/static/components/search.js"></script>'
        + message_list(_link("/api/search", _query(params, "page")), "search"),
        text,
    )


def one_card(a: Archive, chat_id: int, message_id: int) -> dict[str, Any] | None:
    """The newest version of one message as its card's part ({t, attrs, card}): a placeholder opened in place
    (<kept-moved>, /api/card); None when it is not in the archive."""
    row = a.db.execute(
        "SELECT * FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()
    if row is None:
        return None
    urls, deleted = a.media_urls(chat_id, [message_id]), a.deleted(chat_id, [message_id])
    caps = a.captures(chat_id, [message_id]).get(message_id)
    return message_part(a, row, urls, deleted, caps, chat_id=chat_id)


def message_history(a: Archive, chat_id: int, message_id: int) -> bytes:
    rows = a.db.execute(
        "SELECT * FROM message_versions WHERE chat_id = ? AND message_id = ? ORDER BY version_no", (chat_id, message_id)
    ).fetchall()
    if not rows:
        return page("Not found", "<p class=muted>No such message in the archive.</p>")
    urls, deleted = a.media_urls(chat_id, [message_id]), a.deleted(chat_id, [message_id])
    caps = a.captures(chat_id, [message_id]).get(message_id)
    parts = []
    for v in rows:
        before = render.raw_json(rows[v["version_no"] - 2]["raw"]) if v["version_no"] > 1 else None
        kind = items.change(render.raw_json(v["raw"]), before)
        parts.append(
            f'<div class="version"><div class="muted">Version {v["version_no"]} · captured '
            f"{esc(v['captured_at'])} · {kind} · from {esc(v['source'])}</div>"
            f"{message_card(a, v, urls, deleted, caps)}</div>"
        )
    snapshots = a.db.execute(
        "SELECT captured_at, state FROM message_states WHERE chat_id = ? AND message_id = ? ORDER BY id",
        (chat_id, message_id),
    ).fetchall()
    rows_html = []
    for snap in snapshots:
        numbers = items.numbers(render.raw_json(snap["state"]))
        reactions = " ".join(render.stats_parts({"reactions": numbers["reactions"]}))
        rows_html.append(
            f"<tr><td>{esc(render.local(snap['captured_at']))}</td>"
            f"<td>{numbers['views']}</td><td>{numbers['forwards']}</td>"
            f"<td>{numbers['replies']}</td><td>{esc(reactions)}</td>"
            f"<td>{'📌' if numbers['pinned'] else ''}</td></tr>"
        )
    stats_html = (
        (
            f'<h2>Views, forwards and reactions over time</h2><table class="stats-table"><tr><th>captured</th>'
            f"<th>👁 views</th><th>↪ forwards</th><th>💬 replies</th><th>reactions</th><th>pinned</th></tr>"
            f"{''.join(rows_html)}</table>"
        )
        if snapshots
        else ""
    )
    events = a.db.execute(
        "SELECT event, at FROM message_events WHERE chat_id = ? AND message_id = ? ORDER BY id", (chat_id, message_id)
    ).fetchall()
    event_html = "".join(f"<li>{esc(e['event'])} · {esc(e['at'])}</li>" for e in events)
    title = a.chat_title(chat_id) or str(chat_id)
    body = (
        f'<a class="back" href="/" title="the list of chats in kept">← All chats</a><h1><a href="{chat_path(chat_id)}?before={message_id + 1}#m{message_id}">{esc(title)}</a> · message '
        f"{message_id}</h1>{''.join(parts)}{stats_html}" + (f"<h2>Events</h2><ul>{event_html}</ul>" if events else "")
    )
    return page(f"Message {message_id}", body)


def article_translations(a: Archive, capture_id: int) -> tuple[list[dict[str, Any]], int]:
    """An archived article's translations as tabs ({name, said, worth, tip}: `translations-of-texts`) and how many of
    its texts are left to translate (`untranslated-texts`), from the modules that make them; none without one."""
    texts = [text for of_capture in registry.services("article-texts") for _, _, text in of_capture(a.db, capture_id)]
    if not texts:
        return [], 0
    tabs = [tab for of_texts in registry.services("translations-of-texts") for tab in of_texts(a.db, texts)]
    return tabs, sum(left(a.db, texts) for left in registry.services("untranslated-texts"))


def _article_tabs(capture_id: int, tabs: list[dict[str, Any]], chosen: int) -> str:
    """The tab bar above an article: Telegram's, then each translation (?tab=N keeps the one read, D201's rule)."""
    if not tabs:
        return ""
    links = [
        f'<a class="tab-button{" active" * (chosen == 0)}" href="/iv/{capture_id}" title="as Telegram gave it">Telegram</a>'
    ]
    for n, tab in enumerate(tabs, 1):
        done = len(tab["said"])
        part = f" ({units.count(done, 'text')} of {units.short(tab['worth'])})" if done < tab["worth"] else ""
        links.append(
            f'<a class="tab-button{" active" * (chosen == n)}" href="/iv/{capture_id}?tab={n}" '
            f'title="{esc(tab["tip"])}">{esc(tab["name"])}{esc(part)}</a>'
        )
    return f'<div class="tab-bar iv-tabs">{"".join(links)}</div>'


def instant_view(a: Archive, capture_id: int, tab: int = 0) -> bytes:
    from kept.store import captures as capture_log

    c = capture_log.article(a.db, capture_id)  # the article as it was at this capture, its page's versions (D252)
    if c is None:
        return page("Not found", "<p class=muted>No archived Instant View with that number.</p>")
    urls = a.media_urls(c["chat_id"], [c["message_id"]])

    def media_url(unique_id: str) -> str | None:
        return urls.get((c["message_id"], unique_id))

    original = render.safe_url(c["source_url"]) or ""
    back = f"{chat_path(c['chat_id'])}?before={c['message_id'] + 1}#m{c['message_id']}"
    head = (
        f'<div class="back-row"><a class="back" href="/" title="the list of chats in kept">← All chats</a>'
        f'<a class="back" href="{back}" title="the message this article came from">← Back to the message</a></div>'
        f'<div class="muted">Instant View of <a href="{esc(original)}" target="_blank" rel="noopener noreferrer">'
        f"{esc(c['url'])}</a> · archived {esc(render.local(c['captured_at'], day=True))}</div>"
    )
    versions = c["versions"]
    shown = next((number for number, _ in reversed(versions) if number <= capture_id), versions[0][0])
    if len(versions) > 1:  # the article looked at again and changed (Q133): every version stays
        head += (
            '<div class="muted">Versions: '
            + " · ".join(
                esc(at[:10]) if number == shown else f'<a href="/iv/{number}">{esc(at[:10])}</a>'
                for number, at in versions
            )
            + "</div>"
        )
    from kept.runs import jobs

    if "article-again" in jobs.JOBS:  # the source's job (Telegram's): asked for again when the user wants
        values = esc(json.dumps({"capture": versions[-1][0] if versions else capture_id}))
        head += (
            f'<kept-job-button job="article-again" values="{values}" label="Look again" tip="ask Telegram for '
            f'this article again: if its author edited it, the new version is kept beside this one">'
            f'</kept-job-button><script type="module" src="/static/components/job-button.js"></script>'
        )
    tabs, left = article_translations(a, capture_id)
    if left and "translate-article" in jobs.JOBS:  # Q291: an article is translated when asked
        label = "Translate the rest" if tabs else "Translate"
        head += (
            f'<kept-job-button job="translate-article" values="{esc(json.dumps({"capture": capture_id}))}" '
            f'label="{label}" tip="translate this article on this PC ({units.count(left, "text")} left), into each '
            f'language of Settings, Links, Translation tabs: reload this page when its run ends"></kept-job-button>'
            '<script type="module" src="/static/components/job-button.js"></script>'
        )
    chosen = tab if 0 <= tab <= len(tabs) else 0
    said = tabs[chosen - 1]["said"] if chosen else None
    return page(
        "Instant View",
        head
        + _article_tabs(capture_id, tabs, chosen)
        + f'<article class="iv">{items.instant_view_html(render.raw_json(c["raw"]), media_url, said)}</article>',
        components=True,
    )


def _describe_change(request: Any) -> str:
    """A block change for the log: 'join #12, #13 onto #40 (after) in chat -100…' (message numbers as in Telegram)."""
    if not isinstance(request, dict):
        return "a malformed request"

    def number(m: Any) -> str:
        return f"#{int(m) >> 20}" if str(m).lstrip("-").isdigit() else repr(m)

    words = [str(request.get("action"))]
    if request.get("messages"):
        words.append(
            ", ".join(number(m) for m in request["messages"][:20]) + (" …" if len(request["messages"]) > 20 else "")
        )
    if request.get("target") is not None:
        words.append(f"onto {number(request['target'])} ({request.get('place', 'after')})")
    words.append(f"in chat {request.get('chat_id')}")
    return " ".join(words)


class Handler(BaseHTTPRequestHandler):
    archive_path: Path
    write_wait_ms = 15000  # how long a change waits for a sync's write to finish

    def log_message(self, format: str, *args: Any) -> None:  # http.server's own lines: ours are below
        pass

    def log_request_done(self, started: float, status: int, size: int) -> None:
        """Every request at TRACE; at INFO an action (anything but GET: what the user did, however fast) and a
        request that took SLOW_MS or more to build, so slowness shows in the log."""
        took = (time.perf_counter() - started) * 1000
        log.log(
            logging.INFO if took >= SLOW_MS or self.command != "GET" else TRACE,
            "viewer: %s %s -> %d, %s, %.0f ms%s",
            self.command,
            self.path[:300],
            status,
            f"{size / 1024:.0f} KB" if size >= 1024 else f"{size} B",
            took,
            " (slow)" if took >= SLOW_MS else "",
        )

    def send_page(self, body: bytes, status: int = 200) -> None:
        self.log_request_done(getattr(self, "started", time.perf_counter()), status, len(body))
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def send_events(self, params: dict[str, str]) -> None:
        """What changes, as it changes (Server-Sent Events, D262); the page names its last event on coming back
        (Last-Event-ID, or ?since= when a new tab takes the stream over). Open until the page leaves or serve stops:
        not a slow request, so not logged as one."""
        from kept.viewer import live

        named = self.headers.get("Last-Event-ID") or params.get("since") or ""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        log.log(TRACE, "viewer: a page listens for events (after %s)", named or "none")

        def write(data: bytes) -> None:
            self.wfile.write(data)
            self.wfile.flush()

        live.serve(write, int(named) if named.isdigit() else None)

    def send_static(self, path: str) -> None:
        """A file of the frontend (/static/...): only inside the package's web folder, only the types it serves. The
        vendored libraries are pinned (cached a week); our components change with the code (checked each time)."""
        relative = path[len("/static/") :]
        base = STATIC_DIR
        if relative.startswith("modules/"):  # a module's own files (D116): /static/modules/<name>/<file>
            name, _, relative = relative[len("modules/") :].partition("/")
            base = registry.static_dir(name)
            if base is None:
                return self.send_json(b'{"error": "not found"}', 404)
        target = static_file(base, relative)
        kind = STATIC_TYPES.get(PurePosixPath(relative).suffix)
        if kind is None or target is None:
            return self.send_json(b'{"error": "not found"}', 404)
        body = target.read_bytes()
        self.log_request_done(getattr(self, "started", time.perf_counter()), 200, len(body))
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=604800" if relative.startswith("vendor/") else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    answered = False  # the status line went out: a failure after it can only close the connection

    def send_response(self, code: int, message: str | None = None) -> None:
        self.answered = True
        super().send_response(code, message)

    def failed(self, error: Exception) -> None:
        """A request that broke: its traceback in the log, and a 500 the page can show, not a dropped connection."""
        log.error("viewer: %s %s failed", self.command, self.path[:300], exc_info=error)
        if self.answered:
            return
        said = f"kept could not answer this request ({type(error).__name__}); the details are in the log"
        self.send_json(json.dumps({"error": said}).encode("utf-8"), 500)

    def do_GET(self) -> None:
        self.started = time.perf_counter()
        try:
            self._get()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass  # the browser hung up (a video paused or sought, a page left): normal, nothing to report
        except Exception as e:
            self.failed(e)

    host_names: tuple[str, ...] = ("127.0.0.1", "localhost")  # serve() adds [viewer] host and name

    def host_ok(self) -> bool:
        """Only requests addressed to this PC's viewer: a DNS-rebinding page names its own host."""
        address = self.server.server_address
        if not isinstance(address, tuple):  # a Unix socket's path: never serve's, which listens on (host, port)
            return False
        port = address[1]
        return self.headers.get("Host", "") in {f"{name}:{port}" for name in self.host_names}

    def do_POST(self) -> None:
        self.started = time.perf_counter()
        try:
            self._post()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except Exception as e:
            self.failed(e)

    def _post(self) -> None:
        if not self.host_ok() or not hmac.compare_digest(self.headers.get("X-Token", ""), WRITE_TOKEN):
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= 1 << 20:  # read before refusing: a body left unread makes Windows reset the connection,
                self.rfile.read(length)  # and the caller sees no 403 at all (a test failed so, 2027-01-02)
            self.close_connection = True
            return self.send_json(b'{"error": "forbidden"}', 403)
        if urlsplit(self.path).path == "/api/search/warm":  # the search box focused: its model loads meanwhile (D177)
            threading.Thread(target=_warm_search, name="search-warm", daemon=True).start()
            return self.send_json(b'{"warming": true}')
        if urlsplit(self.path).path == "/api/settings":
            return self._post_setting()
        if urlsplit(self.path).path == "/api/tags":
            return self._post_tag()
        if urlsplit(self.path).path == "/api/files/download":  # a card's Download (download on demand)
            return self._post_download()
        if urlsplit(self.path).path == "/api/original/remove":  # a picture's original, removed on the card (D224)
            return self._post_original_remove()
        if urlsplit(self.path).path == "/api/chat-settings":
            return self._post_chat_setting()
        if urlsplit(self.path).path == "/api/errors/retry":  # skipped downloads, Try again (kept errors retry)
            return self._post_retry()
        if urlsplit(self.path).path == "/api/statistics/count":  # Statistics' Recount: in the background (D261)
            from kept.store import statistics

            started = statistics.recount()
            return self.send_json(json.dumps({"started": started, "counting": True}).encode("utf-8"))
        if urlsplit(self.path).path in ("/api/home/star", "/api/home/order"):  # the main page's ★ and order (D130)
            return self._post_home(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path == "/api/serve/stop":  # Stop kept (D160): Settings and `kept stop`, as the tray
            length = int(self.headers.get("Content-Length") or 0)
            try:
                asked = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 12 else {}
            except ValueError:
                asked = {}
            if asked.get("confirm") is not True:
                return self.send_json(b'{"error": "not confirmed"}', 400)
            log.info("viewer: stopping (from %s)", str(asked.get("from") or "the Settings page")[:40])
            sent = self.send_json(b'{"stopping": true}')
            threading.Thread(target=self.server.shutdown, name="stop", daemon=True).start()
            return sent
        if urlsplit(self.path).path == "/api/startup":  # kept started at sign-in, or no longer (D209)
            from kept.core import install

            length = int(self.headers.get("Content-Length") or 0)
            try:
                asked = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 12 else {}
                on = install.set_startup(asked.get("on") is True)
            except (ValueError, install.InstallError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            log.info("viewer: kept %s when the user signs in (Settings)", "starts" if on else "no longer starts")
            return self.send_json(json.dumps({**install.startup_state(), "on": on}).encode("utf-8"))
        if urlsplit(self.path).path == "/api/uninstall":  # Remove kept from this PC (D137): then serve ends
            from kept.core import install

            length = int(self.headers.get("Content-Length") or 0)
            try:
                asked = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 12 else {}
                if asked.get("confirm") is not True:
                    raise install.InstallError("not confirmed")
                program = install.remove()
            except (ValueError, install.InstallError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            log.info("viewer: removing kept from %s (Settings): serve ends now", program)
            sent = self.send_json(json.dumps({"removing": install.shown(program)}).encode("utf-8"))
            threading.Thread(target=self.server.shutdown, name="remove", daemon=True).start()
            return sent
        if urlsplit(self.path).path == "/api/background-level":  # the menu's levels, as the tray's (D132)
            from kept.runs import mend

            length = int(self.headers.get("Content-Length") or 0)
            try:
                level = str(json.loads(self.rfile.read(length)).get("level", "")) if 0 < length <= 1 << 12 else ""
                db = archive.connect()
                try:
                    mend.switch(db, level, how="viewer")
                finally:
                    db.close()
            except (ValueError, AttributeError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(json.dumps({"level": level}).encode("utf-8"))
        if urlsplit(self.path).path == "/api/update-check":  # GitHub asked only on the button (D123)
            from kept.core import updates

            try:
                found = updates.check()
            except updates.CheckFailed as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 502)
            return self.send_json(json.dumps({**found, "how": updates.HOW}).encode("utf-8"))
        if urlsplit(self.path).path in (
            "/api/setup/level",
            "/api/setup/offer",
            "/api/setup/done",
            "/api/setup/install",
            "/api/setup/data-folder",
            "/api/setup/pick-folder",
            "/api/setup/hello",
        ):
            return self._post_setup(urlsplit(self.path).path.rsplit("/", 1)[1])
        if handler := module_route("POST", urlsplit(self.path).path):  # a module's own (D101 step 5)
            return self._post_module(handler)
        if urlsplit(self.path).path == "/api/data/empty":  # a module's cache emptied on demand (registry.Cache)
            from kept.store import datafolder

            try:
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 10 else {}
                freed = datafolder.empty(str(request.get("cache") or ""))
            except (ValueError, OSError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(json.dumps({"ok": True, "freed": freed}).encode("utf-8"))
        if urlsplit(self.path).path in ("/api/data/move", "/api/data/move-cancel"):
            from kept.store import datafolder

            try:
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
                if self.path.endswith("/move"):
                    datafolder.request_move(Path(str(request.get("folder") or "").strip().strip('"')))
                else:
                    datafolder.cancel_move()
            except (datafolder.MoveError, ValueError, OSError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(b'{"ok": true}')
        if urlsplit(self.path).path == "/api/otherdisk/check":  # the other disk's guide, a step's check (D257)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
                answer = registry.service("other-disk-check")(str(request.get("step") or ""), request.get("values"))
            except registry.Unavailable:
                answer = {"ok": False, "said": "the other disk's module is not in this build"}
            except (ValueError, OSError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(json.dumps(answer).encode("utf-8"))
        if urlsplit(self.path).path == "/api/open":  # the ☰ menu: the app folder, the data folder, the log (D189)
            from kept.store import datafolder

            length = int(self.headers.get("Content-Length") or 0)
            try:
                what = (json.loads(self.rfile.read(length)) if 0 < length <= 1 << 10 else {}).get("what", "")
                datafolder.open_place(str(what))
            except (ValueError, OSError) as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(b'{"ok": true}')
        if urlsplit(self.path).path in ("/api/data/open", "/api/data/terminal"):
            from kept.store import datafolder

            try:
                (datafolder.open_folder if self.path.endswith("/open") else datafolder.open_terminal)()
            except OSError as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(b'{"ok": true}')
        if urlsplit(self.path).path.startswith("/api/vault/"):
            return self._post_vault(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path in (
            "/api/jobs/start",
            "/api/jobs/stop",
            "/api/jobs/cancel",
            "/api/jobs/remove-chat",
            "/api/jobs/delete-chat",
        ):
            return self._post_job(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path in ("/api/schedules/add", "/api/schedules/toggle", "/api/schedules/remove"):
            return self._post_schedule(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path != "/api/blocks":
            return self.send_json(b'{"error": "not found"}', 404)
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 20:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")  # a sync may be writing: wait for its commit
        try:
            result = blocks.apply(db, request)
            db.commit()
        except (ValueError, KeyError, TypeError) as e:
            db.rollback()
            log.warning("viewer: block change refused: %s: %s", _describe_change(request), e)
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError as e:  # "database is locked": a sync held it longer than we waited
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            log.warning(
                "viewer: block change waited %d ms for a sync's write and gave up: %s",
                self.write_wait_ms,
                _describe_change(request),
            )
            return self.send_json(
                json.dumps({"error": "the archive is busy (a sync is writing): try again in a moment"}).encode("utf-8"),
                503,
            )
        finally:
            db.close()
        log.info("viewer: %s -> %s", _describe_change(request), result.get("message"))
        self.send_json(json.dumps(result).encode("utf-8"))

    def _post_vault(self, action: str) -> None:
        """The secret store's changes (D063). The value is never logged, and the answer never carries one."""
        from kept.keys import vault
        from kept.viewer import vault_page

        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 20:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
            result = vault_page.handle(action, request if isinstance(request, dict) else {})
        except vault.VaultError as e:
            log.info("viewer: secret store %s refused: %s", action, e)
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        except Exception as e:  # Windows Hello cancelled, and the like: a short reason, no secret in it
            log.warning("viewer: secret store %s failed: %s", action, type(e).__name__)
            return self.send_json(json.dumps({"error": f"{type(e).__name__}: {e}"}).encode("utf-8"), 400)
        log.info("viewer: secret store %s%s", action, f" {request.get('name')}" if request.get("name") else "")
        self.send_json(json.dumps(result).encode("utf-8"))

    def _post_module(self, handler: Callable[[sqlite3.Connection, dict[str, Any]], Any]) -> None:
        """A module's POST route: the JSON posted in, its answer out; a refusal is a 400 with its reason. What was
        posted is never logged (the login's code, an API key)."""
        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        db = archive.connect()
        try:
            found = handler(db, request if isinstance(request, dict) else {})
        except registry.Refused as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        finally:
            db.close()
        log.info("viewer: %s", urlsplit(self.path).path)
        self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))

    def _post_schedule(self, action: str) -> None:
        """Add a schedule, turn one on or off, or remove one (D069)."""
        from kept.runs import scheduler

        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 16:
            return self.send_json(b'{"error": "bad request"}', 400)
        db = archive.connect()
        try:
            request = json.loads(self.rfile.read(length))
            if action == "add":
                found = scheduler.add(
                    db,
                    str(request.get("job") or ""),
                    request.get("values") or {},
                    int(request.get("every_minutes") or 0),
                )
                log.info(
                    "viewer: schedule %d added: %s every %s min",
                    found,
                    request.get("job"),
                    request.get("every_minutes"),
                )
            elif action == "toggle":
                row = db.execute("SELECT enabled FROM job_schedules WHERE id = ?", (int(request["id"]),)).fetchone()
                if row is None:
                    raise ValueError("no such schedule")
                scheduler.set_enabled(db, int(request["id"]), not row[0])
            else:
                scheduler.remove(db, int(request["id"]))
            return self.send_json(b'{"ok": true}')
        except (ValueError, TypeError, KeyError) as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        finally:
            db.close()

    def _post_setup(self, action: str) -> None:
        """The setup guide (D085): what kept does with files (a level: the settings, then the models to fetch), or
        finished. Answers the guide's state, and for a level the models whose downloads the page queues."""
        from kept import guide

        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 12 else {}
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        if action == "pick-folder":  # Windows' folder picker, on this PC (the viewer is this PC's only)
            from kept.core import install

            try:
                chosen = install.shown(
                    install.pick_folder(
                        str(install.expand(str(request.get("start") or ""))), str(request.get("title") or "kept")
                    )
                )
            except install.InstallError as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(json.dumps({"folder": chosen}, ensure_ascii=False).encode("utf-8"))
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        restart_from = None
        try:
            download = guide.choose_level(db, str(request.get("level", ""))) if action == "level" else []
            if action == "offer":
                download = guide.choose_offer(db, str(request.get("name", "")), request.get("on") is True)
            if action == "done":
                guide.finish(db)
            if action == "hello":
                guide.choose_hello(db, str(request.get("choice") or ""))
            if action == "install":
                restart_from = guide.do_install(
                    db,
                    str(request.get("folder") or ""),
                    bool(request.get("start_menu")),
                    bool(request.get("desktop")),
                    bool(request.get("startup")),
                )
            if action == "data-folder":
                guide.choose_data_folder(str(request.get("folder") or ""))
                restart_from = config.ROOT
            db.commit()
            sent = self.send_json(
                json.dumps(
                    {"download": download, "restart": bool(restart_from), "state": guide.state_json(db)},
                    ensure_ascii=False,
                ).encode("utf-8")
            )
            if restart_from is not None:  # kept again from there (D128): the page reloads when it answers
                self._restart(restart_from)
            return sent
        except ValueError as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError:
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()

    def _post_home(self, action: str) -> None:
        """★ on or off (to the end of the ★ list, or the top of the hidden one), or one list's new order; with
        `moved` and `on`, a chat dragged into that list (★ or hidden) first, in the same transaction (D147)."""
        from kept.store import chat_settings

        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
            db = archive.connect()
            db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
            try:
                if action == "star":
                    chat_settings.star(db, int(request["chat_id"]), bool(request.get("on")))
                else:
                    if request.get("moved") is not None:  # dragged from the other list: ★ on or off, then its place
                        chat_settings.change(db, int(request["moved"]), "favourite", bool(request.get("on")))
                    chat_settings.reorder(db, [int(c) for c in request.get("chats") or []])
                db.commit()
            finally:
                db.close()
            events.post(  # every open page's counts follow (D262)
                "kept/chat/changed", chat=request.get("chat_id", request.get("moved")), what=f"main page {action}"
            )
        except (ValueError, KeyError, TypeError) as e:
            return self.send_json(json.dumps({"error": f"not understood: {e}"}).encode("utf-8"), 400)
        except sqlite3.OperationalError:
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        log.info("viewer: main page %s", action)
        return self.send_json(b'{"ok": true}')

    def _restart(self, program: Path) -> None:
        """Start kept from `program` once this one has ended, and end this one (its jobs stop with it, D127)."""
        from kept.core import install

        log.info("viewer: restarting from %s (the setup guide)", program)
        install.restart(program)
        threading.Thread(target=self.server.shutdown, name="restart", daemon=True).start()

    def _post_job(self, action: str) -> None:
        """Start a job (the same command as the command line, D065), or ask a run to stop."""
        from kept.runs import jobs
        from kept.viewer import jobs_page

        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 16:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        db = archive.connect()
        try:
            if action == "start":  # now, or queued behind the run holding what it needs (D081)
                name, values = jobs_page.start_request(request)
                if name == "sync":  # Keep: a chat removed from kept comes back (Q217)
                    for chat in values.get("chats") or []:
                        jobs.keep_chat(db, int(chat))
                    db.commit()
                    for chat in values.get("chats") or []:
                        events.post("kept/chat/changed", chat=int(chat), what="kept")
                return self.send_json(json.dumps(jobs.submit(db, name, values)).encode("utf-8"))
            if action == "remove-chat":  # Remove from kept (Q217): hidden, its jobs stopped
                return self.send_json(json.dumps(jobs.remove_chat(db, int(request["chat"]))).encode("utf-8"))
            if action == "delete-chat":  # a removed chat's data deleted (Q319, D266): a job, the archive copied first
                from kept.store import erase

                chat = int(request["chat"])
                if not erase.plan(db, chat)["removed"]:
                    return self.send_json(b'{"error": "the chat is still in kept: remove it from kept first"}', 400)
                return self.send_json(json.dumps(jobs.submit(db, "delete-chat", {"chat": [chat]})).encode("utf-8"))
            if action == "cancel":
                if not jobs.cancel(db, int(request.get("queued") or 0)):
                    return self.send_json(b'{"error": "no longer queued: it started or was cancelled"}', 400)
                return self.send_json(b'{"ok": true}')
            message = jobs.stop(db, int(request.get("run") or 0))
            return self.send_json(json.dumps({"message": message}).encode("utf-8"))
        except (ValueError, TypeError, KeyError, OSError) as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        finally:
            db.close()

    def _post_download(self) -> None:
        """A card's Download: {chat, message, files: [unique id]}, those of its files not here that Telegram still has,
        queued first (the download job, Job.first); answers as a job's start does ({run} or {queued, why})."""
        from kept.runs import jobs

        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
            chat, message = int(request["chat"]), int(request["message"])
            asked = [str(u) for u in request["files"]][:100]
        except (ValueError, KeyError, TypeError) as e:
            return self.send_json(json.dumps({"error": f"not understood: {e}"}).encode("utf-8"), 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        try:
            marks = ",".join("?" * len(asked)) or "''"
            found = [
                r[0]
                for r in db.execute(
                    f"SELECT unique_id FROM message_files WHERE chat_id = ? AND message_id = ? AND unique_id IN ({marks}) "
                    "AND status IN ('pending', 'failed')",
                    (chat, message, *asked),
                )
            ]
            if not found:
                return self.send_json(
                    b'{"error": "nothing to download: kept has it already, or Telegram no longer"}', 400
                )
            answer = jobs.submit(db, "download", {"files": [f"{chat}:{message}:{u}" for u in found]})
        except (ValueError, sqlite3.OperationalError) as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        finally:
            db.close()
        log.info("viewer: download asked for %d files of message %s in chat %s", len(found), message, chat)
        return self.send_json(json.dumps(answer).encode("utf-8"))

    def _post_chat_setting(self) -> None:
        """One of a chat's own settings (D080): {chat_id, name, value}; answers with the chat's settings."""
        from kept.store import chat_settings

        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 12:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
            chat_id, name = int(request["chat_id"]), str(request["name"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(b'{"error": "not a chat setting change"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        try:
            if db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (chat_id,)).fetchone() is None:
                return self.send_json(b'{"error": "no such chat in the archive"}', 400)
            found = chat_settings.change(db, chat_id, name, request.get("value"))
            db.commit()
            events.post("kept/chat/changed", chat=chat_id, what=name)
        except chat_settings.Invalid as e:
            db.rollback()
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info("viewer: chat %s: %s -> %r", chat_id, name, found[name])
        self.send_json(json.dumps({"chat_id": chat_id, "values": found}).encode("utf-8"))

    def _post_retry(self) -> None:
        """Skipped downloads pending again (`files`: [[chat, message, unique id]], or `all`); answers how many and
        the Telegram chats a sync is to fetch them from (the page starts it, as Retry now)."""
        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 20 else {}
            files = None if request.get("all") is True else [(int(c), int(m), str(u)) for c, m, u in request["files"]]
        except (ValueError, KeyError, TypeError) as e:
            return self.send_json(json.dumps({"error": f"not understood: {e}"}).encode("utf-8"), 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        try:
            done, chats = captures.retry_skipped(db, files=files)
            db.commit()
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info("viewer: %d skipped downloads to try again", done)
        found = {"retried": done, "chats": [c for c in chats if synced(c)]}
        return self.send_json(json.dumps(found).encode("utf-8"))

    def _post_original_remove(self) -> None:
        """Forget a picture's original (D224): its record goes, its stored file to the Recycle Bin."""
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 12:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            picture = str(json.loads(self.rfile.read(length))["picture"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(b'{"error": "not a picture"}', 400)
        if not re.fullmatch(r"[0-9a-f]{64}", picture):
            return self.send_json(b'{"error": "not a picture"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")  # a sync may be writing: wait for its commit
        try:
            removed = originals.remove(db, picture)
            db.commit()
        except originals.Refused as e:
            db.rollback()
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info("original of %s removed on the card", picture)
        return self.send_json(json.dumps({"removed": removed}).encode("utf-8"))

    def _post_tag(self) -> None:
        """Add or remove one of the user's own tags on a message (D056); answers with the tag and its count in the chat."""
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 16:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
            chat_id, message_id = int(request["chat_id"]), int(request["message_id"])
            name, add = str(request["tag"]), bool(request.get("add", True))
        except (ValueError, KeyError, TypeError):
            return self.send_json(b'{"error": "not a tag change"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")  # a sync may be writing: wait for its commit
        try:
            tag = tags.set_custom(db, chat_id, message_id, name, add)
            db.commit()
            count = db.execute(
                "SELECT count(*) FROM message_tags WHERE chat_id = ? AND tag = ?", (chat_id, tag)
            ).fetchone()[0]
            box = ids.container_of(db, chat_id)  # the chat's page (D111)
        except ValueError as e:
            db.rollback()
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info(
            "viewer: tag %r %s message #%s of chat %s",
            tag,
            "added to" if add else "removed from",
            message_id >> 20,
            chat_id,
        )
        key = f"tag:{tag}"
        self.send_json(
            json.dumps(
                {
                    "key": key,
                    "name": tag,
                    "label": tags.label_of(key),
                    "count": count,
                    "href": _link(f"/chat/{box}", {"tags": key}),
                },
                ensure_ascii=False,
            ).encode("utf-8")
        )

    def _post_setting(self) -> None:
        """A change made in the settings page: validated, kept in the archive (settings.toml is never written)."""
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 20:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
            name = str(request["name"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(b'{"error": "not a setting change"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")  # a sync may be writing: wait for its commit
        try:
            result = settings_page.change(db, name, request.get("value"), reset=bool(request.get("reset")))
            from kept.store import places

            places.refresh(db)  # the forwards' rules (D165): every message placed again when they changed
            db.commit()
        except settings_page.Invalid as e:
            db.rollback()
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info("viewer: setting %s %s", name, "reset" if request.get("reset") else f"-> {result['value']!r}")
        result["applies"] = settings_page.SETTINGS[name]["applies"]
        self.send_json(json.dumps(result, ensure_ascii=False).encode("utf-8"))

    def _get(self) -> None:
        if not self.host_ok():
            return self.send_page(
                page(
                    "Forbidden",
                    f"<p class=muted>Open the viewer at its own address: {esc(settings_file.load().viewer.url())}</p>",
                ),
                403,
            )
        url = urlsplit(self.path)
        if url.path.startswith("/static/"):  # the frontend's files: no archive needed
            return self.send_static(url.path)
        if url.path in ("/favicon.png", "/favicon.ico"):  # kept's icon, with what it shows (D172)
            return self.send_icon(url)
        params = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path == "/api/events":  # the pages' event stream (D262): held open, no archive needed
            return self.send_events(params)
        if url.path == "/api/styles.css":  # the user's own look (Q317), after kept's on every page
            return self.send_text(user_styles(), "text/css; charset=utf-8")
        a = Archive(self.archive_path)
        token = render.MEDIA_CAPTION.set(a.media_caption)
        _BOXES.set(a.box)  # this request's thread: chat_path() names containers
        stamps = _request_stamps.set({})  # this request's chat stamps, each looked at once
        try:
            if url.path == "/":
                return self.send_page(home(a))
            for key in ("from", "to"):  # a malformed date is simply ignored
                if not dates.valid(params.get(key)):
                    params.pop(key)
            if url.path == "/errors":
                return self.send_page(errors_page(a))
            if url.path == "/import":
                return self.send_page(import_page(a))
            if found := module_pages().get(url.path):  # a module's own page (D116)
                return self.send_page(module_page(found[0].name, found[1]))
            if url.path == "/api/errors":  # the Errors page's data (D095); kept errors list prints the same
                found = with_containers(a, errors_data(a, params.get("show") == "all"))
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if url.path == "/status":
                return self.send_page(status_page(a))
            if url.path == "/chats":
                return self.send_page(all_chats(a))
            if url.path == "/status.json":
                return self.send_json(json.dumps(status_json(a), ensure_ascii=False).encode("utf-8"))
            if (
                url.path == "/api/statistics"
            ):  # the Statistics page's sections (Q303, D261); the per-chat table is status.json
                from kept.store import statistics

                found = statistics.page(a.db, status_data(a)["chats"])
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if url.path == "/downloads.json":  # live card tints while a sync runs
                chat_id = int(params["chat"]) if params.get("chat", "").lstrip("-").isdigit() else 0
                wanted = [int(x) for x in params.get("ids", "").split(",") if x.isdigit()][:1000]
                return self.send_json(json.dumps(a.downloads(chat_id, wanted)).encode("utf-8"))
            if url.path == "/search":
                return self.send_page(search(a, params))
            if url.path == "/api/chats/all":  # every chat kept knows, as the All chats page draws them
                return self.send_json(json.dumps(all_chats_data(a), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/home":  # the home page's chats (D095); kept chats list prints the same numbers
                return self.send_json(json.dumps(with_containers(a, home_data(a)), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/search":  # the Search page's data (D095): the same search as kept messages search
                return self.send_json(json.dumps(search_data(a, params), ensure_ascii=False).encode("utf-8"))
            if url.path == "/all":
                return self.send_page(timeline(a, params))
            if url.path == "/settings":
                return self.send_page(page("Settings", settings_page.page_html()))
            if url.path == "/api/settings":  # every setting: its declaration, default and state (the page draws it)
                return self.send_json(json.dumps(settings_page.catalog_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/secrets":
                from kept.viewer import vault_page

                return self.send_page(page("Accounts and secrets", vault_page.page_html(), components=True))
            if url.path == "/api/data":  # the data folder: its parts' sizes and the models (D074)
                from kept.steps import models
                from kept.store import datafolder, media

                try:
                    db = archive.connect_readonly()
                    try:
                        stored = [{"storage": s, "items": n, "bytes": b} for s, n, b in media.stats(db)]
                        parts = datafolder.summary(db)  # media/'s size from its record, not a walk (87-SLOW-PLACES)
                    finally:
                        db.close()
                except (sqlite3.Error, OSError, archive.ArchiveError):
                    stored, parts = [], datafolder.summary()
                found = {**parts, "models": models.listing(), "media": stored}
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/vault/status":  # names, kinds and ways in; never a value
                from kept.viewer import vault_page

                return self.send_json(json.dumps(vault_page.status_json(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/glance":  # the header's look every 10 s: the padlock, the level, the tab's icon
                return self.send_json(json.dumps(glance_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/vault/open":  # the header's padlock (D142): whether it is locked, nothing more
                from kept.viewer import vault_page

                return self.send_json(json.dumps(vault_page.open_json()).encode("utf-8"))
            if url.path == "/jobs":
                from kept.viewer import jobs_page

                return self.send_page(page("Jobs", jobs_page.page_html(a.db), components=True))
            if url.path == "/api/jobs":  # the jobs, their parameters, the chats to pick from
                from kept.viewer import jobs_page

                return self.send_json(json.dumps(jobs_page.catalog_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/jobs/state":  # the runs and the schedules, polled while a run is under way
                from kept.viewer import jobs_page

                return self.send_json(json.dumps(jobs_page.state_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/setup":
                from kept.viewer import setup_page

                return self.send_page(page("Set up kept", setup_page.page_html(), components=True))
            if url.path == "/api/setup":
                from kept import guide

                return self.send_json(json.dumps(guide.state_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/serve/stop":  # what Stop kept ends (D160)
                return self.send_json(json.dumps(stopping_with_serve(a), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/startup":  # whether kept starts when the user signs in to Windows (D209)
                from kept.core import install

                return self.send_json(json.dumps(install.startup_state(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/uninstall":  # what Remove kept would delete, what stays (D137)
                from kept.core import install

                return self.send_json(json.dumps(install.removal_state(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/doctor":
                from kept.viewer import doctor_page

                return self.send_page(page("Doctor", doctor_page.page_html(), components=True))
            if url.path == "/api/doctor":
                from kept.viewer import doctor_page

                return self.send_json(
                    json.dumps(with_containers(a, doctor_page.state_json(a.db)), ensure_ascii=False).encode("utf-8")
                )
            if m := re.fullmatch(r"/jobs/(\d+)/log\.json", url.path):  # the log page follows a running run
                from kept.viewer import jobs_page

                found = jobs_page.log_json(a.db, int(m.group(1)))
                return self.send_json(
                    json.dumps(found, ensure_ascii=False).encode("utf-8") if found else b'{"error": "no such run"}',
                    200 if found else 404,
                )
            if m := re.fullmatch(r"/jobs/(\d+)/log", url.path):
                from kept.viewer import jobs_page

                found = jobs_page.log_html(a.db, int(m.group(1)))
                return self.send_page(
                    page("Run log", found) if found else page("Not found", "<p class=muted>No such run.</p>"),
                    200 if found else 404,
                )
            if url.path == "/api/tag-names":
                return self.send_json(json.dumps({"names": tags.names(a.db)}, ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/modules/test":  # a module's check (D068); live: it may ask its site now
                from kept.steps import modules

                return self.send_json(
                    modules.as_json(params.get("point", ""), params.get("key", ""), params.get("live") == "1")
                )
            if url.path == "/api/chat-settings":  # each chat's own settings (D080); ?chat= for one
                from kept.store import chat_settings

                asked = params.get("chat", "")  # not "chat": that is the chat page's function
                found = chat_settings.catalog_json(a.db, int(asked) if asked.lstrip("-").isdigit() else None)
                return self.send_json(json.dumps(with_containers(a, found), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/chats/delete-plan":  # what deleting a removed chat's data would delete (D266)
                from kept.store import erase

                asked = params.get("chat", "")
                if not asked.lstrip("-").isdigit():
                    return self.send_json(b'{"error": "which chat?"}', 400)
                found = erase.plan(a.db, int(asked))
                return self.send_json(json.dumps({**found, "said": erase.said(found)}).encode("utf-8"))
            if url.path == "/api/settings/health":
                return self.send_json(json.dumps(settings_page.health(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/mirror-test":
                found = settings_page.mirror_test(params.get("url", ""))
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if handler := module_route("GET", url.path):  # a module's own (D101 step 5): Telegram's login state
                try:
                    found = handler(a.db, params)
                except registry.Refused as e:
                    return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if (m := re.fullmatch(r"/chat/(\d+)", url.path)) and (chat_id := ids.chat_of(a.db, int(m.group(1)))):
                return self.send_page(chat(a, chat_id, params))  # by its container id (D111)
            if (m := re.fullmatch(r"/api/list/chat/(\d+)", url.path)) and (
                chat_id := ids.chat_of(a.db, int(m.group(1)))
            ):  # a page of a chat's list (D099)
                return self.send_json(json.dumps(chat_list(a, chat_id, params), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/list/all":  # a page of the Timeline's list (D099)
                return self.send_json(json.dumps(timeline_list(a, params), ensure_ascii=False).encode("utf-8"))
            if m := re.fullmatch(r"/api/card/(-?\d+)/(\d+)", url.path):  # a placeholder opened in place
                found = one_card(a, int(m.group(1)), int(m.group(2)))
                return self.send_json(
                    json.dumps(found, ensure_ascii=False).encode("utf-8")
                    if found
                    else b'{"error": "not in the archive"}',
                    200 if found else 404,
                )
            if (m := re.fullmatch(r"/message/(\d+)", url.path)) and (found := ids.item_of(a.db, int(m.group(1)))):
                return self.send_page(message_history(a, *found))  # by its item id (D111)
            if m := re.fullmatch(r"/iv/(\d+)", url.path):
                tab = params.get("tab", "0")
                return self.send_page(instant_view(a, int(m.group(1)), int(tab) if tab.isdigit() else 0))
            if m := re.fullmatch(r"/media/([0-9a-f]{64})", url.path):
                return self.send_media(a, m.group(1))
            self.send_page(page("Not found", "<p class=muted>Not found.</p>"), 404)
        finally:
            render.MEDIA_CAPTION.reset(token)
            _request_stamps.reset(stamps)
            a.close()

    def send_icon(self, url: SplitResult) -> None:
        """/favicon.png?level=&running=&locked= (the page names its state: each a file of its own, cached a day);
        /favicon.ico, or no query: the icon as things are now, never cached."""
        from kept.viewer import icon

        asked = {k: v[-1] for k, v in parse_qs(url.query).items()}
        state = icon.parse(asked) if asked else icon_state()
        body = icon.ico(32, state) if url.path.endswith(".ico") else icon.png(32, state)
        self.log_request_done(getattr(self, "started", time.perf_counter()), 200, len(body))
        self.send_response(200)
        self.send_header("Content-Type", "image/x-icon" if url.path.endswith(".ico") else "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400" if asked else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, body: bytes, status: int = 200) -> None:
        self.send_text(body, "application/json; charset=utf-8", status)

    def send_text(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.log_request_done(getattr(self, "started", time.perf_counter()), status, len(body))
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_media(self, a: Archive, sha256: str) -> None:
        row = a.db.execute(
            "SELECT size, mime, extension, storage, data, place FROM media WHERE sha256 = ?", (sha256,)
        ).fetchone()
        if row is None:
            return self.send_page(page("Not found", "<p class=muted>Not in the archive.</p>"), 404)
        from kept.store import otherdisk

        if row["storage"] == "file" and row["place"] and not otherdisk.reachable(row["place"]):  # D256
            return self.send_page(
                page("On the other disk", f"<p class=muted>On {esc(row['place'])}, not reachable now.</p>"), 503
            )
        mime = row["mime"] or mimetypes.guess_type("x" + row["extension"])[0] or "application/octet-stream"
        size = row["size"]
        start, end = 0, size - 1
        ranged = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if ranged and size:
            if ranged.group(1):
                start = int(ranged.group(1))
                end = min(int(ranged.group(2)), size - 1) if ranged.group(2) else size - 1
            else:  # the last N bytes
                start = max(size - int(ranged.group(2) or 0), 0)
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.log_request_done(getattr(self, "started", time.perf_counter()), 206 if ranged else 200, end - start + 1)
        self.send_response(HTTPStatus.PARTIAL_CONTENT if ranged else HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")  # content-addressed
        if ranged:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if row["storage"] == "inline":
            self.wfile.write(row["data"][start : end + 1])
            return
        with media.file_path(sha256, row["extension"], row["place"]).open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(left, 1 << 20))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


def _answers(url: str) -> bool:
    """Whether a viewer already answers at this address (this PC only, never through a proxy)."""
    import urllib.request

    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url + "status.json", timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def _first_connect(
    tries: int = 10, pause: float = 2.0, sleep: Callable[[float], None] = time.sleep
) -> sqlite3.Connection:
    """The archive opened as serve starts: a run of the kept that stopped just before may still be ending (its steps
    finishing a batch); SQLite then said "disk I/O error" and kept did not start (2026-12-21). Tried again for a
    while, saying why; another error, or the last try's, is raised."""
    for attempt in range(1, tries + 1):
        try:
            return archive.connect()
        except sqlite3.OperationalError as e:
            if attempt == tries or not any(word in str(e) for word in ("disk I/O", "locked", "busy")):
                raise
            log.warning("serve: the archive is still in use (%s): a moment, then again (%d of %d)", e, attempt, tries)
            sleep(pause)
    raise AssertionError("unreachable")


def serve(
    port: int | None = None, open_browser: bool = True, with_scheduler: bool = False, with_tray: bool = False
) -> None:
    """The viewer; with the scheduler (`kept serve`, D069), scheduled jobs start by themselves while it runs; with
    the tray (D073), an icon in Windows' notification area opens it, locks the secrets and stops it."""
    db = _first_connect()  # create and migrate before serving read-only
    # what rebuildable/derived.sqlite holds is made again here when it is missing (deleted, or a new derivation)
    indexed = archive.rebuild_search(db) if archive.search_missing(db) else 0
    if indexed:
        print(f"Search index made again: {indexed} messages.")
    probed = media.probe_missing(db)  # the headers of stored files (format, size, length)
    printed = picture.fill_missing(db)  # fingerprints from the tiny previews of photos and videos
    db.commit()
    derived = facts.fill_missing(db)  # facts for tags and duplicates
    if derived:
        print(f"Indexed {derived} messages for tags and duplicates.")
    if printed:
        print(f"Fingerprinted {printed} pictures from their previews.")
    archive.optimize(db)  # SQLite's statistics, where missing or stale (D167)
    db.close()
    if left := config.clean_temp():  # what stopped runs left in rebuildable/temp (Q275)
        print(f"Removed {left} work folders stopped runs had left.")
    if probed:
        print(f"Read the headers of {probed} media files.")
    address = settings_file.load().viewer  # [viewer] host, port, name (Q83); --port over it
    port = address.port if port is None else port
    handler = type(
        "ArchiveHandler",
        (Handler,),
        {"archive_path": archive.path(), "host_names": (address.host, address.name, "127.0.0.1", "localhost")},
    )
    try:
        server = ThreadingHTTPServer((address.host, port), handler)
    except OSError:  # the port is taken: kept started twice (a second double-click) opens the running one
        url = f"http://{address.name}:{port}/"
        if open_browser and _answers(url):
            print(f"kept is already running: opening {url}")
            webbrowser.open(url)
            return
        raise
    url = f"http://{address.name}:{server.server_address[1]}/"  # a name, as passkeys need (D070)
    print(f"Viewer: {url}  (this PC only; Ctrl+C to stop)")
    from kept.core import runfiles

    runfiles.write_private(config.serve_info(), {"pid": os.getpid(), "url": url, "token": WRITE_TOKEN})  # `kept stop`
    from kept.keys import agent, vault

    keeper, held = agent.start()
    if held is None:
        print("Key agent: did not start; the viewer keeps the secret store itself (commands unlock on their own)")
    else:
        # unlocked once here, the store serves jobs and terminal commands too (D072)
        vault.VAULT = held
        print("Key agent: on (unlock the secret store once; jobs and commands use it while serve runs)")
    from kept.store import reader

    # its pages read through connections kept open (D166)
    reader.POOLED = True
    for keep_loaded in registry.services("search-keep-loaded"):  # its searches through a model kept loaded (D177)
        keep_loaded()
    warmer = Warmer()
    warmer.start()
    from kept.viewer import live

    listening = live.start()  # what jobs and commands tell, to the handlers and the pages (D262)
    ticker = None
    if with_scheduler:
        from kept.runs import scheduler

        ticker = scheduler.Scheduler()
        ticker.start()
        print("Scheduler: on (the Jobs page lists the schedules)")
    icon = None
    if with_tray:
        from kept.store import datafolder
        from kept.viewer import tray

        def stop_serve() -> None:
            print("Stopping (from the tray icon)...")
            threading.Thread(target=server.shutdown, name="tray-stop", daemon=True).start()

        def background_on() -> str:
            from kept.core import power

            return power.level()

        def switch_background(level: str) -> None:
            from kept.core import power
            from kept.runs import mend
            from kept.store import archive

            db = archive.connect()
            try:
                mend.switch(db, level)
            finally:
                db.close()
            print(f"Background work: {power.LEVELS[level]} (from the tray icon)")

        def unlock() -> None:  # Windows Hello's dialog, off the tray's thread; no Hello unlock: the Secrets page
            def run() -> None:
                try:
                    vault.VAULT.unlock(kind="hello")
                    print("Secret store: unlocked (from the tray icon)")
                except vault.VaultError:
                    webbrowser.open(url + "secrets")
                except Exception as e:  # cancelled, and the like: a short reason, no secret in it
                    log.info("tray: Windows Hello did not unlock the store: %s", type(e).__name__)

            threading.Thread(target=run, name="tray-unlock", daemon=True).start()

        icon = tray.start(
            url,
            on_open=lambda: webbrowser.open(url),
            on_lock=lambda: (log.info("tray: secret store lock"), vault.VAULT.lock()),
            on_stop=stop_serve,
            is_open=lambda: vault.VAULT.is_open(),
            on_unlock=unlock,
            background=background_on if with_scheduler else None,
            on_background=switch_background if with_scheduler else None,
            on_app_folder=lambda: datafolder.open_folder(config.ROOT),
            on_data_folder=lambda: datafolder.open_folder(config.DATA_DIR),
            on_log=datafolder.open_log,
            state=icon_state,
        )
        if icon is not None:
            print(
                "Tray: the icon opens the viewer; right-click it for the app and data folders, to lock or "
                "unlock the secrets or stop. It shows the level (teal: Full power, half: Low, grey: Off), a "
                "green dot while a job runs, a padlock while the secrets are locked"
            )
    if open_browser:
        from kept import guide

        webbrowser.open(url + ("setup" if guide.needed() else ""))  # the first start: the setup guide (D085)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if icon is not None:
            icon.stop()
        if ticker is not None:
            ticker.stop()
        warmer.stop()
        live.stop(listening)
        server.server_close()
        reader.close_all()
        runfiles.remove_own(config.serve_info())
        _stop_own_jobs()  # before the agent goes: a stopping job may still ask it for a key
        agent.stop(keeper)
