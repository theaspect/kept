"""Each chat's change counters (D171): the triggers count every change a chat's derived results depend on, the
right counter for each, one chat's changes never another's; a page's stamp follows them; derived.sqlite made again
never gives back a number it had; an older archive gets them from its upgrade."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, changes, tags

CHAT, OTHER = -1005550001, -1005550002


def message(chat_id: int, number: int, text: str = "made-up") -> dict:
    return {
        "@type": "message",
        "id": number << 20,
        "chat_id": chat_id,
        "date": 1767225600 + number,
        "edit_date": 0,
        "is_outgoing": False,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }


class ChangesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for chat in (CHAT, OTHER):
            self.db.execute("INSERT INTO chats VALUES (?, 'channel', 'Made-up', '[]', '{}', 'now')", (chat,))
            raw_messages.record(self.db, message(chat, 1), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def moved(self, change) -> tuple[bool, bool, bool]:
        """Which of CHAT's counters (firm, noise, fingerprints) `change` moved; OTHER's must stay."""
        before, other = changes.of(self.db, CHAT), changes.of(self.db, OTHER)
        change()
        self.db.commit()
        after = changes.of(self.db, CHAT)
        self.assertEqual(changes.of(self.db, OTHER), other)
        return tuple(a != b for a, b in zip(before, after, strict=True))

    def test_each_change_moves_its_counter(self):
        db = self.db

        def file(status):
            return db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "updated_at) VALUES (?, ?, 'u1', 'photo', 1, 'image/jpeg', 1, ?, 'now')",
                (CHAT, 1 << 20, status),
            )

        def fingerprint(value):
            return db.execute(
                "INSERT OR REPLACE INTO derived.picture_fingerprints VALUES (?, ?, 1, ?, 1.0)", (CHAT, 1 << 20, value)
            )

        cases = [
            ("a new message", lambda: raw_messages.record(db, message(CHAT, 2), "history"), (True, False, False)),
            ("an edit", lambda: raw_messages.record(db, message(CHAT, 2, "edited"), "history"), (True, False, False)),
            (
                "the same again",
                lambda: raw_messages.record(db, message(CHAT, 2, "edited"), "history"),
                (False, False, False),
            ),
            (
                "a deletion",
                lambda: db.execute(
                    "INSERT INTO message_events (chat_id, message_id, event, at) VALUES (?, ?, 'deleted', 'now')",
                    (CHAT, 2 << 20),
                ),
                (True, False, False),
            ),
            ("a tag", lambda: tags.set_custom(db, CHAT, 1 << 20, "made-up", True), (True, False, False)),
            ("a file waiting", lambda: file("pending"), (False, True, False)),
            (
                "a file stored",
                lambda: db.execute("UPDATE message_files SET status = 'stored' WHERE chat_id = ?", (CHAT,)),
                (False, True, False),
            ),
            (
                "a file touched, its status the same",
                lambda: db.execute(
                    "UPDATE message_files SET status = 'stored', updated_at = 'later' WHERE chat_id = ?", (CHAT,)
                ),
                (False, False, False),
            ),
            (
                "a link captured",
                lambda: db.execute(
                    "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
                    "VALUES (?, ?, 'https://example.com', 'link_preview', 'https://example.com', 'now', 'ok')",
                    (CHAT, 1 << 20),
                ),
                (False, True, False),
            ),
            ("no readable preview", lambda: fingerprint(None), (False, False, False)),
            ("a fingerprint", lambda: fingerprint(-5), (False, False, True)),
            ("another", lambda: fingerprint(7), (False, False, True)),
            (
                "a file gone",
                lambda: db.execute("DELETE FROM message_files WHERE chat_id = ?", (CHAT,)),
                (False, True, False),
            ),
        ]
        for what, change, expected in cases:
            with self.subTest(what):
                self.assertEqual(self.moved(change), expected)

    def test_a_pages_stamp_follows_them(self):
        from kept.viewer import viewer

        before = viewer.chat_stamp(self.db, CHAT)
        raw_messages.record(self.db, message(CHAT, 3), "history")
        self.db.commit()
        after = viewer.chat_stamp(self.db, CHAT)
        self.assertNotEqual(before[0], after[0])
        self.assertEqual(before[1], after[1])

    def test_derived_made_again_never_gives_back_a_number(self):
        self.db.execute("INSERT INTO derived.picture_fingerprints VALUES (?, ?, 1, 5, 1.0)", (CHAT, 1 << 20))
        self.db.commit()
        was = changes.of(self.db, CHAT)[2]
        self.db.close()
        (config.rebuild_dir() / archive.DERIVED_FILE).unlink()  # deleted: made again, empty, on the next connect
        self.db = archive.connect()
        self.assertIsNone(changes.of(self.db, CHAT)[2])
        self.db.execute("INSERT INTO derived.picture_fingerprints VALUES (?, ?, 1, 5, 1.0)", (CHAT, 1 << 20))
        self.db.commit()
        self.assertNotEqual(changes.of(self.db, CHAT)[2], was)

    def test_an_older_archive_gets_them_from_its_upgrade(self):
        from kept import upgrade

        db = self.db  # this archive taken back to schema 39, its derived file made before the counters
        for name in [
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'chat_changed_%'")
        ]:
            db.execute(f"DROP TRIGGER {name}")
        for name in ("fingerprint_taken", "fingerprint_changed", "fingerprint_dropped"):
            db.execute(f"DROP TRIGGER derived.{name}")
        db.execute("DROP TABLE derived.fingerprint_changes")
        db.execute("DROP TABLE chat_changes")
        db.execute("PRAGMA user_version = 39")
        db.commit()
        db.close()
        upgrade.prepare(say=lambda *_: None)
        self.db = archive.connect()
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], archive.SCHEMA_VERSION)
        self.assertEqual(
            self.moved(lambda: raw_messages.record(self.db, message(CHAT, 4), "history")), (True, False, False)
        )
        self.assertEqual(
            self.moved(
                lambda: self.db.execute(
                    "INSERT INTO derived.picture_fingerprints VALUES (?, ?, 1, 5, 1.0)", (CHAT, 4 << 20)
                )
            ),
            (False, False, True),
        )


class IsoTimesTest(unittest.TestCase):  # D182: rows sync wrote with Unix seconds for their time, made ISO again
    def test_the_upgrade_makes_digits_iso_and_leaves_iso_alone(self):
        from datetime import UTC, datetime

        from kept import upgrade

        with tempfile.TemporaryDirectory() as folder:
            saved = config.OUTPUT_DIR, config.DATA_DIR
            config.OUTPUT_DIR = config.DATA_DIR = Path(folder)
            try:
                db = archive.connect()
                add = (
                    "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                    "status, updated_at) VALUES (1, ?, ?, 'photo', 1, 'image/jpeg', 1, 'stored', ?)"
                )
                db.execute(add, (1, "u1", "1766300000"))
                db.execute(add, (2, "u2", "2026-12-01T10:00:00+00:00"))
                db.execute("PRAGMA user_version = 40")
                db.commit()
                db.close()
                upgrade.prepare(say=lambda *_: None)
                db = archive.connect()
                found = dict(db.execute("SELECT unique_id, updated_at FROM message_files").fetchall())
                db.close()
            finally:
                config.OUTPUT_DIR, config.DATA_DIR = saved
        expected = datetime.fromtimestamp(1766300000, UTC).isoformat(timespec="seconds")  # as sync writes it now
        self.assertEqual(found, {"u1": expected, "u2": "2026-12-01T10:00:00+00:00"})


if __name__ == "__main__":
    unittest.main()
