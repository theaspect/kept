"""The same post in other chats (D235, Q274): a card's "also in". Within a chat, copies are joined (duplicates.py);
across chats a card says where else the post is:
- another forward of the same post (or, on the post itself, a forward of it): the source named it;
- the same picture or file (its stored bytes) under the same own text: a draft's published copy, a re-upload.

Not a sticker, nor a file inside a link preview or an article: those are anyone's. The original itself, when the card
is a forward of it, has its own mark ("original in", the viewer's `archived_originals`). A page's cards are looked up
together: a few statements a page, whatever its length (the speed test's count).
"""

import json
import sqlite3
from typing import Any

from kept.store import items

SHOWN = 3  # places named on a card; the rest counted
OWN = ("photo", "video", "animation", "document", "audio", "voice_note", "video_note", "pictures", "x")
PART = 400  # pairs in one statement (SQLite's parameter limit is 32,766; a page has 50)


def _own(role: str) -> bool:
    return role.split(".", 1)[0] in OWN


def _pairs(db: sqlite3.Connection, sql: str, pairs: list[tuple[int, int]], columns: str) -> list[sqlite3.Row]:
    """`sql` with `{where}` filled by (a, b) pairs over `columns`, in parts."""
    found: list[Any] = []
    for i in range(0, len(pairs), PART):
        part = pairs[i : i + PART]
        where = " OR ".join(f"({columns})" for _ in part)
        found += db.execute(sql.format(where=where), [x for p in part for x in p]).fetchall()
    return found


def copies(db: sqlite3.Connection, rows: list[Any]) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """(chat, message) -> its copies in other chats, in the order found, once each, for a page's rows (chat_id,
    message_id, raw)."""
    page: dict[tuple[int, int], tuple[int, int] | None] = {}  # (chat, message) -> its original, when a forward
    for row in rows:
        raw = row["raw"]
        origin = items.item(json.loads(raw) if isinstance(raw, str) else raw).forward
        page[(row["chat_id"], row["message_id"])] = origin.original if origin and origin.original else None
    if not page:
        return {}
    found: dict[tuple[int, int], list[tuple[int, int]]] = {}

    # another forward of the same post, or of this one
    post_of = {key: original or key for key, original in page.items()}
    by_post: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for c, m, oc, op in _pairs(
        db,
        "SELECT chat_id, message_id, origin_chat, origin_post FROM message_facts WHERE {where}",
        sorted(set(post_of.values())),
        "origin_chat = ? AND origin_post = ?",
    ):
        by_post.setdefault((oc, op), []).append((c, m))
    for key, post in post_of.items():
        found[key] = [p for p in by_post.get(post, []) if p[0] != key[0]]

    # the same file under the same own text
    files: dict[tuple[int, int], set[str]] = {}
    for c, m, sha, role in _pairs(
        db,
        "SELECT chat_id, message_id, sha256, role FROM message_files WHERE status = 'stored' AND sha256 != '' "
        "AND ({where})",
        sorted(page),
        "chat_id = ? AND message_id = ?",
    ):
        if sha and _own(role):
            files.setdefault((c, m), set()).add(sha)
    shas = sorted({s for held in files.values() for s in held})
    holders: dict[str, list[tuple[int, int]]] = {}
    for i in range(0, len(shas), PART):
        part = shas[i : i + PART]
        for c, m, sha, role in db.execute(
            f"SELECT chat_id, message_id, sha256, role FROM message_files WHERE sha256 IN ({','.join('?' * len(part))}) "
            "AND status = 'stored'",
            part,
        ):
            if _own(role):
                holders.setdefault(sha, []).append((c, m))
    candidates = {p for key, held in files.items() for s in held for p in holders.get(s, []) if p[0] != key[0]}
    texts = {
        (c, m): text
        for c, m, text in _pairs(
            db,
            "SELECT chat_id, message_id, own_text FROM message_facts WHERE {where}",
            sorted(candidates | set(files)),
            "chat_id = ? AND message_id = ?",
        )
    }
    for key, held in files.items():
        text = texts.get(key, "")
        found[key] += [
            p for s in sorted(held) for p in holders.get(s, []) if p[0] != key[0] and texts.get(p, "") == text
        ]

    result = {}
    for key, places in found.items():
        shown = {page[key]} if page[key] else set()  # the original has its own mark
        places = [p for p in dict.fromkeys(places) if p not in shown]
        if places:
            result[key] = places
    return result
