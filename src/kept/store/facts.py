"""Facts of each message's newest version, kept at archive time (derived, `message_facts`): the stored neutral item
row (D060, D109), made from its Item (store/items.py), so the store's queries read columns, never a source's JSON.

The tag counts, the duplicate scan and the source filters used to parse every message's raw JSON on each page
(0.4 s for tags and 0.23 s for duplicates on 3,000 messages, 2026-12-14). These facts are what they need, as plain
columns: written by the source's raw store (Telegram: `raw_messages.record`) with each new version, made again by
`fill_missing` when missing (at viewer and sync start: derived.sqlite is rebuildable), and recomputed when DERIVED
changes.
"""

import json
import sqlite3
from typing import Any

from kept.core.urls import SITES
from kept.store import items

# Bump when what is derived changes: rows written by an older derivation are recomputed by fill_missing
DERIVED = 3  # 2: from the Item (D109): time, kind, album, links, the forward's key and time, the source's transcript;
# 3: the tags it came with from its source (D231: a picture's folder)


def of(message: dict[str, Any]) -> dict[str, Any]:
    """The facts of one message, from its Item (store/items.py: its source reads its own format)."""
    from kept.store import duplicates, tags  # lazily: duplicates and tags import modules that import versions

    item = items.item(message)
    links = " ".join(items.links_of(message))
    named = f"{item.text} {links}"  # a site named in the text counts, even unmarked (x.com/a); a link must be one
    sites = (["link"] if links else []) + [s for s in SITES if tags.links_to(named, s)]
    origin, reply = item.forward, item.reply
    return {
        "time": item.time,
        "kind": item.kind,
        "album": item.group,
        "has_preview": int(item.previewed),
        "links": links,
        "sites": "," + ",".join(sites) + "," if sites else "",
        "forwarded": int(origin is not None),
        "forward_key": origin.key if origin else "",
        "forward_time": origin.time if origin else 0,
        "origin_chat": origin.chat or None if origin and origin.kind == "chat" else None,
        "origin_post": origin.original[1] if origin and origin.original else None,  # D235
        "origin_user": origin.user or None if origin and origin.kind == "user" else None,
        "origin_name": origin.name or None if origin and origin.kind == "hidden" else None,
        "hashtags": "," + ",".join(item.hashtags) + "," if item.hashtags else "",
        "source_tags": "," + ",".join(t.replace(",", " ") for t in item.tags) + "," if item.tags else "",
        "reply_to": reply.id if reply and reply.id and reply.chat in (0, item.chat) and reply.id != item.id else None,
        "transcribed": int(item.transcribed),
        "own_text": duplicates.own_text(message),
        "dup_keys": None
        if item.kind == "self-destructing"
        else json.dumps(duplicates.keys(message), ensure_ascii=False),
    }


COLUMNS = (
    "time",
    "kind",
    "album",
    "has_preview",
    "links",
    "sites",
    "forwarded",
    "forward_key",
    "forward_time",
    "origin_chat",
    "origin_post",
    "origin_user",
    "origin_name",
    "hashtags",
    "source_tags",
    "reply_to",
    "transcribed",
    "own_text",
    "dup_keys",
)


def store(db: sqlite3.Connection, message: dict[str, Any], version_no: int) -> None:
    """Write (or replace) the facts of the message's newest version. The caller commits."""
    found = of(message)
    db.execute(
        f"INSERT OR REPLACE INTO message_facts (chat_id, message_id, version_no, derived, {', '.join(COLUMNS)}) "
        f"VALUES (?, ?, ?, ?, {', '.join('?' * len(COLUMNS))})",
        (message["chat_id"], message["id"], version_no, DERIVED, *(found[c] for c in COLUMNS)),
    )


def fill_missing(db: sqlite3.Connection, chat_id: int | None = None) -> int:
    """Facts for newest versions that have none, an older version's, or an older derivation's. Returns how many
    were written; commits."""
    where = " AND l.chat_id = ?" if chat_id is not None else ""
    rows = db.execute(
        "SELECT l.version_no, l.raw FROM latest_versions l LEFT JOIN message_facts f ON "
        "f.chat_id = l.chat_id AND f.message_id = l.message_id WHERE (f.message_id IS NULL OR "
        f"f.version_no != l.version_no OR f.derived != ?){where}",
        (DERIVED, *([chat_id] if chat_id is not None else [])),
    ).fetchall()
    for version_no, raw in rows:
        store(db, json.loads(raw), version_no)
    db.commit()
    return len(rows)
