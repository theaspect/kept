"""A reply's quote is searchable (D183): a reply quoting part of another message is found by the quoted words, as
Telegram finds it; an archive whose index was made before is made to find it once. Made-up messages."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, smart

CHAT = -1005550001


def reply(number: int, own: str, quoted: str) -> dict:
    return {
        "@type": "message", "id": number << 20, "chat_id": CHAT, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": own, "entities": []}},
        "reply_to": {"@type": "messageReplyToMessage", "chat_id": -1005550002, "message_id": 7 << 20,
                     "quote": {"@type": "textQuote", "text": {"@type": "formattedText", "text": quoted,
                                                              "entities": []}, "position": 0}},
    }  # fmt: skip


class QuoteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.execute("INSERT INTO chats VALUES (?, 'channel', 'Made-up', '[]', '{}', 'now')", (CHAT,))
        raw_messages.record(self.db, reply(1, "well", "you cannot tie two words together"), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def found(self, words: str) -> list[int]:
        hits = smart.find(self.db, smart.parse(words), " AND m.chat_id = ?", [CHAT])
        return [m >> 20 for _, m in hits.keys]

    def test_a_reply_is_found_by_the_words_it_quotes(self):
        self.assertEqual(self.found("tie two words"), [1])
        self.assertEqual(self.found("well"), [1])  # and by its own

    def test_an_index_made_before_finds_them_once_kept_opens(self):
        self.db.execute("UPDATE message_search SET text = 'well' WHERE rowid IN (SELECT rowid FROM messages)")
        self.db.execute("PRAGMA derived.user_version = 0")  # as an index made before D183
        self.db.commit()
        self.assertEqual(self.found("tie two words"), [])
        self.db.close()
        self.db = archive.connect()
        self.assertEqual(self.found("tie two words"), [1])
        self.assertEqual(self.db.execute("PRAGMA derived.user_version").fetchone()[0], archive.INDEX_TEXT)


if __name__ == "__main__":
    unittest.main()
