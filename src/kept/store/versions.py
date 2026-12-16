"""Message versions (D015): what counts as a new version, and recording messages, states and deletions.

Telegram keeps only the current message. We keep every distinct content we ever saw:
- A **version** is a distinct *content*: the message minus its changing state and local noise. Same content seen
  again = no new row; changed content = a new row, even when it changes back to an earlier text.
- **State** (pinned, reactions and tags, views, replies count) changes without the content: `message_states`,
  a snapshot only when it differs from the previous one. The 👀 review tag lives here.
- **Local noise** (download progress, local paths, unread flags, countdowns) never creates anything.
- **Deletions** are events; nothing is ever removed.
"""

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from kept.store import facts

# Top-level message fields that are state or noise, not content.
STATE_FIELDS = ("is_pinned", "interaction_info")
NOISE_FIELDS = (
    "sending_state", "scheduling_state", "is_from_offline", "can_be_saved", "contains_unread_mention",
    "contains_unread_poll_votes", "unread_reactions", "self_destruct_in", "auto_delete_in", "sender_boost_count",
    "summary_language_code", "edit_date",  # edit_date is stored in its own column
    "@extra", "@client_id",
)


# Content type of a self-destructing message's stand-in: our own name, never one of TDLib's.
PLACEHOLDER = "tgsyncSelfDestructing"
PLACEHOLDER_FIELDS = ("@type", "id", "chat_id", "date", "sender_id", "is_outgoing", "media_album_id")


def self_destructing(message: dict[str, Any]) -> bool:
    """A view-once or timed message, or one under a chat's auto-delete timer. Telegram's API terms (1.4) forbid
    keeping such content from disappearing, so only a placeholder is archived (Q23)."""
    return bool(message.get("self_destruct_type")) or (message.get("auto_delete_in") or 0) > 0


def placeholder(message: dict[str, Any]) -> dict[str, Any]:
    """The message without its content: who sent it and when, what kind it was, and which timer it had."""
    kept = {key: message[key] for key in PLACEHOLDER_FIELDS if key in message}
    timer = message.get("self_destruct_type") or {}
    kept["content"] = {"@type": PLACEHOLDER, "was": (message.get("content") or {}).get("@type", ""),
                       "timer": timer.get("@type") or ("auto_delete" if message.get("auto_delete_in") else "")}
    return kept


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize(value: Any) -> Any:
    """Drop what changes without the content changing. A TDLib `file` is reduced to its size and its permanent
    remote id: its numeric id is local to this database, and `local` holds paths and download progress."""
    if isinstance(value, dict):
        if value.get("@type") == "file":
            return {"@type": "file", "size": value.get("size", 0),
                    "unique_id": (value.get("remote") or {}).get("unique_id", "")}
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def canonical(message: dict[str, Any]) -> dict[str, Any]:
    """The content that defines a version."""
    return _normalize({k: v for k, v in message.items() if k not in STATE_FIELDS and k not in NOISE_FIELDS})


def _digest(obj: Any) -> str:
    data = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def content_hash(message: dict[str, Any]) -> str:
    return _digest(canonical(message))


def state_of(message: dict[str, Any]) -> dict[str, Any]:
    return _normalize({k: message.get(k) for k in STATE_FIELDS})


def plain_text(message: dict[str, Any]) -> str:
    """Text and caption, plus the link preview's title and description, for search."""
    content = message.get("content") or {}
    parts = []
    for key in ("text", "caption"):
        formatted = content.get(key)
        if isinstance(formatted, dict) and formatted.get("text"):
            parts.append(formatted["text"])
    preview = content.get("link_preview") or {}
    for key in ("site_name", "title", "author"):
        if preview.get(key):
            parts.append(preview[key])
    description = preview.get("description") or {}
    if description.get("text"):
        parts.append(description["text"])
    if spoken := transcript_of(message):
        parts.append(spoken)
    return "\n".join(parts)


def transcript_of(message: dict[str, Any]) -> str:
    """Telegram's transcript of a voice or round-video message, if it has one."""
    content = message.get("content") or {}
    holder = content.get("voice_note") or content.get("video_note") or {}
    result = holder.get("speech_recognition_result") or {}
    return result.get("text", "") if result.get("@type") == "speechRecognitionResultText" else ""


def _sender(message: dict[str, Any]) -> str:
    sender = message.get("sender_id") or {}
    if sender.get("@type") == "messageSenderUser":
        return f"user:{sender.get('user_id')}"
    if sender.get("@type") == "messageSenderChat":
        return f"chat:{sender.get('chat_id')}"
    return "unknown"


