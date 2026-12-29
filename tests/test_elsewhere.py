"""The same post in other chats (D235, Q274): a card's "also in": another forward of the same post, the post itself
for its forwards, the same picture under the same own text; never a sticker, a link preview's picture, a picture
under other words, or the chat's own copies. Made-up chats, posts and pictures."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, elsewhere

SOURCE, DRAFTS, PUBLISHED, SAVED = -1001111111111, -1002222222222, -1003333333333, 7777777


def message(chat: int, number: int, text: str, origin: tuple[int, int] | None = None) -> dict:
    found = {
        "@type": "message", "id": number << 20, "chat_id": chat, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }  # fmt: skip
    if origin:
        found["forward_info"] = {
            "@type": "messageForwardInfo", "date": 1767000000,
            "origin": {"@type": "messageOriginChannel", "chat_id": origin[0], "message_id": origin[1] << 20},
        }  # fmt: skip
    return found


class ElsewhereTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.row_factory = sqlite3.Row

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def keep(self, raw: dict, sha: str = "", role: str = "photo") -> None:
        raw_messages.record(self.db, raw, "history")
        if sha:
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (?, ?, ?, ?, 3, 'image/jpeg', 0, 'stored', ?, 'now')",
                (raw["chat_id"], raw["id"], f"U{raw['chat_id']}{raw['id']}{role}", role, sha),
            )

    def also(self, chat: int, number: int) -> list[tuple[int, int]]:
        row = self.db.execute(
            "SELECT chat_id, message_id, raw FROM latest_versions WHERE chat_id = ? AND message_id = ?",
            (chat, number << 20),
        ).fetchone()
        return [(c, m >> 20) for c, m in elsewhere.copies(self.db, [row]).get((chat, number << 20), [])]

    def test_another_forward_of_the_same_post_and_the_post_itself(self):
        self.keep(message(SOURCE, 5, "the post"))
        self.keep(message(DRAFTS, 1, "the post", origin=(SOURCE, 5)))
        self.keep(message(PUBLISHED, 9, "the post", origin=(SOURCE, 5)))
        self.keep(message(DRAFTS, 2, "the post again", origin=(SOURCE, 5)))  # the same chat: its own copies, joined
        self.db.commit()
        self.assertEqual(self.also(DRAFTS, 1), [(PUBLISHED, 9)])  # the original has its own mark, "original in"
        self.assertEqual(
            sorted(self.also(SOURCE, 5)), sorted([(DRAFTS, 1), (DRAFTS, 2), (PUBLISHED, 9)])
        )  # its forwards

    def test_the_same_picture_under_the_same_words(self):  # a deleted draft and its published copy
        self.keep(message(DRAFTS, 1, "a made-up mosaic"), sha="aa")
        self.keep(message(PUBLISHED, 9, "a made-up mosaic"), sha="aa")
        self.keep(message(SAVED, 3, "other words"), sha="aa")  # one picture, two thoughts: not the same post
        self.keep(message(SAVED, 4, "a made-up mosaic"), sha="aa", role="link_preview.type.photo")  # anyone's
        self.keep(message(SAVED, 5, ""), sha="bb", role="sticker.sticker")
        self.keep(message(PUBLISHED, 10, ""), sha="bb", role="sticker.sticker")
        self.db.commit()
        self.assertEqual(self.also(DRAFTS, 1), [(PUBLISHED, 9)])
        self.assertEqual(self.also(PUBLISHED, 9), [(DRAFTS, 1)])  # both ways
        self.assertEqual(self.also(SAVED, 5), [])  # a sticker is anyone's


if __name__ == "__main__":
    unittest.main()
