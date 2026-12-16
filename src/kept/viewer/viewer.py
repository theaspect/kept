"""Local web viewer (PLAN phase 5): search first, chat timelines, message versions, media. Standard library only.

Listens on 127.0.0.1 only and loads nothing from the internet: images and videos come from the archive. Read-only:
each request opens its own read-only connection, so a sync can write at the same time (WAL).
"""

import hmac
import json
import logging
import mimetypes
import re
import secrets
import threading
import time
import sqlite3
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from kept.store import archive, blocks, coverage, duplicates, facts, media, picture, probe, tags, versions
from kept.sources.telegram import files, links, origins, people
from kept.steps import ocr, speech
from kept.viewer import settings_page, render, smart
from kept.core import config, dates, units, settings as settings_file
from kept.core.log import TRACE
from kept.viewer.render import esc

log = logging.getLogger("kept.viewer")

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
    """Everything a chat's derived results depend on, in a few small queries, as (firm, sync noise). Firm: new or
    edited messages, deletions, fingerprints, block changes (the user's own), settings. Sync noise: downloads
    finishing and link captures, which change every second or so while a sync runs."""
    found = db.execute(
        "SELECT (SELECT max(rowid) FROM message_versions WHERE chat_id = ?1), "
        "(SELECT count(*) FROM message_events WHERE chat_id = ?1), "
        "(SELECT count(*) FROM picture_fingerprints WHERE chat_id = ?1 AND fingerprint IS NOT NULL), "
        "(SELECT max(id) FROM overlay_block_log WHERE chat_id = ?1), "
        "(SELECT max(id) FROM overlay_message_tags WHERE chat_id = ?1), "
        "(SELECT count(*) || ':' || total(status = 'stored') || ':' || total(status = 'failed') FROM message_files "
        "WHERE chat_id = ?1), (SELECT max(id) FROM link_captures WHERE chat_id = ?1)", (chat_id,)).fetchone()
    try:
        settings_changed = settings_file.SETTINGS_FILE.stat().st_mtime_ns
    except OSError:
        settings_changed = None
    try:  # a change in the settings page counts like a change of the file
        page_changed = db.execute("SELECT max(id) FROM overlay_settings").fetchone()[0]
    except sqlite3.Error:
        page_changed = None
    return (*found[:5], settings_changed, page_changed), tuple(found[5:])


NOISE_HOLD_SECONDS = 30.0  # a sync's downloads and captures recalculate a chat's derived results at most this often
SLOW_MS = 100              # anything slower is logged with its time
# The code that computes derived results: a new version recalculates what a persisted cache holds
CODE_STAMP = max(p.stat().st_mtime_ns for p in Path(__file__).resolve().parents[1].rglob("*.py"))  # all of kept


