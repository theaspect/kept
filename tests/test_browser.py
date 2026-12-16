"""The cards as the browser draws them (D100): a made-up chat served by a viewer on this PC, opened in headless Edge,
its DOM read back. Telegram's formatting (UTF-16 offsets, nesting, overlaps), escaping, safe links, bare addresses,
hashtags and the self-destructing placeholder, as message-body.js draws them. Skipped when Edge is not installed."""

import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config  # noqa: E402
from kept.store import archive, versions  # noqa: E402
from kept.viewer import viewer  # noqa: E402

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
CHAT = 7


def ft(text, *entities):
    return {"@type": "formattedText", "text": text,
            "entities": [{"@type": "textEntity", "offset": o, "length": n, "type": {"@type": t, **extra}}
                         for o, n, t, extra in entities]}


MESSAGES = {  # number -> content
    1: {"@type": "messageText", "text": ft("see https://example.com 🙂 @example_user",  # the emoji: 2 UTF-16 units
                                           (4, 19, "textEntityTypeUrl", {}), (27, 13, "textEntityTypeMention", {}))},
    2: {"@type": "messageText", "text": ft("<script>x</script> & co", (0, 8, "textEntityTypeBold", {}))},
    3: {"@type": "messageText", "text": ft("click", (0, 5, "textEntityTypeTextUrl", {"url": "javascript:alert(1)"}))},
    4: {"@type": "messageText", "text": ft("bold italic", (0, 11, "textEntityTypeBold", {}),
                                           (5, 6, "textEntityTypeItalic", {}))},
    5: {"@type": "messageText", "text": ft("abcdef", (0, 4, "textEntityTypeBold", {}), (2, 4, "textEntityTypeItalic", {}))},
    6: {"@type": "messageText", "text": ft("read https://example.com/a/1, and http://example.org.")},
    7: {"@type": "messageText", "text": ft("see #Tea", (4, 4, "textEntityTypeHashtag", {}))},
    8: {"@type": "tgsyncSelfDestructing", "was": "messageVideo"},
    9: {"@type": "messageText", "text": ft("site\ncode", (0, 4, "textEntityTypeTextUrl", {"url": "https://a.b/?q=1&r=2"}),
                                           (5, 4, "textEntityTypePreCode", {"language": "py"}))},
}


@unittest.skipUnless(EDGE.exists(), "Microsoft Edge is not installed here")
class BrowserCardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)
        db = archive.connect()
        db.execute("INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'private', "
                   "'A made-up chat', '[]', '{}', '2026-12-16')", (CHAT,))
        for n, content in MESSAGES.items():
            versions.record(db, {"@type": "message", "id": n << 20, "chat_id": CHAT, "date": 1767225600 + n * 60,
                                 "sender_id": {"@type": "messageSenderUser", "user_id": 1111}, "content": content},
                            "history")
        db.commit()
        db.close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            profile = Path(cls.tmp.name) / "edge"
            dom = subprocess.run([str(EDGE), "--headless=new", "--disable-gpu", f"--user-data-dir={profile}",
                                  "--no-first-run", "--virtual-time-budget=8000", "--dump-dom",
                                  f"http://127.0.0.1:{server.server_address[1]}/chat/{CHAT}"],
                                 capture_output=True, text=True, encoding="utf-8", timeout=120).stdout
        finally:
            server.shutdown()
            server.server_close()
        dom = re.sub(r"<!--.*?-->", "", dom, flags=re.S)  # lit's markers
        cls.cards = {int(m.group(1)) >> 20: m.group(2) for m in
                     re.finditer(r'<kept-message [^>]*id="m(\d+)"[^>]*>(.*?)</kept-message>', dom, flags=re.S)}

    @classmethod
    def tearDownClass(cls):
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def test_every_card_is_drawn(self):
        self.assertEqual(sorted(self.cards), sorted(MESSAGES))

    def test_offsets_are_utf16(self):
        card = self.cards[1]
        self.assertIn('href="https://example.com"', card)
        self.assertIn('href="https://t.me/example_user"', card)
        self.assertIn(">@example_user</a>", card)
        self.assertIn("🙂", card)

    def test_text_is_escaped_and_unsafe_links_are_none(self):
        self.assertIn("<strong>&lt;script&gt;</strong>x&lt;/script&gt; &amp; co", self.cards[2])
        self.assertNotIn("<script>x", self.cards[2])
        self.assertNotIn("javascript:", self.cards[3])
        self.assertIn("click", self.cards[3])

    def test_nesting_and_overlaps(self):
        self.assertIn("<strong>bold <em>italic</em></strong>", self.cards[4])
        self.assertIn("<strong>ab<em>cd</em></strong><em>ef</em>", self.cards[5])

    def test_bare_addresses_become_links(self):
        card = self.cards[6]
        self.assertIn('href="https://example.com/a/1"', card)
        self.assertIn('href="http://example.org"', card)  # the full stop is not part of it

    def test_hashtags_filter_the_chat(self):
        self.assertRegex(self.cards[7], r'class="hashtag" href="/chat/7\?tags=hashtag(:|%3A)tea"')

    def test_a_self_destructing_message_says_what_it_was(self):
        self.assertIn("Self-destructing video", self.cards[8])
        self.assertIn("not archived", self.cards[8])

    def test_text_links_and_code(self):
        self.assertIn('href="https://a.b/?q=1&amp;r=2"', self.cards[9])
        self.assertIn('<code class="language-py">code</code>', self.cards[9])


if __name__ == "__main__":
    unittest.main()
