"""Message versions (D015), the store's part: the search index of each message's newest version, and deletions
(events: nothing is ever removed). Recording a source's messages is the source's (Telegram's raw store,
`sources/telegram/raw_messages.py`, D112); a message's own text comes from its source (the `index-text` service).
"""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from kept.core import dataflow


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def texts_of(db: sqlite3.Connection, chat_id: int, message_id: int, message: dict[str, Any]) -> dict[str, str]:
    """The message's searchable texts by kind (the word index's columns, D105): its own text, caption and link preview;
    then what each module found for it (D101: text read in its pictures, what is said in its videos, a linked post's
    captions). Telegram's own transcript of a voice message counts as a transcript."""
    from kept.core import dataflow
    from kept.store import items

    own, spoken = items.search_text(message)
    found = {"text": own}
    for kind, published in dataflow.text_kinds():
        found[kind] = "\n".join(published(db, chat_id, message_id))
    if spoken:
        kind = "transcript" if "transcript" in found else "text"
        found[kind] = "\n".join(t for t in (found[kind], spoken) if t)
    return found


def picture_texts(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """Every text the modules found for the message (texts_of without its own): for tests and the doctor."""

    return [t for _, published in dataflow.text_kinds() for t in published(db, chat_id, message_id)]


def index(db: sqlite3.Connection, chat_id: int, message_id: int, message: dict[str, Any]) -> None:
    """The message's texts into the word index (its source has just kept a new version of it)."""
    _index_for_search(db, chat_id, message_id, texts_of(db, chat_id, message_id, message))


def reindex(db: sqlite3.Connection, chat_id: int, message_id: int) -> None:
    """The message's search text again: its newest version's text plus the text in its pictures."""
    row = db.execute(
        "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()
    if row is None:
        return
    _index_for_search(db, chat_id, message_id, texts_of(db, chat_id, message_id, json.loads(row[0])))


def _index_for_search(db: sqlite3.Connection, chat_id: int, message_id: int, texts: dict[str, str]) -> None:
    """Keep the derived full-text index on the newest version (rowid = the message's row in `messages`), each kind
    of text in its column, and which kinds it has (`message_text_kinds`: `is:translated`)."""
    from kept.store import archive

    rowid = db.execute(
        "SELECT rowid FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()[0]
    columns = archive.search_columns()
    db.execute("DELETE FROM message_search WHERE rowid = ?", (rowid,))
    db.execute(
        f"INSERT INTO message_search (rowid, {', '.join(columns)}, chat_id, message_id) VALUES "
        f"(?, {', '.join('?' * len(columns))}, ?, ?)",
        (rowid, *(texts.get(c, "") for c in columns), chat_id, message_id),
    )
    kinds = columns[1:]
    db.execute(
        f"DELETE FROM message_text_kinds WHERE kind IN ({', '.join('?' * len(kinds))}) AND chat_id = ? AND "
        "message_id = ?",
        (*kinds, chat_id, message_id),
    )
    db.executemany(
        "INSERT INTO message_text_kinds (kind, chat_id, message_id) VALUES (?, ?, ?)",
        [(kind, chat_id, message_id) for kind in kinds if texts.get(kind)],
    )


def record_deletion(
    db: sqlite3.Connection,
    chat_id: int,
    message_ids: list[int],
    by_cleanup: bool = False,
    details: dict[str, Any] | None = None,
) -> int:
    """Record that messages were deleted (from Telegram, or by our cleanup). Only archived messages get an event.
    Returns how many were recorded."""
    event = "deleted_by_cleanup" if by_cleanup else "deleted"
    count = 0
    for message_id in message_ids:
        if db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)).fetchone():
            db.execute(
                "INSERT INTO message_events (chat_id, message_id, event, at, details) VALUES (?, ?, ?, ?, ?)",
                (chat_id, message_id, event, _now(), json.dumps(details or {}, ensure_ascii=False)),
            )
            count += 1
    return count