def record(db: sqlite3.Connection, message: dict[str, Any], source: str) -> tuple[int, bool]:
    """Archive `message` (a TDLib message object). Returns (version number in force, whether a version was added).
    Also snapshots its state if that changed. The caller commits."""
    chat_id, message_id, now = message["chat_id"], message["id"], _now()
    db.execute("INSERT OR IGNORE INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
               "first_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
               (chat_id, message_id, message.get("date", 0), _sender(message), int(message.get("is_outgoing", False)),
                int(message.get("media_album_id", 0)), now))
    _record_state(db, message, now)

    digest = content_hash(message)
    latest = db.execute("SELECT version_no, content_hash FROM message_versions WHERE chat_id = ? AND message_id = ? "
                        "ORDER BY version_no DESC LIMIT 1", (chat_id, message_id)).fetchone()
    if latest and latest[1] == digest:
        return latest[0], False
    version_no = latest[0] + 1 if latest else 1
    text = plain_text(message)
    searched = "\n".join([text, *picture_texts(db, chat_id, message_id)])
    db.execute("INSERT INTO message_versions (chat_id, message_id, version_no, captured_at, edit_date, content_type, "
               "content_hash, text, source, raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (chat_id, message_id, version_no, now, message.get("edit_date", 0),
                (message.get("content") or {}).get("@type", ""), digest, text, source,
                json.dumps(message, ensure_ascii=False)))
    _index_for_search(db, chat_id, message_id, searched)
    facts.store(db, message, version_no)  # derived columns for tags and duplicates, kept with the version
    return version_no, True


def picture_texts(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """Text found for the message beyond its own: read in its pictures (ocr.py), each picture once, and the captions
    of a linked post's video (xcaptions.py), each track once. All of it is searchable."""
    from kept.store import readings
    found = [r[0] for r in db.execute(  # each picture's best reading (D090): one engine's, not all of them
        "SELECT DISTINCT t.text FROM message_files f JOIN media_text t USING (sha256) WHERE f.chat_id = ? AND "
        "f.message_id = ? AND f.status = 'stored' AND trim(t.text) != '' AND " + readings.best_sql("t"),
        (chat_id, message_id))]
    found += [r[0] for r in db.execute(  # what is said in its videos (speech.py)
        "SELECT DISTINCT s.text FROM message_files f JOIN media_speech s USING (sha256) WHERE f.chat_id = ? AND "
        "f.message_id = ? AND f.status = 'stored' AND trim(s.text) != ''", (chat_id, message_id))]
    for (raw,) in db.execute("SELECT raw FROM link_captures WHERE chat_id = ? AND message_id = ? AND "
                             "kind = 'captions' AND status = 'ok' AND raw IS NOT NULL", (chat_id, message_id)):
        for video in json.loads(raw).get("videos") or []:
            found += [t["text"] for t in video.get("tracks") or [] if (t.get("text") or "").strip()]
    return found


def reindex(db: sqlite3.Connection, chat_id: int, message_id: int) -> None:
    """The message's search text again: its newest version's text plus the text in its pictures."""
    row = db.execute("SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?",
                     (chat_id, message_id)).fetchone()
    if row is None:
        return
    text = plain_text(json.loads(row[0]))
    _index_for_search(db, chat_id, message_id, "\n".join([text, *picture_texts(db, chat_id, message_id)]))


def _index_for_search(db: sqlite3.Connection, chat_id: int, message_id: int, text: str) -> None:
    """Keep the derived full-text index on the newest version (rowid = the message's row in `messages`)."""
    rowid = db.execute("SELECT rowid FROM messages WHERE chat_id = ? AND message_id = ?",
                       (chat_id, message_id)).fetchone()[0]
    db.execute("DELETE FROM message_search WHERE rowid = ?", (rowid,))
    db.execute("INSERT INTO message_search (rowid, text, chat_id, message_id) VALUES (?, ?, ?, ?)",
               (rowid, text, chat_id, message_id))


def _record_state(db: sqlite3.Connection, message: dict[str, Any], now: str) -> None:
    state = state_of(message)
    digest = _digest(state)
    latest = db.execute("SELECT state_hash FROM message_states WHERE chat_id = ? AND message_id = ? "
                        "ORDER BY id DESC LIMIT 1", (message["chat_id"], message["id"])).fetchone()
    if latest and latest[0] == digest:
        return
    db.execute("INSERT INTO message_states (chat_id, message_id, captured_at, state_hash, state) VALUES (?, ?, ?, ?, ?)",
               (message["chat_id"], message["id"], now, digest, json.dumps(state, ensure_ascii=False)))


def record_deletion(db: sqlite3.Connection, chat_id: int, message_ids: list[int], by_cleanup: bool = False,
                    details: dict[str, Any] | None = None) -> int:
    """Record that messages were deleted (from Telegram, or by our cleanup). Only archived messages get an event.
    Returns how many were recorded."""
    event = "deleted_by_cleanup" if by_cleanup else "deleted"
    count = 0
    for message_id in message_ids:
        if db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)).fetchone():
            db.execute("INSERT INTO message_events (chat_id, message_id, event, at, details) VALUES (?, ?, ?, ?, ?)",
                       (chat_id, message_id, event, _now(), json.dumps(details or {}, ensure_ascii=False)))
            count += 1
    return count
