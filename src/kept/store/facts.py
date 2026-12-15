"""Facts of each message's newest version, kept at archive time (derived, `message_facts`).

The tag counts, the duplicate scan and the source filters used to parse every message's raw JSON on each page
(0.4 s for tags and 0.23 s for duplicates on 3,000 messages, 2026-12-14). These facts are what they need, as plain
columns: written by `versions.record` with each new version, made again by `fill_missing` when missing (at viewer
and sync start: derived.sqlite is rebuildable), and recomputed when DERIVED changes.
"""

import json
import sqlite3
from typing import Any

# Bump when what is derived changes: rows written by an older derivation are recomputed by fill_missing
DERIVED = 1


def of(message: dict[str, Any]) -> dict[str, Any]:
    """The facts of one TDLib message."""
    from kept.store import duplicates, tags  # lazily: duplicates and tags import modules that import versions
    content = message.get("content") or {}
    blob = (json.dumps(content.get("text") or "", ensure_ascii=False) + json.dumps(content.get("caption") or "",
            ensure_ascii=False) + ((content.get("link_preview") or {}).get("url") or ""))
    sites = (["link"] if tags.links_to(blob, "any") else []) + [s for s in tags.SITES if tags.links_to(blob, s)]
    origin = (message.get("forward_info") or {}).get("origin") or {}
    reply = message.get("reply_to") or {}
    answered = int(reply.get("message_id") or 0) if reply.get("@type") == "messageReplyToMessage" else 0
    same_chat = int(reply.get("chat_id") or message["chat_id"]) == message["chat_id"]
    skip = content.get("@type") == "tgsyncSelfDestructing"  # never a copy of anything
    return {
        "content_type": content.get("@type", ""),
        "has_preview": int(bool(content.get("link_preview"))),
        "sites": "," + ",".join(sites) + "," if sites else "",
        "forwarded": int(bool(message.get("forward_info"))),
        "origin_chat": origin.get("chat_id") or origin.get("sender_chat_id"),
        "origin_user": origin.get("sender_user_id"),
        "origin_name": origin.get("sender_name"),
        "hashtags": "," + ",".join(tags.hashtags_of(message)) + "," if tags.hashtags_of(message) else "",
        "reply_to": answered if answered and same_chat and answered != message["id"] else None,
        "own_text": duplicates.own_text(message),
        "dup_keys": None if skip else json.dumps(duplicates.keys(message), ensure_ascii=False),
    }


COLUMNS = ("content_type", "has_preview", "sites", "forwarded", "origin_chat", "origin_user", "origin_name",
           "hashtags", "reply_to", "own_text", "dup_keys")


def store(db: sqlite3.Connection, message: dict[str, Any], version_no: int) -> None:
    """Write (or replace) the facts of the message's newest version. The caller commits."""
    found = of(message)
    db.execute(f"INSERT OR REPLACE INTO message_facts (chat_id, message_id, version_no, derived, {', '.join(COLUMNS)}) "
               f"VALUES (?, ?, ?, ?, {', '.join('?' * len(COLUMNS))})",
               (message["chat_id"], message["id"], version_no, DERIVED, *(found[c] for c in COLUMNS)))


def fill_missing(db: sqlite3.Connection, chat_id: int | None = None) -> int:
    """Facts for newest versions that have none, an older version's, or an older derivation's. Returns how many
    were written; commits."""
    where = " AND l.chat_id = ?" if chat_id is not None else ""
    rows = db.execute("SELECT l.version_no, l.raw FROM latest_versions l LEFT JOIN message_facts f ON "
                      "f.chat_id = l.chat_id AND f.message_id = l.message_id WHERE (f.message_id IS NULL OR "
                      f"f.version_no != l.version_no OR f.derived != ?){where}",
                      (DERIVED, *([chat_id] if chat_id is not None else []))).fetchall()
    for version_no, raw in rows:
        store(db, json.loads(raw), version_no)
    db.commit()
    return len(rows)
