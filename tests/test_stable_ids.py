"""Stable ids (D060 step 3, D111): the registry, and an archive at schema 33 upgraded with its overlay re-keyed. All
made-up data in a temporary data folder."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept import upgrade
from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, blocks, ids

SAVED, OTHER = 1111, -1002222  # made-up chat ids: the account's Saved Messages, and a channel

SCHEMA_33 = [  # the overlay as schema 33 had it
    "CREATE TABLE overlay_blocks (block_id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, anchor_id INTEGER NOT NULL, "
    "updated_at TEXT NOT NULL)",
    "CREATE TABLE overlay_block_members (chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, block_id INTEGER NOT "
    "NULL, position INTEGER NOT NULL, PRIMARY KEY (chat_id, message_id))",
    "CREATE TABLE overlay_separations (chat_id INTEGER NOT NULL, before_id INTEGER NOT NULL, after_id INTEGER NOT NULL, "
    "decided_at TEXT NOT NULL, PRIMARY KEY (chat_id, before_id, after_id))",
    "CREATE TABLE overlay_block_log (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, at TEXT NOT NULL, how TEXT NOT "
    "NULL, action TEXT NOT NULL, request TEXT NOT NULL, before TEXT NOT NULL, after TEXT NOT NULL, undone_by INTEGER)",
    "CREATE TABLE overlay_unduplicated (chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, decided_at TEXT NOT "
    "NULL, PRIMARY KEY (chat_id, message_id))",
    "CREATE TABLE overlay_message_view (chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, collapsed INTEGER, "
    "hidden INTEGER NOT NULL DEFAULT 0, decided_at TEXT NOT NULL, PRIMARY KEY (chat_id, message_id))",
    "CREATE TABLE overlay_message_tags (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, "
    "tag TEXT NOT NULL, added INTEGER NOT NULL CHECK (added IN (0, 1)), at TEXT NOT NULL, how TEXT NOT NULL)",
    "CREATE TABLE overlay_chat_settings (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, name TEXT NOT NULL, "
    "value TEXT NOT NULL, at TEXT NOT NULL, how TEXT NOT NULL)",
    "CREATE INDEX overlay_blocks_by_chat ON overlay_blocks (chat_id)",
    "CREATE INDEX overlay_block_members_by_block ON overlay_block_members (block_id, position)",
    "CREATE INDEX overlay_block_log_by_chat ON overlay_block_log (chat_id, id)",
    "CREATE INDEX overlay_message_tags_by_message ON overlay_message_tags (chat_id, message_id, tag, id)",
    "CREATE INDEX overlay_chat_settings_by_chat ON overlay_chat_settings (chat_id, name, id)",
    "CREATE VIEW message_tags AS SELECT chat_id, message_id, tag FROM overlay_message_tags o WHERE added = 1 AND id = "
    "(SELECT max(id) FROM overlay_message_tags WHERE chat_id = o.chat_id AND message_id = o.message_id AND tag = o.tag)",
    "CREATE VIEW chat_settings AS SELECT chat_id, name, value FROM overlay_chat_settings o WHERE id = (SELECT max(id) "
    "FROM overlay_chat_settings WHERE chat_id = o.chat_id AND name = o.name)",
]
NEW_ONLY = [
    "VIEW block_members",
    "VIEW item_keys",
    "VIEW container_keys",
    "VIEW message_tags",
    "VIEW chat_settings",
    "TABLE overlay_blocks",
    "TABLE overlay_block_members",
    "TABLE overlay_separations",
    "TABLE overlay_block_log",
    "TABLE overlay_unduplicated",
    "TABLE overlay_message_view",
    "TABLE overlay_message_tags",
    "TABLE overlay_chat_settings",
    "TABLE registry_items",
    "TABLE registry_containers",
    "TABLE sources",
    "TABLE imports",
    "TABLE import_items",
]  # schema 35's too (D115)


def message(chat_id: int, number: int, when: int) -> dict:
    return {
        "@type": "message",
        "id": number << 20,
        "chat_id": chat_id,
        "date": when,
        "sender_id": {"@type": "messageSenderUser", "user_id": 3333},
        "content": {"@type": "messageText", "text": {"text": f"made-up {number}", "entities": []}},
    }


def columns(db: sqlite3.Connection, table: str) -> list[tuple]:
    return [(r[1], r[2], r[3], r[5]) for r in db.execute(f"PRAGMA table_info({table})")]


class StableIdsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_a_message_gets_its_id_once_and_keeps_it(self):
        db = archive.connect()
        try:
            raw_messages.record(db, message(SAVED, 5, 1767225600), "history")
            first = ids.item(db, SAVED, 5 << 20)
            raw_messages.record(db, message(SAVED, 2, 1767225000), "history")  # older history, read later
            self.assertEqual(ids.item(db, SAVED, 5 << 20), first)
            older = ids.item(db, SAVED, 2 << 20)
            self.assertGreater(older, first)  # an id does not follow time...
            order = [r[0] for r in db.execute("SELECT item_id FROM registry_items ORDER BY sort_key")]
            self.assertEqual(order, [older, first])  # ...the sort key does (Q122)
            self.assertEqual(ids.item_of(db, first), (SAVED, 5 << 20))
            self.assertEqual(ids.chat_of(db, ids.container_of(db, SAVED)), SAVED)
        finally:
            db.close()

    def make_schema_33(self):
        """An archive as schema 33 left it, with made-up overlay data."""
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (?, 'channel', 'A made-up channel', '[]', '{}', 'now')", (OTHER,))
        db.execute("INSERT INTO chats VALUES (?, 'saved', 'Saved Messages', '[]', '{}', 'now')", (SAVED,))
        for n in range(1, 7):
            raw_messages.record(db, message(SAVED, n, 1767225600 + n), "history")
        raw_messages.record(db, message(OTHER, 9, 1767000000), "history")  # archived first: container 1
        db.commit()
        for kind_name in NEW_ONLY:
            kind, name = kind_name.split()
            db.execute(f"DROP {kind} {name}")
        for statement in SCHEMA_33:
            db.execute(statement)

        def m(n):
            return n << 20

        db.execute("INSERT INTO overlay_blocks VALUES (1, ?, ?, 'now')", (SAVED, m(5)))
        db.executemany(
            "INSERT INTO overlay_block_members VALUES (?, ?, 1, ?)",
            [(SAVED, m(5), 0), (SAVED, m(1), 1), (SAVED, m(3), 2)],
        )
        db.execute("INSERT INTO overlay_separations VALUES (?, ?, ?, 'now')", (SAVED, m(2), m(4)))
        db.execute("INSERT INTO overlay_message_view VALUES (?, ?, 1, 0, 'now')", (SAVED, m(6)))
        db.execute("INSERT INTO overlay_message_tags VALUES (1, ?, ?, 'idea', 1, 'now', 'viewer')", (SAVED, m(2)))
        db.execute("INSERT INTO overlay_chat_settings VALUES (1, ?, 'fold', '1', 'now', 'viewer')", (OTHER,))
        before = {
            "blocks": [{"anchor": m(5), "members": [m(5), m(1)]}],
            "separated": [[m(2), m(4)]],
            "unduplicated": [],
            "collapsed": {str(m(6)): True},
            "hidden": [],
        }
        after = {
            "blocks": [{"anchor": m(5), "members": [m(5), m(1), m(3)]}],
            "separated": [[m(2), m(4)]],
            "unduplicated": [],
            "collapsed": {str(m(6)): True},
            "hidden": [],
        }
        db.execute(
            "INSERT INTO overlay_block_log VALUES (1, ?, 'now', 'viewer', 'join', ?, ?, ?, NULL)",
            (
                SAVED,
                json.dumps({"action": "join", "chat_id": SAVED, "messages": [m(3)], "target": m(5)}),
                json.dumps(before),
                json.dumps(after),
            ),
        )
        db.execute("PRAGMA user_version = 33")
        db.commit()
        db.close()
        return before, after

    def test_an_archive_at_33_keeps_the_users_overlay_under_stable_ids(self):
        before, after = self.make_schema_33()
        upgrade.prepare(say=lambda *_: None)
        db = archive.connect()
        try:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], archive.SCHEMA_VERSION)
            self.assertEqual(ids.containers(db), {OTHER: 1, SAVED: 2})  # in the order first archived
            self.assertEqual(db.execute("SELECT account FROM sources").fetchone()[0], str(SAVED))
            self.assertEqual(blocks.load(db, SAVED), after)  # the overlay reads as it did
            self.assertEqual(
                [tuple(r) for r in db.execute("SELECT chat_id, message_id, tag FROM message_tags")],
                [(SAVED, 2 << 20, "idea")],
            )
            self.assertEqual(
                [tuple(r) for r in db.execute("SELECT chat_id, name, value FROM chat_settings")], [(OTHER, "fold", "1")]
            )
            stored = json.loads(db.execute("SELECT before FROM overlay_block_log").fetchone()[0])
            self.assertEqual(stored["blocks"][0]["anchor"], ids.item(db, SAVED, 5 << 20))  # the log in item ids
            self.assertEqual(blocks.undo(db, SAVED)["changed"], True)  # and undo reads it back
            self.assertEqual(blocks.load(db, SAVED), before)
            self.assertEqual(blocks.undo(db, SAVED)["message"], "nothing to undo")  # nothing older in the log
        finally:
            db.close()
        fresh_folder = Path(self.tmp.name) / "fresh"
        config.OUTPUT_DIR = config.DATA_DIR = fresh_folder
        fresh = archive.connect()
        upgraded = sqlite3.connect(Path(self.tmp.name) / "crucial" / archive.path().name)
        try:
            for kind_name in NEW_ONLY:
                kind, name = kind_name.split()
                if kind == "TABLE":
                    self.assertEqual(columns(upgraded, name), columns(fresh, name), name)

            def names(d):
                return sorted(
                    r[0]
                    for r in d.execute(
                        "SELECT name FROM main.sqlite_master WHERE type IN "
                        "('table', 'index', 'view') AND name NOT LIKE 'sqlite_%'"
                    )
                )

            self.assertEqual(names(upgraded), names(fresh))  # the same tables, indexes and views as a new archive
        finally:
            upgraded.close()
            fresh.close()


if __name__ == "__main__":
    unittest.main()
