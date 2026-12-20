"""Archive schema 38 -> 39: where a message stands (D165, Q175, Q176): each message's original time when it is a
forward (`origin_time`, from its newest version's `forward_info.date`), its `place` (a forward at its original's
time: the defaults, every chat, no limit; `store/places.refresh` writes the settings' rules on the next change or
sync), the rules' table, two indexes and the trigger placing new messages. The SQL is this transition's own copy
of store/places.py's at schema 39 (a migration is history).

- From: schema 38. To: schema 39 (`messages.origin_time`, `messages.place`, `place_rules`, `messages_in_place`,
  `messages_in_place_all`, the trigger `messages_placed`).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3

from kept.transitional import ARCHIVE

_PLACE = ("CASE WHEN NEW.origin_time > 0 AND coalesce((SELECT moves FROM place_rules WHERE chat_id = 0), 1) = 1 "
          "AND NEW.chat_id NOT IN (SELECT chat_id FROM chat_settings WHERE name = 'forwards_at_original' AND "
          "value = '0') AND (coalesce((SELECT max_days FROM place_rules WHERE chat_id = 0), 0) = 0 OR "
          "NEW.date - NEW.origin_time <= 86400 * (SELECT max_days FROM place_rules WHERE chat_id = 0)) "
          "THEN NEW.origin_time ELSE NEW.date END")

_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS place_rules (
        chat_id     INTEGER PRIMARY KEY,
        moves       INTEGER NOT NULL,
        max_days    INTEGER NOT NULL
    )""",
    """UPDATE messages SET origin_time = f.t FROM (
        SELECT chat_id, message_id, CAST(json_extract(raw, '$.forward_info.date') AS INTEGER) AS t FROM latest_versions
        WHERE json_extract(raw, '$.forward_info.date') IS NOT NULL) AS f
    WHERE messages.chat_id = f.chat_id AND messages.message_id = f.message_id""",
    "UPDATE messages SET place = CASE WHEN origin_time > 0 THEN origin_time ELSE date END",
    "CREATE INDEX IF NOT EXISTS messages_in_place ON messages (chat_id, place, message_id)",
    "CREATE INDEX IF NOT EXISTS messages_in_place_all ON messages (place, chat_id, message_id)",
    f"""CREATE TRIGGER IF NOT EXISTS messages_placed AFTER INSERT ON messages BEGIN
        UPDATE messages SET place = {_PLACE} WHERE rowid = NEW.rowid;
    END""",
]


def _places(db: sqlite3.Connection) -> None:
    """The two columns (when missing: a test marks an archive of this build older), then the rest."""
    have = {r[1] for r in db.execute("PRAGMA table_info(messages)")}
    if "origin_time" not in have:
        db.execute("ALTER TABLE messages ADD COLUMN origin_time INTEGER NOT NULL DEFAULT 0")
    if "place" not in have:
        db.execute("ALTER TABLE messages ADD COLUMN place INTEGER")
    for statement in _STATEMENTS:
        db.execute(statement)


ARCHIVE[39] = _places
