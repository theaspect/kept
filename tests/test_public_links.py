"""A public channel's post shows its public address beside the t.me/c one (D200, Q196): the username kept from TDLib's
supergroup, forgotten when it goes; private chats and other kinds have none. Made-up chats and names."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import chats
from kept.sources.telegram.tdjson import TdError
from kept.store import archive, items

CHANNEL, PRIVATE = -1001111111111, -1002222222222


class FakeTd:
    def __init__(self, usernames: dict[int, list[str]]):
        self.usernames, self.asked = usernames, []

    def request(self, query: dict) -> dict:
        self.asked.append(query)
        if query["supergroup_id"] not in self.usernames:
            raise TdError(400, "SUPERGROUP_NOT_FOUND")
        return {"@type": "supergroup", "usernames": {"active_usernames": self.usernames[query["supergroup_id"]]}}


def supergroup(number: int) -> dict:
    return {"@type": "chat", "type": {"@type": "chatTypeSupergroup", "supergroup_id": number, "is_channel": True}}


class UsernameTest(unittest.TestCase):
    def test_a_public_one_has_its_first_active_name(self):
        td = FakeTd({1111111111: ["someone_news", "someone_old"], 2222222222: []})
        self.assertEqual(chats.public_username(td, supergroup(1111111111)), "someone_news")
        self.assertEqual(chats.public_username(td, supergroup(2222222222)), "")  # private
        self.assertEqual(chats.public_username(td, supergroup(3333333333)), "")  # not known
        private = {"@type": "chat", "type": {"@type": "chatTypePrivate", "user_id": 1111}}
        self.assertEqual(chats.public_username(td, private), "")
        self.assertEqual(len(td.asked), 3)  # a private chat asks nothing


class LinkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def names(self) -> dict[int, str]:
        return dict(self.db.execute("SELECT chat_id, username FROM chat_usernames").fetchall())

    def test_a_public_post_has_its_address(self):
        chats.save_username(self.db, CHANNEL, "someone_news")
        name = self.names().get(CHANNEL, "")
        self.assertEqual(items.public_link(name, CHANNEL, 1546 << 20), "https://t.me/someone_news/1546")
        self.assertEqual(items.public_link(self.names().get(PRIVATE, ""), PRIVATE, 1546 << 20), "")
        self.assertEqual(items.web_link(CHANNEL, 1546 << 20), "https://t.me/c/1111111111/1546")  # still there

    def test_a_name_given_up_is_forgotten(self):
        chats.save_username(self.db, CHANNEL, "someone_news")
        chats.save_username(self.db, CHANNEL, "someone_else")
        self.assertEqual(self.names(), {CHANNEL: "someone_else"})
        chats.save_username(self.db, CHANNEL, "")
        self.assertEqual(self.names(), {})

    def test_another_source_has_none(self):
        self.assertEqual(items.public_link("someone", -7_000_000_000_000_001, 1), "")  # an X export's chat


if __name__ == "__main__":
    unittest.main()
