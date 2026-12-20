"""Message versions: what creates a version, a state snapshot, or nothing. Synthetic TDLib messages."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, versions


def text_message(text: str, **extra) -> dict:
    message = {
        "@type": "message",
        "id": 1000,
        "chat_id": 42,
        "date": 1767225600,
        "edit_date": 0,
        "is_outgoing": True,
        "is_pinned": False,
        "can_be_saved": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 42},
        "interaction_info": None,
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }
    message.update(extra)
    return message


def photo_message(downloaded: int) -> dict:
    file = {
        "@type": "file",
        "id": 7,
        "size": 5000,
        "expected_size": 5000,
        "local": {
            "@type": "localFile",
            "path": "C:\\x.jpg" if downloaded else "",
            "downloaded_size": downloaded,
            "is_downloading_completed": downloaded == 5000,
        },
        "remote": {"@type": "remoteFile", "id": "AgAC", "unique_id": "AQAD123"},
    }
    message = text_message("")
    message["content"] = {
        "@type": "messagePhoto",
        "caption": {"@type": "formattedText", "text": "a cat", "entities": []},
        "photo": {"@type": "photo", "sizes": [{"@type": "photoSize", "type": "x", "photo": file}]},
    }
    return message


class VersionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_output = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved_output
        self.tmp.cleanup()

    def count(self, table: str) -> int:
        return self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_same_message_twice_is_one_version(self):
        self.assertEqual(raw_messages.record(self.db, text_message("hello"), "history"), (1, True))
        self.assertEqual(raw_messages.record(self.db, text_message("hello"), "update"), (1, False))
        self.assertEqual(self.count("message_versions"), 1)

    def test_edit_adds_a_version_and_keeps_the_old_one(self):
        raw_messages.record(self.db, text_message("helo"), "history")
        self.assertEqual(raw_messages.record(self.db, text_message("hello", edit_date=1767229200), "update"), (2, True))
        texts = [r[0] for r in self.db.execute("SELECT text FROM message_versions ORDER BY version_no")]
        self.assertEqual(texts, ["helo", "hello"])

    def test_changing_back_is_a_new_version(self):
        for text in ("a", "b", "a"):
            raw_messages.record(self.db, text_message(text), "update")
        self.assertEqual(self.count("message_versions"), 3)

    def test_download_progress_is_not_a_version(self):
        raw_messages.record(self.db, photo_message(downloaded=0), "history")
        raw_messages.record(self.db, photo_message(downloaded=2500), "update")
        raw_messages.record(self.db, photo_message(downloaded=5000), "update")
        self.assertEqual(self.count("message_versions"), 1)

    def test_preview_filled_in_later_is_a_version_with_the_same_edit_date(self):
        raw_messages.record(self.db, text_message("see https://example.com"), "history")
        later = text_message("see https://example.com")
        later["content"]["link_preview"] = {
            "@type": "linkPreview",
            "url": "https://example.com",
            "title": "Example",
            "description": {"@type": "formattedText", "text": "A page"},
        }
        self.assertEqual(raw_messages.record(self.db, later, "update"), (2, True))
        rows = self.db.execute("SELECT edit_date, text FROM message_versions ORDER BY version_no").fetchall()
        self.assertEqual(rows[0][0], rows[1][0])
        self.assertIn("Example", rows[1][1])

    def test_reactions_and_pins_are_state_not_versions(self):
        raw_messages.record(self.db, text_message("x"), "history")
        tagged = text_message(
            "x",
            interaction_info={
                "@type": "messageInteractionInfo",
                "view_count": 0,
                "reactions": {
                    "@type": "messageReactions",
                    "are_tags": True,
                    "reactions": [{"@type": "messageReaction", "type": {"@type": "reactionTypeEmoji", "emoji": "👀"}}],
                },
            },
        )
        raw_messages.record(self.db, tagged, "update")
        raw_messages.record(self.db, copy.deepcopy(tagged), "update")  # same state again: no snapshot
        pinned = dict(tagged, is_pinned=True)
        raw_messages.record(self.db, pinned, "update")
        self.assertEqual(self.count("message_versions"), 1)
        self.assertEqual(self.count("message_states"), 3)  # untagged, tagged, tagged+pinned

    def test_noise_fields_do_not_create_versions(self):
        raw_messages.record(self.db, text_message("x"), "history")
        raw_messages.record(
            self.db, text_message("x", can_be_saved=False, contains_unread_mention=True, auto_delete_in=3.5), "update"
        )
        self.assertEqual(self.count("message_versions"), 1)

    def test_deletions_are_events_and_nothing_is_removed(self):
        raw_messages.record(self.db, text_message("x"), "history")
        self.assertEqual(versions.record_deletion(self.db, 42, [1000, 999]), 1)  # 999 was never archived
        versions.record_deletion(self.db, 42, [1000], by_cleanup=True)
        events = [r[0] for r in self.db.execute("SELECT event FROM message_events ORDER BY id")]
        self.assertEqual(events, ["deleted", "deleted_by_cleanup"])
        self.assertEqual(self.count("message_versions"), 1)


class SelfDestructingTest(unittest.TestCase):
    def test_timed_view_once_and_auto_delete_become_placeholders(self):
        timed = {
            "@type": "message",
            "id": 5,
            "chat_id": 7,
            "date": 100,
            "is_outgoing": False,
            "sender_id": {"@type": "messageSenderUser", "user_id": 9},
            "self_destruct_type": {"@type": "messageSelfDestructTypeImmediately"},
            "forward_info": {"origin": {"@type": "messageOriginUser", "sender_user_id": 3}},
            "content": {
                "@type": "messagePhoto",
                "caption": {"text": "secret"},
                "photo": {"sizes": [{"photo": {"@type": "file", "id": 1}}]},
            },
        }
        self.assertTrue(raw_messages.self_destructing(timed))
        self.assertTrue(raw_messages.self_destructing({"auto_delete_in": 3600.0}))
        self.assertFalse(raw_messages.self_destructing({"auto_delete_in": 0, "self_destruct_type": None}))
        kept = raw_messages.placeholder(timed)
        self.assertEqual(
            kept["content"],
            {"@type": raw_messages.PLACEHOLDER, "was": "messagePhoto", "timer": "messageSelfDestructTypeImmediately"},
        )
        self.assertEqual((kept["id"], kept["date"], kept["sender_id"]["user_id"]), (5, 100, 9))
        self.assertNotIn("secret", str(kept))
        self.assertNotIn("forward_info", kept)
        self.assertEqual(raw_messages.plain_text(kept), "")


if __name__ == "__main__":
    unittest.main()
