"""Where a message stands, in its chat and in the Timeline (D165, Q175, Q176): its `place`, the time it is shown at.
A message's own time; a forward's, its original's (the user: "I tend to move it to original date's time. In that case
we can join together and hide duplicates more"): copies forwarded apart then meet, a batch reads in its original's
order. Unless Settings > Copies turns that off, the chat's own setting does (`forwards_at_original`), or the forward
came more than `forwards_max_days` after its original (0, the default: no limit).

Stored (`messages.place`, indexed for a chat's pages and for the Timeline) and kept by the store itself, whoever
writes a message (a Telegram sync, an import): a trigger places every new one by the rules in force (`place_rules`:
the global row, chat 0; a chat's own switch is its chat setting), and `refresh` places them again when a rule
changes. `origin_time` is the original's time, kept when the message is recorded (0: not a forward).
"""

import sqlite3
from collections.abc import Mapping
from typing import Any

from kept.core import settings as settings_file

DAY = 86400


def place_sql(row: str) -> str:
    """The place of a messages row (`row`: "NEW" in the trigger, "messages" in an UPDATE) by the rules in force."""
    moves = (
        f"coalesce((SELECT moves FROM place_rules WHERE chat_id = 0), 1) = 1 AND {row}.chat_id NOT IN "
        f"(SELECT chat_id FROM chat_settings WHERE name = 'forwards_at_original' AND value = '0')"
    )
    near = (
        f"(coalesce((SELECT max_days FROM place_rules WHERE chat_id = 0), 0) = 0 OR "
        f"{row}.date - {row}.origin_time <= {DAY} * (SELECT max_days FROM place_rules WHERE chat_id = 0))"
    )
    return f"CASE WHEN {row}.origin_time > 0 AND {moves} AND {near} THEN {row}.origin_time ELSE {row}.date END"


TABLE = """CREATE TABLE place_rules (              -- the rules a message's place follows (D165): chat 0, the settings'
        chat_id     INTEGER PRIMARY KEY,
        moves       INTEGER NOT NULL,           -- 1: a forward stands at its original's time
        max_days    INTEGER NOT NULL            -- ... when forwarded at most this long after it (0: no limit)
    );"""
INDEXES = """CREATE INDEX messages_in_place ON messages (chat_id, place, message_id);
CREATE INDEX messages_in_place_all ON messages (place, chat_id, message_id);"""
TRIGGER = f"""CREATE TRIGGER messages_placed AFTER INSERT ON messages BEGIN
        UPDATE messages SET place = {place_sql("NEW")} WHERE rowid = NEW.rowid;
    END;"""


def refresh(db: sqlite3.Connection, rules: settings_file.DuplicateSettings | None = None) -> int:
    """The settings' rules written, and every message placed again if they changed (one UPDATE: a second or two on
    300,000 messages); how many moved. Cheap when nothing changed: callers ask after any setting's change, and a sync
    asks when it starts (a change in settings.toml). The caller commits."""
    rules = settings_file.load().duplicates if rules is None else rules
    wanted = (int(bool(rules.forwards_at_original)), max(0, int(rules.forwards_max_days)))
    have = db.execute("SELECT moves, max_days FROM place_rules WHERE chat_id = 0").fetchone()
    if have is not None and tuple(have) == wanted:
        return 0
    db.execute(
        "INSERT INTO place_rules (chat_id, moves, max_days) VALUES (0, ?, ?) ON CONFLICT (chat_id) DO UPDATE "
        "SET moves = excluded.moves, max_days = excluded.max_days",
        wanted,
    )
    return _place(db, "1 = 1", ())


def refresh_chat(db: sqlite3.Connection, chat_id: int) -> int:
    """One chat's messages placed again (its own switch changed); how many moved. The caller commits."""
    return _place(db, "chat_id = ?", (chat_id,))


def _place(db: sqlite3.Connection, where: str, args: tuple) -> int:
    expression = place_sql("messages")
    return db.execute(
        f"UPDATE messages SET place = {expression} WHERE {where} AND place IS NOT {expression}", args
    ).rowcount


def moved(row: sqlite3.Row | Mapping[str, Any]) -> bool:
    """Whether a message row (with `place` and `date`) stands away from its own time: a forward at its original's."""
    keys = row.keys()
    return "place" in keys and "date" in keys and row["place"] is not None and row["place"] != row["date"]
