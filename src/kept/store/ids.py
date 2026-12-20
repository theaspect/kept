"""Stable ids (D060, D111): every container (a chat) and item (a message) gets an integer id once, kept in a registry
that rebuilds never touch. The user's overlay (blocks, view choices, tags, chat settings) refers to these ids, so a
second source, or a second Telegram account, can come without touching it.

The rest of the code still works in Telegram's ids (chat id, message id): the overlay's readers go through the views
that map the registry back to them (`container_keys`, `item_keys`, `block_members`, `message_tags`, `chat_settings`),
and its writers through this module. An item's order in its container is its `sort_key` (Q122): Telegram's message
id, which grows with time; a stable id does not (older history read later gets a larger one).
"""

import sqlite3
from collections.abc import Iterable

TELEGRAM = "telegram"


def inserted(cursor: sqlite3.Cursor) -> int:
    """The id of the row an INSERT just added (sqlite3 types it optional: None only before any INSERT)."""
    if cursor.lastrowid is None:
        raise sqlite3.InterfaceError("no row was inserted")
    return cursor.lastrowid


def _telegram_account(db: sqlite3.Connection) -> str | None:
    """The account's own user id: its Saved Messages chat has it as its chat id."""
    row = db.execute("SELECT chat_id FROM chats WHERE kind = 'saved' LIMIT 1").fetchone()
    return str(row[0]) if row else None


def source(db: sqlite3.Connection, kind: str = TELEGRAM) -> int:
    """The source's number: one Telegram account for now (its account noted once known)."""
    row = db.execute(
        "SELECT source_no, account FROM sources WHERE kind = ? ORDER BY source_no LIMIT 1", (kind,)
    ).fetchone()
    if row is None:
        account = _telegram_account(db) if kind == TELEGRAM else None
        return inserted(
            db.execute("INSERT INTO sources (kind, account, added_at) VALUES (?, ?, datetime('now'))", (kind, account))
        )
    if row[1] is None and kind == TELEGRAM and (account := _telegram_account(db)):
        db.execute("UPDATE sources SET account = ? WHERE source_no = ?", (account, row[0]))
    return row[0]


def container(db: sqlite3.Connection, chat_id: int, source_no: int | None = None) -> int:
    """The chat's container id, given now if it has none yet, in `source_no` (Telegram's when not given); the
    caller commits. Each source other than Telegram keeps its chats in a band of ids of its own (D115)."""
    found = container_of(db, chat_id)
    if found is not None:
        return found
    return inserted(
        db.execute(
            "INSERT INTO registry_containers (source_no, external_id) VALUES (?, ?)",
            (source(db) if source_no is None else source_no, str(chat_id)),
        )
    )


def container_of(db: sqlite3.Connection, chat_id: int) -> int | None:
    """The chat's container id, or None when it has none (read only)."""
    row = db.execute("SELECT container_id FROM registry_containers WHERE external_id = ?", (str(chat_id),)).fetchone()
    return row[0] if row else None


def account_source(db: sqlite3.Connection, kind: str, account: str) -> int:
    """The source of one account of a kind (an X account by its id), given a number when first met."""
    row = db.execute("SELECT source_no FROM sources WHERE kind = ? AND account = ?", (kind, account)).fetchone()
    if row:
        return row[0]
    return inserted(
        db.execute("INSERT INTO sources (kind, account, added_at) VALUES (?, ?, datetime('now'))", (kind, account))
    )


def containers(db: sqlite3.Connection) -> dict[int, int]:
    """Every registered chat: chat id -> container id."""
    return dict(db.execute("SELECT chat_id, container_id FROM container_keys"))


def chat_of(db: sqlite3.Connection, container_id: int) -> int | None:
    """The Telegram chat id of a container, or None."""
    row = db.execute("SELECT chat_id FROM container_keys WHERE container_id = ?", (container_id,)).fetchone()
    return row[0] if row else None


def item(db: sqlite3.Connection, chat_id: int, message_id: int) -> int:
    """The message's item id, given now if it has none yet (the caller commits)."""
    return items(db, chat_id, [message_id])[message_id]


def items(db: sqlite3.Connection, chat_id: int, message_ids: Iterable[int]) -> dict[int, int]:
    """message id -> item id for these messages of one chat, giving ids to those without one (the caller commits)."""
    wanted = sorted({int(m) for m in message_ids})
    if not wanted:
        return {}
    box = container(db, chat_id)
    found = known(db, box, wanted)
    for message_id in (m for m in wanted if m not in found):
        found[message_id] = inserted(
            db.execute(
                "INSERT INTO registry_items (container_id, external_id, sort_key) VALUES (?, ?, ?)",
                (box, str(message_id), message_id),
            )
        )
    return found


def known(db: sqlite3.Connection, box: int, message_ids: list[int]) -> dict[int, int]:
    """message id -> item id for those of these messages that have one (read only)."""
    found: dict[int, int] = {}
    for start in range(0, len(message_ids), 500):
        chunk = [str(m) for m in message_ids[start : start + 500]]
        marks = ",".join("?" * len(chunk))
        found.update(
            (int(external), item_id)
            for external, item_id in db.execute(
                f"SELECT external_id, item_id FROM registry_items WHERE container_id = ? AND external_id IN ({marks})",
                (box, *chunk),
            )
        )
    return found


def item_of(db: sqlite3.Connection, item_id: int) -> tuple[int, int] | None:
    """(chat id, message id) of an item, or None."""
    row = db.execute("SELECT chat_id, message_id FROM item_keys WHERE item_id = ?", (item_id,)).fetchone()
    return (row[0], row[1]) if row else None


def messages_of(db: sqlite3.Connection, item_ids: Iterable[int]) -> dict[int, int]:
    """item id -> Telegram message id."""
    wanted = sorted({int(i) for i in item_ids})
    found: dict[int, int] = {}
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        marks = ",".join("?" * len(chunk))
        found.update(
            db.execute(
                f"SELECT item_id, CAST(external_id AS INTEGER) FROM registry_items WHERE item_id IN ({marks})", chunk
            )
        )
    return found