def _cache_db() -> sqlite3.Connection:
    """rebuildable/viewer-cache.sqlite: derived results only (rebuilt if deleted)."""
    db = sqlite3.connect(config.rebuild_dir() / "viewer-cache.sqlite", timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS memo (name TEXT NOT NULL, chat_id INTEGER NOT NULL, code INTEGER NOT NULL, "
               "firm TEXT NOT NULL, noise TEXT NOT NULL, value TEXT NOT NULL, computed_at REAL NOT NULL, "
               "PRIMARY KEY (name, chat_id))")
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
            row = db.execute("SELECT firm, noise, computed_at, value FROM memo WHERE name = ? AND chat_id = ? AND "
                             "code = ?", (name, chat_id, CODE_STAMP)).fetchone()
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
                db.execute("INSERT OR REPLACE INTO memo (name, chat_id, code, firm, noise, value, computed_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", (name, chat_id, CODE_STAMP, json.dumps(firm),
                                                            json.dumps(noise), json.dumps(_encode(value)), at))
        finally:
            db.close()
    except sqlite3.Error as e:  # a cache: the page is served all the same
        log.debug("viewer: cache file not written: %s", e)


def remembered(db: sqlite3.Connection, chat_id: int, name: str, compute):
    """compute() once per state of the chat, kept across restarts (output/viewer-cache.sqlite). A firm change
    recalculates at once; sync noise only when the result is older than NOISE_HOLD_SECONDS (a running sync would
    otherwise make every page and scroll recalculate)."""
    where = str(archive.path())  # tests (and --test) use other archives with the same chat ids
    key = (name, where, chat_id)
    firm, noise = chat_stamp(db, chat_id)
    held = _memo.get(key) or _persisted(name, chat_id)
    if held is not None and held[0] == firm and (held[1] == noise or time.time() - held[2] < NOISE_HOLD_SECONDS):
        _memo[key] = held
        return held[3]
    started = time.perf_counter()
    value = compute()
    took = (time.perf_counter() - started) * 1000
    if took >= SLOW_MS:
        why = ("first time" if held is None else "messages, blocks or settings changed" if held[0] != firm
               else "downloads or link captures changed")
        log.info("viewer: %s of chat %s recalculated in %.0f ms (%s)", name, chat_id, took, why)
    _memo[key] = (firm, noise, time.time(), value)
    _persist(name, chat_id, _memo[key])
    return value


class Archive:
    """Read-only queries for one request."""

    def __init__(self, path: Path):
        self.db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row
        archive._attach(self.db, readonly=True)  # media.sqlite and derived.sqlite beside it (D066)
        tags.install(self.db)
        self._titles: dict[int, str] | None = None

    def close(self) -> None:
        self.db.close()

    def chat_title(self, chat_id: int | None) -> str | None:
        if self._titles is None:
            self._titles = {r["chat_id"]: r["title"] for r in self.db.execute("SELECT chat_id, title FROM chats")}
        return self._titles.get(chat_id) if chat_id is not None else None

    def avatar(self, chat_id: int, size: int = 40) -> str:
        """The chat's photo in a circle, or Telegram-style initials on the chat's accent colour."""
        row = self.db.execute("SELECT c.title, c.kind, json_extract(c.raw, '$.accent_color_id') AS accent, "
                              "p.sha256 FROM chats c LEFT JOIN chat_photos p USING (chat_id) WHERE c.chat_id = ?",
                              (chat_id,)).fetchone()
        title, kind, accent, sha = (row["title"], row["kind"], row["accent"], row["sha256"]) if row else \
            (str(chat_id), "", None, None)
        style = f"width:{size}px;height:{size}px;font-size:{size * 0.42:.0f}px"
        if sha:
            return f'<img class="avatar" src="/media/{sha}" alt="" style="{style}">'
        if kind == "saved":
            return f'<span class="avatar" style="{style};background:#65aadd">🔖</span>'
        colour = AVATAR_COLOURS[(accent if isinstance(accent, int) else abs(chat_id)) % len(AVATAR_COLOURS)]
        initials = "".join(w[0] for w in title.split()[:2] if w).upper() or "?"
        return f'<span class="avatar" style="{style};background:{colour}">{esc(initials)}</span>'

    @staticmethod
    def timeline_avatar(size: int = 40) -> str:
        """The Timeline's picture: Σ, the sum of every chat, on the accent colour."""
        return (f'<span class="avatar timeline-avatar" style="width:{size}px;height:{size}px;'
                f'font-size:{size * 0.55:.0f}px">Σ</span>')

    def user_name(self, user_id: int | None) -> str | None:
        row = self.db.execute("SELECT first_name, last_name, username FROM users WHERE user_id = ?",
                              (user_id,)).fetchone()
        return people.display_name(row["first_name"], row["last_name"], row["username"]) if row else None

    def user_avatar(self, user_id: int, size: int = 20) -> str:
        row = self.db.execute("SELECT u.first_name, u.last_name, json_extract(u.raw, '$.accent_color_id') AS accent, "
                              "p.sha256 FROM users u LEFT JOIN user_photos p USING (user_id) WHERE u.user_id = ?",
                              (user_id,)).fetchone()
        style = f"width:{size}px;height:{size}px;font-size:{size * 0.45:.0f}px"
        if row and row["sha256"]:
            return f'<img class="avatar" src="/media/{row["sha256"]}" alt="" style="{style}">'
        name = f'{row["first_name"]} {row["last_name"]}' if row else "?"
        accent = row["accent"] if row and isinstance(row["accent"], int) else abs(user_id or 0)
        initials = "".join(w[0] for w in name.split()[:2] if w).upper() or "?"
        return (f'<span class="avatar" style="{style};background:{AVATAR_COLOURS[accent % len(AVATAR_COLOURS)]}">'
                f'{esc(initials)}</span>')

    def original(self, message: dict[str, Any]) -> tuple[str, str, str]:
        """(archive link, Telegram link, note) for the original of a forwarded message. The archive link when the
        original is archived; Telegram's link when it still existed at the last check (unchecked: computed from the
        ids for channels); a deleted mark when the last check found it gone."""
        found = origins.origin_of(message)
        if not found:
            return "", "", ""
        chat_id, message_id = found
        archived = self.db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?",
                                   (chat_id, message_id)).fetchone()
        local = f"/chat/{chat_id}?before={message_id + 1}#m{message_id}" if archived else ""
        check = self.db.execute("SELECT status, link, checked_at, state FROM forward_origins WHERE origin_chat_id = ? AND "
                                "origin_message_id = ? ORDER BY id DESC LIMIT 1", (chat_id, message_id)).fetchone()
        if check and check["status"] == "deleted":
            source = self.chat_title(chat_id) or "the source chat"
            return local, "", (f' <span class="gone-icon" title="the Telegram post this was forwarded from no longer '
                               f'exists in {esc(source)} (checked on {esc(check["checked_at"][:10])}); this archived '
                               f'copy is kept">🗑 deleted in {esc(source)}</span>')
        if check and check["status"] == "inaccessible":
            return local, "", ""
        telegram = (check["link"] if check else "") or render.channel_post_link(chat_id, message_id) or ""
        numbers = render.stats_parts(render.raw_json(check["state"])) if check else []
        note = (f' <span class="orig-stats" title="the original, as of {esc(check["checked_at"][:10])}">original: '
                f'{esc(" · ".join(numbers))}</span>') if numbers else ""
        return local, telegram, note

    def origin_avatar(self, kind: str, owner_id: int) -> str:
        return self.user_avatar(owner_id) if kind == "user" else self.avatar(owner_id, 20)

    def kind_icon(self, chat_id: int) -> str:
        row = self.db.execute("SELECT kind FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
        icon = {"channel": "📢", "supergroup": "👥", "group": "👥", "secret": "🔒"}.get(row["kind"] if row else "")
        return f'<span class="kind" title="{esc(row["kind"])}">{icon}</span> ' if icon else ""

    def media_urls(self, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(f"SELECT message_id, unique_id, sha256 FROM message_files WHERE chat_id = ? AND "
                               f"message_id IN ({marks}) AND status = 'stored'", (chat_id, *message_ids))
        return {(r["message_id"], r["unique_id"]): f"/media/{r['sha256']}" for r in rows}

    def failures(self, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
        """(message id, unique id) -> render.FAILED or render.GONE and the error, for files that failed or are
        gone."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(f"SELECT message_id, unique_id, status, error FROM message_files WHERE chat_id = ? AND "
                               f"message_id IN ({marks}) AND status IN ('failed', 'gone')", (chat_id, *message_ids))
        return {(r[0], r[1]): (render.GONE if r[2] == "gone" else render.FAILED)
                + (r[3] or "unknown error").removeprefix("TDLib error ") for r in rows}

    def downloads(self, chat_id: int, message_ids: list[int]) -> dict[int, str]:
        """message id -> 'failed' or 'pending' for messages with such a file; a failure outweighs a pending one."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(f"SELECT message_id, max(status = 'failed') FROM message_files WHERE chat_id = ? AND "
                               f"message_id IN ({marks}) AND status IN ('pending', 'failed') GROUP BY message_id",
                               (chat_id, *message_ids))
        return {r[0]: "failed" if r[1] else "pending" for r in rows}

    def captures(self, chat_id: int, message_ids: list[int]) -> dict[int, list[sqlite3.Row]]:
        """The newest capture attempt per (kind, url) for each message."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT * FROM link_captures WHERE id IN (SELECT max(id) FROM link_captures WHERE chat_id = ? AND "
            f"message_id IN ({marks}) GROUP BY message_id, kind, url) ORDER BY id", (chat_id, *message_ids))
        found: dict[int, list[sqlite3.Row]] = {}
        for row in rows:
            found.setdefault(row["message_id"], []).append(row)
        return found

    def states(self, chat_id: int, message_ids: list[int]) -> dict[int, tuple[dict[str, Any], str]]:
        """message id -> (latest state: views, forwards, replies, reactions, pinned; when it was captured)."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT message_id, state, captured_at FROM message_states WHERE id IN (SELECT max(id) FROM message_states "
            f"WHERE chat_id = ? AND message_id IN ({marks}) GROUP BY message_id)", (chat_id, *message_ids))
        return {r[0]: (render.raw_json(r[1]), r[2]) for r in rows}

    def histories(self, chat_id: int, message_ids: list[int]) -> dict[int, list[sqlite3.Row]]:
        """Every version of those messages that have more than one, oldest first."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        rows = self.db.execute(
            f"SELECT * FROM message_versions WHERE chat_id = ? AND message_id IN ({marks}) AND message_id IN "
            f"(SELECT message_id FROM message_versions WHERE chat_id = ? GROUP BY message_id HAVING count(*) > 1) "
            f"ORDER BY message_id, version_no", (chat_id, *message_ids, chat_id))
        found: dict[int, list[sqlite3.Row]] = {}
        for row in rows:
            found.setdefault(row["message_id"], []).append(row)
        return found

    def preview_score(self, preview: dict[str, Any] | None, media_url) -> tuple[int, int]:
        """(has a playable video, largest pixel count) over the stored media of a link preview."""
        best = (0, 0)
        for ref in files.files_in(preview or {}):
            url = media_url(ref.unique_id)
            if not url:
                continue
            row = self.db.execute("SELECT format, codec, width, height FROM media_info WHERE sha256 = ?",
                                  (url.rsplit("/", 1)[-1],)).fetchone()
            if row is None:
                continue
            is_video = int(row["format"] in ("MP4", "MOV", "WebM") or bool(row["codec"]))
            best = max(best, (is_video, (row["width"] or 0) * (row["height"] or 0)))
        return best

    def media_caption(self, url: str) -> str:
        """'H.264 · 720×1280 · 2:10 · 11.8 MB' for a /media/<sha256> URL."""
        sha = url.rsplit("/", 1)[-1]
        row = self.db.execute("SELECT m.size, i.format, i.codec, i.width, i.height, i.seconds FROM media m "
                              "LEFT JOIN media_info i USING (sha256) WHERE m.sha256 = ?", (sha,)).fetchone()
        if row is None:
            return ""
        info = probe.Info(row["format"] or "", row["codec"] or "", row["width"] or 0, row["height"] or 0,
                          row["seconds"] or 0.0) if row["format"] is not None else None
        return probe.caption(info, row["size"])

    def deleted(self, chat_id: int, message_ids: list[int]) -> dict[int, tuple[str, str]]:
        """message id -> (event, when), for deleted messages among these. Our own cleanup wins over a deletion seen
        from Telegram: it explains it."""
        if not message_ids:
            return {}
        marks = ",".join("?" * len(message_ids))
        found: dict[int, tuple[str, str]] = {}
        for message_id, event, at in self.db.execute(
                f"SELECT message_id, event, min(at) FROM message_events WHERE chat_id = ? AND message_id IN ({marks}) "
                f"AND event IN ('deleted', 'deleted_by_cleanup') GROUP BY message_id, event", (chat_id, *message_ids)):
            if message_id not in found or event == "deleted_by_cleanup":
                found[message_id] = (event, at)
        return found


CSS = """
/* WCAG 2.2 AA: every text colour reaches 4.5:1 on each background it sits on (cards, tinted cards and
   header bands, the page); lines and ticks are graphics and need 3:1 (2026-12-14). */
:root { --bg:#eef1f5; --card:#fff; --text:#1c1f23; --muted:#59606a; --accent:#255cbc; --line:#dde2e8;
        --danger:#a33e3b; --warn:#80590c; --ok:#246c44; --on-accent:#fff; --band-tint:#6b7480;
        --mark:#ffe58a; --bubble:#ffffff; --head-text:#1c1f23; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#0f1318; --card:#182029; --text:#e6e9ee; --muted:#afb6c0; --accent:#8cb6ff; --line:#2a3440;
          --danger:#eba4a2; --warn:#d0b172; --ok:#8ec0a4; --on-accent:#0f1318; --band-tint:#8b95a3;
          --mark:#6b5a12; --bubble:#1d2732; --head-text:#eef1f5; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:15px/1.45 "Segoe UI", system-ui, sans-serif; }
header { position:sticky; top:0; z-index:5; background:var(--card); border-bottom:1px solid var(--line);
         padding:10px 16px; display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
header a.home { font-weight:600; color:var(--text); text-decoration:none; }
header form { flex:1; min-width:200px; display:flex; gap:8px; }
header input { flex:1; padding:8px 12px; border:1px solid var(--line); border-radius:8px; background:var(--bg);
               color:var(--text); font:inherit; }
header button { padding:8px 14px; border:0; border-radius:8px; background:var(--accent); color:var(--on-accent); font:inherit; }
main { max-width:760px; margin:0 auto; padding:16px; }
h1 { font-size:20px; margin:4px 0 14px; } h2 { font-size:16px; margin:20px 0 8px; color:var(--muted); }
a { color:var(--accent); }
.chats a { display:flex; align-items:center; gap:12px; padding:10px 14px; margin-bottom:6px;
           background:var(--card); border-radius:10px; text-decoration:none; color:var(--text);
           box-shadow:0 0 0 1px transparent; transition:background .12s, box-shadow .12s; }
/* the row under the pointer (or keyboard focus) lights up: the whole card is the link */
.chats a:hover, .chats a:focus-visible { background:color-mix(in srgb, var(--card), var(--accent) 8%);
                                         box-shadow:0 0 0 1px var(--accent); outline:none; }
.chats .chat-info { flex:1; min-width:0; display:flex; flex-direction:column; gap:2px; }
.chats .meta { display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.chats .meta .span { white-space:nowrap; }
.chats .chat-name { font-weight:500; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.kind { font-size:.9em; }
.avatar { display:inline-flex; align-items:center; justify-content:center; flex:none; border-radius:50%;
          color:#fff; font-weight:600; object-fit:cover; vertical-align:middle; }
h1.chat-title { display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; min-width:0; }
/* the chat's controls: small buttons at the right of the title, or under it, right-aligned, when both do not fit; a
   title longer than the line is cut short */
h1.chat-title .title-text { flex:1 1 10em; min-width:0; overflow:hidden; text-overflow:ellipsis;
                            white-space:nowrap; }
.head-actions { margin-left:auto; display:flex; flex-wrap:wrap; justify-content:flex-end; align-items:center; gap:6px;
                font-size:13px; font-weight:400; letter-spacing:0; }
.chats .meta, .muted { color:var(--muted); font-size:13px; }
.msg { background:var(--bubble); border-radius:12px; padding:10px 12px; margin:10px 0;
       box-shadow:0 1px 1px rgba(0,0,0,.06); overflow-wrap:anywhere; }
.msg { position:relative; }
.handle { position:absolute; top:10px; right:-9px; width:4px; height:24px; border-radius:3px; background:var(--line);
          cursor:grab; opacity:.8; transition:width .12s, right .12s, opacity .12s, background .12s; }
.msg:hover > .handle, .handle:hover { width:14px; right:-19px; opacity:1; background:var(--muted); }
.handle:active, .block-handle:active { cursor:grabbing; }
.block { position:relative; background:var(--bubble); border-radius:12px; margin:24px 0 10px; counter-reset:part;
         box-shadow:0 1px 1px rgba(0,0,0,.06); }
/* A group must read as one at a glance: a 2px frame at 3:1 or more against the page (WCAG non-text contrast), solid
   for your blocks, dashed for automatic ones (2026-12-14: the 1px faint dash was hard to see). */
.block { outline:2px solid var(--accent); outline-offset:3px; }
.block.auto { outline:2px dashed var(--muted); }
.block.dup { outline:2px dashed var(--accent); }
.block > .msg, .block > .album { margin:0; border-radius:0; box-shadow:none; }
.block > :nth-child(2) { border-radius:12px 12px 0 0; } .block > :last-child { border-radius:0 0 12px 12px; }
.block > :nth-child(2):last-child { border-radius:12px; }
.block > .msg + .msg, .block > .msg + .album, .block > .album + .msg, .block > .album + .album {
  border-top:1px solid var(--line); }
.block .msg { counter-increment:part; }
.block .handle, .block .msg:hover > .handle, .block .handle:hover {
  right:-27px; width:22px; height:26px; opacity:1; border-radius:0 7px 7px 0; background:var(--card);
  border:1px solid var(--muted); border-left:0; font-size:11px; color:var(--text); display:flex; align-items:center;
  justify-content:center; }
.block .handle:hover { background:var(--line); color:var(--text); }
.block .handle::after { content:counter(part); }
.part-cut { display:none; }
.block .part-cut { display:block; position:absolute; top:40px; right:-27px; width:22px; height:22px; padding:0;
                   border:0; border-radius:0 7px 7px 0; background:var(--card); color:var(--muted); font-size:12px;
                   cursor:pointer; opacity:0; transition:opacity .12s; box-shadow:0 0 0 1px var(--line); }
.block .msg:hover > .part-cut, .block .part-cut:focus-visible { opacity:1; }
.block .part-cut:hover { color:var(--danger); background:var(--line); }
.search-help { font-size:13px; margin:0 0 12px; } .search-help summary { cursor:pointer; color:var(--muted); }
.search-help table { border-collapse:collapse; margin:6px 0; } .search-help td { padding:3px 10px 3px 0;
  vertical-align:top; } .search-help code { background:var(--card); border-radius:4px; padding:0 4px; }
a.hashtag { color:var(--accent); text-decoration:none; } a.hashtag:hover { text-decoration:underline; }
.gap { margin:14px 0; padding:8px 12px; border:1px dashed #d9a520; border-radius:10px; font-size:13px;
       color:var(--text); background:color-mix(in srgb, var(--bg) 90%, #f0a020); }
.gap code { font-size:12px; background:var(--card); border-radius:4px; padding:0 4px; user-select:all; }
.coverage { font-size:12px; } .coverage.ok { color:var(--ok); } .coverage.warn { color:var(--warn); }
.syncing, .errors-link { white-space:nowrap; }  /* '● syncing now' and '↻ 2 to retry' never break */
kept-progress.sync-progress { display:block; width:100%; }
kept-progress[hidden] { display:none; }
.status-bar .sync-progress { flex-basis:100%; }
/* An album inside a block: its pictures span the block's width like any part, so every tab sits on the block's
   edge (album items are inset 12px elsewhere, which left their tabs floating inside, 2026-12-14). */
.block > .album { padding:0; background:none; }
.block .album .msg { padding:8px 12px; }
.block .album .msg-top { margin:-8px -12px 6px; padding:5px 12px; border-radius:0; }
.block > .album:nth-child(2) .msg:first-child .msg-top { border-radius:12px 12px 0 0; }
.block.dup .handle { border-style:dashed; border-left:0; }
.msg-tools { display:inline-flex; gap:4px; align-items:center; }
a.copy-of, a.similar-to { color:var(--warn); text-decoration:none; }
a.reply-to, span.reply-to { color:var(--accent); text-decoration:none; } a.reply-to:hover { text-decoration:underline; }
.reply-quote { font-size:13px; color:var(--muted); margin:2px 0 6px; }
.block.reply { outline:2px dashed var(--accent); } .block.reply .handle { border-style:dashed; border-left:0; }
a.copy-of:hover, a.similar-to:hover { text-decoration:underline; }
.msg-tools button { border:0; background:none; padding:0 3px; font:inherit; font-size:12px; color:var(--muted);
                    cursor:pointer; border-radius:4px; }
.msg-tools button:hover { background:var(--line); color:var(--text); }
.separated-flag { color:var(--warn); white-space:nowrap; } .separated-flag button { color:var(--warn); text-decoration:underline; }
.msg.collapsed .msg-body { display:none; } .msg.collapsed.peek .msg-body { display:block; }
.msg.collapsed.peek .collapsed-line { display:none; }
.collapsed-line { color:var(--muted); font-size:13px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
                  cursor:pointer; padding:2px 0; }
.msg.collapsed .msg-top { margin-bottom:2px; }
.msg.hidden-part { display:none; } .block.show-hidden .msg.hidden-part { display:block; opacity:.55; }
.block-hidden { font-size:11px; border:0; border-radius:10px; padding:1px 8px; background:var(--card);
                color:var(--muted); cursor:pointer; box-shadow:0 0 0 1px var(--line); }
.all-chats-link { font-size:14px; font-weight:400; margin-left:12px; }
.chat-badge { display:flex; flex-wrap:wrap; gap:4px 10px; font-size:12px; margin-top:2px; }
.chat-badge:empty { display:none; }
.badge-part { white-space:nowrap; color:var(--muted); }
.badge-part.syncing, .badge-part.complete { color:var(--ok); font-weight:600; }
.badge-part.pending, .badge-part.gaps, .badge-part.partial { color:var(--warn); }
.badge-part.failed { color:var(--danger); text-decoration:underline; cursor:pointer; }
.failed-link { color:var(--danger); white-space:nowrap; }
.chat-filters { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin:10px 0 14px; }
.chat-filters input { padding:6px 10px; border:1px solid var(--line); border-radius:8px; background:var(--card);
                      color:var(--text); font:inherit; min-width:220px; }
.filter-group { display:inline-flex; flex-wrap:wrap; gap:4px; }
button.pick { border:1px solid var(--line); background:var(--card); color:var(--text); border-radius:14px;
              padding:2px 10px; font:inherit; font-size:13px; cursor:pointer; }
button.pick.on { background:var(--accent); border-color:var(--accent); color:var(--on-accent); }
.known-chat { display:flex; align-items:center; gap:12px; padding:8px 14px; margin-bottom:4px; background:var(--card);
              border-radius:10px; }
.known-chat .chat-info { display:flex; flex-direction:column; gap:2px; flex:1; min-width:0; }
.known-chat .chat-line { display:flex; justify-content:space-between; gap:10px; align-items:baseline; }
.known-chat .chat-name { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.known-chat .meta { display:flex; justify-content:space-between; gap:4px 10px; flex-wrap:wrap; font-size:13px; }
.known-chat .chips { display:flex; flex-wrap:wrap; gap:4px; align-items:center; }
.last-active { font-size:12px; color:var(--muted); white-space:nowrap; font-variant-numeric:tabular-nums; }
button.sort { border:0; background:none; color:var(--accent); font:inherit; font-size:13px; cursor:pointer; padding:0 4px; }
button.sort.on { color:var(--text); font-weight:600; } .sort-group { color:var(--muted); font-size:13px; align-items:center; }
.known-chat .chat-name a { color:var(--text); text-decoration:none; } .known-chat .chat-name a:hover { color:var(--accent); }
.kind-name { font-size:12px; color:var(--muted); font-weight:400; margin-right:2px; }
.list-chip { font-size:11px; border:1px solid var(--line); border-radius:8px; padding:0 6px; margin-right:4px;
             color:var(--muted); } .list-chip.faint { border-style:dashed; }
.archived-state { color:var(--ok); } .not-archived { color:var(--muted); }  /* may wrap; the command stays whole */
.known-chat .meta > * { min-width:0; } code.command { white-space:nowrap; }
code.command { font-size:12px; background:var(--bg); border-radius:4px; padding:0 4px; cursor:pointer; user-select:all; }
.search-problem { color:var(--danger); font-size:13px; margin:0 0 8px; }
.block.auto .handle { border-style:dashed; border-left:0; }
/* The bar sticks under the chat title while a long block scrolls by, like GitHub's file headers. Zero height: it
   takes no room; its pill and scissors hang over the block's top edge. */
.block-bar { position:sticky; top:calc(var(--header-height, 56px) + var(--chat-head-height, 0px) + 14px); height:0;
             z-index:2; display:flex; justify-content:flex-end; align-items:flex-start; gap:4px; padding-right:10px; }
.block-bar > * { transform:translateY(-11px); }
.block-why { font-size:11px; padding:1px 8px; border-radius:10px; background:var(--card); color:var(--muted);
             box-shadow:0 0 0 1px var(--line); white-space:nowrap; min-width:0; overflow:hidden;
             text-overflow:ellipsis; }
.block-bar { padding-left:10px; }
.block-bar > .block-why { flex:0 1 auto; }
.block-tags { display:flex; gap:6px; font-size:11px; padding:1px 8px; border-radius:10px; background:var(--card);
              box-shadow:0 0 0 1px var(--line); }
.block-handle { font-size:11px; padding:1px 8px; border-radius:10px; background:var(--accent); color:var(--on-accent);
                cursor:grab; user-select:none; }
.block.auto .block-handle { background:var(--muted); }
.block-break { font:12px/1.4 inherit; border:0; border-radius:10px; padding:1px 7px; background:var(--card);
               color:var(--text); cursor:pointer; box-shadow:0 0 0 1px var(--line); opacity:0;
               transition:opacity .12s; }
.block:hover .block-break, .block-break:focus-visible { opacity:1; }
.moved { margin:4px 0 4px 14px; font-size:12px; }
.moved a, .moved .open-here { color:var(--muted); text-decoration:none; border-bottom:1px dashed; }
.moved a:hover, .moved .open-here:hover { color:var(--accent); }
.moved .open-here { font:inherit; background:none; border-width:0 0 1px; padding:0; cursor:pointer; text-align:left; }
.moved .arrow { display:inline-block; width:1em; }
.moved .opened { margin:6px 0 10px -14px; font-size:14px; }
.msg.drop-before { box-shadow:0 -3px 0 var(--accent); } .msg.drop-after { box-shadow:0 3px 0 var(--accent); }
.msg.selected { outline:2px solid var(--accent); outline-offset:-2px; }
.msg.selected > .handle, .block .msg.selected > .handle { background:var(--accent); color:var(--on-accent); opacity:1; }
.msg.selected > .handle { width:14px; right:-19px; }
.flash { animation:arrived 2s ease-out; }
#toast { position:fixed; left:50%; bottom:18px; transform:translateX(-50%); z-index:60; display:flex; gap:12px;
         align-items:center; padding:6px 10px 6px 14px; border-radius:18px; background:var(--text); color:var(--bg);
         font-size:13px; box-shadow:0 4px 14px rgba(0,0,0,.25); }
#toast[hidden] { display:none; }
#toast button { border:0; background:none; color:inherit; font:inherit; font-weight:600; text-decoration:underline;
                cursor:pointer; padding:0; }
.msg { --card-bg:var(--bubble); --head-tint:var(--accent); --head-mix:20%; }  /* plain: a clear light-blue band */
.msg.download-pending { --card-bg:color-mix(in srgb, var(--bubble) 86%, #f0a020); --head-tint:#f0a020; --head-mix:12%;
                        background:var(--card-bg); }
.msg.download-failed { --card-bg:color-mix(in srgb, var(--bubble) 88%, #e0453f); --head-tint:#e0453f; --head-mix:12%;
                       background:var(--card-bg); }
/* Red only for what can still be fixed (failed downloads); what is gone for good is neutral (the user, 2026-12-14). */
.msg.deleted.elsewhere { border-left:3px solid #8a95a3; } .msg.deleted.cleanup { border-left:3px solid #8a95a3; }
.deletion { font-size:12px; margin:2px 0 6px; padding:3px 8px; border-radius:6px; }
.deletion.elsewhere { color:var(--muted); background:var(--bg); }
.deletion.cleanup { color:var(--muted); background:var(--bg); }
.gone-icon { color:var(--muted); font-size:12px; white-space:nowrap; }
a.forward-link { color:inherit; text-decoration:none; } a.forward-link:hover { text-decoration:underline; }
a.tg-link { font-size:12px; color:var(--muted); text-decoration:none; } a.tg-link:hover { color:var(--accent); }
.stats { font-size:12px; color:var(--muted); margin-top:6px; }
/* The card's last line: views and reactions on the left, its tags on the right (D056): the user's own in the accent,
   hashtags in the link colour, the sidebar's filters quiet; a click filters the chat by one. */
.msg-foot { display:flex; align-items:flex-end; gap:6px 12px; flex-wrap:wrap; margin-top:6px; }
.msg-foot > .stats { margin-top:0; }
.msg-tags { display:flex; flex-wrap:wrap; gap:4px; justify-content:flex-end; align-items:center; margin-left:auto; }
.mtag { display:inline-flex; align-items:center; border-radius:10px; font-size:11.5px; line-height:1.6;
        border:1px solid var(--line); background:var(--card); }
.mtag-link { padding:0 7px; color:var(--muted); text-decoration:none; white-space:nowrap; }
.mtag-link:hover { color:var(--text); }
.mtag.hashtag .mtag-link { color:var(--accent); }
.mtag.custom { border-color:var(--accent); background:color-mix(in srgb, var(--card), var(--accent) 12%); }
.mtag.custom .mtag-link { color:var(--text); padding-right:2px; }
.mtag-remove { border:0; background:none; color:var(--muted); cursor:pointer; padding:0 6px 0 2px; font-size:13px;
               line-height:1; }
.mtag-remove:hover { color:var(--danger); }
.mtag-add { border:1px dashed var(--line); background:none; color:var(--muted); border-radius:10px; font-size:11.5px;
            line-height:1.6; padding:0 7px; cursor:pointer; }
.mtag-add:hover { color:var(--accent); border-color:var(--accent); }
.mtag-input { font-size:12px; padding:1px 6px; border:1px solid var(--accent); border-radius:10px; width:12em;
              background:var(--bg); color:var(--text); }
#messages.readonly .mtag-add, #messages.readonly .mtag-remove { display:none; }
.match-how { font-size:11px; border:1px solid var(--line); border-radius:8px; padding:0 6px; margin-left:6px; }
/* the chat's switch for AI assistants (D059): quiet when off, the accent when shared */
.share-switch { font-size:12px; font-weight:400; border:1px solid var(--line); border-radius:12px;
                background:var(--card); color:var(--muted); padding:2px 10px; cursor:pointer; white-space:nowrap; }
.share-switch:hover { border-color:var(--accent); color:var(--text); }
.share-switch.on { border-color:var(--accent); color:var(--text);
                   background:color-mix(in srgb, var(--card), var(--accent) 14%); }
.status-bar { display:block; font-size:13px; color:var(--muted); background:var(--card); border-radius:10px;
              padding:8px 14px; margin-bottom:12px; text-decoration:none; }
.status-bar .syncing { color:var(--ok); font-weight:600; }
.status-bar.chat-status { background:none; padding:0; margin:0; font-size:12px; }
.table-wrap { overflow-x:auto; }
.status-bar a.status-link { color:inherit; text-decoration:none; } a.errors-link { color:var(--danger); margin-left:8px; } a.run-log { margin-left:8px; white-space:nowrap; }
td.err { color:var(--danger); } td.was { color:var(--muted); text-decoration:line-through; }
h2.ok { color:var(--ok); }
.toggle { display:inline-flex; border:1px solid var(--line); border-radius:8px; overflow:hidden; margin-bottom:8px; }
.toggle a { padding:4px 14px; font-size:13px; text-decoration:none; color:var(--muted); background:var(--card); }
.toggle a.on { background:var(--accent); color:var(--on-accent); } td.url { overflow-wrap:anywhere; max-width:280px; }
.log-problems { list-style:none; padding:0; font-size:13px; }
td .snippet { font-size:12px; color:var(--text); max-width:260px; overflow-wrap:anywhere; }
.msg:target { outline:2px solid var(--accent); outline-offset:2px; animation:arrived 2s ease-out; }
@keyframes arrived { from { background:rgba(42,106,216,.18); } }
.log-problems li { padding:4px 0; border-bottom:1px solid var(--line); }
.logmsg { white-space:pre-wrap; overflow-wrap:anywhere; } .lvl-warning { color:var(--warn); } .lvl-error { color:var(--danger); }
.media-meta { font-size:11px; color:var(--muted); margin:-2px 0 6px; font-variant-numeric:tabular-nums; } .orig-stats { font-size:12px; color:var(--muted); }
.stats-table { border-collapse:collapse; font-size:13px; }
.stats-table td, .stats-table th { border-bottom:1px solid var(--line); padding:3px 10px; text-align:left; }
.msg-head { display:flex; gap:10px; flex-wrap:wrap; font-size:12px; color:var(--muted); margin-bottom:4px; }
/* Each message's header stays under the chat title while the message scrolls by, like GitHub's file headers;
   it takes the card's own colour (tints included) so the text below slides under it. */
.msg-top { position:sticky; top:calc(var(--header-height, 56px) + var(--chat-head-height, 0px)); z-index:1;
           background:color-mix(in srgb, var(--card-bg), var(--head-tint) var(--head-mix)); margin:-10px -12px 6px;
           padding:5px 12px; border-radius:12px 12px 0 0;
           border-bottom:1px solid color-mix(in srgb, var(--card-bg), var(--head-tint) 45%); }
.msg-top > :last-child { margin-bottom:0; }
/* The header band: a light tint of the accent on a plain card, with a line of the same hue under it (grey read dim,
   near-white could not be told from the card: the user, 2026-12-14); amber and red when a download waits or failed.
   Text in the main colour, 13px. */
.msg-top .msg-head, .msg-top .forward { font-size:13px; }
.msg-top .msg-head, .msg-top .msg-head a, .msg-top a.tg-link, .msg-top .msg-tools button,
.msg-top .forward, .msg-top .forward a, .msg-top a.forward-link { color:var(--head-text); }
.msg-top a.tg-link, .msg-top .msg-tools button { font-size:13px; }
.msg-top .forward a:hover, .msg-top .msg-head a:hover { color:var(--accent); }
.msg-top a.tg-link:hover, .msg-top .msg-head a:hover { color:var(--accent); }
.msg-top.stuck, .block .msg-top.stuck, .album .msg-top.stuck { border-radius:0; }
.msg-top { cursor:pointer; } .msg-top a { cursor:pointer; }
.block-handle { cursor:grab; }
.album .msg-top { margin:-8px 0 6px; padding:4px 8px; border-radius:6px; }
.block > .msg .msg-top { border-radius:0; } .block > .msg:nth-child(2) .msg-top { border-radius:12px 12px 0 0; }
.msg-head a { color:var(--muted); }
.msg-no { font-variant-numeric:tabular-nums; }
.badge { padding:0 6px; border-radius:6px; background:var(--line); }
.badge.del { background:#b3261e; color:#fff; }
.text { white-space:pre-wrap; }
.forward { font-size:13px; color:var(--accent); margin-bottom:4px; }
.linked-post { border-left:3px solid var(--accent); padding:4px 0 2px 10px; margin:6px 0; }
.linked-post > summary { cursor:pointer; list-style:none; font-size:12px; overflow:hidden; text-overflow:ellipsis;
                         white-space:nowrap; }
.linked-post > summary::-webkit-details-marker { display:none; }
.linked-post > summary::before { content:"▸ "; color:var(--muted); }
.linked-post[open] > summary::before { content:"▾ "; }
.linked-post[open] > summary { margin-bottom:4px; }
.linked-post[open] .linked-words { display:none; }
.linked-head { color:var(--muted); } .linked-head a { color:var(--accent); }
.linked-words { color:var(--text); }
.forward .avatar { margin:0 4px 0 2px; }
.media { display:block; max-width:100%; max-height:520px; border-radius:8px; margin:4px 0; }
.media.round { width:240px; height:240px; object-fit:cover; border-radius:50%; }
.sticker { max-width:180px; max-height:180px; } .sticker-emoji { font-size:64px; }
.album { background:var(--bubble); border-radius:12px; padding:2px 12px; margin:10px 0;
         box-shadow:0 1px 1px rgba(0,0,0,.06); }
.album .msg { box-shadow:none; background:none; border-radius:0; padding:8px 0; margin:0; }
.album .msg + .msg { border-top:1px solid var(--line); }
img.media, video.media { height:auto; }
.sentinel { text-align:center; padding:8px; color:var(--muted); font-size:13px; }
#rail { position:fixed; right:0; top:64px; bottom:10px; width:124px; z-index:4; display:flex; flex-direction:column;
        justify-content:flex-end; align-items:flex-end; padding:6px 8px 4px 0; }
/* 32px wider on the right than the cards: the drag handles stick out up to 28px and must slide under it, not beside */
.chat-head { position:sticky; top:var(--header-height, 57px); z-index:3; background:var(--bg);
             margin:0 -32px 0 -16px; padding:8px 32px 6px 16px; border-bottom:1px solid var(--line); }
.chat-head h1 { margin:0 0 2px; }
.head-fold { border:1px solid var(--line); background:var(--card); color:var(--muted);
             border-radius:6px; width:26px; height:26px; font-size:13px; cursor:pointer; flex:none; }
.head-fold:hover { color:var(--accent); }
.chat-head.folded .head-fold { transform:rotate(180deg); }
.chat-head.folded { padding-top:4px; padding-bottom:4px; }
.chat-head.folded h1 { font-size:17px; }
.chat-head.folded .back, .chat-head.folded .coverage, .chat-head.folded #status-line,
.chat-head.folded .failed-link, .chat-head.folded .syncing { display:none; }
#messages, .msg, .album { scroll-margin-top: calc(var(--header-height, 57px) + var(--chat-head-height, 0px) + 8px); }
a.back { display:inline-block; font-size:13px; color:var(--muted); text-decoration:none; margin-bottom:4px; }
a.back:hover { color:var(--accent); }
.back-row { display:flex; gap:18px; flex-wrap:wrap; }
/* Each tick at most 6% of the window's height: the rail fills it at any zoom (a fixed 26px left the top half
   empty when zoomed out, 2026-12-14), and a chat of a few months still gets no giant gaps. */
.rail-tick { position:relative; flex:1 1 0; min-height:3px; max-height:6vh; width:100%; display:flex;
             align-items:center; justify-content:flex-end; text-decoration:none; }
.rail-line { display:block; height:2px; width:12px; border-radius:1px; background:var(--muted); opacity:.5;
             transition:width .08s ease-out, opacity .08s ease-out, background-color .08s; }
.rail-tick.month-start .rail-line { width:20px; opacity:.75; }
.rail-month { position:absolute; right:54px; font-size:10px; color:var(--muted); white-space:nowrap;
              pointer-events:none; transform-origin:right center;
              transition:transform .08s ease-out, opacity .08s ease-out; }  /* clear of ticks up to 42 px */
.rail-month.crowded { visibility:hidden; }
#rail { cursor:grab; user-select:none; touch-action:none; } #rail.dragging { cursor:grabbing; }
#rail.dragging .rail-line, #rail.dragging .rail-month { transition:none; }  /* follow the pointer at once */
.rail-tick.in-view::after { content:""; position:absolute; right:-4px; top:0; bottom:0; width:50px;
                            background:color-mix(in srgb, var(--accent) 13%, transparent); pointer-events:none; }
.rail-tick.in-view + .rail-tick.in-view::after { top:-1px; }  /* adjacent ticks: one continuous band */  /* would overlap a neighbour's label */
.rail-tick.pending .rail-line { background:#e0a400; opacity:1; }
.rail-tick.failed .rail-line { background:#d9534f; opacity:1; }
.rail-tick.current .rail-line { background:var(--accent) !important; opacity:1 !important; min-width:30px; height:3px; }
.rail-now { font-size:11px; font-weight:600; color:var(--muted); text-decoration:none; padding-top:4px; }
.rail-now:hover { color:var(--accent); }
#rail-tip { position:fixed; right:136px; transform:translateY(-14px); z-index:6; pointer-events:none;
            background:var(--card); color:var(--text); border:1px solid var(--line); font-size:12px;
            padding:3px 9px; border-radius:6px; white-space:nowrap; box-shadow:0 2px 6px rgba(0,0,0,.08);
            box-sizing:border-box; text-align:right; line-height:1.35; }
/* A fixed width and fixed slots: only digits change as the pointer passes ticks. */
.tip-date { font-weight:600; font-variant-numeric:tabular-nums; }
.tip-slots { display:flex; justify-content:flex-end; gap:10px; font-size:11px; color:var(--muted); }
.tip-slot { white-space:nowrap; }
.tip-slot.zero { visibility:hidden; }  /* none pending or failed: the slot keeps its room, nothing shifts */
.tip-num { display:inline-block; text-align:right; margin-right:3px; color:var(--text);
           font-variant-numeric:tabular-nums; }
.tip-slot:nth-child(1) .tip-num { color:var(--danger); } .tip-slot:nth-child(2) .tip-num { color:var(--warn); }
.tip-failed { font-size:11px; color:var(--danger); overflow:hidden; text-overflow:ellipsis; }
.tip-failed:empty { display:none; }
main { padding-right:136px; }
/* Chat pages: the rail is the scrollbar. The browser's own one measured only the loaded stretch of messages, beside
   a rail measuring the whole history: two misaligned scrollbars (2026-12-14). Wheel, keys and touch still scroll. */
html:has(#rail) { scrollbar-width:none; }
html:has(#rail)::-webkit-scrollbar { display:none; }
#lightbox { position:fixed; inset:0; z-index:100; display:flex; align-items:center; justify-content:center;
            background:rgba(0, 0, 0, .88); cursor:zoom-out; }
#lightbox[hidden] { display:none; }
#lightbox img { max-width:96vw; max-height:96vh; object-fit:contain; cursor:default; box-shadow:0 4px 30px #000; }
.lb-close { position:absolute; top:14px; right:18px; width:40px; height:40px; border:0; border-radius:50%;
            background:rgba(255, 255, 255, .16); color:#fff; font-size:20px; cursor:pointer; opacity:0;
            transition:opacity .15s; }
#lightbox:hover .lb-close, .lb-close:focus-visible { opacity:1; }
.lb-close:hover { background:rgba(255, 255, 255, .3); }
html.lightbox-open { overflow:hidden; }
a.zoom { cursor:zoom-in; }
#tags { position:fixed; left:0; top:64px; bottom:10px; width:210px; overflow-y:auto; padding:8px 10px;
        font-size:13px; z-index:4; scrollbar-width:thin; scrollbar-color:var(--line) transparent; }
#tags::-webkit-scrollbar { width:6px; } #tags::-webkit-scrollbar-thumb { background:var(--line); border-radius:3px; }
.tags-top { display:flex; gap:6px; align-items:center; margin:0 0 8px; }
.tags-filter { flex:1; min-width:0; font:inherit; font-size:12px; padding:3px 7px; border:1px solid var(--line);
               border-radius:6px; background:var(--card); color:var(--text); }
.tags-filter:focus { outline:2px solid var(--accent); outline-offset:-1px; }
html.tags-narrow #tags .tags-filter { display:none; }
#tags [hidden] { display:none !important; }  /* a.tag is display:flex, which beats the hidden attribute */
.tags-toggle { display:block; margin:0 0 0 auto; border:0; background:none; color:var(--muted); cursor:pointer;
               font-size:14px; padding:2px 6px; border-radius:6px; } .tags-toggle:hover { background:var(--line); }
html.tags-narrow #tags { width:36px; padding:8px 4px; }
html.tags-narrow #tags .tag-text, html.tags-narrow #tags .tag-count, html.tags-narrow #tags .tag-clear-text { display:none; }
html.tags-narrow #tags .tag-title { font-size:0; border-top:1px solid var(--line); margin:4px 2px; }
html.tags-narrow #tags a.tag { justify-content:center; padding:4px 0; }
html.tags-narrow #tags .tags-toggle { margin:0 auto; }
html.tags-narrow .tag-clear { text-align:center; margin:0 0 8px; }
.tag-section { margin-bottom:12px; } .tag-title { font-size:11px; text-transform:uppercase; letter-spacing:.04em;
  color:var(--muted); margin:4px 4px 2px; }
a.tag { display:flex; justify-content:space-between; align-items:center; gap:6px; padding:3px 6px; border-radius:6px;
        color:var(--text); text-decoration:none; }
a.tag:hover { background:var(--line); } a.tag.on { background:var(--accent); color:var(--on-accent); }
.tag-name { overflow:hidden; white-space:nowrap; display:flex; align-items:center; gap:6px; min-width:0; }
.tag-icon { flex:0 0 18px; width:18px; display:inline-flex; justify-content:center; align-items:center; }
.tag-text { overflow:hidden; text-overflow:ellipsis; }
.tag-count { color:var(--muted); font-size:12px; font-variant-numeric:tabular-nums; } a.tag.on .tag-count { color:var(--on-accent); }
.tag-clear { display:block; margin:0 6px 8px; font-size:12px; }
.active-filter { font-size:12px; color:var(--muted); margin-top:2px; }
.chip { display:inline-flex; align-items:center; gap:3px; background:var(--accent); color:var(--on-accent); border-radius:10px;
        padding:0 7px; margin-right:2px; }
@media (min-width: 1100px) { body:has(#tags) main { padding-left:220px; max-width:980px; }
  html.tags-narrow body:has(#tags) main { padding-left:56px; } }
@media (max-width: 1099px) { #tags { display:none; } }
.link-preview { border-left:3px solid var(--accent); padding:4px 10px; margin-top:8px; border-radius:4px;
                background:rgba(42,106,216,.06); }
.lp-compact > summary { display:flex; align-items:center; gap:8px; cursor:pointer; font-size:13px; padding:2px 0;
                        list-style:none; }
.lp-compact > summary::-webkit-details-marker { display:none; }
.lp-compact > summary::before { content:"▸"; color:var(--muted); width:.8em; flex:none; }
.lp-compact[open] > summary::before { content:"▾"; }
.lp-compact[open] > summary { margin-bottom:6px; }
.lp-face { width:24px; height:24px; border-radius:50%; object-fit:cover; flex:none; }
.lp-name { font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.lp-kind { color:var(--muted); font-size:12px; flex:none; }
.lp-site { font-weight:600; color:var(--accent); font-size:13px; } .lp-title { font-weight:600; display:block; }
.lp-author, .lp-iv { font-size:12px; color:var(--muted); } .lp-desc { font-size:14px; }
.lp-media.small .media { max-width:160px; max-height:160px; }
.missing, .unsupported { color:var(--muted); font-style:italic; padding:6px 0; }
.missing.failed { color:var(--danger); font-style:normal; font-size:13px; }
.document { display:inline-block; padding:8px 10px; border:1px solid var(--line); border-radius:8px;
            text-decoration:none; }
.spoiler { background:var(--muted); color:transparent; border-radius:4px; cursor:pointer; }
.spoiler.shown { background:none; color:inherit; }
blockquote { margin:6px 0; padding:2px 10px; border-left:3px solid var(--accent); }
pre { background:var(--bg); padding:8px; border-radius:6px; overflow-x:auto; white-space:pre; }
code { background:var(--bg); padding:0 4px; border-radius:4px; }
mark { background:var(--mark); color:inherit; }
.pager { display:flex; justify-content:space-between; margin:16px 0; }
.filters { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:0 0 10px; font-size:13px; }
.filters input { padding:4px 6px; border:1px solid var(--line); border-radius:6px; background:var(--card);
                 color:var(--text); font:inherit; }
.filters input[type=number] { width:80px; }
.filters button { padding:4px 10px; border:0; border-radius:6px; background:var(--accent); color:var(--on-accent); font:inherit; }
.version { border-top:1px solid var(--line); padding-top:10px; margin-top:16px; }
/* a search result: how and where it matched, over the message's own card (as in the chat) */
.search-results .result { margin:14px 0; }
.result-head { display:flex; gap:8px; align-items:baseline; font-size:13px; color:var(--muted); margin:0 0 4px 2px; }
.result-head .match-how { margin-left:0; flex:none; }
.result .snippet { white-space:pre-wrap; overflow-wrap:anywhere; }
.pagers { display:flex; justify-content:space-between; margin:16px 0; } a.pager { color:var(--accent); }
.capture { margin-top:8px; } .capture-label { font-size:12px; color:var(--muted); }
.tab-bar { display:flex; flex-wrap:wrap; gap:4px; margin:8px 0 0; }
.tab-button { border:1px solid var(--line); background:var(--bg); color:var(--muted); border-radius:6px 6px 0 0;
              padding:2px 10px; font:inherit; font-size:12px; cursor:pointer; }
.tab-button.active { background:var(--accent); border-color:var(--accent); color:var(--on-accent); }
.tab-panel { display:none; } .tab-panel.active { display:block; }
.preview-tabs > .tab-panel > .link-preview { margin-top:0; }
.version-tabs > .tab-bar { margin-top:0; }
.capture.gone { font-size:12px; color:var(--muted); margin-top:6px; }
.capture.none { font-size:12px; color:var(--muted); margin-top:6px; }
.dead-post { white-space:nowrap; cursor:help; }
header a.settings-link { order:3; color:var(--muted); text-decoration:none; font-size:14px; white-space:nowrap; }
header a.settings-link:hover { color:var(--accent); }
.msg-top a.in-chat { display:inline-flex; align-items:center; gap:5px; font-weight:600; text-decoration:none;
                     background:var(--card); border-radius:10px; padding:0 8px 0 2px; }
.msg-top a.in-chat:hover { color:var(--accent); }
#messages.readonly .block-handle, #messages.readonly .block-break, #messages.readonly .part-cut { display:none; }
.timeline-avatar { background:var(--accent); color:var(--on-accent); font-weight:600; }
.transcript { font-size:14px; margin-top:6px; padding:4px 8px; border-left:3px solid var(--line); }
.transcript.pending { color:var(--muted); }
.story-ref { color:var(--muted); font-size:13px; }
.not-archived.timed { color:var(--warn); }
.picture-text .other { margin:6px 0 0 11px; font-size:13px; } .picture-text .other summary { font-size:12.5px; }
.picture-text { margin-top:6px; font-size:14px; } .picture-text summary { cursor:pointer; color:var(--muted);
  font-size:13px; } .picture-text .text { white-space:pre-wrap; border-left:3px solid var(--line); padding-left:8px; }
.thread { margin-top:8px; border-left:3px solid var(--accent); padding:2px 0 2px 10px; }
.thread summary { cursor:pointer; font-size:13px; font-weight:600; color:var(--text); }
.thread-post { margin:6px 0; } .thread-post.this { color:var(--muted); font-size:12px; }
.caption-preview { margin-top:6px; }
.setup-invite { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px; margin:12px 0 4px; padding:14px 16px;
                border-radius:12px; background:var(--card); border:1px solid var(--accent); color:var(--text);
                text-decoration:none; }
.setup-invite span { color:var(--muted); font-size:14px; flex:1 1 320px; }
.setup-invite .go { color:var(--accent); flex:none; font-weight:600; }
.setup-invite:hover { box-shadow:0 2px 10px rgba(0,0,0,.08); }
.lp-same { font-size:12px; color:var(--muted); margin:4px 0; }
.link-more { margin-top:10px; }
.link-more-head { display:block; font-size:12px; color:var(--muted); text-decoration:none; margin-bottom:4px;
                  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.link-more-head:hover { color:var(--accent); }
.missing.gone { color:var(--muted); font-style:normal; font-size:13px; }
a.lp-iv { display:inline-block; margin-top:4px; font-size:13px; }
article.iv { background:var(--card); border-radius:12px; padding:8px 20px 20px; margin-top:12px; line-height:1.6; }
article.iv figure { margin:12px 0; } article.iv figcaption { font-size:13px; color:var(--muted); }
.iv-subtitle { font-size:17px; color:var(--muted); } .iv-embed { padding:8px; border:1px dashed var(--line); }
.iv-table { border-collapse:collapse; } .iv-table td, .iv-table th { border:1px solid var(--line); padding:4px 8px; }
blockquote.pull { font-size:18px; font-style:italic; }
"""

SCRIPT = """// Images enlarge on the page instead of opening their file: Esc, the close button (shown on hover) or a click
// outside the image closes it. Ctrl, Shift or middle click still open the file in a new tab.
const lightbox = (() => {
  const box = document.createElement('div');
  box.id = 'lightbox';
  box.hidden = true;
  box.innerHTML = '<img alt=""><button type="button" class="lb-close" aria-label="Close" title="Close (Esc)">✕</button>';
  document.body.append(box);
  const img = box.querySelector('img');
  const close = () => {
    if (box.hidden) return;
    box.hidden = true;
    img.removeAttribute('src');
    document.documentElement.classList.remove('lightbox-open');
  };
  box.addEventListener('click', e => { if (e.target !== img) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  return {
    open(src, alt) {
      img.src = src;
      img.alt = alt || '';
      box.hidden = false;
      document.documentElement.classList.add('lightbox-open');
      box.querySelector('.lb-close').focus({preventScroll: true});
    },
  };
})();
document.addEventListener('click', e => {
  const zoom = e.target.closest('a.zoom');
  if (zoom && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
    e.preventDefault();
    const shown = zoom.querySelector('img');
    lightbox.open(zoom.href, shown && shown.alt);
    return;
  }
  if (e.target.classList.contains('spoiler')) e.target.classList.add('shown');
  const button = e.target.closest('.tab-button');
  if (button) {  // show the panel at the clicked button's position, in this tab group only
    const group = button.closest('.tabs');
    const buttons = [...group.querySelector(':scope > .tab-bar').children];
    const panels = [...group.querySelectorAll(':scope > .tab-panel')];
    const index = buttons.indexOf(button);
    buttons.forEach((b, i) => b.classList.toggle('active', i === index));
    panels.forEach((p, i) => p.classList.toggle('active', i === index));
    group.querySelectorAll('video').forEach(v => { if (!v.closest('.tab-panel.active')) v.pause(); });
  } });

// All chats: filter by name as you type; toggles narrow by archived, type and list (one pick per row of toggles).
const known = document.getElementById('all-chats');
if (known) {
  const box = document.getElementById('chat-filter'), counter = document.getElementById('chat-count');
  const rows = [...known.querySelectorAll('.known-chat')];
  const picked = {};
  const apply = () => {
    const words = box.value.trim().toLowerCase();
    let shown = 0;
    rows.forEach(r => {
      const ok = (!words || r.dataset.title.includes(words))
        && (picked.archived === undefined || r.dataset.archived === picked.archived)
        && (picked.kind === undefined || r.dataset.kind === picked.kind)
        && (picked.list === undefined || r.dataset.lists.split('|').includes(picked.list));
      r.hidden = !ok;
      shown += ok;
    });
    counter.textContent = `${shown.toLocaleString()} shown`;
  };
  box.addEventListener('input', apply);
  document.querySelector('.chat-filters').addEventListener('click', e => {
    const b = e.target.closest('button.pick');
    if (!b) return;
    const key = Object.keys(b.dataset)[0], value = b.dataset[key];
    const on = picked[key] === value;
    b.parentElement.querySelectorAll('button.pick').forEach(x => x.classList.remove('on'));
    if (on) delete picked[key]; else { picked[key] = value; b.classList.add('on'); }
    apply();
  });
  document.querySelector('.sort-group').addEventListener('click', e => {  // reorder the rows in place
    const b = e.target.closest('button.sort');
    if (!b) return;
    b.parentElement.querySelectorAll('button.sort').forEach(x => x.classList.toggle('on', x === b));
    const by = {
      order: (x, y) => x.dataset.order - y.dataset.order,
      date: (x, y) => y.dataset.date - x.dataset.date || x.dataset.title.localeCompare(y.dataset.title),
      name: (x, y) => x.dataset.title.localeCompare(y.dataset.title),
    }[b.dataset.sort];
    known.append(...rows.slice().sort(by));
  });
  known.addEventListener('click', e => {  // a click on the command selects it, ready to copy
    const command = e.target.closest('code.command');
    if (command) getSelection().selectAllChildren(command);
  });
  apply();
}

// Chat pages: read top-down, newest at the bottom. Opens at the newest message, at a #m... message from search,
// or at the top of a day chosen on the rail. Pages load while scrolling near either end.
// Videos are sized from Telegram's dimensions up front; once the browser knows the real ones, use those (Telegram
// can report wrong sizes, e.g. 320x320 for a portrait clip), keeping the same height cap.
document.addEventListener('loadedmetadata', e => {
  const v = e.target;
  if (!(v instanceof HTMLVideoElement) || !v.classList.contains('media') || !v.videoWidth || !v.videoHeight) return;
  const shown = v.getAttribute('width') && v.getAttribute('height') ? v.getAttribute('width') / v.getAttribute('height') : 0;
  const real = v.videoWidth / v.videoHeight;
  if (shown && Math.abs(shown - real) < 0.02) return;
  v.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
  v.style.width = `min(100%, ${Math.round(520 * real)}px)`;
  v.style.height = 'auto';
}, true);

// A playing video pauses once it is scrolled out of view (the user, 2026-12-14); only videos that play are watched,
// so cards loaded later and preview tabs need nothing more. Fullscreen is left alone.
const offscreen = new IntersectionObserver(entries => entries.forEach(entry => {
  const video = entry.target;
  if (!entry.isIntersecting && !video.paused && document.fullscreenElement !== video) video.pause();
}));
document.addEventListener('play', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.observe(e.target);
}, true);
document.addEventListener('pause', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.unobserve(e.target);
}, true);

// The tag sidebar's filter: tags whose name holds the typed text, sections with none hidden; Enter opens the first
// match, Esc clears.
document.addEventListener('input', e => {
  if (!e.target.matches('.tags-filter')) return;
  const wanted = e.target.value.trim().toLowerCase();
  const nav = e.target.closest('#tags');
  nav.querySelectorAll('a.tag').forEach(t => { t.hidden = Boolean(wanted) && !t.dataset.name.includes(wanted); });
  nav.querySelectorAll('.tag-section').forEach(s => { s.hidden = !s.querySelector('a.tag:not([hidden])'); });
});
document.addEventListener('keydown', e => {
  if (!e.target.matches || !e.target.matches('.tags-filter')) return;
  if (e.key === 'Escape') {
    e.target.value = '';
    e.target.dispatchEvent(new Event('input', {bubbles: true}));
  } else if (e.key === 'Enter') {
    const first = e.target.closest('#tags').querySelector('a.tag:not([hidden])');
    if (first) location.href = first.href;
  }
});

// The tag sidebar: only its icons, or the names too (remembered in this browser).
document.addEventListener('click', e => {
  const toggle = e.target.closest('.tags-toggle');
  if (!toggle) return;
  const narrow = document.documentElement.classList.toggle('tags-narrow');
  toggle.textContent = narrow ? '»' : '«';
  try { localStorage.setItem('kept-tags-narrow', narrow ? '1' : '0'); } catch (err) { /* private window */ }
});
document.querySelectorAll('.tags-toggle').forEach(t => {
  t.textContent = document.documentElement.classList.contains('tags-narrow') ? '»' : '«';
});

// A span acting as a link inside a link (the failed count on a home row): go to its own page, not the row's.
document.addEventListener('click', e => {
  const link = e.target.closest('[data-href]');
  if (!link) return;
  e.preventDefault();
  e.stopPropagation();
  location.href = link.dataset.href;
});
document.addEventListener('keydown', e => {
  const link = e.target.closest && e.target.closest('[data-href]');
  if (!link || e.key !== 'Enter') return;
  e.preventDefault();
  location.href = link.dataset.href;
});

// Status (home and /status): while a sync runs, refresh the numbers every 2 s; reload the table on /status.
const statusBar = document.querySelector('.status-bar');
if (statusBar) {
  let railFetched = 0, wasSyncing = statusBar.dataset.live === '1';
  const refresh = async () => {
    try {
      const data = await (await fetch('/status.json')).json();
      const chatId = statusBar.dataset.chat;
      const own = chatId ? data.chats.find(c => String(c.chat_id) === chatId) : data.totals;
      if (own) {
        document.getElementById('status-line').textContent = statusBar.dataset.short && own.short ? own.short : own.line;
        const failedLink = statusBar.querySelector('.failed-link');
        if (failedLink) {
          failedLink.hidden = !own.failed;
          failedLink.textContent = `⚠\u00a0${own.failed.toLocaleString('en')}\u00a0failed`;
        }
        const flag = statusBar.querySelector('.syncing');
        if (flag) flag.textContent = own.syncing ? '● syncing now' : (location.pathname === '/status' ? 'idle' : '');
      }
      const rail = document.getElementById('rail');
      // The rail's colours while a sync runs: only the rail (?part=rail), at most every 10 s; fetching the whole page
      // every 2 s cost 100-870 ms of the viewer's time each (2026-12-14)
      const ended = wasSyncing && own && !own.syncing;  // one last refresh when the sync ends
      wasSyncing = Boolean(own && own.syncing);
      if (chatId && rail && own && (own.syncing || ended) && !rail.matches(':hover') &&
          (ended || Date.now() - railFetched > 10000)) {
        railFetched = Date.now();
        const railUrl = new URL(location.href);
        railUrl.searchParams.set('part', 'rail');
        const railDoc = new DOMParser().parseFromString(await (await fetch(railUrl.pathname + railUrl.search)).text(),
                                                        'text/html');
        const fresh = railDoc.getElementById('rail');
        const history = railDoc.querySelector('.coverage'), shownHistory = document.querySelector('.chat-head .coverage');
        if (history && shownHistory) shownHistory.replaceWith(history);  // "older than ... not loaded" follows the sync
        if (fresh) {
          const old = [...rail.querySelectorAll('.rail-tick')], updated = [...fresh.querySelectorAll('.rail-tick')];
          const same = old.length === updated.length && old.every((t, i) => t.dataset.start === updated[i].dataset.start);
          if (same) {  // update colours and tooltips in place: the magnification and highlight stay untouched
            updated.forEach((u, i) => {
              ['pending', 'failed'].forEach(c => old[i].classList.toggle(c, u.classList.contains(c)));
              Object.assign(old[i].dataset, u.dataset);
              old[i].setAttribute('aria-label', u.dataset.label);
            });
            window.dispatchEvent(new Event('rail-counts'));  // the tooltip may need room for a bigger number
          } else {  // new days appeared: rebuild, keeping the highlight of the period being read
            const current = rail.querySelector('.rail-tick.current');
            rail.innerHTML = fresh.innerHTML;
            if (current) rail.querySelector(`.rail-tick[data-start="${current.dataset.start}"]`)?.classList.add('current');
            window.dispatchEvent(new Event('rail-redrawn'));
          }
        }
      }
      document.querySelectorAll('.chat-badge[data-chat]').forEach(el => {  // home: each chat's own state
        const c = data.chats.find(x => String(x.chat_id) === el.dataset.chat);
        if (!c || !c.badge) return;
        el.replaceChildren(...c.badge.flatMap(([cls, text], i) => [
          ...(i ? [document.createTextNode(' ')] : []),
          Object.assign(document.createElement('span'), {className: `badge-part ${cls}`, textContent: text},
                        BADGE_TIPS[cls] ? {title: BADGE_TIPS[cls]} : {},
                        cls === 'failed' ? {role: 'link', tabIndex: 0} : {}),
        ]));
        el.querySelectorAll('.badge-part.failed').forEach(s => { s.dataset.href = `/chat/${el.dataset.chat}?tags=failed`; });
      });
      const shownCards = document.getElementById('messages');
      if (chatId && shownCards) {  // card tints follow downloads as they finish or fail
        const cardsNow = [...shownCards.querySelectorAll('.msg[id^="m"]')].slice(0, 1000);
        if (cardsNow.length) {
          const ids = cardsNow.map(c => c.id.slice(1)).join(',');
          const states = await (await fetch(`/downloads.json?chat=${chatId}&ids=${ids}`)).json();
          cardsNow.forEach(c => {
            const s = states[c.id.slice(1)];
            if (c.classList.contains('download-pending') && s !== 'pending') c.dataset.redraw = '1';  // its file came
            c.classList.toggle('download-pending', s === 'pending');
            c.classList.toggle('download-failed', s === 'failed');
            if (s) c.title = s === 'failed' ? 'a file of this message failed to download'
                                            : 'a file of this message is waiting to download';
            else c.removeAttribute('title');
          });
        }
      }
      document.dispatchEvent(new CustomEvent('kept-status', {detail: data}));  // the bars of running work
      if (location.pathname === '/status' && data.totals.syncing) {
        const fresh = new DOMParser().parseFromString(await (await fetch('/status')).text(), 'text/html');
        document.getElementById('status-table').replaceWith(fresh.getElementById('status-table'));
      }
      setTimeout(refresh, (own && own.syncing) || data.totals.syncing ? 2000 : 15000);
    } catch (e) { setTimeout(refresh, 15000); }
  };
  setTimeout(refresh, statusBar.dataset.live === '1' ? 2000 : 15000);
}

// The chat header folds to one line (its button; remembered in this browser, restored before the first paint).
document.addEventListener('click', e => {
  const button = e.target.closest('.head-fold');
  if (!button) return;
  const head = button.closest('.chat-head');
  const folded = head.classList.toggle('folded');
  button.setAttribute('aria-expanded', String(!folded));
  head.querySelectorAll('kept-progress').forEach(p => { p.compact = folded; });
  try { localStorage.setItem('kept.headFolded', folded ? '1' : '0'); } catch (err) { /* private window */ }
});

// The chat title bar sticks right under the top bar, whatever height the top bar has.
const topBar = document.querySelector('header');
const keepHeight = () => {
  const root = document.documentElement.style, chatHead = document.querySelector('.chat-head');
  root.setProperty('--header-height', topBar.offsetHeight + 'px');
  root.setProperty('--chat-head-height', (chatHead ? chatHead.offsetHeight : 0) + 'px');
};
keepHeight();
window.addEventListener('resize', keepHeight);
// The chat head grows and shrinks on its own (the live progress lines of a running sync come and go): measure again
// whenever it does, or the cards' sticky headers stop short of it and a strip of the card shows between them.
if (window.ResizeObserver) {
  const watcher = new ResizeObserver(keepHeight);
  watcher.observe(topBar);
  const head = document.querySelector('.chat-head');
  if (head) watcher.observe(head);
}

const list = document.getElementById('messages');
if (list) {
  const mode = list.dataset.mode;
  const target = location.hash && document.querySelector(location.hash);
  // Where the page itself last put the view; any other scroll is the reader's (wheel, keys, or dragging the
  // scrollbar, which sends no pointer events).
  let ownScrollY = null;
  const ours = fn => { fn(); ownScrollY = window.scrollY; };
  // Hold a message, not the list: older pages load above the chosen day right away, and "the top of the list"
  // would then be an older day (the rail seemed to jump back up, 2026-12-14).
  const dayStart = mode === 'after' ? list.firstElementChild : null;
  const settle = () => ours(() => {
    if (target) target.scrollIntoView({block: 'center'});
    else if (mode === 'newest') window.scrollTo(0, document.documentElement.scrollHeight);
    else if (dayStart) dayStart.scrollIntoView({block: 'start'});
  });
  // Images and videos grow the page as they load; until the reader scrolls (or for 8 s), keep the opening
  // position: the newest message at the bottom, the search hit, or the chosen day.
  let pinned = true;
  const unpin = () => { pinned = false; };
  ['wheel', 'keydown', 'touchstart', 'pointerdown'].forEach(e => window.addEventListener(e, unpin, {once: true}));
  setTimeout(unpin, 8000);
  window.addEventListener('scroll', () => {
    if (pinned && ownScrollY !== null && Math.abs(window.scrollY - ownScrollY) > 4) unpin();
  });
  settle();
  new ResizeObserver(() => { if (pinned) settle(); }).observe(list);
  window.addEventListener('load', () => { if (pinned) settle(); });

  // A header pinned under the chat title (its card's top scrolled away) loses its rounded top corners: the white
  // card behind showed through them as little triangles (2026-12-14).
  let stuckFrame = 0;
  const markStuck = () => {
    stuckFrame = 0;
    list.querySelectorAll('.msg-top').forEach(band => {
      const r = band.getBoundingClientRect();
      if (r.bottom < 0 || r.top > window.innerHeight) return band.classList.remove('stuck');
      band.classList.toggle('stuck', r.top > band.parentElement.getBoundingClientRect().top + 1);
    });
  };
  window.addEventListener('scroll', () => { if (!stuckFrame) stuckFrame = requestAnimationFrame(markStuck); });

  const MAX_CARDS = 300;  // cards kept in the page; the far end is unloaded and re-fetched when scrolled back to
  const cursorLink = (sentinel, key, id) => {
    const url = new URL(sentinel.dataset.href || location.href, location.origin);
    url.searchParams.delete('before'); url.searchParams.delete('after'); url.searchParams.delete('skip');
    url.searchParams.set(key, id);
    url.searchParams.set('fragment', '1');
    return url.pathname + url.search;
  };
  const trim = keptOlder => {
    if (list.dataset.all) return;  // the timeline: ids of different chats do not order; keep every loaded card
    const items = [...list.children];
    if (items.length <= MAX_CARDS) return;
    const extra = items.slice(...(keptOlder ? [MAX_CARDS] : [0, items.length - MAX_CARDS]));
    const ids = el => el.dataset.first ? [+el.dataset.first, +el.dataset.last]  // blocks, placeholders: their place
      : [...(el.id ? [el] : []), ...el.querySelectorAll('[id^="m"]')].map(x => +x.id.slice(1)).filter(n => n);
    if (keptOlder) {  // dropped the newest: the bottom loads again after the last kept message
      extra.forEach(el => el.remove());
      const last = Math.max(...ids(list.lastElementChild));
      const s = document.getElementById('newer-sentinel');
      s.dataset.href = cursorLink(s, 'after', last); s.textContent = 'scroll down for newer messages';
    } else {  // dropped the oldest: keep the view still, the top loads again before the first kept message
      const before = document.documentElement.scrollHeight;
      extra.forEach(el => el.remove());
      ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));
      const first = Math.min(...ids(list.firstElementChild));
      const s = document.getElementById('older-sentinel');
      s.dataset.href = cursorLink(s, 'before', first); s.textContent = 'scroll up for older messages';
    }
  };
  const loading = new Set();
  let paused = false;  // while the rail is dragged: pages loading mid-drag would shift everything
  const load = async (sentinel, older) => {
    const link = sentinel.dataset.href;
    if (!link || loading.has(sentinel) || paused) return;
    loading.add(sentinel);
    sentinel.textContent = older ? 'loading older messages…' : 'loading newer messages…';
    const url = new URL(link, location.origin);
    url.searchParams.set('fragment', '1');  // only the messages: no sidebar counts, rail or status to compute
    const doc = new DOMParser().parseFromString(await (await fetch(url.pathname + url.search)).text(), 'text/html');
    const items = [...doc.getElementById('messages').children];
    if (older) {
      const before = document.documentElement.scrollHeight;
      list.prepend(...items);
      ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));  // keep the view where it was
    } else {
      list.append(...items);
    }
    trim(older);
    const next = doc.getElementById(sentinel.id);
    sentinel.dataset.href = next ? next.dataset.href : '';
    sentinel.textContent = sentinel.dataset.href
      ? (older ? 'scroll up for older messages' : 'scroll down for newer messages')
      : (older ? 'beginning of the archive' : 'newest message');
    loading.delete(sentinel);
  };
  const watch = (id, older) => {
    const sentinel = document.getElementById(id);
    if (sentinel) new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) load(sentinel, older); },
                                           {rootMargin: '800px 0px'}).observe(sentinel);
  };
  watch('older-sentinel', true);
  watch('newer-sentinel', false);

  // While a sync runs (the status poll's kept-status event), every 10 s and once more when it ends: an end of the list
  // that is shown (its sentinel says "beginning of the archive" or "newest message") takes what the sync has read
  // beyond it, with the page's own note on what is still not loaded; cards whose file arrived are drawn again.
  // Scrolling and dragging go first: nothing changes while a page loads or the rail is dragged.
  const idsOf = el => [...(el.id && /^m[0-9]/.test(el.id) ? [el] : []), ...el.querySelectorAll('[id^="m"]')]
    .map(x => +x.id.slice(1)).filter(n => n);
  const fetchDoc = async link => new DOMParser().parseFromString(await (await fetch(link)).text(), 'text/html');
  const growEnd = async older => {
    const sentinel = document.getElementById(older ? 'older-sentinel' : 'newer-sentinel');
    if (!sentinel || sentinel.dataset.href || loading.has(sentinel) || paused) return;  // not this end: scrolling loads
    const shown = [...list.children].flatMap(idsOf);
    if (!shown.length) return;
    const edge = older ? Math.min(...shown) : Math.max(...shown);
    loading.add(sentinel);
    try {  // the page reaching past the edge, the edge included (its note on what is not loaded is about it)
      const doc = await fetchDoc(cursorLink(sentinel, older ? 'before' : 'after', older ? edge + 1 : edge - 1));
      const fresh = doc.getElementById('messages');
      if (!fresh) return;
      const have = new Set(shown);
      const items = [...fresh.children].filter(el => {
        const ids = idsOf(el);
        return ids.length ? !ids.some(id => have.has(id)) : older && el.classList.contains('gap');
      });
      if (older) {
        const before = document.documentElement.scrollHeight;
        if (list.firstElementChild?.classList.contains('gap')) list.firstElementChild.remove();  // the page's own now
        list.prepend(...items);
        ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));  // the view stays still
      } else {
        list.append(...items);
      }
      const next = doc.getElementById(sentinel.id);
      sentinel.dataset.href = next ? next.dataset.href : '';
      sentinel.textContent = sentinel.dataset.href
        ? (older ? 'scroll up for older messages' : 'scroll down for newer messages')
        : (older ? 'beginning of the archive' : 'newest message');
    } finally {
      loading.delete(sentinel);
    }
  };
  const redraw = async () => {  // cards whose file arrived: the stretch they are in, drawn again
    const stale = [...list.querySelectorAll('.msg[data-redraw]')].slice(0, 60);
    if (!stale.length || paused) return;
    const ids = stale.map(c => +c.id.slice(1));
    const link = new URL(location.href);
    ['before', 'after', 'skip'].forEach(k => link.searchParams.delete(k));
    link.searchParams.set('first', Math.min(...ids)); link.searchParams.set('last', Math.max(...ids));
    link.searchParams.set('fragment', '1');
    const doc = await fetchDoc(link.pathname + link.search);
    stale.forEach(card => {
      const fresh = doc.getElementById(card.id);
      if (fresh && fresh.classList.contains('msg')) card.replaceWith(fresh);
      else delete card.dataset.redraw;  // drawn elsewhere (a block's place): the next visit shows it
    });
  };
  const chatPage = location.pathname.match(/^[/]chat[/](-?[0-9]+)$/);
  let liveAt = 0, liveSyncing = false, liveBusy = false;
  document.addEventListener('kept-status', async e => {
    if (!chatPage || list.dataset.all || liveBusy) return;
    const own = (e.detail.chats || []).find(c => String(c.chat_id) === chatPage[1]);
    const syncing = Boolean(own && own.syncing), ended = liveSyncing && !syncing;
    liveSyncing = syncing;
    const due = ended || (syncing && Date.now() - liveAt > 10000);
    if (!due && !list.querySelector('.msg[data-redraw]')) return;
    liveBusy = true;
    try {
      if (due) {
        liveAt = Date.now();
        await growEnd(true);
        await growEnd(false);
      }
      await redraw();
    } catch (err) {
      // the viewer busy or gone: the next reading tries again
    } finally {
      liveBusy = false;
    }
  });

  // The address bar follows the message being read: reloading or sharing it opens the chat right there.
  // replaceState: no reload, no extra history entries; skipped while the opening position is still settling.
  let lastId = null;
  const followInUrl = card => {
    if (list.dataset.all) return;  // the timeline's address is a date cursor, not one chat's message
    const id = +card.id.slice(1);
    if (!id || id === lastId || pinned) return;
    lastId = id;
    const url = new URL(location.href);
    ['before', 'after', 'skip'].forEach(k => url.searchParams.delete(k));
    url.searchParams.set('before', +(card.dataset.pos || id) + 1);  // a block member: the page of the block's place
    url.hash = card.id;
    history.replaceState(null, '', url.pathname + url.search + url.hash);
  };

  // Timeline rail (Time Machine style): ticks grow near the pointer, a label floats beside them, and the period
  // being read is highlighted.
  const rail = document.getElementById('rail');
  const tip = document.getElementById('rail-tip');
  if (rail && tip) {
    let ticks = [...rail.querySelectorAll('.rail-tick')];
    let lines = ticks.map(t => t.querySelector('.rail-line'));
    let labels = ticks.map(t => t.querySelector('.rail-month'));  // only month starts have one
    window.addEventListener('rail-redrawn', () => {
      ticks = [...rail.querySelectorAll('.rail-tick')];
      lines = ticks.map(t => t.querySelector('.rail-line'));
      labels = ticks.map(t => t.querySelector('.rail-month'));
    });
    // While hovering, the tip glides with the pointer and only its text follows the nearest period; snapping to
    // packed ticks made it hop about (2026-12-14). Scrolling still puts it beside the period being read.
    // Two lines (the date, then the counts) in a box of steady width: one-day and several-day ticks alternate,
    // and a box sized to each text made its edge jump (2026-12-14). "2025-02-11 – 2025-02-13" reads "2025-02-11 – 13".
    // The period, then three fixed slots: only the numbers change as the pointer moves (labels never move or
    // turn singular, 2026-12-14). Anchored by its first line: a line of failed files grows downward.
    const make = (tag, className, textContent = '') => Object.assign(document.createElement(tag), {className, textContent});
    const slots = ['failed', 'pending', 'n'].map(key => {  // messages rightmost: always there, always in place
      const cell = make('span', 'tip-slot');
      const number = make('span', 'tip-num');
      cell.append(number, make('span', 'tip-word', {pending: 'pending', n: 'messages', failed: 'failed'}[key]));
      return {key, cell, number};
    });
    const tipDate = make('div', 'tip-date'), tipFailed = make('div', 'tip-failed');
    const row = make('div', 'tip-slots');
    row.append(...slots.map(s => s.cell));
    tip.replaceChildren(tipDate, row, tipFailed);
    // Sized to this rail: each number as wide as its largest value here, a column dropped when it is zero on every
    // tick, and the box as wide as its widest date with those columns, measured once (a worst-case box was wide
    // and sparse, 2026-12-14). Redone when the rail changes.
    const sizeTip = () => {
      const all = ticks.map(t => t.dataset);
      tip.style.width = 'max-content';
      slots.forEach(({key, cell, number}) => {
        cell.hidden = key !== 'n' && !all.some(d => +d[key] > 0);
        number.style.minWidth = Math.max(1, ...all.map(d => (+d[key] || 0).toLocaleString().length)) + 'ch';
        number.textContent = '';
      });
      const wasHidden = tip.hidden;
      tip.style.visibility = 'hidden';
      tip.hidden = false;
      tipFailed.textContent = '';
      let widest = 0;
      for (const when of new Set(all.map(d => d.when || d.start))) {
        tipDate.textContent = when;
        widest = Math.max(widest, tip.getBoundingClientRect().width);
      }
      tip.style.width = Math.ceil(widest) + 'px';
      tip.hidden = wasHidden;
      tip.style.visibility = '';
    };
    sizeTip();
    window.addEventListener('rail-redrawn', sizeTip);
    window.addEventListener('rail-counts', sizeTip);
    const showTip = (tick, text, y) => {
      const r = tick.getBoundingClientRect(), d = tick.dataset;
      tipDate.textContent = d.when || d.start;
      slots.forEach(({key, cell, number}) => {
        const value = +(d[key] || 0);
        number.textContent = value.toLocaleString();
        cell.classList.toggle('zero', !value);
      });
      tipFailed.textContent = d.failedNames || '';
      tip.style.top = (y ?? r.top + r.height / 2) + 'px';
      tip.hidden = false;
    };
    // Magnify the ticks around a height on the screen (the pointer, or the period being read); returns the
    // nearest tick.
    // Month labels never overlap. Which ones show is decided at rest, with room for the magnified size (1.5x), so
    // hovering never hides or reveals one ("hide and seek is not good while hovering", 2026-12-14).
    const declutter = () => {
      const placed = [];
      labels.map((l, i) => l && {l, i}).filter(Boolean)
        .forEach(({l, i}) => {
          const r = ticks[i].getBoundingClientRect(), middle = r.top + r.height / 2;
          const half = l.offsetHeight * 1.5 / 2 + 1;
          const clash = placed.some(p => middle - half < p.bottom && middle + half > p.top);
          l.classList.toggle('crowded', clash);
          if (!clash) placed.push({top: middle - half, bottom: middle + half});
        });
    };
    declutter();
    window.addEventListener('resize', () => declutter());
    window.addEventListener('rail-redrawn', () => declutter());
    const magnify = (y, centers) => {  // centers: tick middles measured once (while dragging)
      let nearest = null, best = Infinity;
      ticks.forEach((t, i) => {
        let middle = centers && centers[i];
        if (middle === undefined) { const r = t.getBoundingClientRect(); middle = r.top + r.height / 2; }
        const d = Math.abs(y - middle);
        const grow = Math.max(0, 1 - d / 90);  // like the Dock: the closer, the bigger
        lines[i].style.width = (12 + 30 * grow) + 'px';
        lines[i].style.opacity = 0.5 + 0.5 * grow;
        if (labels[i]) {  // like Time Machine: the dates near the pointer grow too
          labels[i].style.transform = `scale(${1 + 0.5 * grow})`;
          labels[i].style.color = grow > 0.5 ? 'var(--text)' : '';
        }
        if (d < best) { best = d; nearest = t; }
      });
      return nearest;
    };
    const relax = () => {
      lines.forEach(l => { l.style.width = ''; l.style.opacity = ''; });
      labels.forEach(l => { if (l) { l.style.transform = ''; l.style.opacity = ''; l.style.color = ''; } });
      tip.hidden = true;
    };
    let hovering = false, fade = null, scrolled = false;
    // The magnification rests on the period being read once the reader has scrolled; only its date label fades.
    const restOnCurrent = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current) return relax();
      const r = current.getBoundingClientRect();
      magnify(r.top + r.height / 2);
    };
    rail.addEventListener('mousemove', e => {
      hovering = true;
      clearTimeout(fade);
      const nearest = magnify(e.clientY);
      if (nearest) showTip(nearest, null, e.clientY);
    });
    rail.addEventListener('mouseleave', () => {
      hovering = false;
      tip.hidden = true;
      if (scrolled) restOnCurrent(); else relax();
    });
    window.addEventListener('rail-redrawn', () => { if (scrolled && !hovering) restOnCurrent(); });

    // Drag along the rail to scroll: the page follows live through the loaded days; let go over a day not loaded
    // yet and the page opens there. A plain click on a tick still jumps (Q33, 2026-12-14).
    let drag = null;
    const cardOn = tick => [...list.querySelectorAll('[data-day]')]
      .find(c => c.dataset.day >= tick.dataset.start && c.dataset.day <= tick.dataset.end);
    // Kept light so the rail keeps up with the pointer: ticks measured once per drag (the rail does not move),
    // one step per frame for the latest position only, and a scroll only when the day under the pointer changes
    // (every mouse event did all of it, and the work trailed behind, 2026-12-14).
    let frame = 0;
    const step = () => {
      frame = 0;
      if (!drag) return;
      const tick = magnify(drag.y, drag.centers);
      if (!tick) return;
      showTip(tick, null, drag.y);
      if (tick === drag.tick) return;
      drag.tick = tick;
      const card = cardOn(tick);
      if (card) ours(() => card.scrollIntoView({block: 'start'}));
      else showDay(tick);
    };
    // A day not loaded shows at once while dragging: a small page (DRAG_PAGE messages, fast to render) from that
    // day replaces the list. A short pause skips days swept past; a request overtaken by the pointer is dropped
    // (waiting for the release felt broken, 2026-12-14). Scrolling from there loads full pages again.
    const DRAG_PAGE = 20;
    let dayTimer = 0, dayRequest = null, wanted = null;
    const showDay = (tick, wait = 60) => {
      wanted = tick;
      clearTimeout(dayTimer);
      dayTimer = setTimeout(async () => {
        if (dayRequest) dayRequest.abort();
        dayRequest = new AbortController();
        const url = new URL(tick.href, location.origin);
        url.searchParams.set('limit', DRAG_PAGE);
        url.searchParams.set('fragment', '1');
        let doc;
        try {
          const response = await fetch(url.pathname + url.search, {signal: dayRequest.signal});
          doc = new DOMParser().parseFromString(await response.text(), 'text/html');
        } catch (e) { return; }  // overtaken: a newer day is on its way
        if (wanted !== tick || cardOn(tick)) return;
        list.replaceChildren(...doc.getElementById('messages').children);
        ['older-sentinel', 'newer-sentinel'].forEach(id => {  // scrolling on from here continues from this day
          const mine = document.getElementById(id), theirs = doc.getElementById(id);
          if (mine && theirs) { mine.dataset.href = theirs.dataset.href; mine.textContent = theirs.textContent; }
        });
        const first = cardOn(tick) || list.firstElementChild;
        if (first) ours(() => first.scrollIntoView({block: 'start'}));
      }, wait);
    };
    rail.addEventListener('pointerdown', e => {
      if (e.button !== 0 || e.target.closest('.rail-now')) return;
      drag = {startY: e.clientY, y: e.clientY, moved: false, tick: null,
              centers: ticks.map(t => { const r = t.getBoundingClientRect(); return r.top + r.height / 2; })};
      rail.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    rail.addEventListener('pointermove', e => {
      if (!drag) return;
      if (!drag.moved && Math.abs(e.clientY - drag.startY) < 4) return;  // a click, so far
      if (!drag.moved) {
        drag.moved = true;
        rail.classList.add('dragging');
        hovering = true;
        paused = true;
      }
      drag.y = e.clientY;
      if (!frame) frame = requestAnimationFrame(step);
    });
    const resumeLoading = () => {  // pages near either end that would have loaded during the drag load now
      paused = false;
      [['older-sentinel', true], ['newer-sentinel', false]].forEach(([id, older]) => {
        const sentinel = document.getElementById(id), r = sentinel && sentinel.getBoundingClientRect();
        if (r && r.bottom > -800 && r.top < window.innerHeight + 800) load(sentinel, older);
      });
    };
    const endDrag = e => {
      if (!drag) return;
      const {moved, tick} = drag;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
      if (!moved) {  // a click: the tick under the pointer opens its day, as a link would
        const clicked = document.elementFromPoint(e.clientX, e.clientY)?.closest('.rail-tick');
        if (clicked) location.href = clicked.href;
        return;
      }
      if (tick && !cardOn(tick)) showDay(tick, 0);  // not shown yet: right away, in place
    };
    rail.addEventListener('pointerup', endDrag);
    rail.addEventListener('pointercancel', () => {
      const moved = drag && drag.moved;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
    });
    rail.addEventListener('click', e => {  // pointer clicks are handled above; Enter on a focused tick still opens it
      if (e.detail && e.target.closest('.rail-tick')) e.preventDefault();
    });
    const showWhereWeAre = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current || hovering) return;
      scrolled = true;
      restOnCurrent();
      showTip(current);
      clearTimeout(fade);
      fade = setTimeout(() => { if (!hovering) tip.hidden = true; }, 1500);
    };
    let ticking = false;
    const mark = () => {
      ticking = false;
      const probe = window.innerHeight / 3;
      const card = [...list.querySelectorAll('[data-day]')].find(c => c.getBoundingClientRect().bottom > probe);
      if (!card) return;
      const day = card.dataset.day;
      ticks.forEach(t => t.classList.toggle('current', t.dataset.start <= day && day <= t.dataset.end));
      // The band: every period with a message on screen, like a scrollbar's thumb.
      const onScreen = [...list.querySelectorAll('[data-day]')].filter(c => {
        const r = c.getBoundingClientRect();
        return r.bottom > topBar.offsetHeight && r.top < window.innerHeight;
      }).map(c => c.dataset.day);
      if (onScreen.length) {
        const first = onScreen.reduce((a, b) => a < b ? a : b), last = onScreen.reduce((a, b) => a > b ? a : b);
        ticks.forEach(t => t.classList.toggle('in-view', t.dataset.start <= last && t.dataset.end >= first));
      }
      followInUrl(card);
      // Show where we are once the reader scrolls, or right away when they came to a chosen place
      // (a rail day, a search hit, an errors-page link); a plain opening at the newest message stays calm.
      if (!pinned || mode === 'after' || target) showWhereWeAre();
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(mark); } });
    mark();
  }

  // Blocks (D023): drag a message's handle onto another message to join them, out of a block to detach;
  // Shift+click selects a range of handles, Ctrl+click one more; the bar drags a whole block, its scissors break
  // it up. Every change can be undone from the notice or with Ctrl+Z.
  const token = document.querySelector('meta[name="kept-token"]')?.content;
  const chatMatch = location.pathname.match(/^[/]chat[/](-?[0-9]+)$/);
  if (token && chatMatch) {
    const chat = +chatMatch[1];
    const note = document.createElement('div');
    note.id = 'toast';
    note.hidden = true;
    document.body.append(note);
    let noteTimer = null, noteActions = {};
    const notify = (text, actions = {}, ms = 0) => {
      clearTimeout(noteTimer);
      noteActions = actions;
      note.replaceChildren(Object.assign(document.createElement('span'), {textContent: text}),
        ...Object.keys(actions).map(name => Object.assign(document.createElement('button'), {type: 'button', textContent: name})));
      note.hidden = !text;
      if (ms) noteTimer = setTimeout(() => { note.hidden = true; }, ms);
    };
    note.addEventListener('click', e => {
      const button = e.target.closest('button');
      if (button && noteActions[button.textContent]) noteActions[button.textContent]();
    });

    // A change reloads the page at the message it concerns; the notice survives the reload.
    const post = async body => {
      let data = {};
      try {
        const response = await fetch('/api/blocks', {method: 'POST', body: JSON.stringify({chat_id: chat, ...body}),
                                                     headers: {'Content-Type': 'application/json', 'X-Token': token}});
        data = await response.json();
        if (!response.ok) return notify('⚠ ' + (data.error || response.status), {}, 6000);
      } catch (e) { return notify('⚠ the viewer did not answer', {}, 6000); }
      if (!data.changed) return notify(data.message || 'nothing changed', {}, 2500);
      selected = [];
      await refreshInPlace(body.target, body.messages || []);
      if (data.undo) notify('Undone', {}, 3000);
      else notify(data.message.charAt(0).toUpperCase() + data.message.slice(1), {'Undo': undo}, 8000);
    };
    const undo = () => post({action: 'undo'});

    // After a change, fetch the stretch already loaded and swap it in, holding the view still: the card dropped
    // onto stays where it was on screen, else the first card that was in view (a reload jumped to the block's
    // anchor, which looked random, 2026-12-14).
    const span = el => el.dataset.first ? [+el.dataset.first, +el.dataset.last]
      : [...(el.id ? [el] : []), ...el.querySelectorAll('[id^="m"]')].map(x => +x.id.slice(1)).filter(n => n);
    const refreshInPlace = async (target, moving) => {
      if (!list.firstElementChild) return location.reload();
      const top = topBar.offsetHeight;
      const inView = [...list.querySelectorAll('.msg[id^="m"], .moved')].filter(el => {
        const r = el.getBoundingClientRect();
        return r.bottom > top && r.top < window.innerHeight && !moving.includes(+el.id.slice(1));
      });
      const anchors = [...(target ? [document.getElementById('m' + target)] : []), ...inView]
        .filter(Boolean).map(el => ({id: el.id, top: el.getBoundingClientRect().top}));
      const url = new URL(location.href);
      ['before', 'after', 'skip'].forEach(k => url.searchParams.delete(k));
      url.searchParams.set('first', Math.min(...span(list.firstElementChild)));
      url.searchParams.set('last', Math.max(...span(list.lastElementChild)));
      url.searchParams.set('fragment', '1');
      const doc = new DOMParser().parseFromString(await (await fetch(url.pathname + url.search)).text(), 'text/html');
      list.replaceChildren(...doc.getElementById('messages').children);
      const kept = anchors.find(a => document.getElementById(a.id));
      if (kept) ours(() => window.scrollBy(0, document.getElementById(kept.id).getBoundingClientRect().top - kept.top));
      const changed = target && document.getElementById('m' + target);
      const shown = changed && (changed.closest('.block') || changed);
      if (shown) { shown.classList.remove('flash'); void shown.offsetWidth; shown.classList.add('flash'); }
    };

    let selected = [], lastClicked = null;
    const handleIds = () => [...list.querySelectorAll('.handle')].map(h => +h.dataset.id);
    const inOrder = () => handleIds().filter(id => selected.includes(id));
    const showSelection = () => {
      list.querySelectorAll('.msg.selected').forEach(m => m.classList.remove('selected'));
      selected.forEach(id => document.getElementById('m' + id)?.classList.add('selected'));
      if (!selected.length) return notify('');
      const n = selected.length, actions = {};
      if (n > 1) actions['Join'] = () => {
        const [first, ...rest] = inOrder();
        post({action: 'join', messages: rest, target: first, place: 'after'});
      };
      actions['Detach'] = () => post({action: 'detach', messages: inOrder()});
      actions['Clear'] = () => { selected = []; showSelection(); };
      notify(`${n} message${n === 1 ? '' : 's'} selected`, actions);
    };
    // A click on a message's pinned header band (not on its links) or on a block's pill goes back to its top,
    // like GitHub's sticky file headers.
    const toTopOf = el => {
      const chatHead = document.querySelector('.chat-head');
      const below = topBar.offsetHeight + (chatHead ? chatHead.offsetHeight : 0) + (el.classList.contains('block') ? 16 : 4);
      window.scrollBy({top: el.getBoundingClientRect().top - below, behavior: 'smooth'});
    };
    list.addEventListener('click', e => {
      const pill = e.target.closest('.block-handle');
      if (pill) return toTopOf(pill.closest('.block'));
      const band = e.target.closest('.msg-top');
      if (band && !e.target.closest('a, button')) return toTopOf(band.closest('.msg'));
    });
    list.addEventListener('click', e => {  // per-message view choices and the way back from a split
      const fold = e.target.closest('.msg-collapse'), hide = e.target.closest('.msg-hide');
      const back = e.target.closest('.rejoin'), peek = e.target.closest('.collapsed-line');
      const reveal = e.target.closest('.block-hidden');
      if (fold) return post({action: 'collapse', messages: [+fold.dataset.id],
                             value: !fold.closest('.msg').classList.contains('collapsed')});
      if (hide) return post({action: 'hide', messages: [+hide.dataset.id],
                             value: !hide.closest('.msg').classList.contains('hidden-part')});
      if (back) return post({action: back.dataset.scope === 'group' ? 'rejoin-group' : 'rejoin',
                             messages: [+back.dataset.id]});
      if (peek) return peek.closest('.msg').classList.toggle('peek');  // a look, not remembered
      if (reveal) return reveal.closest('.block').classList.toggle('show-hidden');
    });
    list.addEventListener('click', e => {
      const cut = e.target.closest('.part-cut');
      if (cut) return post({action: 'detach', messages: [+cut.dataset.id]});
      const handle = e.target.closest('.handle');
      if (handle) {
        e.preventDefault();
        const id = +handle.dataset.id;
        if (e.shiftKey && lastClicked !== null) {
          const all = handleIds(), a = all.indexOf(lastClicked), b = all.indexOf(id);
          if (a >= 0 && b >= 0) selected = [...new Set([...selected, ...all.slice(Math.min(a, b), Math.max(a, b) + 1)])];
        } else if (e.ctrlKey || e.metaKey) {
          selected = selected.includes(id) ? selected.filter(x => x !== id) : [...selected, id];
        } else {
          selected = selected.length === 1 && selected[0] === id ? [] : [id];
        }
        lastClicked = id;
        return showSelection();
      }
      const scissors = e.target.closest('.block-break');
      if (scissors) {
        const block = scissors.closest('.block');
        const members = block.dataset.members.split(',').map(Number);
        const automatic = ['auto', 'dup', 'reply'].some(k => block.classList.contains(k));
        return post({action: automatic ? 'break' : 'detach', messages: members});
      }
      const opener = e.target.closest('.moved .open-here');  // a placeholder: its message opened right here
      if (opener) {
        e.preventDefault();
        const box = opener.closest('.moved');
        const shown = box.querySelector('.opened');
        const open = !(shown && !shown.hidden);
        opener.setAttribute('aria-expanded', String(open));
        opener.querySelector('.arrow').textContent = open ? '▾' : '▸';
        if (shown) { shown.hidden = !open; return; }
        const holder = Object.assign(document.createElement('div'), {className: 'opened', textContent: 'loading…'});
        box.append(holder);
        fetch(`/message/${opener.dataset.chat}/${opener.dataset.message}/card`).then(r => r.text()).then(text => {
          const card = new DOMParser().parseFromString(text, 'text/html').querySelector('.msg');
          if (!card) { holder.textContent = 'not in the archive'; return; }
          card.removeAttribute('id');  // the same message may be on the page in its block: one id, one place
          card.classList.add('opened-copy');
          holder.replaceChildren(card);
        }).catch(() => { holder.textContent = 'the viewer cannot be reached'; });
        return;
      }
      const jump = e.target.closest('a.jump');  // a placeholder: go to its block, right here when it is loaded
      const there = jump && document.getElementById(jump.dataset.target);
      if (there) {
        e.preventDefault();
        there.scrollIntoView({block: 'center', behavior: 'smooth'});
        there.classList.remove('flash');
        void there.offsetWidth;
        there.classList.add('flash');
      }
    });
    document.addEventListener('keydown', e => {
      if (e.target.closest && e.target.closest('input, textarea')) return;
      if (e.key === 'Escape' && selected.length) { selected = []; showSelection(); }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); }
    });

    let dragging = null;
    const dropPlace = (card, y) => {
      const r = card.getBoundingClientRect();
      return y < r.top + r.height / 2 ? 'before' : 'after';
    };
    const unmark = () => list.querySelectorAll('.drop-before, .drop-after')
      .forEach(c => c.classList.remove('drop-before', 'drop-after'));
    const cardAt = e => e.target instanceof Element ? e.target.closest('#messages .msg') : null;
    list.addEventListener('dragstart', e => {
      const whole = e.target.closest('.block-handle'), one = e.target.closest('.handle');
      if (!whole && !one) return;
      if (whole) dragging = whole.closest('.block').dataset.members.split(',').map(Number);
      else {
        const id = +one.dataset.id;
        dragging = selected.includes(id) && selected.length > 1 ? inOrder() : [id];
      }
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', dragging.join(','));
      const shown = whole ? whole.closest('.block') : one.closest('.msg');
      e.dataTransfer.setDragImage(shown, Math.max(0, shown.offsetWidth - 30), 16);
      if (dragging.length > 1) notify(`moving ${dragging.length} messages: drop on a message to join, elsewhere to detach`);
    });
    document.addEventListener('dragover', e => {
      if (!dragging) return;
      e.preventDefault();
      unmark();
      const card = cardAt(e);
      if (card && !dragging.includes(+card.id.slice(1))) card.classList.add('drop-' + dropPlace(card, e.clientY));
      if (e.clientY < topBar.offsetHeight + 60) window.scrollBy(0, -20);  // drag towards an edge to scroll
      else if (e.clientY > window.innerHeight - 60) window.scrollBy(0, 20);
    });
    document.addEventListener('drop', e => {
      if (!dragging) return;
      e.preventDefault();
      const moving = dragging, card = cardAt(e);
      dragging = null;
      unmark();
      if (!card) return post({action: 'detach', messages: moving});
      const target = +card.id.slice(1);
      if (!moving.includes(target)) post({action: 'join', messages: moving, target, place: dropPlace(card, e.clientY)});
    });
    document.addEventListener('dragend', () => { dragging = null; unmark(); });
  }
}
// Tags of your own on a card (D056): "+ tag" opens a field suggesting the tags already used (yours first, then
// hashtags), Enter adds, Esc cancels; × removes one. The sidebar's "My tags" follows without a reload.
(() => {
  const token = (document.querySelector('meta[name="kept-token"]') || {}).content || '';
  let names = null;
  const datalist = () => document.getElementById('tag-options') ||
    document.body.appendChild(Object.assign(document.createElement('datalist'), {id: 'tag-options'}));
  const fill = () => datalist().replaceChildren(...(names || []).map(n => Object.assign(document.createElement('option'), {value: n})));
  const suggest = async () => {
    if (names) return;
    try { names = (await (await fetch('/api/tag-names')).json()).names || []; } catch (err) { names = []; }
    fill();
  };
  const send = async (box, tag, add) => {
    try {
      const response = await fetch('/api/tags', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Token': token},
        body: JSON.stringify({chat_id: +box.dataset.chat, message_id: +box.dataset.id, tag, add})});
      const data = await response.json();
      return response.ok ? data : {error: data.error || String(response.status)};
    } catch (err) { return {error: 'the viewer did not answer'}; }
  };
  const sidebar = data => {
    const nav = document.getElementById('tags');
    if (!nav) return;
    let link = [...nav.querySelectorAll('a.tag')].find(a => a.dataset.key === data.key);
    if (!data.count) { if (link) link.remove(); return; }
    if (!link) {
      let section = [...nav.querySelectorAll('.tag-section')].find(s => (s.querySelector('.tag-title') || {}).textContent === 'My tags');
      if (!section) {
        section = Object.assign(document.createElement('div'), {className: 'tag-section'});
        section.append(Object.assign(document.createElement('div'), {className: 'tag-title', textContent: 'My tags'}));
        const first = nav.querySelector('.tag-section');
        if (first) nav.insertBefore(section, first); else nav.append(section);
      }
      link = Object.assign(document.createElement('a'), {className: 'tag', href: data.href, title: data.label});
      link.dataset.key = data.key;
      link.dataset.name = data.name;
      const name = Object.assign(document.createElement('span'), {className: 'tag-name'});
      name.append(Object.assign(document.createElement('span'), {className: 'tag-icon', textContent: '🏷'}),
                  Object.assign(document.createElement('span'), {className: 'tag-text', textContent: data.name}));
      link.append(name, Object.assign(document.createElement('span'), {className: 'tag-count'}));
      section.append(link);
    }
    link.querySelector('.tag-count').textContent = data.count.toLocaleString('en-US');
  };
  const chip = data => {
    const span = Object.assign(document.createElement('span'), {className: 'mtag custom'});
    span.dataset.key = data.key;
    span.append(Object.assign(document.createElement('a'), {className: 'mtag-link', href: data.href,
                                                            textContent: data.label, title: 'show only the messages tagged ' + data.label}),
                Object.assign(document.createElement('button'), {type: 'button', className: 'mtag-remove',
                                                                 textContent: '\u00d7', title: 'remove the tag ' + data.name}));
    return span;
  };
  document.addEventListener('click', async e => {
    const add = e.target.closest && e.target.closest('.mtag-add');
    const remove = e.target.closest && e.target.closest('.mtag-remove');
    if (!add && !remove) return;
    e.preventDefault();
    e.stopPropagation();
    const box = (add || remove).closest('.msg-tags');
    if (remove) {
      const span = remove.closest('.mtag');
      const data = await send(box, span.dataset.key.slice(4), false);
      if (data.error) { remove.title = '\u26a0 ' + data.error; return; }
      span.remove();
      sidebar(data);
      return;
    }
    const input = Object.assign(document.createElement('input'), {type: 'text', className: 'mtag-input',
                                                                  placeholder: 'new or existing tag'});
    input.setAttribute('list', 'tag-options');
    input.setAttribute('aria-label', 'a tag for this message');
    add.hidden = true;
    box.append(input);
    input.focus();
    suggest();
    const close = () => { input.remove(); add.hidden = false; };
    input.addEventListener('input', () => input.setCustomValidity(''));
    input.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== input) close(); }, 200));
    input.addEventListener('keydown', async k => {
      if (k.key === 'Escape') { k.preventDefault(); close(); return; }
      if (k.key !== 'Enter' || !input.value.trim()) return;
      k.preventDefault();
      const data = await send(box, input.value, true);
      if (data.error) { input.setCustomValidity(data.error); input.reportValidity(); return; }
      if (!box.querySelector(`.mtag[data-key="${CSS.escape(data.key)}"]`))
        box.insertBefore(chip(data), box.querySelector('.mtag:not(.custom)') || add);
      sidebar(data);
      if (names && !names.includes(data.name)) { names.unshift(data.name); fill(); }
      close();
    });
  }, true);
})();

