"""Search results that are the same post shown once (D253, the user: "show only one and remaining as collapsed also in
section", "show the first one, or the oldest one"): an original and its forwards in other chats, all matching, are
one result, the oldest, the others under it. Made-up messages."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive
from kept.viewer import viewer

CHANNEL, GROUP, OTHER = -1001111111111, -1002222222222, -1003333333333
TEXT = "A made-up note about safety at the workshop and its red padlocks"


def message(chat: int, number: int, date: int, origin: tuple[int, int] | None = None) -> dict:
    found = {
        "@type": "message", "id": number << 20, "chat_id": chat, "date": date, "edit_date": 0, "is_outgoing": False,
        "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": TEXT, "entities": []}},
    }  # fmt: skip
    if origin:
        found["forward_info"] = {
            "date": 1767225600,
            "origin": {"@type": "messageOriginChannel", "chat_id": origin[0], "message_id": origin[1]},
        }
    return found


class SearchCopiesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        db = archive.connect()
        original = (CHANNEL, 1922 << 20)
        for m in (
            message(GROUP, 4462, 1767229200, original),  # forwarded an hour later
            message(CHANNEL, 1922, 1767225600),  # the original
            message(OTHER, 7, 1767232800, original),  # and again
        ):
            raw_messages.record(db, m, "history")
        db.commit()
        db.close()

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_the_same_post_in_three_chats_is_one_result_the_oldest(self):
        a = viewer.Archive(archive.path())
        try:
            found = viewer.search_page(a, {"q": "padlocks"})
        finally:
            a.close()
        self.assertEqual(found["count"], 1)
        item = found["items"][0]
        self.assertEqual((item["chat_id"], item["message_id"]), (CHANNEL, 1922 << 20))  # the oldest: the original
        self.assertEqual(len(item["copies"]), 2)  # the forwards, folded under it, the older first
        self.assertTrue(all(c["parts"] for c in item["copies"]))


if __name__ == "__main__":
    unittest.main()
