"""Telegram's rich messages (D199: messageRichMessage, a post of an Instant View's page blocks): drawn, found by
their words, their links counted, fetched whole when Telegram sends only their start; an archive kept before finds
them once kept opens. Made-up messages."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import card, links, raw_messages, sync
from kept.sources.telegram.tdjson import TdError
from kept.store import archive, items, smart

CHAT = -1005550003


def plain(text: str) -> dict:
    return {"@type": "richTextPlain", "text": text}


def paragraph(*texts: dict) -> dict:
    return {"@type": "pageBlockParagraph", "text": {"@type": "richTexts", "texts": list(texts)}}


BLOCKS = [
    paragraph(plain("Lanterns over "), {"@type": "richTextBold", "text": plain("the harbour")}),
    {"@type": "pageBlockDivider"},
    {"@type": "pageBlockBlockQuote", "blocks": [paragraph(plain("quiet water"))], "credit": plain("")},
    paragraph(plain("read "), {"@type": "richTextUrl", "text": plain("more"), "url": "https://example.com/more",
                               "is_cached": False}),
]  # fmt: skip


def rich(number: int, blocks: list, full: bool = True) -> dict:
    return {
        "@type": "message", "id": number << 20, "chat_id": CHAT, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": CHAT},
        "content": {"@type": "messageRichMessage",
                    "message": {"@type": "richMessage", "blocks": blocks, "is_rtl": False, "is_full": full}},
    }  # fmt: skip


class RichTextTest(unittest.TestCase):
    def test_its_words_each_block_on_a_line(self):
        self.assertEqual(
            raw_messages.rich_message_text(rich(1, BLOCKS)["content"]),
            "Lanterns over the harbour\nquiet water\nread more",
        )
        self.assertIn("quiet water", raw_messages.plain_text(rich(1, BLOCKS)))

    def test_the_card_draws_its_blocks(self):
        found = card.body(rich(1, BLOCKS), lambda _: None)
        self.assertEqual(found["kind"], "RichMessage")
        self.assertIn("<strong>the harbour</strong>", found["page"])
        self.assertIn("<blockquote>", found["page"])
        self.assertNotIn("part", found)
        self.assertTrue(card.body(rich(1, BLOCKS, full=False), lambda _: None)["part"])

    def test_it_is_a_text_with_its_words_and_links(self):
        item = card.item_of(rich(1, BLOCKS))
        self.assertEqual((item.kind, item.text.splitlines()[0]), ("text", "Lanterns over the harbour"))
        self.assertEqual(links.urls_of(rich(1, BLOCKS)), ["https://example.com/more"])


class WholeTest(unittest.TestCase):
    def test_its_start_is_completed(self):
        throttle = mock.Mock()
        throttle.request.return_value = {"@type": "richMessage", "blocks": BLOCKS, "is_rtl": False, "is_full": True}
        whole = sync.whole_rich_message(None, throttle, rich(1, BLOCKS[:1], full=False))
        self.assertEqual(whole["content"]["message"]["blocks"], BLOCKS)
        asked = throttle.request.call_args[0][1]
        self.assertEqual((asked["@type"], asked["message_id"]), ("getFullRichMessage", 1 << 20))

    def test_a_whole_one_or_another_message_is_not_asked_for(self):
        throttle = mock.Mock()
        message = rich(1, BLOCKS)
        self.assertIs(sync.whole_rich_message(None, throttle, message), message)
        text = {**message, "content": {"@type": "messageText", "text": {"text": "hi", "entities": []}}}
        self.assertIs(sync.whole_rich_message(None, throttle, text), text)
        throttle.request.assert_not_called()

    def test_its_start_is_kept_when_the_whole_cannot_be_had(self):
        throttle = mock.Mock()
        throttle.request.side_effect = TdError(400, "MESSAGE_ID_INVALID")
        message = rich(1, BLOCKS[:1], full=False)
        self.assertIs(sync.whole_rich_message(None, throttle, message), message)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.execute("INSERT INTO chats VALUES (?, 'channel', 'Made-up', '[]', '{}', 'now')", (CHAT,))
        raw_messages.record(self.db, rich(1, BLOCKS), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def found(self, words: str) -> list[int]:
        hits = smart.find(self.db, smart.parse(words), " AND m.chat_id = ?", [CHAT])
        return [m >> 20 for _, m in hits.keys]

    def test_it_is_found_by_its_words(self):
        self.assertEqual(self.found("harbour"), [1])
        stored = self.db.execute("SELECT text FROM latest_versions").fetchone()[0]
        self.assertIn("quiet water", stored)  # what the search by meaning embeds

    def test_an_index_made_before_finds_it_once_kept_opens(self):
        self.db.execute("UPDATE message_search SET text = '' WHERE rowid IN (SELECT rowid FROM messages)")
        self.db.execute("UPDATE message_facts SET kind = 'richmessage', links = ''")
        self.db.execute("PRAGMA derived.user_version = 1")  # as an index made before D199
        self.db.commit()
        self.assertEqual(self.found("harbour"), [])
        self.db.close()
        self.db = archive.connect()
        self.assertEqual(self.found("harbour"), [1])
        self.assertEqual(tuple(self.db.execute("SELECT kind, links FROM message_facts").fetchone()),
                         ("text", "https://example.com/more"))  # fmt: skip
        self.assertEqual(self.db.execute("PRAGMA derived.user_version").fetchone()[0], archive.INDEX_TEXT)

    def test_the_upgrade_gives_a_kept_version_its_words(self):
        from kept import transitional

        transitional.load()
        self.db.execute("UPDATE message_versions SET text = ''")
        transitional.ARCHIVE[42](self.db)
        self.assertEqual(
            self.db.execute("SELECT text FROM message_versions").fetchone()[0],
            raw_messages.rich_message_text(rich(1, BLOCKS)["content"]),
        )
        transitional.ARCHIVE[42](self.db)  # once only: the words are not added again
        self.assertEqual(self.db.execute("SELECT text FROM message_versions").fetchone()[0].count("harbour"), 1)

    def test_its_card_body_through_the_core(self):
        raw = json.loads(self.db.execute("SELECT raw FROM latest_versions").fetchone()[0])
        self.assertIn("quiet water", items.body(raw, lambda _: None)["page"])


if __name__ == "__main__":
    unittest.main()
