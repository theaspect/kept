"""Where a message stands (D165, Q175, Q176): a forward at its original's time unless Settings > Copies or the chat
turn it off, or it came more than the limit after its original; new messages placed by the store's trigger, every
message again when a rule changes; the upgrade fills an older archive."""

import dataclasses
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config  # noqa: E402
from kept.core.settings import DuplicateSettings  # noqa: E402
from kept.sources.telegram import raw_messages  # noqa: E402
from kept.store import archive, chat_settings, places  # noqa: E402

CHAT, OTHER = -1005550001, -1005550002
DAY = 86400
NOW = 1767225600  # 2026-01-01


def message(chat_id: int, number: int, date: int, original: int | None = None) -> dict:
    found = {"@type": "message", "id": number << 20, "chat_id": chat_id, "date": date, "edit_date": 0,
             "is_outgoing": False, "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
             "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": f"m{number}",
                                                          "entities": []}}}
    if original is not None:
        found["forward_info"] = {"@type": "messageForwardInfo", "date": original,
                                 "origin": {"@type": "messageOriginUser", "sender_user_id": 2222}}
    return found


class PlacesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for chat in (CHAT, OTHER):
            self.db.execute("INSERT INTO chats VALUES (?, 'channel', 'Made-up', '[]', '{}', 'now')", (chat,))
            raw_messages.record(self.db, message(chat, 1, NOW), "history")                  # its own
            raw_messages.record(self.db, message(chat, 2, NOW + 60, NOW - 3 * DAY), "history")  # 3 days after
            raw_messages.record(self.db, message(chat, 3, NOW + 120, NOW - 400 * DAY), "history")  # 400 days after
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def placed(self, chat: int = CHAT) -> dict[int, int]:
        return {m >> 20: p for m, p in self.db.execute("SELECT message_id, place FROM messages WHERE chat_id = ?",
                                                        (chat,))}

    def test_a_forward_stands_at_its_originals_time(self):
        self.assertEqual(self.placed(), {1: NOW, 2: NOW - 3 * DAY, 3: NOW - 400 * DAY})

    def test_the_settings_turn_it_off_or_limit_it(self):
        rules = DuplicateSettings()
        self.assertEqual(places.refresh(self.db, rules), 0)  # the defaults: as placed already
        self.assertEqual(places.refresh(self.db, dataclasses.replace(rules, forwards_max_days=30)), 2)  # one per chat
        self.assertEqual(self.placed(), {1: NOW, 2: NOW - 3 * DAY, 3: NOW + 120})   # 400 days after: where forwarded
        raw_messages.record(self.db, message(CHAT, 4, NOW + 180, NOW - 100 * DAY), "history")  # a new one, too far
        self.assertEqual(self.placed()[4], NOW + 180)                                  # the trigger keeps the rule
        self.assertEqual(places.refresh(self.db, dataclasses.replace(rules, forwards_at_original=False)), 2)
        self.assertEqual(self.placed(), {1: NOW, 2: NOW + 60, 3: NOW + 120, 4: NOW + 180})
        self.assertEqual(places.refresh(self.db, dataclasses.replace(rules, forwards_at_original=False)), 0)

    def test_a_chat_turns_it_off_for_itself(self):
        chat_settings.change(self.db, CHAT, "forwards_at_original", False)
        self.assertEqual(self.placed(), {1: NOW, 2: NOW + 60, 3: NOW + 120})
        self.assertEqual(self.placed(OTHER)[2], NOW - 3 * DAY)          # the other chat's stay
        raw_messages.record(self.db, message(CHAT, 4, NOW + 180, NOW - DAY), "history")
        self.assertEqual(self.placed()[4], NOW + 180)
        chat_settings.change(self.db, CHAT, "forwards_at_original", True)
        self.assertEqual(self.placed()[4], NOW - DAY)

    def test_search_dates_are_the_dates_shown(self):  # Q177
        from kept.store import smart
        found = smart.find(self.db, smart.parse("after:2025-12-01"), " AND m.chat_id = ?", [CHAT])
        self.assertEqual(sorted(m >> 20 for _, m in found.keys), [1, 2])  # 3 stands 400 days back, where it is shown
        newest = smart.find(self.db, smart.parse(""), " AND m.chat_id = ?", [CHAT], order="newest")
        self.assertEqual([m >> 20 for _, m in newest.keys], [1, 2, 3])  # by place; by their own times 3, 2, 1

    def test_statistics_are_gathered_for_the_archive_not_the_derived_results(self):  # D167
        archive.optimize(self.db)
        stat = lambda schema: self.db.execute(f"SELECT count(*) FROM {schema}.sqlite_master WHERE name = "
                                              f"'sqlite_stat1'").fetchone()[0]
        self.assertEqual((stat("main"), stat("derived")), (1, 0))
        self.assertTrue(self.db.execute("SELECT count(*) FROM sqlite_stat1 WHERE tbl = 'messages'").fetchone()[0])

    def test_the_upgrade_places_an_older_archives_messages(self):
        from kept import upgrade
        db = self.db  # this archive taken back to schema 38: no places, no origin times
        for statement in ("DROP TRIGGER messages_placed", "DROP INDEX messages_in_place",
                          "DROP INDEX messages_in_place_all", "DROP TABLE place_rules",
                          "ALTER TABLE messages DROP COLUMN place", "ALTER TABLE messages DROP COLUMN origin_time",
                          "PRAGMA user_version = 38"):
            db.execute(statement)
        db.commit()
        db.close()
        upgrade.prepare(say=lambda *_: None)
        self.db = archive.connect()
        self.assertEqual(self.placed(), {1: NOW, 2: NOW - 3 * DAY, 3: NOW - 400 * DAY})
        raw_messages.record(self.db, message(CHAT, 4, NOW + 180, NOW - DAY), "history")  # and the trigger is there
        self.assertEqual(self.placed()[4], NOW - DAY)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], archive.SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
