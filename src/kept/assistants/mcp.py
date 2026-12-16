"""MCP server (D059): the archive for AI assistants (Claude Code, Claude Desktop), over stdio, standard library only.

`kept mcp` speaks MCP's JSON-RPC 2.0, one message per line on stdin and stdout (logs go to the log file
and stderr). It reads the archive only, never Telegram: no TDLib, no fingerprint.

Whatever a tool returns goes to the assistant's model, so to its provider: it is off until the user turns it on
(settings page, `mcp.enabled`), and it sees only the chats the user shares one by one (the chat's own switch, kept in
the overlay as `chat_settings` 'mcp'). Pictures go out only with `mcp.pictures`; changes (the user's own tags,
joining and splitting blocks) only with `mcp.changes`, and only in the overlay, never in what Telegram sent. Every
tool call is logged with what it handed out.
"""

import base64
import json
import logging
import sqlite3
import sys
from datetime import datetime
from typing import Any, BinaryIO, Callable

from kept.store import archive, blocks, tags, versions
from kept.steps import ocr, speech
from kept.viewer import smart
from kept.sources.telegram import people
from kept.core import build, config, settings

log = logging.getLogger("kept.mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
SERVER = {"name": "kept", "version": build.version()}
def viewer_url() -> str:
    """The viewer's address as the settings give it ([viewer] name and port, Q83)."""
    from kept.core import settings
    return settings.load().viewer.url()
MAX_TEXT = 4000           # characters of one message's text handed out at most (an Instant View can be long)
MAX_PICTURE = 5 << 20     # bytes: a bigger picture is described, not sent
INSTRUCTIONS = (
    "Kept is the user's local archive of their Telegram chats: messages, link previews, text read in pictures and "
    "videos, transcripts, and the user's own tags. Only the chats the user shared are visible. Search with `search` "
    "(words plus filters such as #hashtag, tag:name, has:video, site:twitter, from:\"name\", in:\"chat\", "
    "after:YYYY-MM-DD), then read hits with `get_message` and `context`. Ids: chat_id and message_id as returned. "
    "Cite messages with their viewer_url.")


class ToolError(Exception):
    """A tool call that cannot be answered: told to the model as an error result, not a protocol error."""


# ---------------------------------------------------------------- what the user allows

def shared_chats(db: sqlite3.Connection) -> dict[int, str]:
    """chat id -> title of the chats the user shares with assistants."""
    return {r[0]: r[1] or str(r[0]) for r in db.execute(
        "SELECT s.chat_id, c.title FROM chat_settings s LEFT JOIN chats c USING (chat_id) "
        "WHERE s.name = 'mcp' AND s.value = '1' ORDER BY c.title")}


def set_shared(db: sqlite3.Connection, chat_id: int, shared: bool, how: str = "viewer") -> None:
    """Share a chat with assistants, or stop (the caller commits)."""
    db.execute("INSERT INTO overlay_chat_settings (chat_id, name, value, at, how) VALUES (?, 'mcp', ?, "
               "datetime('now'), ?)", (chat_id, "1" if shared else "0", how))


# ---------------------------------------------------------------- messages as the model sees them

def _when(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M") if unix else ""


def _formatted(value: Any) -> str:
    return (value.get("text") or "") if isinstance(value, dict) else ""


def _short(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + f"… [{len(text) - limit:,} more characters]"


class Reader:
    """One tool call's view of the archive: read-only, limited to the shared chats."""

    def __init__(self, db: sqlite3.Connection, rules):
        self.db, self.rules = db, rules
        self.shared = shared_chats(db)
        self._users: dict[int, str] = {}
        self.viewer = viewer_url()

    def check(self, chat_id: Any) -> int:
        try:
            chat_id = int(chat_id)
        except (TypeError, ValueError):
            raise ToolError("chat_id must be a number (see list_chats)") from None
        if chat_id not in self.shared:
            raise ToolError(f"chat {chat_id} is not shared with assistants: the user shares chats one by one in the "
                            f"viewer (the chat's header)")
        return chat_id

    def user(self, user_id: int) -> str:
        if user_id not in self._users:
            row = self.db.execute("SELECT first_name, last_name, username FROM users WHERE user_id = ?",
                                  (user_id,)).fetchone()
            self._users[user_id] = people.display_name(*row) if row else f"user {user_id}"
        return self._users[user_id]

    def chat_title(self, chat_id: int) -> str:
        row = self.db.execute("SELECT title FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
        return row[0] if row else f"chat {chat_id}"

    def who(self, sender: dict[str, Any]) -> str:
        if sender.get("@type") == "messageSenderUser":
            return self.user(int(sender.get("user_id") or 0))
        if sender.get("@type") == "messageSenderChat":
            return self.chat_title(int(sender.get("chat_id") or 0))
        return ""

    def origin(self, message: dict[str, Any]) -> str:
        origin = (message.get("forward_info") or {}).get("origin") or {}
        kind = origin.get("@type", "")
        if kind == "messageOriginUser":
            return self.user(int(origin.get("sender_user_id") or 0))
        if kind in ("messageOriginChat", "messageOriginChannel"):
            return self.chat_title(int(origin.get("sender_chat_id") or origin.get("chat_id") or 0))
        if kind == "messageOriginHiddenUser":
            return origin.get("sender_name") or "hidden user"
        return ""

    def message(self, chat_id: int, message_id: int, full: bool = False,
                tag_keys: dict[int, list[str]] | None = None) -> dict[str, Any] | None:
        """One message as a plain object: who, when, text, preview, text read in its pictures and videos, transcripts,
        tags, and its viewer link. `full`: every version, longer texts, its files."""
        row = self.db.execute("SELECT m.date, l.raw, l.version_no FROM messages m JOIN latest_versions l USING "
                              "(chat_id, message_id) WHERE m.chat_id = ? AND m.message_id = ?",
                              (chat_id, message_id)).fetchone()
        if row is None:
            return None
        raw = json.loads(row[1])
        content = raw.get("content") or {}
        found: dict[str, Any] = {
            "chat_id": chat_id, "chat": self.shared.get(chat_id) or self.chat_title(chat_id),
            "message_id": message_id, "number": message_id >> 20, "date": _when(row[0]),
            "viewer_url": f"{self.viewer}/chat/{chat_id}?before={message_id + 1}#m{message_id}",
        }
        if who := self.who(raw.get("sender_id") or {}):
            found["sender"] = who
        if origin := self.origin(raw):
            found["forwarded_from"] = origin
        found["kind"] = content.get("@type", "").removeprefix("message") or "Unknown"
        if text := _formatted(content.get("text")) or _formatted(content.get("caption")):
            found["text"] = _short(text, MAX_TEXT if full else 1500)
        preview = content.get("link_preview") or {}
        if preview:
            found["link_preview"] = {k: v for k, v in {
                "url": preview.get("url"), "site": preview.get("site_name"), "title": preview.get("title"),
                "description": _short(_formatted(preview.get("description")), 1500)}.items() if v}
        read = ocr.texts_of(self.db, chat_id, [message_id]).get(message_id) or []
        if read:
            found["text_in_media"] = [{"in": where, "text": _short(t, 1500)} for where, t in read]
        heard = speech.texts_of(self.db, chat_id, [message_id]).get(message_id) or []
        if heard:
            found["transcripts"] = [{"language": lang, "text": _short(t, MAX_TEXT if full else 1500)} for lang, t in heard]
        if spoken := versions.transcript_of(raw):
            found.setdefault("transcripts", []).append({"by": "Telegram", "text": spoken})
        keys = (tag_keys if tag_keys is not None else tags.of_messages(self.db, chat_id)).get(message_id) or []
        if keys:
            found["tags"] = [tags.label_of(k) for k in keys]
        if row[2] > 1:
            found["versions"] = row[2]
        if full:
            found["files"] = [{"index": i, "role": r[0], "mime": r[1], "size": r[2], "status": r[3]}
                              for i, r in enumerate(self.files(chat_id, message_id))]
            if row[2] > 1:
                found["earlier_versions"] = [
                    {"version": v[0], "captured": v[1], "text": _short(v[2] or "", 1500)}
                    for v in self.db.execute("SELECT version_no, captured_at, text FROM message_versions WHERE "
                                             "chat_id = ? AND message_id = ? AND version_no < ? ORDER BY version_no",
                                             (chat_id, message_id, row[2]))]
        return found

    def files(self, chat_id: int, message_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT role, mime, size, status, sha256 FROM message_files WHERE chat_id = ? AND "
                               "message_id = ? ORDER BY role, unique_id", (chat_id, message_id)).fetchall()


# ---------------------------------------------------------------- tools

def _limit(args: dict[str, Any], rules, default: int = 20) -> int:
    try:
        wanted = int(args.get("limit") or default)
    except (TypeError, ValueError):
        wanted = default
    return max(1, min(wanted, rules.max_results))


def tool_list_chats(r: Reader, args: dict[str, Any]) -> Any:
    found = []
    for chat_id, title in r.shared.items():
        count, first, last = r.db.execute("SELECT count(*), min(date), max(date) FROM messages WHERE chat_id = ?",
                                          (chat_id,)).fetchone()
        found.append({"chat_id": chat_id, "title": title, "messages": count, "from": _when(first)[:10],
                      "to": _when(last)[:10]})
    if not found:
        return {"chats": [], "note": "no chat is shared yet: the user shares chats one by one in the viewer"}
    return {"chats": found}


def tool_search(r: Reader, args: dict[str, Any]) -> Any:
    text = str(args.get("query") or "").strip()
    if args.get("chat_id") is not None:
        r.check(args["chat_id"])
    q = smart.parse(text)
    if q.empty and args.get("chat_id") is None:
        raise ToolError("give words, filters, or a chat_id")
    if not r.shared:
        return {"results": [], "note": "no chat is shared yet"}
    limit = _limit(args, r.rules)
    offset = max(0, int(args.get("offset") or 0))  # results to skip: the command line pages with it (D092)
    want = limit + offset
    cond, cond_args = smart.conditions(q)
    chats = [int(args["chat_id"])] if args.get("chat_id") is not None else list(r.shared)
    marks = ",".join("?" * len(chats))
    if q.words:
        rows = r.db.execute(
            "SELECT m.chat_id, m.message_id, snippet(message_search, 0, '[', ']', '…', 24) FROM message_search s "
            f"JOIN messages m ON m.rowid = s.rowid WHERE message_search MATCH ? AND m.chat_id IN ({marks}){cond} "
            "ORDER BY rank LIMIT ?", (smart.fts(q.words), *chats, *cond_args, want)).fetchall()
    else:
        rows = r.db.execute(f"SELECT m.chat_id, m.message_id, NULL FROM messages m WHERE m.chat_id IN ({marks}){cond} "
                            "ORDER BY m.date DESC LIMIT ?", (*chats, *cond_args, want)).fetchall()
    how: dict[tuple[int, int], str] = {}
    meaning_note = ""
    if q.words:  # merged with matches by meaning (D053), within the same chats and filters
        from kept.steps import vectors
        chat_filter = f" AND m.chat_id IN ({marks})"
        try:
            hits = vectors.by_meaning(r.db, settings.load(), " ".join(q.words), chat_filter + cond,
                                      [*chats, *cond_args], limit=want * 2)
            words = [(c, m) for c, m, _ in rows]
            meaning = [(c, m) for c, m, _ in hits]
            snippets = {(c, m): s for c, m, s in rows}
            fused = vectors.fuse(words, meaning)[:want]
            how = {k: "both" if k in snippets and k in meaning else "words" if k in snippets else "meaning"
                   for k in fused}
            rows = [(c, m, snippets.get((c, m))) for c, m in fused]
        except vectors.Unavailable as e:
            meaning_note = str(e)
        except (RuntimeError, OSError, ValueError, sqlite3.Error) as e:
            log.warning("mcp: search by meaning failed: %s", e)
            meaning_note = "search by meaning failed"
    tag_cache: dict[int, dict[int, list[str]]] = {}
    results = []
    for chat_id, message_id, snip in rows[offset:]:
        keys = tag_cache.setdefault(chat_id, tags.of_messages(r.db, chat_id))
        found = r.message(chat_id, message_id, tag_keys=keys)
        if found is None:
            continue
        if snip:
            found["match"] = snip
        if (chat_id, message_id) in how:
            found["matched_by"] = how[(chat_id, message_id)]
        results.append(found)
    answer: dict[str, Any] = {"query": text, "results": results}
    if q.problems:
        answer["problems"] = q.problems
    if meaning_note:
        answer["meaning"] = f"words only: {meaning_note}"
    if len(results) == limit:
        answer["note"] = f"the first {limit}; narrow the query or raise limit (at most {r.rules.max_results})"
    return answer


def tool_get_message(r: Reader, args: dict[str, Any]) -> Any:
    chat_id = r.check(args.get("chat_id"))
    found = r.message(chat_id, int(args.get("message_id") or 0), full=True)
    if found is None:
        raise ToolError("no such message in this chat's archive")
    return found


def tool_context(r: Reader, args: dict[str, Any]) -> Any:
    chat_id = r.check(args.get("chat_id"))
    message_id = int(args.get("message_id") or 0)
    before, after = (max(0, min(int(args.get(k) or 5), 25)) for k in ("before", "after"))
    earlier = [m for (m,) in r.db.execute("SELECT message_id FROM messages WHERE chat_id = ? AND message_id < ? ORDER "
                                          "BY message_id DESC LIMIT ?", (chat_id, message_id, before))]
    later = [m for (m,) in r.db.execute("SELECT message_id FROM messages WHERE chat_id = ? AND message_id > ? ORDER "
                                        "BY message_id LIMIT ?", (chat_id, message_id, after))]
    keys = tags.of_messages(r.db, chat_id)
    state = blocks.load(r.db, chat_id)
    block = blocks.member_of(state).get(message_id)
    ids = sorted(set(earlier) | set(later) | {message_id} | set((block or {}).get("members") or []))
    return {"messages": [m for m in (r.message(chat_id, i, tag_keys=keys) for i in ids) if m],
            "block": (block or {}).get("members")}


def tool_timeline(r: Reader, args: dict[str, Any]) -> Any:
    chat_id = r.check(args.get("chat_id"))
    limit = _limit(args, r.rules)
    sql, params = "SELECT message_id FROM messages WHERE chat_id = ?", [chat_id]
    for key, op in (("from", ">="), ("to", "<")):
        if args.get(key):
            from kept.core import dates
            if not dates.valid(str(args[key])):
                raise ToolError(f"{key} must be a date, YYYY-MM-DD")
            start = dates.day_start(str(args[key]))
            sql += f" AND date {op} ?"
            params.append(start + (86400 if key == "to" else 0))
    if args.get("before_message_id"):
        sql += " AND message_id < ?"
        params.append(int(args["before_message_id"]))
    rows = r.db.execute(sql + " ORDER BY message_id DESC LIMIT ?", (*params, limit)).fetchall()
    keys = tags.of_messages(r.db, chat_id)
    found = [m for m in (r.message(chat_id, i, tag_keys=keys) for (i,) in rows) if m]
    answer: dict[str, Any] = {"messages": found}
    if len(rows) == limit:
        answer["next"] = {"before_message_id": rows[-1][0]}
    return answer


def tool_list_tags(r: Reader, args: dict[str, Any]) -> Any:
    chat_id = r.check(args.get("chat_id"))
    return {"tags": [{"key": t["key"], "label": t["label"] or t["key"], "section": t["section"], "count": t["count"]}
                     for t in tags.counts(r.db, chat_id, []) if t["count"] and t["section"] != "Source"]}


def tool_get_picture(r: Reader, args: dict[str, Any]) -> list[dict[str, Any]]:
    if not r.rules.pictures:
        raise ToolError("pictures are not shared: the user can allow them on the settings page (AI assistants)")
    chat_id = r.check(args.get("chat_id"))
    message_id = int(args.get("message_id") or 0)
    found = r.files(chat_id, message_id)
    index = int(args.get("index") or 0)
    if not 0 <= index < len(found):
        raise ToolError(f"this message has {len(found)} file(s)")
    role, mime, size, status, sha = found[index]
    if status != "stored" or not mime.startswith("image/"):
        raise ToolError(f"file {index} is {'not a picture' if status == 'stored' else status} ({mime})")
    data = ocr._bytes_of(r.db, sha)
    if data is None:
        raise ToolError("the picture is missing from the media store")
    if len(data) > MAX_PICTURE:
        raise ToolError(f"the picture is too big to send ({len(data):,} bytes)")
    return [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": mime}]


def _writer() -> sqlite3.Connection:
    db = archive.connect()
    db.execute("PRAGMA busy_timeout = 10000")  # a sync may be writing
    return db


def _change(fn: Callable[[sqlite3.Connection], Any]) -> Any:
    db = _writer()
    try:
        result = fn(db)
        db.commit()
        return result
    except sqlite3.OperationalError as e:
        db.rollback()
        if "locked" in str(e) or "busy" in str(e):
            raise ToolError("the archive is busy (a sync is writing): try again in a moment") from None
        raise
    finally:
        db.close()


def tool_tag_message(r: Reader, args: dict[str, Any]) -> Any:
    chat_id = r.check(args.get("chat_id"))
    message_id, add = int(args.get("message_id") or 0), args.get("add", True) is not False
    try:
        tag = _change(lambda db: tags.set_custom(db, chat_id, message_id, str(args.get("tag") or ""), add, how="mcp"))
    except ValueError as e:
        raise ToolError(str(e)) from None
    return {"tag": tag, "added" if add else "removed": True, "chat_id": chat_id, "message_id": message_id}


def _blocks(r: Reader, args: dict[str, Any], action: str) -> Any:
    chat_id = r.check(args.get("chat_id"))
    request = {"action": action, "chat_id": chat_id, "messages": [int(m) for m in args.get("message_ids") or []]}
    if action == "join":
        request.update(target=int(args.get("target_message_id") or 0), place=args.get("place") or "after")
    try:
        return _change(lambda db: blocks.apply(db, request, how="mcp"))
    except ValueError as e:
        raise ToolError(str(e)) from None


TOOLS: dict[str, dict[str, Any]] = {
    "list_chats": dict(fn=tool_list_chats, write=False, description=(
        "The chats the user shared, with their message counts and dates."), schema={}),
    "search": dict(fn=tool_search, write=False, description=(
        "Search the shared chats, newest first without words. Words (the last may be a prefix) and filters: #hashtag, "
        "tag:name (the user's own tags), has:video|photo|voice|link|preview|iv, site:twitter|youtube, "
        "is:edited|deleted|forwarded|direct, from:\"name\" (a forward's origin), in:\"chat\", after:/before:YYYY-MM-DD; "
        "- in front excludes."), schema={
        "query": {"type": "string", "description": "words and filters"},
        "chat_id": {"type": "integer", "description": "only this chat (optional)"},
        "limit": {"type": "integer", "description": "results, default 20"}}, required=["query"]),
    "get_message": dict(fn=tool_get_message, write=False, description=(
        "One message in full: text, link preview, text read in its pictures and videos, transcripts, tags, earlier "
        "versions, files (picture index for get_picture)."), schema={
        "chat_id": {"type": "integer"}, "message_id": {"type": "integer"}}, required=["chat_id", "message_id"]),
    "context": dict(fn=tool_context, write=False, description=(
        "The messages around one message, and the block it belongs to (messages the user keeps together)."), schema={
        "chat_id": {"type": "integer"}, "message_id": {"type": "integer"},
        "before": {"type": "integer", "description": "default 5, at most 25"},
        "after": {"type": "integer", "description": "default 5, at most 25"}}, required=["chat_id", "message_id"]),
    "timeline": dict(fn=tool_timeline, write=False, description=(
        "A shared chat's messages, newest first, optionally between dates; page on with next.before_message_id."),
        schema={"chat_id": {"type": "integer"}, "from": {"type": "string", "description": "YYYY-MM-DD"},
                "to": {"type": "string", "description": "YYYY-MM-DD, included"},
                "before_message_id": {"type": "integer"}, "limit": {"type": "integer"}}, required=["chat_id"]),
    "list_tags": dict(fn=tool_list_tags, write=False, description=(
        "The tags and filters of a shared chat with their counts: the user's own, hashtags, content, links, state."),
        schema={"chat_id": {"type": "integer"}}, required=["chat_id"]),
    "get_picture": dict(fn=tool_get_picture, write=False, picture=True, description=(
        "A stored picture of a message, by its index in get_message's files (only when the user allows pictures)."),
        schema={"chat_id": {"type": "integer"}, "message_id": {"type": "integer"},
                "index": {"type": "integer", "description": "default 0"}}, required=["chat_id", "message_id"]),
    "tag_message": dict(fn=tool_tag_message, write=True, description=(
        "Add (or with add=false remove) one of the user's own tags on a message. Prefer existing tags (list_tags)."),
        schema={"chat_id": {"type": "integer"}, "message_id": {"type": "integer"}, "tag": {"type": "string"},
                "add": {"type": "boolean", "description": "default true"}},
        required=["chat_id", "message_id", "tag"]),
    "join_messages": dict(fn=lambda r, a: _blocks(r, a, "join"), write=True, description=(
        "Join messages into the block of a target message (they then show as one card), before or after it."),
        schema={"chat_id": {"type": "integer"}, "message_ids": {"type": "array", "items": {"type": "integer"}},
                "target_message_id": {"type": "integer"},
                "place": {"type": "string", "enum": ["before", "after"]}},
        required=["chat_id", "message_ids", "target_message_id"]),
    "detach_messages": dict(fn=lambda r, a: _blocks(r, a, "detach"), write=True, description=(
        "Take messages out of their block or group."), schema={
        "chat_id": {"type": "integer"}, "message_ids": {"type": "array", "items": {"type": "integer"}}},
        required=["chat_id", "message_ids"]),
    "undo_block_change": dict(fn=lambda r, a: _blocks(r, {**a, "message_ids": []}, "undo"), write=True,
                              description="Undo the last block change in a chat (made here or in the viewer).",
                              schema={"chat_id": {"type": "integer"}}, required=["chat_id"]),
}


def tool_list(rules) -> list[dict[str, Any]]:
    """The tools this configuration offers: changes only with mcp.changes, pictures only with mcp.pictures."""
    offered = []
    for name, spec in TOOLS.items():
        if (spec["write"] and not rules.changes) or (spec.get("picture") and not rules.pictures):
            continue
        offered.append({"name": name, "description": spec["description"], "inputSchema": {
            "type": "object", "properties": spec["schema"], "required": spec.get("required", [])},
            "annotations": {"readOnlyHint": not spec["write"]}})
    return offered


def call(name: str, args: dict[str, Any], rules=None) -> dict[str, Any]:
    """One tools/call: the result content, or an error result the model can read."""
    rules = rules or settings.load().mcp
    spec = TOOLS.get(name)
    if spec is None:
        return _error_result(f"unknown tool {name!r}")
    if not rules.enabled:
        return _error_result("the archive is not shared with assistants: the user can turn it on in the viewer's "
                             "settings page (AI assistants)")
    if spec["write"] and not rules.changes:
        return _error_result("changes are not allowed: the user can allow them on the settings page")
    db = archive.connect_readonly()
    tags.install(db)
    try:
        reader = Reader(db, rules)
        result = spec["fn"](reader, args or {})
    except ToolError as e:
        log.info("mcp: %s refused: %s", name, e)
        return _error_result(str(e))
    finally:
        db.close()
    if isinstance(result, list):  # content blocks already (a picture)
        log.info("mcp: %s %s -> %d block(s)", name, _args_for_log(args), len(result))
        return {"content": result, "isError": False}
    handed = _handed_out(result)
    log.info("mcp: %s %s -> %s", name, _args_for_log(args), handed or "no messages")
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=1)}],
            "structuredContent": result, "isError": False}


def _error_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _args_for_log(args: dict[str, Any] | None) -> str:
    return json.dumps(args or {}, ensure_ascii=False)[:300]


def _handed_out(result: Any) -> str:
    """'4 messages from chats -100…, -100…' for the log: what went to the assistant."""
    found: list[tuple[int, int]] = []
    if isinstance(result, dict):
        items = result.get("results") or result.get("messages") or ([result] if "message_id" in result else [])
        found = [(m.get("chat_id"), m["message_id"]) for m in items if isinstance(m, dict) and "message_id" in m]
    if not found:
        return ""
    chats = sorted({c for c, _ in found})
    return f"{len(found)} message(s) from chat(s) {', '.join(map(str, chats))}"


# ---------------------------------------------------------------- JSON-RPC over stdio

def handle(request: dict[str, Any]) -> dict[str, Any] | None:
    """One JSON-RPC message in, its answer out (None for a notification)."""
    method, ident = request.get("method"), request.get("id")
    if ident is None:  # a notification: initialized, cancelled... nothing to answer
        return None
    params = request.get("params") or {}
    try:
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                      "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER,
                      "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tool_list(settings.load().mcp)}
        elif method == "tools/call":
            result = call(str(params.get("name") or ""), params.get("arguments") or {})
        else:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"no method {method}"}}
    except Exception as e:  # anything unexpected: logged in full, a short error to the client
        log.exception("mcp: %s failed", method)
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32603, "message": f"internal error: {e}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    """Answer requests until stdin closes. Logs go to the log file, never to stdout (the protocol's channel)."""
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    rules = settings.load().mcp
    try:
        db = _reader_db()
        try:
            shared = len(shared_chats(db))
        finally:
            db.close()
    except sqlite3.Error:  # no archive yet, or one from before migration 28
        shared = 0
    log.info("mcp: server started (%s; %d chat(s) shared)", "on" if rules.enabled else "off: tool calls are refused",
             shared)
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            answer = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}}
        else:
            answers = [handle(m) for m in message] if isinstance(message, list) else [handle(message)]
            answers = [a for a in answers if a is not None]
            if not answers:
                continue
            answer = answers if isinstance(message, list) else answers[0]
        stdout.write(json.dumps(answer, ensure_ascii=False).encode("utf-8") + b"\n")
        stdout.flush()
    log.info("mcp: server stopped (the client closed the connection)")
    return 0


def _reader_db() -> sqlite3.Connection:
    return archive.connect_readonly()


def setup_lines() -> dict[str, str]:
    """How to add the server to Claude Code and to Claude Desktop, for the settings page."""
    python, src = sys.executable, str(config.PACKAGE_PARENT)
    desktop = {"mcpServers": {"kept": {"command": python, "args": ["-m", "kept", "mcp"],
                                          "env": {"PYTHONPATH": src}}}}
    return {
        "claude_code": f'claude mcp add kept --scope user -e PYTHONPATH="{src}" -- "{python}" -m kept mcp',
        "claude_desktop": json.dumps(desktop, indent=2),
        "desktop_file": r"%APPDATA%\Claude\claude_desktop_config.json",
    }