// The chat's switch for AI assistants (D059): one click shares the chat with the MCP server, or stops.
document.addEventListener('click', async e => {
  const button = e.target.closest && e.target.closest('.share-switch');
  if (!button) return;
  const token = (document.querySelector('meta[name="kept-token"]') || {}).content || '';
  const shared = button.dataset.on !== '1';
  try {
    const response = await fetch('/api/chat-share', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Token': token},
      body: JSON.stringify({chat_id: +button.dataset.chat, shared})});
    const data = await response.json();
    if (!response.ok) { button.title = '\u26a0 ' + (data.error || response.status); return; }
  } catch (err) { button.title = '\u26a0 the viewer did not answer'; return; }
  button.dataset.on = shared ? '1' : '0';
  button.classList.toggle('on', shared);
  button.textContent = '🤖 ' + (shared ? 'shared with AI' : 'not shared with AI');
});
"""


# Changes (blocks) need this token, which only pages served by this viewer carry; with the Host check, other sites
# and DNS-rebinding pages can neither read the archive nor change it.
WRITE_TOKEN = secrets.token_urlsafe(24)


# The frontend's modules (60-FRONTEND, Q74): vendored Lit and Web Awesome and our components, served from the package
# at /static/; one import map names them, so a component imports "lit" or "@kept/..." and every page reuses them.
STATIC_DIR = Path(__file__).resolve().parent / "web"
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
                ".woff2": "font/woff2", ".json": "application/json; charset=utf-8"}
IMPORT_MAP = {"imports": {
    "lit": "/static/vendor/lit/index.js", "lit/": "/static/vendor/lit/",
    "lit-html": "/static/vendor/lit-html/lit-html.js", "lit-html/": "/static/vendor/lit-html/",
    "lit-element/": "/static/vendor/lit-element/",
    "@lit/reactive-element": "/static/vendor/@lit/reactive-element/reactive-element.js",
    "@lit/reactive-element/": "/static/vendor/@lit/reactive-element/",
    "webawesome/": "/static/vendor/webawesome/", "@kept/": "/static/components/"}}
# Pages load nothing from elsewhere: scripts, styles, pictures, fonts and requests stay on this viewer (data: for the
# icons Web Awesome draws inline; inline scripts and styles because the older pages are built that way).
# The chat header folded (its button, remembered in this browser): set before the first paint, so it never jumps
HEAD_FOLD = ("<script>try{if(localStorage.getItem('kept.headFolded')==='1'){const h=document.currentScript"
             ".previousElementSibling;h.classList.add('folded');h.querySelector('.head-fold').setAttribute("
             "'aria-expanded','false');h.querySelectorAll('kept-progress').forEach(p=>p.setAttribute('compact',''))}}"
             "catch(e){}</script>")

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self' data:; "
       "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def _components_head() -> str:
    """What a page built from components needs in its head: the import map, Web Awesome's theme, the shared setup."""
    return (f'<script type="importmap">{json.dumps(IMPORT_MAP)}</script>'
            '<link rel="stylesheet" href="/static/vendor/webawesome/styles/themes/default.css">'
            '<script type="module" src="/static/components/base.js"></script>')


