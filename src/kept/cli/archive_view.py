"""The archive as the reading commands see it (`kept chats list`, `kept messages search|get|list`, `kept tags`: D092,
Q102-Q105): every archived chat, a message as a plain object (who, when, text, preview, the text read in its pictures
and videos, transcripts, tags, its viewer link). It reads the store's neutral layer (the Item, D108; the messages'
sender column), never a source's JSON. Until 2026-12-17 this was the MCP server's tools (D059); MCP was removed
(D114, 50-decisions/30-REMOVED), its reading kept here for the command line.
"""

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Any

from kept.core import registry
from kept.store import archive, blocks, ids, items, smart, tags

MAX_TEXT = 4000  # characters of one message's text given at most (an Instant View can be long)


class ReadError(Exception):
    """A request that cannot be answered (no such chat or message, the archive busy): said in one line."""


def when(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M") if unix else ""


def _short(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + f"… [{len(text) - limit:,} more characters]"


class Reader:
    """One command's view of the archive: every archived chat, read only."""

    def __init__(self, db: sqlite3.Connection, max_results: int = 1000) -> None:
        from kept.core import settings

        self.db, self.max_results = db, max_results
        titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
        self.chats = {c: titles.get(c) or str(c) for (c,) in db.execute("SELECT DISTINCT chat_id FROM messages")}
        self._users: dict[int, str] = {}
        self.viewer = settings.load().viewer.url()

    def check(self, chat_id: Any) -> int:
        try:
            chat_id = int(chat_id)
        except (TypeError, ValueError):
            raise ReadError("a chat is a number (kept chats list)") from None
        if chat_id not in self.chats:
            raise ReadError(f"chat {chat_id} is not in the archive (kept chats list)")
        return chat_id

    def user(self, user_id: int) -> str:
        if user_id not in self._users:
            row = self.db.execute(
                "SELECT first_name, last_name, username FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            self._users[user_id] = items.person_name(*row) if row else f"user {user_id}"
        return self._users[user_id]

    def chat_title(self, chat_id: int) -> str:
        row = self.db.execute("SELECT title FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
        return row[0] if row else f"chat {chat_id}"

    def who(self, sender: str) -> str:
        """The sender as the messages table keeps it: 'user:<id>' or 'chat:<id>'."""
        kind, _, number = (sender or "").partition(":")
        if not number.lstrip("-").isdigit():
            return ""
        return self.user(int(number)) if kind == "user" else self.chat_title(int(number)) if kind == "chat" else ""

    def origin(self, forward: items.Forward | None) -> str:
        if forward is None:
            return ""
        if forward.kind == "user":
            return self.user(forward.user)
        if forward.kind == "chat":
            return self.chat_title(forward.chat)
        return forward.name or ("hidden user" if forward.kind == "hidden" else "")

    def message(
        self, chat_id: int, message_id: int, full: bool = False, tag_keys: dict[int, list[str]] | None = None
    ) -> dict[str, Any] | None:
        """One message as a plain object: who, when, text, preview, text read in its pictures and videos, transcripts,
        tags, and its viewer link. `full`: every version, longer texts, its files."""
        row = self.db.execute(
            "SELECT m.date, m.sender_id, l.raw, l.version_no FROM messages m JOIN latest_versions l "
            "USING (chat_id, message_id) WHERE m.chat_id = ? AND m.message_id = ?",
            (chat_id, message_id),
        ).fetchone()
        if row is None:
            return None
        raw = json.loads(row[2])
        item = items.item(raw)
        box = ids.container_of(self.db, chat_id)
        found: dict[str, Any] = {
            "chat_id": chat_id,
            "chat": self.chats.get(chat_id) or self.chat_title(chat_id),
            "message_id": message_id,
            "number": message_id >> 20,
            "date": when(row[0]),
            "viewer_url": f"{self.viewer}/chat/{box}?before={message_id + 1}#m{message_id}",
        }
        if who := self.who(row[1]):
            found["sender"] = who
        if origin := self.origin(item.forward):
            found["forwarded_from"] = origin
        found["kind"] = item.kind or "unknown"
        if item.text:
            found["text"] = _short(item.text, MAX_TEXT if full else 1500)
        from kept.core import message_data  # what the message holds, as its card in the viewer draws it (D100)

        urls = message_data.file_urls(self.db, chat_id, [message_id])
        body = items.body(raw, lambda unique_id: urls.get((message_id, unique_id)))
        if preview := body.get("preview"):
            found["link_preview"] = {
                k: v
                for k, v in {
                    "url": preview.get("url"),
                    "site": preview.get("site"),
                    "title": preview.get("title"),
                    "description": _short((preview.get("description") or {}).get("text", ""), 1500),
                }.items()
                if v
            }
        read = registry.ask("texts-in-files", self.db, chat_id, [message_id], missing={}).get(message_id) or []
        if read:
            found["text_in_media"] = [{"in": where, "text": _short(t, 1500)} for where, t in read]
        heard = registry.ask("transcripts-of", self.db, chat_id, [message_id], missing={}).get(message_id) or []
        if heard:
            found["transcripts"] = [
                {"language": lang, "text": _short(t, MAX_TEXT if full else 1500)} for lang, t in heard
            ]
        if spoken := items.search_text(raw)[1]:  # its source's own transcript
            found.setdefault("transcripts", []).append({"by": "Telegram", "text": spoken})
        keys = (tag_keys if tag_keys is not None else tags.of_messages(self.db, chat_id)).get(message_id) or []
        if keys:
            found["tags"] = [tags.label_of(k) for k in keys]
        if row[3] > 1:
            found["versions"] = row[3]
        found["body"] = body
        if full:
            found["files"] = [
                {"index": i, "role": r[0], "mime": r[1], "size": r[2], "status": r[3]}
                for i, r in enumerate(self.files(chat_id, message_id))
            ]
            if row[3] > 1:
                found["earlier_versions"] = [
                    {"version": v[0], "captured": v[1], "text": _short(v[2] or "", 1500)}
                    for v in self.db.execute(
                        "SELECT version_no, captured_at, text FROM message_versions WHERE "
                        "chat_id = ? AND message_id = ? AND version_no < ? ORDER BY version_no",
                        (chat_id, message_id, row[3]),
                    )
                ]
        return found

    def files(self, chat_id: int, message_id: int) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT role, mime, size, status, sha256 FROM message_files WHERE chat_id = ? AND "
            "message_id = ? ORDER BY role, unique_id",
            (chat_id, message_id),
        ).fetchall()


def _limit(args: dict[str, Any], r: Reader, default: int = 20) -> int:
    try:
        wanted = int(args.get("limit") or default)
    except (TypeError, ValueError):
        wanted = default
    return max(1, min(wanted, r.max_results))


def search(r: Reader, args: dict[str, Any]) -> dict[str, Any]:
    """The viewer's search (D095) over every archived chat, or one."""
    text = str(args.get("query") or "").strip()
    if args.get("chat_id") is not None:
        r.check(args["chat_id"])
    q = smart.parse(text)
    if q.empty and args.get("chat_id") is None:
        raise ReadError("give words, filters, or a chat")
    order = str(args.get("sort") or "relevance")
    if order not in smart.ORDERS:
        raise ReadError(f"sort by {', '.join(smart.ORDERS)}, not {order!r}")
    limit = _limit(args, r)
    offset = max(0, int(args.get("offset") or 0))  # results to skip: the command line pages with it (D092)
    want = limit + offset
    chats = [int(args["chat_id"])] if args.get("chat_id") is not None else list(r.chats)
    if not chats:
        return {"query": text, "results": []}
    hits = smart.find(
        r.db,
        q,
        f" AND m.chat_id IN ({','.join('?' * len(chats))})",
        chats,
        limit=want,
        meaning_limit=want * 2,
        order=order,
    )
    tag_cache: dict[int, dict[int, list[str]]] = {}
    results = []
    for chat_id, message_id in hits.keys[offset:]:
        keys = tag_cache.setdefault(chat_id, tags.of_messages(r.db, chat_id))
        found = r.message(chat_id, message_id, tag_keys=keys)
        if found is None:
            continue
        if snip := hits.snippets.get((chat_id, message_id)):
            found["match"] = snip.replace(smart.MARK_START, "[").replace(smart.MARK_END, "]")
        if (chat_id, message_id) in hits.how:
            found["matched_by"] = hits.how[(chat_id, message_id)]
        if (chat_id, message_id) in hits.seen:  # where its words were found (D105)
            found["words_found_in"] = [smart.SEEN_LABELS.get(k, k) for k in hits.seen[(chat_id, message_id)]]
        results.append(found)
    answer: dict[str, Any] = {"query": text, "results": results}
    if q.problems:
        answer["problems"] = q.problems
    if hits.meaning_note:
        answer["meaning"] = f"words only: {hits.meaning_note}"
    return answer


def get_message(r: Reader, args: dict[str, Any]) -> dict[str, Any]:
    chat_id = r.check(args.get("chat_id"))
    found = r.message(chat_id, int(args.get("message_id") or 0), full=True)
    if found is None:
        raise ReadError("no such message in this chat's archive")
    return found


def context(r: Reader, args: dict[str, Any]) -> dict[str, Any]:
    """The messages around one, and the block it belongs to (messages the user keeps together)."""
    chat_id = r.check(args.get("chat_id"))
    message_id = int(args.get("message_id") or 0)
    before, after = (max(0, min(int(args.get(k) or 5), 25)) for k in ("before", "after"))
    earlier = [
        m
        for (m,) in r.db.execute(
            "SELECT message_id FROM messages WHERE chat_id = ? AND message_id < ? ORDER BY message_id DESC LIMIT ?",
            (chat_id, message_id, before),
        )
    ]
    later = [
        m
        for (m,) in r.db.execute(
            "SELECT message_id FROM messages WHERE chat_id = ? AND message_id > ? ORDER BY message_id LIMIT ?",
            (chat_id, message_id, after),
        )
    ]
    keys = tags.of_messages(r.db, chat_id)
    block = blocks.member_of(blocks.load(r.db, chat_id)).get(message_id)
    wanted = sorted(set(earlier) | set(later) | {message_id} | set((block or {}).get("members") or []))
    return {
        "messages": [m for m in (r.message(chat_id, i, tag_keys=keys) for i in wanted) if m],
        "block": (block or {}).get("members"),
    }


def timeline(r: Reader, args: dict[str, Any]) -> dict[str, Any]:
    """A chat's messages, newest first, optionally between dates; `next.before_message_id` pages on."""
    chat_id = r.check(args.get("chat_id"))
    limit = _limit(args, r)
    sql, params = "SELECT message_id FROM messages WHERE chat_id = ?", [chat_id]
    for key, op in (("from", ">="), ("to", "<")):
        if args.get(key):
            from kept.core import dates

            if not dates.valid(str(args[key])):
                raise ReadError(f"{key} must be a date, YYYY-MM-DD")
            start = dates.day_start(str(args[key]))
            if start is None:  # only an empty date has no start, and this one is set
                raise ReadError(f"{key} must be a date, YYYY-MM-DD")
            sql += f" AND date {op} ?"
            params.append(start + (86400 if key == "to" else 0))
    if args.get("before_message_id"):
        sql += " AND message_id < ?"
        params.append(int(args["before_message_id"]))
    rows = r.db.execute(sql + " ORDER BY message_id DESC LIMIT ?", (*params, limit)).fetchall()
    keys = tags.of_messages(r.db, chat_id)
    answer: dict[str, Any] = {"messages": [m for m in (r.message(chat_id, i, tag_keys=keys) for (i,) in rows) if m]}
    if len(rows) == limit:
        answer["next"] = {"before_message_id": rows[-1][0]}
    return answer


def list_tags(r: Reader, args: dict[str, Any]) -> dict[str, Any]:
    chat_id = r.check(args.get("chat_id"))
    return {
        "tags": [
            {"key": t["key"], "label": t["label"] or t["key"], "section": t["section"], "count": t["count"]}
            for t in tags.counts(r.db, chat_id, [])
            if t["count"] and t["section"] != "Source"
        ]
    }


def change(fn: Callable[[sqlite3.Connection], Any]) -> Any:
    """A change to the user's overlay (a tag, a block) on a connection of its own, committed; the archive busy (a sync
    writing) is said, not raised."""
    db = archive.connect()
    db.execute("PRAGMA busy_timeout = 10000")  # a sync may be writing
    try:
        result = fn(db)
        db.commit()
        return result
    except sqlite3.OperationalError as e:
        db.rollback()
        if "locked" in str(e) or "busy" in str(e):
            raise ReadError("the archive is busy (a sync is writing): try again in a moment") from None
        raise
    finally:
        db.close()