def page(title: str, body: str, query: str = "", components: bool = True) -> bytes:
    root = ' data-webawesome="/static/vendor/webawesome"' if components else ""
    return f"""<!doctype html><html lang="en"{root}><head><meta charset="utf-8"><meta name="kept-token" content="{WRITE_TOKEN}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · Kept</title>
{_components_head() if components else ""}<style>{CSS}</style></head><body>
<header><a class="home" href="/">Kept</a><a class="settings-link" href="/settings" title="Settings">⚙ Settings</a><a class="settings-link" href="/jobs" title="start, follow and stop jobs: sync, links, offline steps, verify">▶ Jobs</a><a class="settings-link" href="/doctor" title="what is missing in the archive, and fix it">🩺 Doctor</a><a class="settings-link" href="/secrets" title="passwords, keys and cookies of the accounts Kept uses, sealed">🔐 Secrets</a>
<form action="/search"><input name="q" value="{esc(query)}" placeholder="Search messages, captions, link previews"
 autofocus><button>Search</button></form></header>
<main>{body}</main><script>const BADGE_TIPS = {json.dumps(BADGE_TIPS)};
{SCRIPT}</script></body></html>""".encode("utf-8")


def capture_parts(message: dict[str, Any], caps: list[sqlite3.Row], media_url,
                  score=None, archived=None) -> tuple[str | None, list[render.Variant], str, int]:
    """(link to the archived Instant View of the message's own preview, preview variants for tabs, notes, index of
    the best tab: a playable video beats a photo, more pixels beat fewer, the newest capture wins a tie)."""
    content = message.get("content") or {}
    own = content.get("link_preview") or {}
    text_message = content.get("@type") == "messageText"  # media captions never show previews
    dead = dead_posts(caps)  # marked in the header instead of a note
    # Telegram's preview is asked for the clean link and the link as shared: one "no preview" note per link, none
    # when either had a preview; an identical second preview is not shown twice
    previewed = {links.clean_url(c["url"]) for c in caps if c["kind"] == "link_preview" and c["status"] == "ok"}
    noted: set[str] = set()
    seen = {_preview_key(own)} if own else set()
    translated: set[int] = set()  # indexes of translation tabs: never opened first on a tie
    iv_by_url = {c["url"]: f"/iv/{c['id']}" for c in caps if c["kind"] == "instant_view" and c["status"] == "ok"}
    posts = {c["url"] for c in caps if c["kind"] == "message_link"}  # loaded as posts: no "no preview" note
    # the message's own files (not its preview's): a capture carrying one of them says so instead of showing it again
    itself = {k: v for k, v in content.items() if k != "link_preview"}
    shown = {url for ref in files.files_in(itself) if (url := media_url(ref.unique_id))}
    card_of = lambda preview, iv=None: render.link_preview(preview, media_url, iv, shown)
    variants: list[render.Variant] = []
    scores = [score(own, media_url) if score and own else (0, 0)] if own else []
    notes = []
    # The tabs under the text are of the post's main link: the one Telegram shows a preview of, else the first one
    # captured. Every other link (Q93) gets its own row of tabs below, under its address.
    main = links.clean_url(own["url"]) if own.get("url") else next(
        (links.clean_url(c["source_url"]) for c in caps
         if c["kind"] in ("link_preview", "mirror_preview") and c["status"] == "ok"), "")
    others: dict[str, list[render.Variant]] = {}
    main_mirror = links.mirror_of(main) if main else None  # older captures name the mirror as their link

    def other(c) -> bool:
        source = links.clean_url(c["source_url"])
        return (c["kind"] in ("link_preview", "mirror_preview", "translation") and bool(main) and source != main
                and source != main_mirror)

    for c in caps:
        if other(c) and c["status"] == "ok" and (text_message or c["kind"] != "link_preview"):
            if c["kind"] == "translation" and _says_nothing_new(render.raw_json(c["raw"]), own, caps):
                continue
            preview = render.raw_json(c["raw"])
            if c["kind"] == "link_preview":
                if _preview_key(preview) in seen:
                    continue  # the clean link and the link as shared: one preview
                seen.add(_preview_key(preview))
            name = {"link_preview": "Telegram", "translation": c["detail"] or "translation"}.get(
                c["kind"], c["detail"] or urlsplit(c["url"]).hostname or "mirror")
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))
            others.setdefault(links.clean_url(c["source_url"]), []).append(
                (name, card, f"{c['url']} · captured {c['captured_at'][:10]}"))
            continue
        day = esc(c["captured_at"][:10])
        ok, gone = c["status"] == "ok", c["status"] == "unavailable"
        if c["kind"] == "mirror_preview" and ok:
            preview = render.raw_json(c["raw"])
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))
            name = c["detail"] or urlsplit(c["url"]).hostname or "mirror"  # rule name; older captures: the host
            variants.append((name, card, f"{c['url']} · captured {c['captured_at'][:10]}"))
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "mirror_preview" and gone and links.clean_url(c["source_url"]) in dead:
            continue
        elif c["kind"] == "mirror_preview" and gone:
            notes.append(f'<div class="capture none">No mirror preview: Telegram has none for {esc(c["url"])} '
                         f'(checked on {day})</div>')
        elif c["kind"] == "translation" and ok and _says_nothing_new(render.raw_json(c["raw"]), own, caps):
            continue  # FxEmbed added no translation (the post is in that language already)
        elif c["kind"] == "translation" and ok:
            preview = render.raw_json(c["raw"])
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))
            translated.add(len(scores))
            variants.append((c["detail"] or "translation", card, f"translated by FxEmbed: {c['url']} · captured "
                                                                  f"{c['captured_at'][:10]}"))
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "translation":
            continue  # none: the tabs without it say enough
        elif c["kind"] == "thread" and ok:
            posts = render.raw_json(c["raw"]).get("posts") or []
            if len(posts) > 1:
                shown = {k["url"]: k for k in caps if k["kind"] == "thread_post" and k["status"] == "ok"}
                notes.append(thread_box(posts, c["source_url"], shown, media_url, iv_by_url))
        elif c["kind"] == "captions" and ok:
            notes.append(captions_box(render.raw_json(c["raw"])))
        elif c["kind"] in ("thread", "thread_post", "captions"):
            continue
        elif c["kind"] == "story" and ok:
            notes.append(story_card(render.raw_json(c["raw"]), media_url, c["captured_at"]))
        elif c["kind"] == "story" and gone:
            notes.append(f'<div class="capture none">🚫 The story is gone: Telegram no longer has it (checked on '
                         f'{day})</div>')
        elif c["kind"] == "link_preview" and not text_message and ok:  # a caption's link: Telegram shows none
            preview = render.raw_json(c["raw"])
            if _preview_key(preview) in seen:
                continue  # the same preview from the clean link and the link as shared
            seen.add(_preview_key(preview))
            notes.append(f'<div class="caption-preview" title="Telegram shows no preview for a link in a caption; '
                         f'this one was asked for on {day}">'
                         f'{card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))}'
                         f'</div>')
        elif c["kind"] == "link_preview" and not text_message:
            continue
        elif c["kind"] == "link_preview" and ok:
            preview = render.raw_json(c["raw"])
            own_files = {f.unique_id for f in files.files_in(own)}
            if own and not any(f.unique_id not in own_files for f in files.files_in(preview)):
                continue  # Telegram now: only when it brings new media
            if _preview_key(preview) in seen:
                continue  # the same preview from the clean link and the link as shared
            seen.add(_preview_key(preview))
            shared = " · as shared" if c["url"] != links.clean_url(c["url"]) else ""
            name, tip = (("Telegram now", "Telegram's preview as of") if own else ("Built later", "preview built on"))
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))
            variants.append((name + shared, card, f"{tip} {c['captured_at'][:10]} for {c['url']}"))
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "message_link" and ok:
            notes.append(linked_post(render.raw_json(c["raw"]), c["url"], media_url, c["captured_at"], archived))
        elif c["kind"] == "message_link" and gone:
            why = esc(c["detail"] or "Telegram has nothing")
            notes.append(f'<div class="capture none">Linked post not available: {why} (checked on {day})</div>')
        elif c["kind"] == "link_preview" and not own and gone and (
                c["url"] in posts or links.clean_url(c["url"]) in dead.keys() | previewed | noted):
            continue
        elif c["kind"] == "link_preview" and not own and gone:
            noted.add(links.clean_url(c["url"]))
            notes.append(f'<div class="capture none">No preview: Telegram has none for '
                         f'{esc(c["url"]) if main else "this link"} (checked on {day})</div>')
        elif c["kind"] == "instant_view" and gone and own.get("url") == c["url"]:
            notes.append(f'<div class="capture gone">Instant View no longer available (checked on {day})</div>')
    for link, items in others.items():  # each further link of the post: its address, then its tabs
        shown = urlsplit(link)
        notes.append(f'<div class="link-more"><a class="link-more-head" href="{esc(render.safe_url(link) or "")}" '
                     f'target="_blank" rel="noopener noreferrer" title="{esc(link)}">🔗 {esc(shown.hostname or "")}'
                     f'{esc(shown.path if len(shown.path) <= 60 else shown.path[:59] + "…")}</a>'
                     f'{render.tabs([(n, h) for n, h, _ in items], 0, "link-more-tabs", [t for *_, t in items])}</div>')
    best = (max(range(len(scores)), key=lambda i: (scores[i], i not in translated, i))  # ties: the later capture,
            if scores else 0)                                                            # never a translation
    return iv_by_url.get(own.get("url", "")), variants, "".join(notes), best


def _says_nothing_new(translated: dict[str, Any], own: dict[str, Any], caps: list[sqlite3.Row]) -> bool:
    """A translation preview whose description is the original's: FxEmbed had nothing to translate."""
    said = ((translated.get("description") or {}).get("text") or "").strip()
    originals = [own] + [render.raw_json(c["raw"]) for c in caps
                         if c["kind"] == "mirror_preview" and c["status"] == "ok" and c["raw"]]
    return bool(said) and any(said == ((p.get("description") or {}).get("text") or "").strip() for p in originals)


def _preview_key(preview: dict[str, Any]) -> tuple:
    """What makes two previews the same to look at: the title and the files."""
    return preview.get("title") or "", frozenset(f.unique_id for f in files.files_in(preview))


def dead_posts(caps: list[sqlite3.Row]) -> dict[str, tuple[str, str]]:
    """clean link -> (previewer asked, day) for posts gone for good: a previewer that shows any post that exists
    (a mirror, FixupX) had nothing for it, and none has had anything since. A link as shared (with a tracker) does
    not count: Telegram may answer it from an old cache."""
    dead: dict[str, tuple[str, str]] = {}
    alive: set[str] = set()
    for c in caps:
        if c["kind"] == "mirror_preview":
            post = links.clean_url(c["source_url"])
        elif c["kind"] == "link_preview" and links.on_previewer(c["url"]) and c["url"] == links.clean_url(c["url"]):
            post = links.clean_url(c["url"])
        else:
            continue
        if c["status"] == "ok":
            alive.add(post)
        elif c["status"] == "unavailable":
            dead[post] = (urlsplit(c["url"]).hostname or "a previewer", c["captured_at"][:10])
    return {post: why for post, why in dead.items() if post not in alive}


def dead_mark(dead: dict[str, tuple[str, str]]) -> str:
    """The header's mark on a message linking to deleted posts, with the why in its tooltip."""
    lines = [f"{post}: {host} had nothing for it on {day}" for post, (host, day) in dead.items()]
    tip = ("Deleted (or its account went private or was suspended): these sites show any post that exists. "
           "It cannot be recovered; what is archived here is all there is, and it is not asked about again.\n\n"
           + "\n".join(lines))
    word = "post deleted" if len(dead) == 1 else f"{len(dead)} posts deleted"
    return f'<span class="dead-post" title="{esc(tip)}">🚫 {word}</span>'


def nothing_left(message: dict[str, Any], caps: list[sqlite3.Row]) -> bool:
    """Every link of the message is to a deleted post, and nothing else is there: no text besides the links, no
    preview of its own (a historical preview keeps it open), nothing captured. Such a card starts collapsed."""
    content = message.get("content") or {}
    if content.get("@type") != "messageText" or content.get("link_preview"):
        return False
    urls = links.urls_of(message)
    dead = dead_posts(caps)
    if not urls or any(links.clean_url(u) not in dead for u in urls):
        return False
    if any(c["status"] == "ok" for c in caps):  # an old cached preview of the link as shared, say
        return False
    text = (content.get("text") or {}).get("text") or ""
    for url in urls:
        text = text.replace(url, "")
    return not text.strip()


def captions_box(captured: dict[str, Any]) -> str:
    """X's captions of the linked post's video, folded: what is said in it, searchable."""
    parts = []
    for video in captured.get("videos") or []:
        for track in video.get("tracks") or []:
            if not (track.get("text") or "").strip():
                continue
            label = track.get("label") or track.get("language") or "captions"
            parts.append(f'<details class="picture-text"><summary>💬 Captions · {esc(label)}</summary>'
                         f'<div class="text">{esc(track["text"])}</div></details>')
    return "".join(parts)


def thread_box(posts: list[dict[str, Any]], url: str, previews: dict[str, Any], media_url, iv_by_url) -> str:
    """An X thread under the post: the author's other posts in order, each as Telegram's preview of it (with its
    media) when one was captured, else its text from FxEmbed."""
    from kept.sources.x import threads
    focal = threads.post_id(url)
    who = posts[0]["author"]["screen_name"]
    items = []
    for post in posts:
        when = esc(render.when(int(post.get("created_timestamp") or 0)))
        mirror = f"https://fixupx.com/{post['author']['screen_name']}/status/{post['id']}"
        if post["id"] == focal:
            items.append(f'<div class="thread-post this"><div class="linked-head">{when} · this post</div></div>')
            continue
        preview = previews.get(mirror)
        body = (render.link_preview(render.raw_json(preview["raw"]), media_url, iv_by_url.get(mirror))
                if preview else f'<div class="text">{esc(post.get("text", ""))}</div>')
        items.append(f'<div class="thread-post"><div class="linked-head"><a href="{esc(post.get("url") or mirror)}" '
                     f'target="_blank" rel="noopener">{when}</a></div>{body}</div>')
    return (f'<details class="thread" open><summary>🧵 Thread · {len(posts)} posts by @{esc(who)}</summary>'
            f'{"".join(items)}</details>')


def story_card(story: dict[str, Any], media_url, captured_at: str) -> str:
    """A story shared into the chat, as loaded: who posted it, when, its picture or video and caption."""
    content = story.get("content") or {}
    if content.get("@type") == "storyContentPhoto":
        shaped = {"@type": "messagePhoto", "photo": content.get("photo"), "caption": story.get("caption")}
    elif content.get("@type") == "storyContentVideo":
        shaped = {"@type": "messageVideo", "video": content.get("video"), "caption": story.get("caption")}
    else:
        shaped = {"@type": "messageText", "text": story.get("caption") or {"text": "(a story of a kind not shown)"}}
    where = story.get("tgsync_chat_title") or "a chat"
    head = f'📖 Story of {esc(where)} · {esc(render.when(story.get("date", 0)))}'
    return (f'<div class="linked-post story" title="the story, loaded on {esc(captured_at[:10])}">'
            f'<div class="linked-head">{head}</div>{render.content({"content": shaped}, media_url)}</div>')


def linked_post(info: dict[str, Any], url: str, media_url, captured_at: str, archived=None) -> str:
    """The Telegram post a message links to, inside the card, folded to one line (where it is from, when, its first
    words) that opens to its content; when the archive has that post too, a link goes to it there."""
    post = info.get("message") or {}
    where = info.get("tgsync_chat_title") or "Telegram"
    chat, number = int(post.get("chat_id") or info.get("chat_id") or 0), int(post.get("id") or 0)
    here = bool(archived and chat and number and archived(chat, number))
    words = " ".join(versions.plain_text(post).split())
    words = words if len(words) <= 90 else words[:89] + "…"
    kind = {"messagePhoto": "🖼 ", "messageVideo": "🎬 ", "messageAnimation": "🎬 ", "messageDocument": "📄 ",
            "messageVoiceNote": "🎙 ", "messageAudio": "🎵 "}.get((post.get("content") or {}).get("@type"), "")
    there = (f' <a class="jump linked-jump" data-target="m{number}" href="/chat/{chat}?before={number + 1}#m{number}" '
             f'title="go to it in the archive">go to it ↪</a>') if here else ""
    head = (f'↪ <a href="{esc(url)}" target="_blank" rel="noopener" title="open it in Telegram">{esc(where)}</a> · '
            f'{esc(render.when(post.get("date", 0)))}{there}')
    return (f'<details class="linked-post" title="the linked post, loaded on {esc(captured_at[:10])}"><summary>'
            f'<span class="linked-head">{head}</span> <span class="linked-words">{kind}{esc(words)}</span></summary>'
            f'{render.content(post, media_url)}</details>')


def deletion_note(event: str, at: str) -> str:
    """The mark on a message that is no longer in Telegram, spelled out."""
    day = esc(at[:10])
    if event == "deleted_by_cleanup":
        return (f'<div class="deletion cleanup">📦 Removed from Telegram by archive cleanup on {day}. '
                f'The archived copy is kept.</div>')
    return (f'<div class="deletion elsewhere">🗑 Deleted in Telegram, not by this archive. Noticed on {day} while '
            f'syncing. The archived copy is kept.</div>')


def message_card(a: Archive, row: sqlite3.Row, urls: dict[tuple[int, str], str], deleted: dict[int, tuple[str, str]],
                 caps: list[sqlite3.Row] | None = None, history: list[sqlite3.Row] | None = None,
                 state: tuple[dict[str, Any], str] | None = None, download: str | None = None,
                 handle: bool = False, day: str | None = None, pos: int | None = None, collapsed: bool = False,
                 in_group: bool = False, hidden: bool = False, separated: bool = False,
                 copy_of: int | None = None, reply_to: int | None = None, similar_to: int | None = None,
                 chat_id: int | None = None,
                 copy_why: str = "", why_here: str = "", original: tuple[int, int] | None = None,
                 in_chat: bool = False, picture_texts: dict[str, tuple] | None = None,
                 speech_texts: list[tuple[str, str]] | None = None, tag_keys: list[str] | None = None) -> str:
    """One message. With `history` (all its versions), the body becomes version tabs, the newest selected.
    `tag_keys`: its tags, shown as chips at the bottom right with a way to add one (None: no tag row).
    `download` ('pending' or 'failed') tints the card. `collapsed`: one line until opened; `hidden`: hidden inside
    its group; `separated`: the user split it off a group (a flag with ways back)."""
    message = render.raw_json(row["raw"])
    message_id = row["message_id"]
    media_url = lambda unique_id: urls.get((message_id, unique_id))
    texts, drawn = picture_texts or {}, set()  # sha256 -> what was read in it; the files drawn with their text

    def text_under(url: str) -> str:  # each file's text under it, in the tab that shows it (D094)
        sha = url.rsplit("/", 1)[-1]
        if sha not in texts:
            return ""
        drawn.add(sha)
        return picture_text_block(*texts[sha])
    under = render.MEDIA_TEXT.set(text_under)
    archived = lambda chat, number: a.db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?",
                                                 (chat, number)).fetchone() is not None
    iv_href, variants, notes, best = capture_parts(message, caps or [], media_url, a.preview_score, archived)
    if history and len(history) > 1:
        items, tips = [], []
        for i, v in enumerate(history):
            this, before = render.raw_json(v["raw"]), render.raw_json(history[i - 1]["raw"]) if i else None
            kind = version_kind(this, before)
            items.append((f"v{v['version_no']}", render.content(this, media_url, iv_href, variants, best)))
            tips.append(f"captured {v['captured_at'][:16].replace('T', ' ')} · {kind}")
        body = render.tabs(items, active=len(items) - 1, cls="version-tabs", titles=tips)
    else:
        body = render.content(message, media_url, iv_href, variants, best)
    render.MEDIA_TEXT.reset(under)
    head = [f'<a href="/message/{row["chat_id"]}/{message_id}">{esc(render.when(message.get("date", 0)))}</a>',
            f'<span class="msg-no" title="message number in Telegram">#{message_id >> 20}</span>']
    if in_chat:  # the timeline: which chat this message is in, a link to it there
        where = a.chat_title(row["chat_id"]) or str(row["chat_id"])
        head.insert(0, f'<a class="in-chat" href="/chat/{row["chat_id"]}?before={message_id + 1}#m{message_id}" '
                       f'title="open it in {esc(where)}">{a.avatar(row["chat_id"], 16)}{esc(where)}</a>')
    if message_id not in deleted and (post := render.channel_post_link(row["chat_id"], message_id)):
        head.append(render.telegram_link(post))
    if message.get("edit_date"):
        head.append(f'<span>edited {esc(render.when(message["edit_date"]))}</span>')
    if dead := dead_posts(caps or []):
        head.append(dead_mark(dead))
    if any(c["kind"] == "story" and c["status"] == "unavailable" for c in caps or []):
        head.append('<span class="dead-post" title="the story shared here expired or was deleted: Telegram no longer '
                    'has it, and it is not asked about again">🚫 story gone</span>')
    if row["version_no"] > 1:
        head.append(f'<a class="badge" href="/message/{row["chat_id"]}/{message_id}">{row["version_no"]} versions</a>')
    if original is not None:  # forwarded from a post archived in another chat (the timeline)
        where = a.chat_title(original[0]) or str(original[0])
        head.append(f'<a class="reply-to" href="/chat/{original[0]}?before={original[1] + 1}#m{original[1]}" '
                    f'title="the original post is archived in {esc(where)} too">↪ original in {esc(where)}</a>')
    if reply_to is not None:  # a reply within this chat: it stands with the message it answers
        head.append(f'<a class="reply-to" href="#m{reply_to}" title="a reply to #{reply_to >> 20}, joined with it">'
                    f'↩ reply to #{reply_to >> 20}</a>')
    elif (answered := reply_elsewhere(a, message)) is not None:
        head.append(answered)
    if copy_of is not None:  # the same thing earlier in this block or group
        head.append(f'<a class="copy-of" href="#m{copy_of}" title="why it was joined: {esc(copy_why) or "a copy"}">'
                    f'copy of #{copy_of >> 20}{": " + esc(copy_why) if copy_why else ""}</a>')
    if similar_to is not None:  # looks like another picture, not close enough to join on its own
        head.append(f'<a class="similar-to" href="/chat/{chat_id}?before={similar_to + 1}#m{similar_to}" title="the '
                    f'pictures look alike; drag one onto the other to join them">similar to #{similar_to >> 20}?</a>')
    if handle:  # timeline tools: remembered and undoable
        tools = [f'<button type="button" class="msg-collapse" data-id="{message_id}" title="'
                 f'{"expand" if collapsed else "collapse to one line"} (remembered; undo with Ctrl+Z)">'
                 f'{"▸" if collapsed else "▾"}</button>']
        if in_group:
            tools.append(f'<button type="button" class="msg-hide" data-id="{message_id}" title="'
                         f'{"show again" if hidden else "hide inside this group"}">{"👁" if hidden else "🙈"}</button>')
        if separated:
            tools.append(f'<span class="separated-flag" title="you split this message off its group">⛓️‍💥 separated by '
                         f'you <button type="button" class="rejoin" data-id="{message_id}" data-scope="message">rejoin'
                         f'</button> <button type="button" class="rejoin" data-id="{message_id}" data-scope="group">'
                         f'rejoin group</button></span>')
        head.append(f'<span class="msg-tools">{"".join(tools)}</span>')
    gone = deleted.get(message_id)
    classes = f"msg deleted {'cleanup' if gone[0] == 'deleted_by_cleanup' else 'elsewhere'}" if gone else "msg"
    classes += " collapsed" * collapsed + " hidden-part" * hidden
    day = day or render.when(message.get("date", 0))[:10]  # a block member: its block's day, for the rail
    tip = ""
    if download:
        classes += f" download-{download}"
        tip = (' title="a file of this message failed to download"' if download == "failed"
               else ' title="a file of this message is waiting to download"')
    at = f' data-pos="{pos}"' if pos is not None else ""  # a block member: the block's place, for the address bar
    hint = ("drag onto another message to join them, out of a block to detach; Shift+click selects a range, "
            "Ctrl+click one more")
    grip = (f'<span class="handle" draggable="true" data-id="{message_id}" title="'
            f'{esc(why_here) + chr(10) + chr(10) if why_here else ""}{hint}"></span>'
            f'<button type="button" class="part-cut" data-id="{message_id}" title="cut this message out of the block">'
            f'✂</button>') if handle else ""
    top = (f'<div class="msg-head">{"".join(head)}</div>{deletion_note(*gone) if gone else ""}{reply_quote(message)}'
           f'{render.forward_header(message, a.chat_title, a.user_name, a.origin_avatar, a.original)}')
    read = "".join(picture_text_block(*found) for sha, found in texts.items() if sha not in drawn)  # not on the card
    read += "".join(f'<details class="picture-text"><summary>🗣 What is said{" · " + esc(lang) if lang else ""} '
                    f'(Whisper)</summary><div class="text">{esc(t)}</div></details>'
                    for lang, t in speech_texts or [])
    stats = render.stats_line(*state) if state else ""
    chips = tag_chips(row["chat_id"], message_id, tag_keys) if tag_keys is not None else ""
    rest = f'{body}{read}{notes}' + (f'<div class="msg-foot">{stats}{chips}</div>' if stats or chips else "")
    if collapsed:  # one line; a click opens it for a look (the full body is already here)
        rest = (f'<div class="collapsed-line" title="click to look; ▸ in the header opens it for good">'
                f'{esc(collapsed_summary(message))}</div><div class="msg-body">{rest}</div>')
    return (f'<div class="{classes}" id="m{message_id}" data-day="{day}"{tip}{at}>{grip}<div class="msg-top">{top}</div>'
            f'{rest}</div>')


def share_switch(a: Archive, chat_id: int) -> str:
    """The chat's switch for AI assistants (D059): shared or not with the MCP server."""
    try:
        row = a.db.execute("SELECT value FROM chat_settings WHERE chat_id = ? AND name = 'mcp'", (chat_id,)).fetchone()
    except sqlite3.Error:  # an archive from before migration 28
        return ""
    on = bool(row and row[0] == "1")
    tip = ("shared with AI assistants (MCP): an assistant can search and read this chat, and what it reads goes to "
           "its provider; click to stop sharing" if on else
           "not shared with AI assistants (MCP); click to let an assistant search and read this chat (the server "
           "itself is turned on in Settings)")
    return (f'<button type="button" class="share-switch{" on" if on else ""}" data-chat="{chat_id}" '
            f'data-on="{int(on)}" title="{esc(tip)}">🤖 {"shared with AI" if on else "not shared with AI"}</button>')


def tag_chips(chat_id: int, message_id: int, keys: list[str]) -> str:
    """A card's tags (D056): each filters the chat by itself; the user's own carry × to remove them; "+ tag" adds one."""
    chips = []
    for key in keys:
        label = tags.label_of(key)
        kind = {"tag": "custom", "hashtag": "hashtag"}.get(key.partition(":")[0] if ":" in key else "", "fixed")
        href = _link(f"/chat/{chat_id}", {"tags": key})
        remove = (f'<button type="button" class="mtag-remove" title="remove the tag {esc(key[4:])}">×</button>'
                  if kind == "custom" else "")
        chips.append(f'<span class="mtag {kind}" data-key="{esc(key)}"><a class="mtag-link" href="{esc(href)}" '
                     f'title="show only the messages tagged {esc(label)}">{esc(label)}</a>{remove}</span>')
    add = ('<button type="button" class="mtag-add" title="add a tag of your own: existing tags are suggested, a new '
           'one is made as you type it">+ tag</button>')
    return f'<div class="msg-tags" data-chat="{chat_id}" data-id="{message_id}">{"".join(chips)}{add}</div>'


def reply_elsewhere(a: Archive, message: dict[str, Any]) -> str | None:
    """'↩ reply to a message in <chat>' for a reply to another chat's message (it cannot join it), else None."""
    reply = message.get("reply_to") or {}
    if reply.get("@type") != "messageReplyToMessage" or int(reply.get("chat_id") or 0) in (0, message.get("chat_id")):
        return None
    where = a.chat_title(int(reply["chat_id"])) or "another chat"
    return f'<span class="reply-to" title="a reply to a message of another chat">↩ reply to {esc(where)}</span>'


def picture_text_block(where: str, text: str, by: str = "", others: list[tuple[str, str]] | None = None) -> str:
    """The text read in a picture or a video's frames: its best reading, and the other engines' folded inside (D090:
    kept, not shown by default; e.g. Windows OCR's under the 4B model's). Drawn under the file it was read in, in
    whichever tab shows it (D094); at the card's bottom only for a file the card does not show."""
    what = "video" if where == "video" else "picture"
    body = f'<div class="text">{esc(text)}</div>' if text else f'<div class="muted">{esc(by or "the best engine")} ' \
                                                                 f'found no text</div>'
    folded = "".join(f'<details class="other"><summary>also read by {esc(name)}</summary>'
                     f'<div class="text">{esc(other)}</div></details>' for name, other in others or [])
    return (f'<details class="picture-text"><summary>📝 Text in the {what}{" · " + esc(by) if by else ""}'
            f'{" · " + str(len(others)) + " more reading" + ("s" if len(others) > 1 else "") if others else ""}'
            f'</summary>{body}{folded}</details>')


def reply_quote(message: dict[str, Any]) -> str:
    """The part of the answered message a reply quotes, above the reply's own text."""
    quote = ((message.get("reply_to") or {}).get("quote") or {}).get("text") or {}
    text = quote.get("text") if isinstance(quote, dict) else ""
    if not text:
        return ""
    return f'<blockquote class="reply-quote" title="quoted from the message it answers">{render.formatted(quote)}</blockquote>'


def collapsed_summary(message: dict[str, Any]) -> str:
    """A collapsed message in one line: its own text, else its link preview's title, else what it holds."""
    content = message.get("content") or {}
    formatted = content.get("text") or content.get("caption") or {}
    text = " ".join(((formatted.get("text") if isinstance(formatted, dict) else "") or "").split())
    if not text:
        text = ((content.get("link_preview") or {}).get("title") or "").strip()
    if not text:
        kind = content.get("@type", "message").removeprefix("message").lower() or "message"
        text = f"[{kind}]"
    return text if len(text) <= 160 else text[:157] + "…"


def block_box(kind: str, inner: str, member_ids: list[int], first: int, last: int,
              hashtags: list[str] | None = None, hidden: int = 0, why: str | tuple[str, str] = "") -> str:
    """A block: its parts stacked, a bar with its parts' hashtags together, the whole-block handle and the break
    button. data-first/last: the timeline positions it occupies (for paging)."""
    label, full = why if isinstance(why, tuple) else (why, why)  # (the short label, the whole of it)
    tip = {"auto": "joined automatically: sent in the same second by the same sender (a batch forwarded at once)",
           "dup": "copies of the same thing, joined automatically; the first one open, later ones collapsed",
           "reply": "a message and the replies to it (comments, quotes), joined automatically; break it with ✂"}.get(
        kind, "a block you made")
    link = render.HASHTAG_LINK.get()
    shown = (f'<button type="button" class="block-hidden" title="show or hide the parts hidden in this group">'
             f'{hidden} hidden</button>') if hidden else ""
    labels = "".join(f'<a class="hashtag" href="{esc(link(t))}">#{esc(t)}</a>' for t in hashtags or [])
    return (f'<div class="block {kind}" data-members="{",".join(map(str, member_ids))}" data-first="{first}" '
            f'data-last="{last}"><div class="block-bar" title="{tip}">'
            f'{f"<span class=block-why title={chr(34)}{esc(full)}{chr(34)}>{esc(label)}</span>" if why else ""}'
            f'{f"<span class=block-tags>{labels}</span>" if labels else ""}{shown}<span class="block-handle" draggable="true" '
            f'title="drag the whole block onto another message; click to go to its top">⠿ {len(member_ids)}</span><button type="button" '
            f'class="block-break" title="break into single messages (you can undo it)">✂</button></div>{inner}</div>')


def joined_hashtags(seq: list[sqlite3.Row]) -> list[str]:
    """Every part's hashtags, once each, in reading order: a block carries them all."""
    return list(dict.fromkeys(t for r in seq for t in tags.hashtags_of(render.raw_json(r["raw"]))))


def placeholder(a: Archive, chat_id: int, row: sqlite3.Row, anchor: int, kind: str = "manual") -> str:
    """Where a message moved into a block used to stand: the line opens the message right here (and closes it);
    the link beside it goes to the block."""
    message_id = row["message_id"]
    when = render.when(render.raw_json(row["raw"]).get("date", 0))
    found = a.db.execute("SELECT date FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, anchor)).fetchone()
    there = render.when(found[0]) if found else "?"
    href = f"/chat/{chat_id}?before={anchor + 1}#m{anchor}"
    where = {"dup": "a copy, shown with the first one at", "reply": "a reply, shown with the message it answers at"
             }.get(kind, "moved into the block at")
    return (f'<div class="moved" id="p{message_id}" data-first="{message_id}" data-last="{message_id}" '
            f'data-day="{when[:10]}"><button type="button" class="open-here" data-chat="{chat_id}" '
            f'data-message="{message_id}" aria-expanded="false" title="open it right here; again to close">'
            f'<span class="arrow">▸</span> #{message_id >> 20} · {esc(when)} · {where} {esc(there)}</button> '
            f'<a class="jump" data-target="m{anchor}" href="{esc(href)}" title="go to it where it is shown">go there ↪</a>'
            f'</div>')


def similar_pictures(a: Archive, chat_id: int, rules, copies: list[list[int]]) -> dict[int, int]:
    """message id -> the closest other picture that looks similar but was not joined (for a look), in this chat."""
    if rules.picture_similar_distance <= max(rules.picture_join_distance, -1):
        return {}
    together = {m: i for i, g in enumerate(copies) for m in g}
    best: dict[int, tuple[int, int]] = {}
    for x, y, d in picture.close_pairs(picture.load(a.db, chat_id), rules.picture_similar_distance,
                                       rules.picture_aspect_tolerance):
        if d <= rules.picture_join_distance or (x in together and together.get(y) == together[x]):
            continue  # joined already
        for m, other in ((x, y), (y, x)):
            if m not in best or d < best[m][1]:
                best[m] = (other, d)
    return {m: other for m, (other, _) in best.items()}


def gap_note(a: Archive, chat_id: int, older: int | None, newer: int, oldest: bool = False) -> str:
    """A marker where the archive has a hole: a sync stopped before reading what lies between two messages, or
    before reaching the chat's first message."""
    when = lambda m: a.db.execute("SELECT date FROM messages WHERE chat_id = ? AND message_id = ?",
                                  (chat_id, m)).fetchone()
    upper = when(newer)
    to_text = render.when(upper[0]) if upper else "?"
    if oldest or older is None:
        text = (f"⋯ Older messages were never loaded: the archive starts at {to_text}. To load them: "
                f"<code>sync --chat {chat_id} --to {to_text[:10]}</code>")
    else:
        lower = when(older)
        from_text = render.when(lower[0]) if lower else "?"
        text = (f"⋯ Not loaded: a sync stopped before reading the messages between {esc(from_text)} and "
                f"{esc(to_text)}. To fill it: <code>sync --chat {chat_id} --from {from_text[:10]} "
                f"--to {to_text[:10]}</code>")
    return f'<div class="gap" data-first="{newer}" data-last="{newer}">{text}</div>'


def cards(a: Archive, chat_id: int, rows: list[sqlite3.Row], state: blocks.State | None = None,
          groups: list[list[int]] | None = None, spans: list[coverage.Span] | None = None,
          dups: list[list[int]] | None = None, copies: list[list[int]] | None = None,
          similar: dict[int, int] | None = None, replies: dict[int, int] | None = None,
          editable: bool = True, timeline: bool = False) -> str:
    """Messages in order: consecutive album members grouped; manual blocks at their anchors, with placeholders at
    their members' own places; automatic groups (`groups`) joined."""
    state = state or blocks.empty()
    members = blocks.member_of(state)
    replies = replies or {}
    for group in dups or []:  # duplicate groups stand at their oldest copy, like manual blocks at their anchor
        kind = "reply" if any(replies.get(m) in group for m in group) else "dup"  # a reply keeps a group open
        members.update((m, {"anchor": group[0], "members": group, "kind": kind}) for m in group if m not in members)
    choices, hidden_ids = state.get("collapsed", {}), set(state.get("hidden", []))
    separated_ids = blocks.separated_by_user(state)
    copy_of: dict[int, int] = {}  # a later copy inside a block or group -> its first copy there
    copy_why: dict[int, str] = {}  # ... and why it counts as one
    part_why: dict[int, str] = {}  # why each part is in its block or group: the tooltip of its tab
    prints = picture.load(a.db, chat_id) if copies or dups else {}
    stored = duplicates.stored_files(a.db, chat_id) if copies or dups else {}

    def note_copies(ids_in: list[int]) -> list[str]:
        """Mark later copies among these parts; returns every reason found (for the group's bar)."""
        reasons: list[str] = []
        for group in copies or []:
            inside = [m for m in ids_in if m in group]
            for m in inside[1:]:
                copy_of[m] = inside[0]
                found = duplicates.why(render.raw_json(by_id[inside[0]]["raw"]), render.raw_json(by_id[m]["raw"]),
                                       prints, stored) if inside[0] in by_id and m in by_id else []
                copy_why[m] = ", ".join(found)
                reasons += found
        return list(dict.fromkeys(reasons))
    by_id = {r["message_id"]: r for r in rows}
    group_by_id: dict[int, list[int]] = {}
    for group in groups or []:
        shown = [m for m in group if m in by_id and m not in members]
        if len(shown) > 1:
            group_by_id.update((m, shown) for m in shown)
    wanted = [m for r in rows if (b := members.get(r["message_id"])) and b["anchor"] == r["message_id"]
              for m in b["members"] if m not in by_id]
    if wanted:
        marks = ",".join("?" * len(wanted))
        for r in a.db.execute(f"SELECT chat_id, message_id, version_no, raw FROM latest_versions WHERE chat_id = ? "
                              f"AND message_id IN ({marks})", (chat_id, *wanted)):
            by_id[r["message_id"]] = r
    ids = list(by_id)
    urls, deleted, caps = a.media_urls(chat_id, ids), a.deleted(chat_id, ids), a.captures(chat_id, ids)
    for key, error in a.failures(chat_id, ids).items():  # failed or gone files: why, where the media would be
        urls.setdefault(key, error)
    histories, states, downloads = a.histories(chat_id, ids), a.states(chat_id, ids), a.downloads(chat_id, ids)
    read_texts = ocr.texts_by_file(a.db, chat_id, ids)  # text found in each picture, and by what
    tagged = remembered(a.db, chat_id, "message_tags", lambda: tags.of_messages(a.db, chat_id))
    heard = speech.texts_of(a.db, chat_id, ids)  # what is said in the videos
    # The timeline: forwards of posts archived in another chat (the originals are on the timeline too), and the groups
    # made only of such forwards whose originals are one group there as well (the same, or a part of it)
    elsewhere = archived_originals(a, list(by_id.values())) if timeline else {}
    hidden_parts: set[int] = set()
    if elsewhere:
        albums: dict[int, list[int]] = {}
        for m, r in by_id.items():
            if album := int(render.raw_json(r["raw"]).get("media_album_id") or 0):
                albums.setdefault(album, []).append(m)
        candidates = ({tuple(b["members"]) for b in members.values()} | {tuple(g) for g in group_by_id.values()}
                      | {tuple(g) for g in albums.values() if len(g) > 1})
        for group in candidates:
            if all(m in elsewhere for m in group) and originals_together(a, [elsewhere[m] for m in group]):
                hidden_parts.update(group)

    def card(row: sqlite3.Row, day: str | None, pos: int | None, kind: str | None = None) -> str:
        mid = row["message_id"]
        # later copies start collapsed, and so do links to deleted posts with nothing of them left, and (the
        # timeline) a lone forward of a post archived in another chat: the original is on the timeline too
        message = render.raw_json(row["raw"])
        alone = kind is None and not int(message.get("media_album_id") or 0)
        default = ((kind == "dup" and mid != pos) or mid in copy_of
                   or nothing_left(message, caps.get(mid) or [])
                   or (alone and mid in elsewhere) or mid in hidden_parts)
        collapsed = choices.get(str(mid), default)
        return message_card(a, row, urls, deleted, caps.get(mid), histories.get(mid), states.get(mid),
                            downloads.get(mid), handle=editable, day=day, pos=pos, collapsed=collapsed,
                            in_group=kind is not None, hidden=kind is not None and mid in hidden_ids,
                            separated=mid in separated_ids, copy_of=copy_of.get(mid), reply_to=replies.get(mid),
                            similar_to=(similar or {}).get(mid), chat_id=chat_id, copy_why=copy_why.get(mid, ""),
                            why_here=part_why.get(mid, ""), original=elsewhere.get(mid), in_chat=timeline,
                            picture_texts=read_texts.get(mid), speech_texts=heard.get(mid),
                            tag_keys=tagged.get(mid, []))

    def plain(seq: list[sqlite3.Row], day: str | None = None, pos: int | None = None, kind: str | None = None) -> str:
        out, album, album_id = [], [], 0
        for row in seq:
            # TDLib's JSON carries 64-bit numbers as strings: "0" means no album (and is truthy as a string)
            current = int(render.raw_json(row["raw"]).get("media_album_id") or 0)
            if album and (not current or current != album_id):
                out.append(f'<div class="album">{"".join(album)}</div>' if len(album) > 1 else album[0])
                album = []
            if current:
                album.append(card(row, day, pos, kind))
                album_id = current
            else:
                out.append(card(row, day, pos, kind))
        if album:
            out.append(f'<div class="album">{"".join(album)}</div>' if len(album) > 1 else album[0])
        return "".join(out)

    out, loose, i = [], [], 0
    while i < len(rows):
        row = rows[i]
        mid = row["message_id"]
        if i and spans and coverage.gap_between(spans, rows[i - 1]["message_id"], mid):
            out.append(plain(loose))
            loose = []
            out.append(gap_note(a, chat_id, rows[i - 1]["message_id"], mid))
        block, group = members.get(mid), group_by_id.get(mid)
        if not block and not group:
            loose.append(row)
            i += 1
            continue
        out.append(plain(loose))
        loose = []
        if block and block["anchor"] == mid:
            kind = block.get("kind", "manual")
            day = render.when(render.raw_json(row["raw"]).get("date", 0))[:10]
            seq = [by_id[m] for m in block["members"] if m in by_id]
            ids_in = [r["message_id"] for r in seq]
            reasons = note_copies(ids_in)
            answers = [m for m in ids_in if replies.get(m) in ids_in]
            why = ("copies: " + ", ".join(reasons) if kind == "dup" else
                   "replies: " + ", ".join(f"#{m >> 20} answers #{replies[m] >> 20}" for m in answers)
                   + ("; copies: " + ", ".join(reasons) if reasons else "") if kind == "reply" else "joined by you")
            if kind == "reply":  # the label says how many answer what; the tip lists each (8 replies ran off the card)
                answered = sorted({replies[m] for m in answers})
                short = (f"{units.count(len(answers), 'reply', 'replies')} to "
                         + ", ".join(f"#{m >> 20}" for m in answered[:3]) + (" …" if len(answered) > 3 else ""))
                why = (short + (f" · {units.count(len(reasons), 'copy', 'copies')}" if reasons else ""), why)
            for m in ids_in:
                if kind == "reply":
                    part_why[m] = (f"Why here: it answers #{replies[m] >> 20}" if m in answers else
                                   f"Why here: a copy of #{copy_of[m] >> 20}: {copy_why.get(m)}" if m in copy_of
                                   else "Why here: the message the replies answer")
                elif kind == "dup":
                    part_why[m] = ("Why here: the first copy" if m == mid else
                                   f"Why here: a copy of #{mid >> 20}: {copy_why.get(m) or 'the same content'}")
                else:
                    part_why[m] = "Why here: you joined it" + (
                        f" (and it is a copy of #{copy_of[m] >> 20}: {copy_why.get(m)})" if m in copy_of else "")
            out.append(block_box(kind, plain(seq, day, mid, kind), ids_in, mid, mid, joined_hashtags(seq),
                                 sum(m in hidden_ids for m in ids_in), why))
            i += 1
        elif block:
            out.append(placeholder(a, chat_id, row, block["anchor"], block.get("kind", "manual")))
            i += 1
        else:
            seq = []
            while i < len(rows) and group_by_id.get(rows[i]["message_id"]) is group:
                seq.append(rows[i])
                i += 1
            ids_in = [r["message_id"] for r in seq]
            note_copies(ids_in)
            first = render.raw_json(seq[0]["raw"])
            why = f"sent together at {render.when(first.get('date', 0))[11:]} · same sender"
            for m in ids_in:
                part_why[m] = (f"Why here: {why} (automatic: consecutive messages sent in the same second by the "
                               f"same sender, such as a batch forwarded at once)")
            out.append(block_box("auto", plain(seq, kind="auto"), ids_in, seq[0]["message_id"],
                                 seq[-1]["message_id"], joined_hashtags(seq), sum(m in hidden_ids for m in ids_in),
                                 why))
    out.append(plain(loose))
    return "".join(out)


def whole_groups(a: Archive, chat_id: int, rows: list[sqlite3.Row], select: str, args: list[Any],
                 state: blocks.State, exclude: set[int] | None = None) -> tuple[list[sqlite3.Row], list[list[int]]]:
    """The page's automatic groups, with the page widened so a group at either end is not cut in two."""
    if not rows:
        return rows, []
    groups = blocks.runs(blocks.same_second(a.db, chat_id, [r["message_id"] for r in rows]), state, exclude=exclude)
    present = {r["message_id"] for r in rows}
    ends = {rows[0]["message_id"], rows[-1]["message_id"]}
    missing = [m for g in groups if ends & set(g) for m in g if m not in present]
    if missing:
        marks = ",".join("?" * len(missing))
        extra = a.db.execute(select + f" AND l.message_id IN ({marks})", [*args, *missing]).fetchall()
        rows = sorted([*rows, *extra], key=lambda r: r["message_id"])
    return rows, groups


SYNCING_WINDOW = 30  # seconds: the archive changed this recently -> "syncing now"
LIVE_STALE = 60      # seconds: a live file this old counts only while its process still runs (asked of Windows)
LIVE_OLDEST = 6 * 3600  # seconds: older than this it never counts (the process id may belong to another program now)


def _running(pid: int) -> bool:
    """Is this process still running? (Windows: OpenProcess and its exit code; elsewhere: signal 0.)"""
    import os
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: it exists
    try:
        code = wintypes.DWORD()
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def live_progress() -> dict[int | None, dict[str, Any]]:
    """What running syncs and commands are doing right now (output/live/<pid>-<n>.json, one per running step, written
    by progress.Progress): chat id (None: a run over all chats) -> its main state (the earliest step of the run,
    else the newest), with the chat's other steps running at the same time under "others" (D061)."""
    import time
    from kept.core.progress import live_dir
    found: dict[int | None, dict[str, Any]] = {}
    folder = live_dir()
    if not folder.is_dir():
        return found
    now = time.time()
    for path in folder.glob("*.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # being replaced right now: the next poll reads it
        age = now - state.get("updated", 0)
        # a step can stand still for minutes (links waiting on a site, a long Whisper batch): its file still counts
        # while the process runs; a process that stopped without removing its file is left out
        if age > LIVE_OLDEST or (age > LIVE_STALE and not _running(int(state.get("pid") or 0))):
            continue
        found.setdefault(state.get("chat_id"), []).append(state)
    main: dict[int | None, dict[str, Any]] = {}
    for key, states in found.items():
        states.sort(key=lambda s: (s.get("step") or 99, -s.get("updated", 0)))
        main[key] = {**states[0], "others": states[1:]}
    return main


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
    if state.get("phase") == "reading messages" and not total and not estimate and fraction is None:
        estimate = archived
    phase = (state.get("phase") or "working").capitalize()
    step = f"Step {state['step']} of {state['steps']} · " if state.get("step") and state.get("steps", 0) > 1 else ""
    percent = None
    if total_bytes:
        percent = min(100.0, 100 * got / total_bytes)
        parts = [f"{step}{phase}: {done:,} of {total:,} {unit}".strip(),
                 f"{units.size(got)} of {units.size(total_bytes)} ({percent:.0f}%)"]
    elif total:
        percent = min(100.0, 100 * done / total)
        parts = [f"{step}{phase}: {done:,} of {total:,} {unit} ({percent:.0f}%)"]
    elif estimate:  # an expected total: never shown as finished while it runs
        percent = min(99.0, 100 * done / estimate)
        parts = [f"{step}{phase}: {done:,} of about {max(estimate, done):,} {unit} ({percent:.0f}%)"]
    elif fraction is not None:
        percent = 100 * fraction
        parts = [f"{step}{phase}: {done:,} {unit}, about {percent:.0f}% of the history"]
    else:  # nothing to measure against: the sentence only, no bar
        parts = [f"{step}{phase}: {done:,} {unit} so far".strip()]
    if state.get("left_seconds") is not None and done:
        parts.append(f"about {_clock(state['left_seconds'])} left")
    if current.get("of"):
        parts.append(f"now {current.get('what', 'a file')}: {units.size(current.get('got') or 0)} of "
                     f"{units.size(current['of'])}")
    if state.get("activity"):
        parts.append(f"now {state['activity']}")
    # the whole program, as a washing machine shows it: from the state written last (steps run at once)
    latest = max([state, *(state.get("others") or [])], key=lambda s: s.get("updated") or 0)
    for other in state.get("others") or []:  # steps running at the same time (D061): one short clause each
        count = f"{other.get('done') or 0:,}" + (f" of {other['total']:,}" if other.get("total") else "")
        parts.append(f"also {(other.get('phase') or 'working')}: {count} {other.get('unit', '')}".strip())
    return {"percent": percent, "text": " · ".join(parts), "pipeline": latest.get("pipeline")}


def progress_html(key: str, view: dict[str, Any] | None) -> str:
    """The bar and its sentence (<kept-progress>, web/components/progress.js): the server's view for the first paint,
    then each status poll's; hidden while nothing runs. `key`: a chat id, or "all". Without a measure (percent None)
    the sentence shows alone: no bar sliding back and forth."""
    return (f'<kept-progress class="sync-progress" key="{key}" data-view="{esc(json.dumps(view, ensure_ascii=False))}"'
            f'{"" if view else " hidden"}></kept-progress>')


def status_data(a: Archive) -> dict[str, Any]:
    """Totals and per-chat numbers: messages, versions, stored media by kind, pending and failed downloads, link
    captures, last change. Cheap aggregate queries; safe while a sync writes (WAL)."""
    import time
    from datetime import datetime
    per_chat: dict[int, dict[str, Any]] = {}

    def chat(chat_id: int) -> dict[str, Any]:
        return per_chat.setdefault(chat_id, {
            "chat_id": chat_id, "title": a.chat_title(chat_id) or str(chat_id), "messages": 0, "versions": 0,
            "images": 0, "videos": 0, "files": 0, "stored_mb": 0.0, "pending": 0, "pending_mb": 0.0, "failed": 0,
            "captures_ok": 0, "captures_none": 0, "captures_error": 0, "last_change": ""})

    for r in a.db.execute("SELECT chat_id, count(*) FROM messages GROUP BY chat_id"):
        chat(r[0])["messages"] = r[1]
    for r in a.db.execute("SELECT chat_id, count(*), max(captured_at) FROM message_versions GROUP BY chat_id"):
        c = chat(r[0]); c["versions"] = r[1]; c["last_change"] = max(c["last_change"], r[2] or "")
    for r in a.db.execute(
            "SELECT f.chat_id, sum(m.mime LIKE 'image/%'), sum(m.mime LIKE 'video/%'), "
            "sum(m.mime NOT LIKE 'image/%' AND m.mime NOT LIKE 'video/%'), sum(m.size) "
            "FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' GROUP BY f.chat_id"):
        c = chat(r[0]); c["images"], c["videos"], c["files"], c["stored_mb"] = r[1] or 0, r[2] or 0, r[3] or 0, (r[4] or 0) / 1e6
    for r in a.db.execute("SELECT chat_id, status, count(*), sum(size), max(updated_at) FROM message_files "
                          "WHERE status IN ('pending', 'failed') OR updated_at IS NOT NULL GROUP BY chat_id, status"):
        c = chat(r[0])
        if r[1] == "pending":
            c["pending"], c["pending_mb"] = r[2], (r[3] or 0) / 1e6
        elif r[1] == "failed":
            c["failed"] = r[2]
        c["last_change"] = max(c["last_change"], r[4] or "")
    for r in a.db.execute("SELECT chat_id, status, count(*), max(captured_at) FROM link_captures c WHERE id = (SELECT "
                          "max(id) FROM link_captures x WHERE x.url = c.url AND x.kind = c.kind) GROUP BY chat_id, "
                          "status"):  # each link by its newest attempt: an error since fixed or settled is not one
        c = chat(r[0])
        c[{"ok": "captures_ok", "unavailable": "captures_none"}.get(r[1], "captures_error")] += r[2]
        c["last_change"] = max(c["last_change"], r[3] or "")
    totals = {k: sum(c[k] for c in per_chat.values()) for k in
              ("messages", "versions", "images", "videos", "files", "stored_mb", "pending", "pending_mb", "failed",
               "captures_ok", "captures_none", "captures_error")}
    def recent(stamp: str) -> bool:
        try:
            return time.time() - datetime.fromisoformat(stamp).timestamp() < SYNCING_WINDOW
        except ValueError:
            return False

    live = live_progress()  # a long Whisper batch writes nothing for minutes: the running process still counts
    for c in per_chat.values():
        c["progress"] = progress_view(live.get(c["chat_id"]), c["messages"])
        c["syncing"] = recent(c["last_change"]) or c["progress"] is not None
    totals["last_change"] = max((c["last_change"] for c in per_chat.values()), default="")
    totals["progress"] = progress_view(live.get(None))
    totals["syncing"] = any(c["syncing"] for c in per_chat.values()) or bool(live)
    return {"totals": totals, "chats": sorted(per_chat.values(), key=lambda c: c["last_change"], reverse=True)}


def status_line(t: dict[str, Any], failed: bool = True, counts: bool = True) -> str:
    """`failed=False` for a chat's own line: there the failed count is a link of its own (failed_link). `counts=False`
    for the home page's bar: only what is under way or to retry (the chats and the Timeline row show the counts)."""
    parts = [_counted(t["messages"], "message"), _counted(t["images"], "image"), _counted(t["videos"], "video"),
             _counted(t["files"], "file"), f'{units.size(t["stored_mb"] * 1e6)} stored'] if counts else []
    if t["pending"]:
        parts.append(f'{units.count(t["pending"])} pending ({units.size(t["pending_mb"] * 1e6)})')
    if t["failed"] and failed:
        parts.append(f'{units.count(t["failed"])} failed')
    if t["captures_error"]:
        parts.append(units.count(t["captures_error"], "link to retry", "links to retry"))
    # Each figure stays on one line ("1 failed", not "1" and "failed"); lines break only between figures.
    return " · ".join(part.replace(" ", " ") for part in parts)


def status_bar(a: Archive) -> str:
    t = status_data(a)["totals"]
    live = '<span class="syncing">● syncing now</span>' if t["syncing"] else ""
    problems = t["failed"] + t["captures_error"]  # only what can still be fixed: retried by the next sync
    errors = (f' <a class="errors-link" href="/errors" title="downloads and links the next sync tries again">'
              f'↻ {units.count(problems)} to retry</a>' if problems else "")
    short = status_line(t, counts=False) or "nothing pending"
    logs = run_logs(a)
    return (f'<div class="status-bar" data-live="{int(t["syncing"])}" data-short="1"><a href="/status" '
            f'class="status-link" title="every number, by chat"><span id="status-line">{esc(short)}</span></a> '
            f'{live}{errors}{logs}{progress_html("all", t["progress"])}</div>')


def run_logs(a: Archive, chat_id: int | None = None) -> str:
    """A link to the log of each running job (followed live there); with `chat_id`, the jobs working on that chat:
    those naming it, and those for every chat (no --chat)."""
    from kept.runs import jobs
    found = []
    for run, job, argv, pid in a.db.execute("SELECT id, job, argv, pid FROM job_runs WHERE finished_at IS NULL AND "
                                            "log IS NOT NULL ORDER BY id").fetchall():
        words = json.loads(argv or "[]")
        if chat_id is not None and "--chat" in words and str(chat_id) not in words:
            continue
        if not jobs.alive(pid):
            continue
        found.append(f' <a class="run-log" href="/jobs/{run}/log" title="what run {run} is doing, as it writes">'
                     f'{esc(jobs.JOBS[job].title if job in jobs.JOBS else job)}: log</a>')
    return "".join(found)


def chat_status(a: Archive, chat_id: int) -> str:
    """The chat's own numbers under its title, refreshed live while a sync writes to it."""
    c = next((c for c in status_data(a)["chats"] if c["chat_id"] == chat_id), None)
    if c is None:
        return '<div class="muted">0 messages</div>'
    live = '<span class="syncing">● syncing now</span>' if c["syncing"] else '<span class="syncing"></span>'
    return (f'<div class="muted status-bar chat-status" data-chat="{chat_id}" data-live="{int(c["syncing"])}">'
            f'<span id="status-line">{esc(status_line(c, failed=False))}</span> {failed_link(chat_id, c["failed"])}'
            f' {live}{run_logs(a, chat_id)}{progress_html(str(chat_id), c["progress"])}</div>')


def failed_link(chat_id: int, failed: int) -> str:
    """'⚠ 4 failed', opening the chat filtered to the messages whose files failed (hidden at 0, kept for live use)."""
    return (f'<a class="failed-link" href="/chat/{chat_id}?tags=failed" title="show the messages whose files failed '
            f'to download"{"" if failed else " hidden"}>⚠\u00a0{failed:,}\u00a0failed</a>')


def coverage_line(a: Archive, chat_id: int) -> str:
    """How much of the chat's history is loaded: complete, gaps, how far back, messages from before tracking."""
    c = coverage.summary(a.db, chat_id)
    if not c["tracked"]:
        return ('<div class="coverage muted">History coverage unknown: synced before it was tracked; the next sync '
                'records it.</div>')
    if c["complete"]:
        return f'<div class="coverage ok">✓ Complete history, checked {esc(c["checked_at"][:10])}</div>'
    parts = []
    if c["gaps"]:
        parts.append(f'⚠ {c["gaps"]} gap{"s" if c["gaps"] != 1 else ""} (marked in the timeline)')
    if not c["to_start"]:
        found = a.db.execute("SELECT date FROM messages WHERE chat_id = ? AND message_id = ?",
                             (chat_id, c["low"])).fetchone()
        parts.append(f"older than {esc(render.when(found[0])[:10]) if found else '?'} not loaded")
    if c["untracked"]:
        parts.append(f'{c["untracked"]} message{"s" if c["untracked"] != 1 else ""} from before tracking')
    return f'<div class="coverage warn">{" · ".join(parts)}</div>'


LOG_TAIL = 200  # warnings and errors from the end of the log file shown on /errors


def log_problems(limit: int = LOG_TAIL) -> list[tuple[str, str, str]]:
    """(time, level, message) of the last `limit` WARNING/ERROR records in the log file (secrets are already masked
    there); a traceback's lines join the record they belong to."""
    from kept.core import log as logfile
    from collections import deque
    import re as _re
    path = logfile.LOG_FILE
    if not path.exists():
        return []
    head = _re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.\d{3} (\w+)\s+[\w.]+: (.*)$")
    found: deque = deque(maxlen=limit)
    current = None
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = head.match(line.rstrip("\n"))
            if m:
                current = [m.group(1), m.group(2), m.group(3)] if m.group(2) in ("WARNING", "ERROR", "CRITICAL") else None
                if current:
                    found.append(current)
            elif current is not None:
                current[2] += "\n" + line.rstrip("\n")
    return [tuple(x) for x in reversed(found)]


def errors_page(a: Archive, show_all: bool = False) -> bytes:
    """Unrecovered errors by default; with show_all, also what failed earlier and has since recovered."""
    failed = a.db.execute(
        "SELECT chat_id, message_id, role, error, updated_at, size FROM message_files WHERE status = 'failed' "
        "ORDER BY updated_at DESC").fetchall()
    captures = a.db.execute(
        "SELECT c.chat_id, c.message_id, c.kind, c.url, c.detail, c.captured_at FROM link_captures c "
        "WHERE c.status = 'error' AND c.id = (SELECT max(id) FROM link_captures x WHERE x.url = c.url AND "
        "x.kind = c.kind) ORDER BY c.captured_at DESC").fetchall()
    def msg_link(chat_id: int, message_id: int) -> str:
        """The message as a reader recognizes it: chat, date and time, the start of its text."""
        row = a.db.execute("SELECT m.date, l.text FROM messages m LEFT JOIN latest_versions l USING (chat_id, message_id) "
                           "WHERE m.chat_id = ? AND m.message_id = ?", (chat_id, message_id)).fetchone()
        when = render.when(row["date"]) if row else ""
        text = " ".join((row["text"] or "").split()) if row else ""
        snippet = (text[:60] + "…") if len(text) > 60 else text
        return (f'<a href="/chat/{chat_id}?before={message_id + 1}#m{message_id}">{esc(when)} · #{message_id >> 20}</a>'
                f'<div class="muted">{esc(a.chat_title(chat_id) or chat_id)}</div>'
                f'<div class="snippet">{esc(snippet) or "<i>no text</i>"}</div>')

    def mirror_of(chat_id: int, message_id: int) -> str:
        row = a.db.execute("SELECT detail FROM link_captures WHERE chat_id = ? AND message_id = ? AND "
                           "kind = 'mirror_preview' AND status = 'ok' ORDER BY id DESC LIMIT 1",
                           (chat_id, message_id)).fetchone()
        return row["detail"] if row and row["detail"] else ""
    toggle = (f'<div class="toggle"><a href="/errors" class="{"" if show_all else "on"}">Unrecovered</a>'
              f'<a href="/errors?show=all" class="{"on" if show_all else ""}">All</a></div>')
    parts = ['<a class="back" href="/">← All chats</a><h1>Errors</h1>', toggle,
             '<p class="muted">Failed downloads and link captures are retried on the next sync.</p>']
    parts.append(f"<h2>Failed downloads ({len(failed)})</h2>")
    if failed:
        rows = "".join(f'<tr><td>{esc(r["updated_at"][:19].replace("T", " "))}</td>'
                       f'<td>{msg_link(r["chat_id"], r["message_id"])}</td>'
                       f'<td title="{esc(r["role"])}">{esc(files.describe_role(r["role"], mirror_of(r["chat_id"], r["message_id"])))}</td>'
                       f'<td>{units.size(r["size"] or 0)}</td><td class="err">{esc(r["error"] or "")}</td></tr>'
                       for r in failed)
        parts.append(f'<div class="table-wrap"><table class="stats-table"><tr><th>when</th><th>message</th>'
                     f'<th>file</th><th>size</th><th>error</th></tr>{rows}</table></div>')
    else:
        parts.append('<p class="muted">None.</p>')
    parts.append(f"<h2>Link capture errors ({len(captures)})</h2>")
    if captures:
        rows = "".join(f'<tr><td>{esc(r["captured_at"][:19].replace("T", " "))}</td>'
                       f'<td>{msg_link(r["chat_id"], r["message_id"])}</td><td>{esc(r["kind"])}</td>'
                       f'<td class="url">{esc(r["url"])}</td><td class="err">{esc(r["detail"])}</td></tr>'
                       for r in captures)
        parts.append(f'<div class="table-wrap"><table class="stats-table"><tr><th>when</th><th>message</th>'
                     f'<th>kind</th><th>url</th><th>error</th></tr>{rows}</table></div>')
    else:
        parts.append('<p class="muted">None.</p>')
    recovered = a.db.execute(
        "SELECT chat_id, message_id, role, error, failed_at, recovered_at FROM download_recoveries "
        "ORDER BY recovered_at DESC LIMIT 200").fetchall()
    healed = a.db.execute(
        "SELECT e.chat_id, e.message_id, e.kind, e.url, e.detail, e.captured_at AS failed_at, "
        "min(o.captured_at) AS recovered_at FROM link_captures e JOIN link_captures o ON o.url = e.url AND "
        "o.kind = e.kind AND o.status IN ('ok', 'unavailable') AND o.id > e.id WHERE e.status = 'error' "
        "GROUP BY e.id ORDER BY recovered_at DESC LIMIT 200").fetchall()
    if not show_all:
        if recovered or healed:
            parts.append(f'<p class="muted"><a href="/errors?show=all">✓ {len(recovered) + len(healed)} recovered '
                         f'errors</a> are hidden.</p>')
    else:
        parts.append(f'<h2 class="ok">✓ Recovered ({len(recovered) + len(healed)})</h2>')
    if show_all and (recovered or healed):
        rows = "".join(
            f'<tr><td>{esc(r["recovered_at"][:19].replace("T", " "))}</td><td>{msg_link(r["chat_id"], r["message_id"])}</td>'
            f'<td>{esc(files.describe_role(r["role"], mirror_of(r["chat_id"], r["message_id"])))}</td>'
            f'<td>{esc(r["failed_at"][:19].replace("T", " "))}</td><td class="was">{esc(r["error"])}</td></tr>'
            for r in recovered)
        rows += "".join(
            f'<tr><td>{esc(r["recovered_at"][:19].replace("T", " "))}</td><td>{msg_link(r["chat_id"], r["message_id"])}</td>'
            f'<td>{esc(r["kind"].replace("_", " "))}<div class="muted url">{esc(r["url"])}</div></td>'
            f'<td>{esc(r["failed_at"][:19].replace("T", " "))}</td><td class="was">{esc(r["detail"])}</td></tr>'
            for r in healed)
        parts.append(f'<div class="table-wrap"><table class="stats-table"><tr><th>recovered</th><th>message</th>'
                     f'<th>what</th><th>failed</th><th>the error was</th></tr>{rows}</table></div>')
    elif show_all:
        parts.append('<p class="muted">None.</p>')
    problems = log_problems()
    parts.append(f"<h2>Recent warnings and errors in the log ({len(problems)})</h2>")
    if problems:
        items = "".join(f'<li><span class="muted">{esc(when)}</span> <b class="lvl-{esc(level.lower())}">'
                        f'{esc(level)}</b> <span class="logmsg">{esc(text)}</span></li>' for when, level, text in problems)
        parts.append(f'<ul class="log-problems">{items}</ul>')
    else:
        parts.append('<p class="muted">None.</p>')
    return page("Errors", "".join(parts))


def status_page(a: Archive) -> bytes:
    data = status_data(a)
    t = data["totals"]
    head = ('<tr><th>chat</th><th>messages</th><th>versions</th><th>images</th><th>videos</th><th>files</th>'
            '<th>stored</th><th>pending</th><th>failed</th><th>links ok / none / error</th><th>last change</th></tr>')
    rows = "".join(
        f'<tr><td><a href="/chat/{c["chat_id"]}">{esc(c["title"])}</a></td><td>{units.count(c["messages"])}</td>'
        f'<td>{units.count(c["versions"])}</td><td>{units.count(c["images"])}</td><td>{units.count(c["videos"])}</td>'
        f'<td>{units.count(c["files"])}</td><td>{units.size(c["stored_mb"] * 1e6)}</td>'
        f'<td>{units.count(c["pending"])} ({units.size(c["pending_mb"] * 1e6)})</td><td>{units.count(c["failed"])}</td>'
        f'<td>{units.count(c["captures_ok"])} / {units.count(c["captures_none"])} / '
        f'{units.count(c["captures_error"])}</td>'
        f'<td>{esc(c["last_change"][:19].replace("T", " "))}</td></tr>' for c in data["chats"])
    live = "● syncing now" if t["syncing"] else "idle"
    body = (f'<a class="back" href="/">← All chats</a><h1>Archive status</h1>'
            f'<div class="status-bar" data-live="{int(t["syncing"])}"><span id="status-line">{esc(status_line(t))}'
            f'</span> <span class="syncing">{live}</span></div>'
            f'<div class="table-wrap"><table class="stats-table" id="status-table">{head}{rows}</table></div>'
            f'<p><a href="/errors">All errors →</a></p>'
            f'<p class="muted">Pending sizes are what Telegram declares; "none" are links Telegram has no preview for. '
            f'Updates every 2 seconds while a sync is running.</p>')
    return page("Status", body)


def _counted(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


BADGE_TIPS = {  # what each part of a home row's state means
    "syncing": "a sync is reading this chat's messages or downloading its files right now",
    "pending": "files found in messages and not downloaded yet; the next sync (or the running one) gets them",
    "failed": "show the messages whose files failed to download (retried on every sync)",
    "complete": "every message from the chat's first to its newest is archived, without gaps; files may still be "
                "downloading",
    "gaps": "stretches of the history no sync has read yet (marked in the chat's timeline)",
    "partial": "messages older than the oldest archived one were never read",
    "unknown": "synced before history coverage was recorded; the next sync records it",
}


def chat_badge(a: Archive, c: dict[str, Any] | None) -> list[tuple[str, str]]:
    """A chat's state in a few words for its row on the home page: (css class, text) pairs."""
    if c is None:
        return []
    parts = []
    if c.get("syncing"):
        parts.append(("syncing", "● syncing now"))
    if c.get("pending"):
        parts.append(("pending", f'{c["pending"]:,}\u00a0pending ({units.size(c["pending_mb"] * 1e6)})'.replace(" ", "\u00a0")))
    if c.get("failed"):
        parts.append(("failed", f'{c["failed"]:,}\u00a0failed'))
    cov = coverage.summary(a.db, c["chat_id"])
    if not cov["tracked"]:
        parts.append(("unknown", "coverage unknown"))
    elif cov["complete"]:
        parts.append(("complete", "✓\u00a0all\u00a0messages"))
    else:
        if cov["gaps"]:
            parts.append(("gaps", f'⚠\u00a0{cov["gaps"]}\u00a0gap{"s" if cov["gaps"] != 1 else ""}'))
        if not cov["to_start"]:
            parts.append(("partial", "older not loaded"))
    return parts


def badge_html(chat_id: int, parts: list[tuple[str, str]]) -> str:
    """The failed part opens the chat's failed messages: a span acting as a link, the row itself being one."""
    def part(cls: str, text: str) -> str:
        link = f' role="link" tabindex="0" data-href="/chat/{chat_id}?tags=failed"' if cls == "failed" else ""
        tip = f' title="{esc(BADGE_TIPS[cls])}"' if cls in BADGE_TIPS else ""
        return f'<span class="badge-part {cls}"{link}{tip}>{esc(text)}</span>'
    return " ".join(part(cls, text) for cls, text in parts)


def home(a: Archive) -> bytes:
    rows = a.db.execute("SELECT chat_id, count(*) AS n, min(date) AS first, max(date) AS last FROM messages "
                        "GROUP BY chat_id ORDER BY last DESC").fetchall()
    media_counts = {r["chat_id"]: r for r in a.db.execute(
        "SELECT f.chat_id, sum(m.mime LIKE 'image/%') AS images, sum(m.mime LIKE 'video/%') AS videos, "
        "sum(m.mime NOT LIKE 'image/%' AND m.mime NOT LIKE 'video/%') AS files "
        "FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' GROUP BY f.chat_id")}
    states = {c["chat_id"]: c for c in status_data(a)["chats"]}
    items = []
    for r in rows:
        counts = media_counts.get(r["chat_id"])
        parts = [_counted(r["n"], "message")]
        if counts:
            parts += [_counted(counts[k], word) for k, word in (("images", "image"), ("videos", "video"),
                                                                ("files", "file")) if counts[k]]
        stored = (states.get(r["chat_id"]) or {}).get("stored_mb") or 0
        if stored:
            parts.append(units.size(stored * 1e6))  # what its files take on disk
        span = f'{render.when(r["first"])[:10]} – {render.when(r["last"])[:10]}'
        items.append(f'<a href="/chat/{r["chat_id"]}">{a.avatar(r["chat_id"])}<span class="chat-info">'
                     f'<span class="chat-name">{a.kind_icon(r["chat_id"])}{esc(a.chat_title(r["chat_id"]) or r["chat_id"])}'
                     f'</span><span class="meta"><span>{esc(" · ".join(parts))}</span><span class="span">{esc(span)}</span></span>'
                     f'<span class="chat-badge" data-chat="{r["chat_id"]}">{badge_html(r["chat_id"], chat_badge(a, states.get(r["chat_id"])))}'
                     f'</span>{progress_html(str(r["chat_id"]), (states.get(r["chat_id"]) or {}).get("progress"))}'
                     f'</span></a>')
    if len(rows) > 1:  # the Timeline: every chat in one, as the first row (a chat of chats)
        total = sum(r["n"] for r in rows)
        media = [sum(c[k] or 0 for c in media_counts.values()) for k in ("images", "videos", "files")]
        parts = [_counted(total, "message")] + [_counted(n, word) for n, word in zip(media, ("image", "video", "file"))
                                                 if n]
        stored = sum((c.get("stored_mb") or 0) for c in states.values())
        if stored:
            parts.append(units.size(stored * 1e6))
        span = f'{render.when(min(r["first"] for r in rows))[:10]} – {render.when(max(r["last"] for r in rows))[:10]}'
        items.insert(0, f'<a href="/all" class="timeline-row" title="every archived message by date, from every chat">'
                        f'{a.timeline_avatar()}<span class="chat-info"><span class="chat-name">Timeline</span>'
                        f'<span class="meta"><span>{esc(" · ".join(parts))} · {len(rows)} chats</span>'
                        f'<span class="span">{esc(span)}</span></span>'
                        f'<span class="chat-badge muted">every chat in one, by date</span></span></a>')
    known = a.db.execute("SELECT count(*) FROM chats").fetchone()[0]
    from kept.viewer import setup_page
    invite = ('<a class="setup-invite" href="/setup"><b>👋 Finish setting up Kept</b><span>A few questions, each '
              'explained: a lock for your Telegram login, connecting Telegram, what to do with photos and videos. '
              'About ten minutes.</span><span class="go">Open the setup guide ›</span></a>'
              if setup_page.needed() else "")
    body = (f'{status_bar(a)}{invite}<h1>Archived chats <a class="all-chats-link" href="/chats">All your chats '
            f'({known:,}) →</a></h1><div class="chats">{"".join(items) or "<p class=muted>Nothing archived yet.</p>"}'
            f'</div>')
    return page("Archive", body)


KIND_NAMES = {"saved": "Saved Messages", "private": "private", "group": "group", "supergroup": "supergroup",
              "channel": "channel", "secret": "secret chat"}


def all_chats(a: Archive) -> bytes:
    """Every chat the archive knows (the chat list from `chats --refresh`, plus chats seen as forward sources):
    archived ones with their numbers, the rest with the command that starts them. Filtered in the page."""
    archived = {r[0]: (r[1], r[2]) for r in a.db.execute("SELECT chat_id, count(*), max(date) FROM messages "
                                                          "GROUP BY chat_id")}
    rows = a.db.execute("SELECT chat_id, kind, title, lists, coalesce(json_extract(raw, '$.last_message.date'), 0) "
                        "AS last, coalesce(json_extract(raw, '$.message_auto_delete_time'), 0) AS timer "
                        "FROM chats").fetchall()

    def order(r: sqlite3.Row) -> tuple:
        lists = json.loads(r["lists"] or "[]")
        place = 0 if r["chat_id"] in archived else 1 if "main" in lists else 2 if "archive" in lists else 3
        return place, -(archived.get(r["chat_id"], (0, 0))[1]), r["title"].lower()

    lists_seen: dict[str, int] = {}
    items = []
    for r in sorted(rows, key=order):
        chat_id, lists = r["chat_id"], json.loads(r["lists"] or "[]")
        for name in lists:
            lists_seen[name] = lists_seen.get(name, 0) + 1
        chips = "".join(f'<span class="list-chip">{esc(n)}</span>' for n in lists) or \
            '<span class="list-chip faint">seen as a forward source</span>'
        if chat_id in archived:
            count, last = archived[chat_id]
            state = (f'<span class="archived-state">{count:,} message{"s" if count != 1 else ""} · last '
                     f'{esc(render.when(last)[:10])}</span>')
            href = f"/chat/{chat_id}"
        elif r["timer"]:  # Telegram deletes its messages after a while: not to be kept (API terms 1.4)
            state = (f'<span class="not-archived timed" title="Telegram\'s API terms forbid keeping messages from '
                     f'disappearing, so a sync skips this chat">⏱ messages disappear after '
                     f'{esc(render.duration(r["timer"]))} · not archived</span>')
            href = ""
        else:
            state = (f'<span class="not-archived">not archived · <kept-sync-button chat="{chat_id}">'
                     f'</kept-sync-button></span>')
            href = ""
        title = f'{a.kind_icon(chat_id)}{esc(r["title"] or str(chat_id))}'
        name = f'<a href="{href}">{title}</a>' if href else title
        active = max(r["last"] or 0, archived.get(chat_id, (0, 0))[1] or 0)  # newest message, archived or not
        when = f'<span class="last-active">{esc(render.when(active)[:10])}</span>' if active else ""
        items.append(f'<div class="known-chat" data-title="{esc((r["title"] or "").lower())}" data-kind="{esc(r["kind"])}" '
                     f'data-date="{active}" data-order="{len(items)}" '
                     f'data-lists="{esc("|".join(lists) or "-")}" data-archived="{int(chat_id in archived)}">'
                     f'{a.avatar(chat_id, 32)}<span class="chat-info"><span class="chat-line"><span class="chat-name">'
                     f'{name}</span>{when}</span><span class="meta"><span class="chips"><span class="kind-name">'
                     f'{esc(KIND_NAMES.get(r["kind"], r["kind"]))}</span>{chips}</span>{state}</span></span></div>')
    kinds = sorted({r["kind"] for r in rows}, key=lambda k: list(KIND_NAMES).index(k) if k in KIND_NAMES else 99)
    toggles = ('<div class="chat-filters"><input id="chat-filter" type="search" placeholder="Filter by name" '
               'autocomplete="off">'
               '<span class="filter-group"><button type="button" class="pick" data-archived="1">archived</button>'
               '<button type="button" class="pick" data-archived="0">not archived</button></span>'
               '<span class="filter-group">' + "".join(
                   f'<button type="button" class="pick" data-kind="{esc(k)}">{esc(KIND_NAMES.get(k, k))}</button>'
                   for k in kinds) + '</span><span class="filter-group">' + "".join(
                   f'<button type="button" class="pick" data-list="{esc(n)}">{esc(n)} ({c})</button>'
                   for n, c in sorted(lists_seen.items(), key=lambda i: (i[0] not in ("main", "archive"), i[0])))
               + '</span><span class="filter-group sort-group">sort: '
                 '<button type="button" class="sort on" data-sort="order">archived first</button>'
                 '<button type="button" class="sort" data-sort="date">recent</button>'
                 '<button type="button" class="sort" data-sort="name">name</button></span>'
                 '<span id="chat-count" class="muted"></span></div>')
    note = ('<p class="muted">From your chat list (refresh it with <code>kept telegram chats --refresh</code>) and '
            'the chats messages were forwarded from. Archive starts the Sync job for a chat; press it on several: '
            'one sync runs at a time, the others wait in the queue (Jobs) and start by themselves. On the '
            'command line: <code>kept telegram sync --chat ID --chat ID</code>.</p>')
    body = (f'<a class="back" href="/">← Archived chats</a><h1>All your chats ({len(rows):,})</h1>{note}{toggles}'
            f'<div id="all-chats">{"".join(items)}</div>'
            f'<script type="module" src="/static/components/sync-button.js"></script>')
    return page("All chats", body)


def _date_filter(params: dict[str, str]) -> tuple[str, list[Any], str]:
    """SQL condition on m.date for the optional from/to dates, its parameters, and a description."""
    sql, args, words = "", [], []
    if (since := dates.day_start(params.get("from"))) is not None:
        sql += " AND m.date >= ?"
        args.append(since)
        words.append(f"from {params['from']}")
    if (until := dates.day_end(params.get("to"))) is not None:
        sql += " AND m.date <= ?"
        args.append(until)
        words.append(f"to {params['to']}")
    return sql, args, " ".join(words)


def _link(path: str, params: dict[str, Any]) -> str:
    kept = {k: v for k, v in params.items() if v is not None and v != "" and not (k == "skip" and v == 0)}
    return path + ("?" + urlencode(kept) if kept else "")


def filter_form(path: str, params: dict[str, str], with_limit: bool) -> str:
    hidden = f'<input type="hidden" name="q" value="{esc(params["q"])}">' if "q" in params else ""
    limit = (f'<label>show <input type="number" name="limit" min="1" max="1000" value="{esc(params.get("limit", ""))}"'
             f' placeholder="{PAGE_SIZE}"></label>') if with_limit else ""
    return (f'<form class="filters" action="{esc(path)}">{hidden}'
            f'<label>from <input type="date" name="from" value="{esc(params.get("from", ""))}"></label>'
            f'<label>to <input type="date" name="to" value="{esc(params.get("to", ""))}"></label>{limit}'
            f'<button>Apply</button> <a href="{esc(_link(path, {"q": params.get("q")}))}">clear</a></form>')


RAIL_MAX_TICKS = 120  # more periods than this are merged: days into weeks, then weeks into months


def date_rail(a: Archive, chat_id: int, date_sql: str, date_args: list[Any], keep: dict[str, Any],
              tag_sql: str = "", tag_args: list[Any] | None = None) -> str:
    """Time-Machine-style timeline on the right edge: a tick per day with messages, oldest at the top, "Now" at the
    bottom; days merge into weeks, then months, when there are too many. A tick opens the chat at its first message,
    reading downward."""
    days = a.db.execute(f"SELECT date(m.date, 'unixepoch', 'localtime') AS day, count(*) AS n, "
                        f"min(m.message_id) AS first FROM messages m WHERE m.chat_id = ?{date_sql}{tag_sql} "
                        f"GROUP BY day ORDER BY day", [chat_id, *date_args, *(tag_args or [])]).fetchall()
    if not days:
        return ""
    import datetime as _dt
    failed_names: dict[str, list[str]] = {}
    for r in a.db.execute(
            f"SELECT date(m.date, 'unixepoch', 'localtime') AS day, f.role, f.message_id FROM message_files f "
            f"JOIN messages m USING (chat_id, message_id) WHERE f.chat_id = ? AND f.status = 'failed'{date_sql}",
            [chat_id, *date_args]):
        failed_names.setdefault(r[0], []).append(f"{files.describe_role(r[1])} #{r[2] >> 20}")
    files_by_day = {r[0]: (r[1] or 0, r[2] or 0) for r in a.db.execute(
        f"SELECT date(m.date, 'unixepoch', 'localtime') AS day, sum(f.status = 'pending'), sum(f.status = 'failed') "
        f"FROM message_files f JOIN messages m USING (chat_id, message_id) WHERE f.chat_id = ?{date_sql} "
        f"GROUP BY day", [chat_id, *date_args])}

    def week_of(day: str) -> str:
        d = _dt.date.fromisoformat(day)
        return (d - _dt.timedelta(days=d.weekday())).isoformat()  # Monday

    # (start, end, messages, first message id, files pending, files failed)
    periods = [(d["day"], d["day"], d["n"], d["first"], *files_by_day.get(d["day"], (0, 0))) for d in days]
    level = "day"
    for level_name, key in (("week", week_of), ("month", lambda day: day[:7] + "-01")):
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
        return begin, begin, begin

    path, ticks, month = f"/chat/{chat_id}", [], None
    for begin, finish, n, first, pending, failed in periods:
        new_month = begin[:7] != month
        month = begin[:7]
        active = begin  # the first day with messages: names the month (a week may start in the one before)
        begin, finish, when = bounds(begin)
        label = f"{when} · {n} message{'s' if n != 1 else ''}"
        label += f" · {pending} file{'s' if pending != 1 else ''} pending" if pending else ""
        names: list[str] = []
        if failed:
            names = [n for day, ns in failed_names.items() if begin <= day <= finish for n in ns]
            label += f" · {failed} failed: " + ", ".join(names[:3]) + (" …" if len(names) > 3 else "")
        state = " failed" if failed else (" pending" if pending else "")
        month_label = f'<span class="rail-month">{_dt.date.fromisoformat(active).strftime("%b %Y")}</span>' \
            if new_month else ""
        href = _link(path, {**keep, "after": first - 1})
        ticks.append(f'<a class="rail-tick{" month-start" if new_month else ""}{state}" href="{esc(href)}" draggable="false" '
                     f'data-start="{begin}" data-end="{finish}" data-label="{esc(label)}" aria-label="{esc(label)}" '
                     f'data-when="{esc(when)}" data-n="{n}" data-pending="{pending}" data-failed="{failed}" '
                     f'data-failed-names="{esc(", ".join(names[:3]) + (" …" if len(names) > 3 else "")) if failed else ""}">'
                     f'{month_label}<span class="rail-line"></span></a>')
    now = f'<a class="rail-now" href="{esc(_link(path, keep))}" title="the newest messages">Now</a>'
    return f'<nav id="rail" aria-label="Timeline">{"".join(ticks)}{now}</nav><div id="rail-tip" hidden></div>'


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
    icon = lambda inner: f'<span class="tag-icon">{inner}</span>'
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
    path = f"/chat/{chat_id}"
    sections: dict[str, list[str]] = {}
    for tag in remembered(a.db, chat_id, "counts", lambda: tags.counts(a.db, chat_id, [])):  # whole chat: stays put
        on = tag["key"] in active
        if not tag["count"]:
            continue
        chosen = [] if on else [tag["key"]]  # one tag at a time: a click switches, a second click clears
        href = _link(path, {**keep, "tags": ",".join(chosen) or None})
        tip = f'{_tag_text(a, tag)} · {tag["count"]:,} · {"remove" if on else "add"} this filter'
        sections.setdefault(tag["section"], []).append(
            f'<a class="tag{" on" if on else ""}" href="{esc(href)}" title="{esc(tip)}" data-key="{esc(tag["key"])}" '
            f'data-name="{esc(_tag_text(a, tag).lower())}">'
            f'<span class="tag-name">{_tag_label(a, tag)}</span><span class="tag-count">{tag["count"]:,}</span></a>')
    body = "".join(f'<div class="tag-section"><div class="tag-title">{esc(name)}</div>{"".join(items)}</div>'
                   for name, items in sections.items())
    clear = (f'<a class="tag-clear" href="{esc(_link(path, {**keep, "tags": None}))}" title="clear filters">✕'
             f'<span class="tag-clear-text"> clear filters</span></a>' if active else "")
    # Collapsed to icons or not, remembered in this browser; set before the sidebar is drawn, so it never jumps
    early = ("<script>try{if(localStorage.getItem('kept-tags-narrow')==='1')"
             "document.documentElement.classList.add('tags-narrow')}catch(e){}</script>")
    toggle = ('<button type="button" class="tags-toggle" title="show only the icons, or the names too">'
              '«</button>')
    finder = ('<input type="search" class="tags-filter" placeholder="Filter tags" aria-label="filter the tags by name" '
              'title="type part of a name; Enter opens the first match, Esc clears">')
    return f'{early}<nav id="tags" aria-label="Filters"><div class="tags-top">{finder}{toggle}</div>{clear}{body}</nav>'


def active_filter(a: Archive, chat_id: int, active: list[str], keep: dict[str, Any]) -> str:
    if not active:
        return ""
    labels = {t["key"]: _tag_label(a, t) for t in remembered(a.db, chat_id, "counts", lambda: tags.counts(a.db, chat_id, []))}
    chips = " ".join(f'<span class="chip">{labels.get(k, esc(k))}</span>' for k in active)
    return (f'<div class="active-filter">filtered: {chips} <a href="{esc(_link(f"/chat/{chat_id}", {**keep, "tags": None}))}">'
            f'clear</a></div>')


def chat_grouping(a: Archive, chat_id: int, state: blocks.State) -> tuple:
    """(duplicate and reply groups, copies, similar pictures, replies) of one chat, remembered per its state."""
    rules = settings_file.load().duplicates

    def grouping() -> tuple:
        scanned, prints = duplicates.scan(a.db, chat_id), picture.load(a.db, chat_id)  # read once, used twice
        replies = duplicates.reply_links(a.db, chat_id)
        dups = duplicates.groups(a.db, chat_id, state, rules=rules, scanned=scanned, prints=prints, replies=replies)
        copies = duplicates.groups(a.db, chat_id, state, include_manual=True, rules=rules, scanned=scanned,
                                   prints=prints, with_replies=False)  # also inside blocks, for "copy of #N"
        return dups, copies, similar_pictures(a, chat_id, rules, copies), replies
    return tuple(remembered(a.db, chat_id, "grouping", grouping))


def archived_originals(a: Archive, rows: list[sqlite3.Row]) -> dict[int, tuple[int, int]]:
    """message id -> (chat, message) of the post it was forwarded from, for posts archived in another chat."""
    wanted: dict[int, tuple[int, int]] = {}
    for r in rows:
        origin = (render.raw_json(r["raw"]).get("forward_info") or {}).get("origin") or {}
        chat, message = origin.get("chat_id"), origin.get("message_id")
        if origin.get("@type") == "messageOriginChannel" and chat and message and int(chat) != r["chat_id"]:
            wanted[r["message_id"]] = (int(chat), int(message))
    if not wanted:
        return {}
    keys = sorted(set(wanted.values()))
    found = set()
    for i in range(0, len(keys), 400):  # SQLite's parameter limit
        part = keys[i:i + 400]
        marks = " OR ".join("(chat_id = ? AND message_id = ?)" for _ in part)
        found |= {(r[0], r[1]) for r in a.db.execute(f"SELECT chat_id, message_id FROM messages WHERE {marks}",
                                                     [x for k in part for x in k])}
    return {m: origin for m, origin in wanted.items() if origin in found}


def originals_together(a: Archive, originals: list[tuple[int, int]]) -> bool:
    """Whether these originals are one post, or parts of one group in their chat: an album, a sent-together batch, or
    one block there. Posts the forwarding chat put together from separate ones are not."""
    chats, ids = {c for c, _ in originals}, sorted({m for _, m in originals})
    if len(chats) != 1:
        return False
    if len(ids) == 1:
        return True
    chat_id = chats.pop()
    marks = ",".join("?" * len(ids))
    albums = {int(render.raw_json(r[0]).get("media_album_id") or 0) for r in a.db.execute(
        f"SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id IN ({marks})", (chat_id, *ids))}
    if len(albums) == 1 and 0 not in albums:
        return True
    state = blocks.load(a.db, chat_id)
    wanted = set(ids)
    if any(wanted <= set(g) for g in blocks.runs(blocks.same_second(a.db, chat_id, ids), state)):
        return True
    return any(wanted <= set(b["members"]) for b in state["blocks"])


def _timeline_cursor(value: str | None) -> tuple[int, int, int] | None:
    """'date_chat_message' -> the three numbers of a place in the timeline, else None."""
    parts = (value or "").split("_")
    if len(parts) != 3 or not all(p.lstrip("-").isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def timeline(a: Archive, params: dict[str, str]) -> bytes:
    """Every archived message by date, across chats (Q38): each chat's own groups kept (blocks, copies, replies),
    never across chats (Q26); read-only, joining and cutting stay on the chat's page. Every card names its chat.
    Pages by (date, chat, message), loaded while scrolling."""
    limit = min(int(params["limit"]) if params.get("limit", "").isdigit() else PAGE_SIZE, 1000)
    date_sql, date_args, date_words = _date_filter(params)
    base = "FROM latest_versions l JOIN messages m USING (chat_id, message_id) WHERE 1 = 1" + date_sql
    select = "SELECT l.chat_id, l.message_id, l.version_no, l.raw, m.date " + base
    before, after = _timeline_cursor(params.get("before")), _timeline_cursor(params.get("after"))
    if after is not None:
        rows = a.db.execute(select + " AND (m.date, l.chat_id, l.message_id) > (?, ?, ?) "
                            "ORDER BY m.date, l.chat_id, l.message_id LIMIT ?", [*date_args, *after, limit]).fetchall()
    else:
        cursor = " AND (m.date, l.chat_id, l.message_id) < (?, ?, ?)" if before is not None else ""
        rows = a.db.execute(select + cursor + " ORDER BY m.date DESC, l.chat_id DESC, l.message_id DESC LIMIT ?",
                            [*date_args, *(before or ()), limit]).fetchall()
        rows = list(reversed(rows))
    place = lambda r: f'{r["date"]}_{r["chat_id"]}_{r["message_id"]}'
    exists = lambda op, r: a.db.execute(f"SELECT 1 {base} AND (m.date, l.chat_id, l.message_id) {op} (?, ?, ?) "
                                        f"LIMIT 1", [*date_args, r["date"], r["chat_id"], r["message_id"]]).fetchone()
    keep = {"from": params.get("from"), "to": params.get("to"), "limit": limit if limit != PAGE_SIZE else None}
    older = _link("/all", {**keep, "before": place(rows[0])}) if rows and exists("<", rows[0]) else ""
    newer = _link("/all", {**keep, "after": place(rows[-1])}) if rows and exists(">", rows[-1]) else ""
    out, start = [], 0
    for i in range(1, len(rows) + 1):  # runs of one chat: its own groups, under a label naming it
        if i < len(rows) and rows[i]["chat_id"] == rows[start]["chat_id"]:
            continue
        run, chat_id = rows[start:i], rows[start]["chat_id"]
        state = blocks.load(a.db, chat_id)
        dups, copies, similar, replies = chat_grouping(a, chat_id, state)
        groups = blocks.runs(blocks.same_second(a.db, chat_id, [r["message_id"] for r in run]), state,
                             exclude={m for g in dups for m in g})
        out.append(cards(a, chat_id, run, state, groups, None, dups, copies, similar, replies, editable=False,
                         timeline=True))
        start = i
    top = (f'<div id="older-sentinel" class="sentinel" data-href="{esc(older)}">'
           f'{"scroll up for older messages" if older else "beginning of the archive"}</div>')
    bottom = (f'<div id="newer-sentinel" class="sentinel" data-href="{esc(newer)}">'
              f'{"scroll down for newer messages" if newer else "newest message"}</div>')
    mode = "after" if after is not None else ("jump" if before is not None else "newest")
    messages = (f'{top}<div id="messages" class="readonly" data-all="1" data-mode="{mode}">{"".join(out)}</div>'
                f'{bottom}')
    if params.get("fragment"):
        return page("Timeline", messages)
    total = a.db.execute("SELECT count(*) " + base, date_args).fetchone()[0]
    chats = a.db.execute("SELECT count(DISTINCT chat_id) FROM messages").fetchone()[0]
    body = (f'<div class="chat-head"><a class="back" href="/" title="the list of all archived chats">← All chats</a>'
            f'<h1 class="chat-title">{a.timeline_avatar(36)}Timeline</h1><div class="muted">{total:,} messages from {chats} chats by '
            f'date{" · " + esc(date_words) if date_words else ""}; each chat keeps its own groups; join and cut in '
            f'the chat itself</div></div>{messages}')
    return page("Timeline", body)


def chat(a: Archive, chat_id: int, params: dict[str, str]) -> bytes:
    """A page of `limit` messages, oldest at the top (read top-down), optionally within from/to dates:
    the newest by default; `before=<id>` the page just older than that message; `after=<id>` the page just
    newer; `skip` = OFFSET counted newest first. Scrolling near either end loads the next page."""
    title = a.chat_title(chat_id) or str(chat_id)
    number = lambda key: int(params[key]) if params.get(key, "").isdigit() else None
    skip, before, after = number("skip") or 0, number("before"), number("after")
    limit = min(number("limit") or PAGE_SIZE, 1000)
    date_sql, date_args, date_words = _date_filter(params)
    active = tags.parse(params.get("tags"))[:1]  # one tag at a time (2026-12-14: several made the list jump)
    tag_filter, tag_args = tags.filter_sql(active, chat_id)
    if params.get("part") == "rail":  # the live refresh while a sync runs: the rail only, not the whole page
        keep = {"from": params.get("from"), "to": params.get("to"),
                "limit": limit if limit != PAGE_SIZE else None, "tags": ",".join(active) or None}
        return (date_rail(a, chat_id, date_sql, date_args, keep, tags.filter_sql(active, chat_id, "m.message_id")[0],
                          tag_args) + coverage_line(a, chat_id)).encode("utf-8")  # the script picks #rail and .coverage
    base = ("FROM latest_versions l JOIN messages m USING (chat_id, message_id) WHERE l.chat_id = ?" + date_sql +
            tag_filter)
    select = "SELECT l.chat_id, l.message_id, l.version_no, l.raw " + base
    args = [chat_id, *date_args, *tag_args]
    first, last = number("first"), number("last")
    if first is not None and last is not None:  # the stretch already on the page, after a block change
        rows = a.db.execute(select + " AND l.message_id BETWEEN ? AND ? ORDER BY l.message_id LIMIT 3000",
                            [*args, first, last]).fetchall()
    elif after is not None:
        rows = a.db.execute(select + " AND l.message_id > ? ORDER BY l.message_id LIMIT ?",
                            [*args, after, limit]).fetchall()
    else:
        cursor = " AND l.message_id < ?" if before is not None else ""
        rows = a.db.execute(select + cursor + " ORDER BY l.message_id DESC LIMIT ? OFFSET ?",
                            [*args, *([before] if before is not None else []), limit, skip]).fetchall()
        rows = list(reversed(rows))
    state = blocks.load(a.db, chat_id)
    dups, copies, similar, replies = chat_grouping(a, chat_id, state)
    rows, groups = whole_groups(a, chat_id, rows, select, args, state, {m for g in dups for m in g})
    spans = coverage.spans(a.db, chat_id)
    lead = ""
    if rows and spans:  # the hole may sit right above this page: between its first message and the one before
        first = rows[0]["message_id"]
        before = a.db.execute("SELECT max(message_id) FROM messages WHERE chat_id = ? AND message_id < ?",
                              (chat_id, first)).fetchone()[0]
        if before is not None and coverage.gap_between(spans, before, first):
            lead = gap_note(a, chat_id, before, first)
        elif before is None and (span := coverage.span_of(spans, first)) and not span.to_start:
            lead = gap_note(a, chat_id, None, first, oldest=True)
    hashtag_link = render.HASHTAG_LINK.set(lambda tag: _link(f"/chat/{chat_id}", {
        "from": params.get("from"), "to": params.get("to"), "tags": f"hashtag:{tag}"}))
    total = a.db.execute("SELECT count(*) " + base, args).fetchone()[0]
    keep = {"from": params.get("from"), "to": params.get("to"), "limit": limit if limit != PAGE_SIZE else None,
            "tags": ",".join(active) or None}
    path = f"/chat/{chat_id}"
    exists = lambda op, message_id: a.db.execute(f"SELECT 1 {base} AND l.message_id {op} ? LIMIT 1",
                                                 [*args, message_id]).fetchone() is not None
    older_href = _link(path, {**keep, "before": rows[0]["message_id"]}) if rows and exists("<", rows[0]["message_id"]) else ""
    newer_href = _link(path, {**keep, "after": rows[-1]["message_id"]}) if rows and exists(">", rows[-1]["message_id"]) else ""
    top = (f'<div id="older-sentinel" class="sentinel" data-href="{esc(older_href)}">'
           f'{"scroll up for older messages" if older_href else "beginning of the archive"}</div>')
    bottom = (f'<div id="newer-sentinel" class="sentinel" data-href="{esc(newer_href)}">'
              f'{"scroll down for newer messages" if newer_href else "newest message"}</div>')
    mode = "after" if after is not None else ("jump" if before is not None or skip else "newest")
    messages = (f'{top}<div id="messages" data-mode="{mode}">{lead}{cards(a, chat_id, rows, state, groups, spans, dups, copies, similar, replies)}'
                f'</div>{bottom}')
    if params.get("fragment"):  # pages loaded by the script (scrolling, dragging the rail): no sidebar, rail, status
        render.HASHTAG_LINK.reset(hashtag_link)
        return page(title, messages)
    summary = f"{total} messages{' · ' + esc(date_words) if date_words else ''}"
    # No filter form: the date rail navigates; ?from=, ?to= and ?limit= still work in the URL.
    body = (f'<div class="chat-head"><a class="back" href="/" title="the list of all archived chats">← All chats</a><h1 class="chat-title">{a.avatar(chat_id, 36)}<span class="title-text" title="{esc(title)}">'
            f'{a.kind_icon(chat_id)}{esc(title)}</span><span class="head-actions">'
            f'{share_switch(a, chat_id)}<kept-sync-button chat="{chat_id}" label="⟳ Sync" full></kept-sync-button>'
            f'<kept-chat-settings chat="{chat_id}"></kept-chat-settings>'
            f'<script type="module" src="/static/components/sync-button.js"></script>'
            f'<script type="module" src="/static/components/chat-settings.js"></script>'
            f'<button type="button" class="head-fold" aria-expanded="true" title="fold the header to one line (the '
            f'numbers and the run\'s stages in its tip); again to unfold">▴</button></span></h1>'
            f'{chat_status(a, chat_id)}{coverage_line(a, chat_id)}{active_filter(a, chat_id, active, keep)}</div>'
            f'{HEAD_FOLD}'
            f'{tag_sidebar(a, chat_id, active, keep)}'
            f'{date_rail(a, chat_id, date_sql, date_args, keep, tags.filter_sql(active, chat_id, "m.message_id")[0], tag_args)}'
            f'{messages}')
    render.HASHTAG_LINK.reset(hashtag_link)
    query = (f"in:{smart.quote(title)} " + " ".join(search_term(a, k) for k in active)) if active else ""
    return page(title, body, query)


SEARCH_HELP = """<details class="search-help"><summary>Filters you can type</summary><table>
<tr><td><code>has:video</code> <code>has:photo</code> <code>has:link</code> <code>has:preview</code> <code>has:iv</code></td>
<td>what the message holds (iv: an archived Instant View)</td></tr>
<tr><td><code>site:twitter</code> <code>site:youtube</code></td><td>links to the site, any of its hosts and mirrors</td></tr>
<tr><td><code>is:edited</code> <code>is:deleted</code> <code>is:failed</code> <code>is:pending</code> <code>is:broken</code>
<code>is:direct</code> <code>is:forwarded</code></td><td>state: deleted in Telegram, a download failed or waits, a link
Telegram has no preview for, written in the chat or forwarded</td></tr>
<tr><td><code>from:"News"</code> <code>from:-1001234</code></td><td>forwarded from a chat or person (name or id)</td></tr>
<tr><td><code>in:"Saved Messages"</code></td><td>only this chat</td></tr>
<tr><td><code>#hashtag</code></td><td>messages Telegram marked with it (their own text, not previews)</td></tr>
<tr><td><code>after:2026-01-01</code> <code>before:2026-02-01</code></td><td>sent on or after, before a day</td></tr>
<tr><td><code>-is:deleted</code> <code>-cats</code></td><td>a minus excludes a filter or a word</td></tr>
</table><p class="muted">Words search texts, captions and link previews; the last word may be a prefix. Everything must
match.</p></details>"""


def search(a: Archive, params: dict[str, str]) -> bytes:
    """Smart search (Q28): words and filters in one query, across every chat, newest first without words."""
    text = params.get("q", "")
    q = smart.parse(text)
    if q.empty:
        return page("Search", f"<p class=muted>Type words, filters, or both.</p>{SEARCH_HELP}", text)
    date_sql, date_args, date_words = _date_filter(params)  # ?from= and ?to= still work
    cond, cond_args = smart.conditions(q)
    try:
        if q.words:
            rows = a.db.execute(
                "SELECT m.chat_id, m.message_id, snippet(message_search, 0, char(1), char(2), '…', 18) AS snip, "
                f"m.date FROM message_search s JOIN messages m ON m.rowid = s.rowid WHERE message_search MATCH ?"
                f"{date_sql}{cond} ORDER BY rank LIMIT 200",
                (smart.fts(q.words), *date_args, *cond_args)).fetchall()
        else:
            rows = a.db.execute(
                "SELECT m.chat_id, m.message_id, m.date, (SELECT CASE WHEN v.text != '' THEN substr(v.text, 1, 240) "
                "ELSE '[' || v.content_type || ']' END FROM message_versions v WHERE v.chat_id = m.chat_id AND "
                "v.message_id = m.message_id ORDER BY v.version_no DESC LIMIT 1) AS snip "
                f"FROM messages m WHERE 1 = 1{date_sql}{cond} ORDER BY m.date DESC LIMIT 200",
                (*date_args, *cond_args)).fetchall()
    except sqlite3.OperationalError as e:
        log.info("viewer: search %r failed: %s", text, e)
        return page("Search", f"<p class=muted>Cannot search for that: {esc(e)}</p>{SEARCH_HELP}", text)
    rows, how, meaning_note = _with_meaning(a, q, rows, date_sql + cond, [*date_args, *cond_args])
    log.info("viewer: search %r: %s result%s", text, f"{len(rows)}+" if len(rows) == 200 else len(rows),
             "" if len(rows) == 1 else "s")

    def snippet(raw: str | None) -> str:
        raw = raw or ""
        if raw.startswith("[message") and raw.endswith("]"):  # no text: what kind of message it is
            return f'<span class="muted">[{esc(raw[8:-1].lower())}]</span>'
        return esc(raw).replace(chr(1), "<mark>").replace(chr(2), "</mark>")

    labels = {"words": ("words", "matched by its words"), "meaning": ("meaning", "matched by meaning"),
              "both": ("words + meaning", "matched by its words and by meaning")}
    page_no = int(params["page"]) if params.get("page", "").isdigit() else 0
    shown = rows[page_no * SEARCH_PAGE:(page_no + 1) * SEARCH_PAGE]

    def hit(r) -> str:  # the message as its card (as in the chat), under how it matched and where
        found = a.db.execute("SELECT l.chat_id, l.message_id, l.version_no, l.raw, m.date FROM latest_versions l "
                             "JOIN messages m USING (chat_id, message_id) WHERE l.chat_id = ? AND l.message_id = ?",
                             (r["chat_id"], r["message_id"])).fetchone()
        label = (f'<span class="match-how" title="{labels[h][1]}">{labels[h][0]}</span>'
                 if (h := how.get((r["chat_id"], r["message_id"]))) else "")
        where = f'<span class="snippet">{snippet(r["snip"])}</span>' if q.words and r["snip"] else ""
        card = cards(a, r["chat_id"], [found], blocks.empty(), editable=False, timeline=True) if found else ""
        return f'<div class="result">{f"<div class=result-head>{label}{where}</div>" if label or where else ""}{card}</div>'

    results = f'<div id="messages" class="readonly search-results">{"".join(hit(r) for r in shown)}</div>'
    keep = {"q": text, "from": params.get("from"), "to": params.get("to")}
    pager = "".join(
        f'<a class="pager" href="{esc(_link("/search", {**keep, "page": n or None}))}">{label}</a>'
        for n, label in ((page_no - 1, "‹ newer results" if not q.words else "‹ previous"),
                         (page_no + 1, "more results ›"))
        if 0 <= n and n * SEARCH_PAGE < len(rows))
    results += f'<div class="pagers">{pager}</div>' if pager else ""
    count = f"{len(rows)}+" if len(rows) == 200 else str(len(rows))
    heading = f'{count} result{"s" if len(rows) != 1 else ""} for “{esc(text)}”'
    problems = "".join(f'<p class="search-problem">⚠ {esc(p)}</p>' for p in q.problems)
    if meaning_note:
        problems += f'<p class="muted">Words only: {esc(meaning_note)}.</p>'
    body = (f'<h1>{heading}{" · " + esc(date_words) if date_words else ""}</h1>{problems}{SEARCH_HELP}'
            f'{"<p class=muted>The first 200, newest first.</p>" if len(rows) == 200 and not q.words else ""}'
            f'{results}')
    return page(f"Search: {text}", body, text)


def _with_meaning(a: Archive, q, rows: list, where_sql: str, args: list) -> tuple[list, dict, str]:
    """Merge matches by meaning into a word search (D053, Q52): the two ranked lists fused by rank, each hit labelled
    words, meaning or both. Returns (rows, {(chat, message): how}, why meaning was left out or "")."""
    if not q.words:
        return rows, {}, ""
    from kept.steps import vectors
    try:
        hits = vectors.by_meaning(a.db, settings_file.load(), " ".join(q.words), where_sql, args, limit=100)
    except vectors.Unavailable as e:
        return rows, {}, str(e)
    except (RuntimeError, OSError, ValueError, sqlite3.Error) as e:
        log.warning("viewer: search by meaning failed: %s", e)
        return rows, {}, "it failed (see the log)"
    words = [(r["chat_id"], r["message_id"]) for r in rows]
    meaning = [(c, m) for c, m, _ in hits]
    by_key = {(r["chat_id"], r["message_id"]): r for r in rows}
    missing = [k for k in meaning if k not in by_key]
    for start in range(0, len(missing), 400):  # meaning-only hits: their date and the start of their text
        chunk = missing[start:start + 400]
        pairs = ",".join("(?, ?)" for _ in chunk)
        for r in a.db.execute(
                "SELECT m.chat_id, m.message_id, m.date, (SELECT CASE WHEN v.text != '' THEN substr(v.text, 1, 240) "
                "ELSE '[' || v.content_type || ']' END FROM message_versions v WHERE v.chat_id = m.chat_id AND "
                "v.message_id = m.message_id ORDER BY v.version_no DESC LIMIT 1) AS snip FROM messages m "
                f"WHERE (m.chat_id, m.message_id) IN (VALUES {pairs})", [x for k in chunk for x in k]):
            by_key[(r["chat_id"], r["message_id"])] = r
    fused = [k for k in vectors.fuse(words, meaning) if k in by_key][:200]
    in_words, in_meaning = set(words), set(meaning)
    how = {k: "both" if k in in_words and k in in_meaning else "words" if k in in_words else "meaning" for k in fused}
    return [by_key[k] for k in fused], how, ""


def _without_preview(message: dict[str, Any]) -> dict[str, Any]:
    content = dict((versions.canonical(message).get("content") or {}))
    content.pop("link_preview", None)
    return content


def version_kind(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    """How a version came about, from the one before it: 'first seen', 'edited by the sender', 'link preview rebuilt
    by Telegram' (new copies of its files under new ids, D054) or 'filled in by Telegram'."""
    if before is None:
        return "first seen"
    if this.get("edit_date") != before.get("edit_date"):
        return "edited by the sender"
    if _without_preview(this) == _without_preview(before):
        return "link preview rebuilt by Telegram"
    return "filled in by Telegram"


def one_card(a: Archive, chat_id: int, message_id: int) -> bytes:
    """The newest version of one message as its card: a placeholder opened in place."""
    row = a.db.execute("SELECT * FROM latest_versions WHERE chat_id = ? AND message_id = ?",
                       (chat_id, message_id)).fetchone()
    if row is None:
        return page("Not found", "<p class=muted>No such message in the archive.</p>")
    urls, deleted = a.media_urls(chat_id, [message_id]), a.deleted(chat_id, [message_id])
    caps = a.captures(chat_id, [message_id]).get(message_id)
    return page("Message", message_card(a, row, urls, deleted, caps, chat_id=chat_id))


def message_history(a: Archive, chat_id: int, message_id: int) -> bytes:
    rows = a.db.execute("SELECT * FROM message_versions WHERE chat_id = ? AND message_id = ? ORDER BY version_no",
                        (chat_id, message_id)).fetchall()
    if not rows:
        return page("Not found", "<p class=muted>No such message in the archive.</p>")
    urls, deleted = a.media_urls(chat_id, [message_id]), a.deleted(chat_id, [message_id])
    caps = a.captures(chat_id, [message_id]).get(message_id)
    parts = []
    for v in rows:
        before = render.raw_json(rows[v["version_no"] - 2]["raw"]) if v["version_no"] > 1 else None
        kind = version_kind(render.raw_json(v["raw"]), before)
        parts.append(f'<div class="version"><div class="muted">Version {v["version_no"]} · captured '
                     f'{esc(v["captured_at"])} · {kind} · from {esc(v["source"])}</div>'
                     f'{message_card(a, v, urls, deleted, caps)}</div>')
    snapshots = a.db.execute("SELECT captured_at, state FROM message_states WHERE chat_id = ? AND message_id = ? "
                             "ORDER BY id", (chat_id, message_id)).fetchall()
    rows_html = []
    for snap in snapshots:
        state = render.raw_json(snap["state"])
        info = state.get("interaction_info") or {}
        reactions = " ".join(p for p in render.stats_parts({"interaction_info": {"reactions": info.get("reactions")}}))
        rows_html.append(f"<tr><td>{esc(snap['captured_at'][:16].replace('T', ' '))}</td>"
                         f"<td>{info.get('view_count') or 0}</td><td>{info.get('forward_count') or 0}</td>"
                         f"<td>{(info.get('reply_info') or {}).get('reply_count') or 0}</td><td>{esc(reactions)}</td>"
                         f"<td>{'📌' if state.get('is_pinned') else ''}</td></tr>")
    stats_html = (f'<h2>Views, forwards and reactions over time</h2><table class="stats-table"><tr><th>captured</th>'
                  f'<th>👁 views</th><th>↪ forwards</th><th>💬 replies</th><th>reactions</th><th>pinned</th></tr>'
                  f'{"".join(rows_html)}</table>') if snapshots else ""
    events = a.db.execute("SELECT event, at FROM message_events WHERE chat_id = ? AND message_id = ? ORDER BY id",
                          (chat_id, message_id)).fetchall()
    event_html = "".join(f"<li>{esc(e['event'])} · {esc(e['at'])}</li>" for e in events)
    title = a.chat_title(chat_id) or str(chat_id)
    body = (f'<a class="back" href="/" title="the list of all archived chats">← All chats</a><h1><a href="/chat/{chat_id}?before={message_id + 1}#m{message_id}">{esc(title)}</a> · message '
            f'{message_id}</h1>{"".join(parts)}{stats_html}' + (f"<h2>Events</h2><ul>{event_html}</ul>" if events else ""))
    return page(f"Message {message_id}", body)


def instant_view(a: Archive, capture_id: int) -> bytes:
    c = a.db.execute("SELECT * FROM link_captures WHERE id = ? AND kind = 'instant_view' AND status = 'ok'",
                     (capture_id,)).fetchone()
    if c is None:
        return page("Not found", "<p class=muted>No archived Instant View with that number.</p>")
    urls = a.media_urls(c["chat_id"], [c["message_id"]])
    media_url = lambda unique_id: urls.get((c["message_id"], unique_id))
    original = render.safe_url(c["source_url"]) or ""
    back = f'/chat/{c["chat_id"]}?before={c["message_id"] + 1}#m{c["message_id"]}'
    head = (f'<div class="back-row"><a class="back" href="/" title="the list of all archived chats">← All chats</a>'
            f'<a class="back" href="{back}" title="the message this article came from">← Back to the message</a></div>'
            f'<div class="muted">Instant View of <a href="{esc(original)}" target="_blank" rel="noopener noreferrer">'
            f'{esc(c["url"])}</a> · archived {esc(c["captured_at"][:10])}</div>')
    blocks = render.raw_json(c["raw"]).get("blocks")
    return page("Instant View", head + f'<article class="iv">{render.page_blocks(blocks, media_url)}</article>')


def _describe_change(request: Any) -> str:
    """A block change for the log: 'join #12, #13 onto #40 (after) in chat -100…' (message numbers as in Telegram)."""
    if not isinstance(request, dict):
        return "a malformed request"
    number = lambda m: f"#{int(m) >> 20}" if str(m).lstrip("-").isdigit() else repr(m)
    words = [str(request.get("action"))]
    if request.get("messages"):
        words.append(", ".join(number(m) for m in request["messages"][:20]) + (" …" if len(request["messages"]) > 20 else ""))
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
        """Every request at TRACE; one that took SLOW_MS or more to build at INFO, so slowness shows in the log."""
        took = (time.perf_counter() - started) * 1000
        log.log(logging.INFO if took >= SLOW_MS else TRACE, "viewer: %s %s -> %d, %s, %.0f ms%s", self.command,
                self.path[:300], status, f"{size / 1024:.0f} KB" if size >= 1024 else f"{size} B", took,
                " (slow)" if took >= SLOW_MS else "")

    def send_page(self, body: bytes, status: int = 200) -> None:
        self.log_request_done(getattr(self, "started", time.perf_counter()), status, len(body))
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, path: str) -> None:
        """A file of the frontend (/static/...): only inside the package's web folder, only the types it serves. The
        vendored libraries are pinned (cached a week); our components change with the code (checked each time)."""
        relative = path[len("/static/"):]
        target = (STATIC_DIR / relative).resolve()
        kind = STATIC_TYPES.get(target.suffix)
        if kind is None or not target.is_relative_to(STATIC_DIR) or not target.is_file():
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

    def do_GET(self) -> None:
        self.started = time.perf_counter()
        try:
            self._get()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass  # the browser hung up (a video paused or sought, a page left): normal, nothing to report

    host_names: tuple[str, ...] = ("127.0.0.1", "localhost")  # serve() adds [viewer] host and name

    def host_ok(self) -> bool:
        """Only requests addressed to this PC's viewer: a DNS-rebinding page names its own host."""
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {f"{name}:{port}" for name in self.host_names}

    def do_POST(self) -> None:
        self.started = time.perf_counter()
        try:
            self._post()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass

    def _post(self) -> None:
        if not self.host_ok() or not hmac.compare_digest(self.headers.get("X-Token", ""), WRITE_TOKEN):
            return self.send_json(b'{"error": "forbidden"}', 403)
        if urlsplit(self.path).path == "/api/settings":
            return self._post_setting()
        if urlsplit(self.path).path == "/api/tags":
            return self._post_tag()
        if urlsplit(self.path).path == "/api/chat-share":
            return self._post_share()
        if urlsplit(self.path).path == "/api/chat-settings":
            return self._post_chat_setting()
        if urlsplit(self.path).path in ("/api/setup/level", "/api/setup/done"):
            return self._post_setup(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path.startswith("/api/telegram/"):
            return self._post_telegram(urlsplit(self.path).path.rsplit("/", 1)[1])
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
        if urlsplit(self.path).path in ("/api/data/open", "/api/data/terminal"):
            from kept.store import datafolder
            try:
                (datafolder.open_folder if self.path.endswith("/open") else datafolder.open_terminal)()
            except OSError as e:
                return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
            return self.send_json(b'{"ok": true}')
        if urlsplit(self.path).path.startswith("/api/vault/"):
            return self._post_vault(urlsplit(self.path).path.rsplit("/", 1)[1])
        if urlsplit(self.path).path in ("/api/jobs/start", "/api/jobs/stop", "/api/jobs/cancel"):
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
            log.warning("viewer: block change waited %d ms for a sync's write and gave up: %s", self.write_wait_ms,
                        _describe_change(request))
            return self.send_json(json.dumps({"error": "the archive is busy (a sync is writing): try again in a "
                                                       "moment"}).encode("utf-8"), 503)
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

    def _post_telegram(self, action: str) -> None:
        """Telegram's API keys into the store, and the web login's steps (D078). Nothing typed is logged."""
        from kept.keys import vault
        from kept.viewer import vault_page
        from kept.sources.telegram import weblogin
        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 16 else {}
            if action == "keys":
                vault_page.put_telegram_keys(request)
            elif action == "start":
                weblogin.LOGIN.start()
            elif action == "answer":
                weblogin.LOGIN.answer(str(request.get("value") or ""))
            elif action == "cancel":
                weblogin.LOGIN.cancel()
            else:
                return self.send_json(b'{"error": "not found"}', 404)
        except (weblogin.LoginError, vault.VaultError, ValueError) as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        log.info("viewer: telegram %s", action)
        self.send_json(json.dumps(vault_page.telegram_json(), ensure_ascii=False).encode("utf-8"))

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
                found = scheduler.add(db, str(request.get("job") or ""), request.get("values") or {},
                                      int(request.get("every_minutes") or 0))
                log.info("viewer: schedule %d added: %s every %s min", found, request.get("job"),
                         request.get("every_minutes"))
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
        """The setup guide (D085): what Kept does with files (a level: the settings, then the models to fetch), or
        finished. Answers the guide's state, and for a level the models whose downloads the page queues."""
        from kept.viewer import setup_page
        length = int(self.headers.get("Content-Length") or 0)
        try:
            request = json.loads(self.rfile.read(length)) if 0 < length <= 1 << 12 else {}
        except ValueError:
            return self.send_json(b'{"error": "not JSON"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        try:
            download = setup_page.choose_level(db, str(request.get("level", ""))) if action == "level" else []
            if action == "done":
                setup_page.finish(db)
            db.commit()
            return self.send_json(json.dumps({"download": download, "state": setup_page.state_json(db)},
                                             ensure_ascii=False).encode("utf-8"))
        except ValueError as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        except sqlite3.OperationalError:
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()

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
                return self.send_json(json.dumps(jobs.submit(db, name, values)).encode("utf-8"))
            if action == "cancel":
                if not jobs.cancel(db, int(request.get("queued") or 0)):
                    return self.send_json(b'{"error": "no longer queued: it started or was cancelled"}', 400)
                return self.send_json(b'{"ok": true}')
            message = jobs.stop(db, int(request.get("run") or 0))
            return self.send_json(json.dumps({"message": message}).encode("utf-8"))
        except (ValueError, TypeError, OSError) as e:
            return self.send_json(json.dumps({"error": str(e)}).encode("utf-8"), 400)
        finally:
            db.close()

    def _post_share(self) -> None:
        """Share a chat with AI assistants, or stop (D059)."""
        from kept.assistants import mcp
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 1 << 12:
            return self.send_json(b'{"error": "bad request"}', 400)
        try:
            request = json.loads(self.rfile.read(length))
            chat_id, shared = int(request["chat_id"]), bool(request["shared"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(b'{"error": "not a share change"}', 400)
        db = archive.connect()
        db.execute(f"PRAGMA busy_timeout = {self.write_wait_ms}")
        try:
            if db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (chat_id,)).fetchone() is None:
                return self.send_json(b'{"error": "no such chat in the archive"}', 400)
            mcp.set_shared(db, chat_id, shared)
            db.commit()
        except sqlite3.OperationalError as e:
            db.rollback()
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            return self.send_json(b'{"error": "the archive is busy (a sync is writing): try again in a moment"}', 503)
        finally:
            db.close()
        log.info("viewer: chat %s %s AI assistants", chat_id, "shared with" if shared else "no longer shared with")
        self.send_json(json.dumps({"chat_id": chat_id, "shared": shared}).encode("utf-8"))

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
            count = db.execute("SELECT count(*) FROM message_tags WHERE chat_id = ? AND tag = ?",
                               (chat_id, tag)).fetchone()[0]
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
        log.info("viewer: tag %r %s message #%s of chat %s", tag, "added to" if add else "removed from",
                 message_id >> 20, chat_id)
        key = f"tag:{tag}"
        self.send_json(json.dumps({"key": key, "name": tag, "label": tags.label_of(key), "count": count,
                                   "href": _link(f"/chat/{chat_id}", {"tags": key})}, ensure_ascii=False).encode("utf-8"))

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
            return self.send_page(page("Forbidden", "<p class=muted>Open the viewer at its own address: "
                                       f"{esc(settings_file.load().viewer.url())}</p>"), 403)
        url = urlsplit(self.path)
        if url.path.startswith("/static/"):  # the frontend's files: no archive needed
            return self.send_static(url.path)
        params = {k: v[-1] for k, v in parse_qs(url.query).items()}
        a = Archive(self.archive_path)
        token = render.MEDIA_CAPTION.set(a.media_caption)
        try:
            if url.path == "/":
                return self.send_page(home(a))
            for key in ("from", "to"):  # a malformed date is simply ignored
                if not dates.valid(params.get(key)):
                    params.pop(key)
            if url.path == "/errors":
                return self.send_page(errors_page(a, params.get("show") == "all"))
            if url.path == "/status":
                return self.send_page(status_page(a))
            if url.path == "/chats":
                return self.send_page(all_chats(a))
            if url.path == "/status.json":
                data = status_data(a)
                data["totals"]["line"] = status_line(data["totals"])
                data["totals"]["short"] = status_line(data["totals"], counts=False) or "nothing pending"
                for c in data["chats"]:
                    c["line"] = status_line(c, failed=False)  # a chat page shows its failed count as a link
                    c["badge"] = chat_badge(a, c)
                return self.send_json(json.dumps(data, ensure_ascii=False).encode("utf-8"))
            if url.path == "/downloads.json":  # live card tints while a sync runs
                chat_id = int(params["chat"]) if params.get("chat", "").lstrip("-").isdigit() else 0
                ids = [int(x) for x in params.get("ids", "").split(",") if x.isdigit()][:1000]
                return self.send_json(json.dumps(a.downloads(chat_id, ids)).encode("utf-8"))
            if url.path == "/search":
                return self.send_page(search(a, params))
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
                from kept.store import datafolder
                return self.send_json(json.dumps(datafolder.summary(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/telegram":  # the API keys (set or not), the login (D078)
                from kept.viewer import vault_page
                return self.send_json(json.dumps(vault_page.telegram_json(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/vault/status":  # names, kinds and ways in; never a value
                from kept.viewer import vault_page
                return self.send_json(json.dumps(vault_page.status_json(), ensure_ascii=False).encode("utf-8"))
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
                return self.send_page(page("Set up Kept", setup_page.page_html(), components=True))
            if url.path == "/api/setup":
                from kept.viewer import setup_page
                return self.send_json(json.dumps(setup_page.state_json(a.db), ensure_ascii=False).encode("utf-8"))
            if url.path == "/doctor":
                from kept.viewer import doctor_page
                return self.send_page(page("Doctor", doctor_page.page_html(), components=True))
            if url.path == "/api/doctor":
                from kept.viewer import doctor_page
                return self.send_json(json.dumps(doctor_page.state_json(a.db), ensure_ascii=False).encode("utf-8"))
            if m := re.fullmatch(r"/jobs/(\d+)/log\.json", url.path):  # the log page follows a running run
                from kept.viewer import jobs_page
                found = jobs_page.log_json(a.db, int(m.group(1)))
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8") if found else
                                      b'{"error": "no such run"}', 200 if found else 404)
            if m := re.fullmatch(r"/jobs/(\d+)/log", url.path):
                from kept.viewer import jobs_page
                found = jobs_page.log_html(a.db, int(m.group(1)))
                return self.send_page(page("Run log", found) if found else
                                      page("Not found", "<p class=muted>No such run.</p>"), 200 if found else 404)
            if url.path == "/api/tag-names":
                return self.send_json(json.dumps({"names": tags.names(a.db)}, ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/modules/test":  # a module's check (D068); live: it may ask its site now
                from kept.steps import modules
                return self.send_json(modules.as_json(params.get("point", ""), params.get("key", ""),
                                                      params.get("live") == "1"))
            if url.path == "/api/chat-settings":  # each chat's own settings (D080); ?chat= for one
                from kept.store import chat_settings
                asked = params.get("chat", "")  # not "chat": that is the chat page's function
                found = chat_settings.catalog_json(a.db, int(asked) if asked.lstrip("-").isdigit() else None)
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/settings/health":
                return self.send_json(json.dumps(settings_page.health(), ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/mirror-test":
                found = settings_page.mirror_test(params.get("url", ""))
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if url.path == "/api/mirror-check":  # a mirror's Test (D088): Telegram asked about a few of your links
                from kept.sources.telegram import mirror_check
                found = mirror_check.check(a.db, params.get("name", ""), params.get("url", ""))
                return self.send_json(json.dumps(found, ensure_ascii=False).encode("utf-8"))
            if m := re.fullmatch(r"/chat/(-?\d+)", url.path):
                return self.send_page(chat(a, int(m.group(1)), params))
            if m := re.fullmatch(r"/message/(-?\d+)/(\d+)/card", url.path):
                return self.send_page(one_card(a, int(m.group(1)), int(m.group(2))))
            if m := re.fullmatch(r"/message/(-?\d+)/(\d+)", url.path):
                return self.send_page(message_history(a, int(m.group(1)), int(m.group(2))))
            if m := re.fullmatch(r"/iv/(\d+)", url.path):
                return self.send_page(instant_view(a, int(m.group(1))))
            if m := re.fullmatch(r"/media/([0-9a-f]{64})", url.path):
                return self.send_media(a, m.group(1))
            self.send_page(page("Not found", "<p class=muted>Not found.</p>"), 404)
        finally:
            render.MEDIA_CAPTION.reset(token)
            a.close()

    def send_json(self, body: bytes, status: int = 200) -> None:
        self.log_request_done(getattr(self, "started", time.perf_counter()), status, len(body))
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_media(self, a: Archive, sha256: str) -> None:
        row = a.db.execute("SELECT size, mime, extension, storage, data FROM media WHERE sha256 = ?",
                           (sha256,)).fetchone()
        if row is None:
            return self.send_page(page("Not found", "<p class=muted>Not in the archive.</p>"), 404)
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
        self.log_request_done(getattr(self, "started", time.perf_counter()),
                              206 if ranged else 200, end - start + 1)
        self.send_response(HTTPStatus.PARTIAL_CONTENT if ranged else HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")  # content-addressed
        if ranged:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if row["storage"] == "inline":
            self.wfile.write(row["data"][start:end + 1])
            return
        with media.external_path(sha256, row["extension"]).open("rb") as f:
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


def serve(port: int | None = None, open_browser: bool = True, with_scheduler: bool = False,
          with_tray: bool = False) -> None:
    """The viewer; with the scheduler (`kept serve`, D069), scheduled jobs start by themselves while it runs; with
    the tray (D073), an icon in Windows' notification area opens it, locks the secrets and stops it."""
    db = archive.connect()  # create and migrate before serving read-only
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
    db.close()
    if probed:
        print(f"Read the headers of {probed} media files.")
    address = settings_file.load().viewer  # [viewer] host, port, name (Q83); --port over it
    port = address.port if port is None else port
    handler = type("ArchiveHandler", (Handler,), {"archive_path": archive.path(),
                                                  "host_names": (address.host, address.name, "127.0.0.1", "localhost")})
    try:
        server = ThreadingHTTPServer((address.host, port), handler)
    except OSError:  # the port is taken: Kept started twice (a second double-click) opens the running one
        url = f"http://{address.name}:{port}/"
        if open_browser and _answers(url):
            print(f"Kept is already running: opening {url}")
            webbrowser.open(url)
            return
        raise
    url = f"http://{address.name}:{server.server_address[1]}/"  # a name, as passkeys need (D070)
    print(f"Viewer: {url}  (this PC only; Ctrl+C to stop)")
    from kept.keys import agent, vault
    keeper, held = agent.start()
    if held is None:
        print("Key agent: did not start; the viewer keeps the secret store itself (commands unlock on their own)")
    else:
        vault.VAULT = held  # unlocked once here, the store serves jobs and terminal commands too (D072)
        print("Key agent: on (unlock the secret store once; jobs and commands use it while serve runs)")
    ticker = None
    if with_scheduler:
        from kept.runs import scheduler
        ticker = scheduler.Scheduler()
        ticker.start()
        print("Scheduler: on (the Jobs page lists the schedules)")
    icon = None
    if with_tray:
        from kept.viewer import tray

        def stop_serve() -> None:
            print("Stopping (from the tray icon)...")
            threading.Thread(target=server.shutdown, name="tray-stop", daemon=True).start()
        icon = tray.start(url, on_open=lambda: webbrowser.open(url), on_lock=lambda: vault.VAULT.lock(),
                          on_stop=stop_serve, is_open=lambda: vault.VAULT.is_open())
        if icon is not None:
            print("Tray: the icon opens the viewer; right-click it to lock the secrets or stop")
    if open_browser:
        from kept.viewer import setup_page
        webbrowser.open(url + ("setup" if setup_page.needed() else ""))  # the first start: the setup guide (D085)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if icon is not None:
            icon.stop()
        if ticker is not None:
            ticker.stop()
        server.server_close()
        agent.stop(keeper)

