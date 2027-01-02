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

from kept.core import config
from kept.core.settings import MediaSettings
from kept.sources.telegram import raw_messages
from kept.store import archive, media
from kept.viewer import live, viewer

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
CHAT = 7


def ft(text, *entities):
    return {
        "@type": "formattedText",
        "text": text,
        "entities": [
            {"@type": "textEntity", "offset": o, "length": n, "type": {"@type": t, **extra}}
            for o, n, t, extra in entities
        ],
    }


MESSAGES = {  # number -> content
    1: {
        "@type": "messageText",
        "text": ft(
            "see https://example.com 🙂 @example_user",  # the emoji: 2 UTF-16 units
            (4, 19, "textEntityTypeUrl", {}),
            (27, 13, "textEntityTypeMention", {}),
        ),
    },
    2: {"@type": "messageText", "text": ft("<script>x</script> & co", (0, 8, "textEntityTypeBold", {}))},
    3: {"@type": "messageText", "text": ft("click", (0, 5, "textEntityTypeTextUrl", {"url": "javascript:alert(1)"}))},
    4: {
        "@type": "messageText",
        "text": ft("bold italic", (0, 11, "textEntityTypeBold", {}), (5, 6, "textEntityTypeItalic", {})),
    },
    5: {
        "@type": "messageText",
        "text": ft("abcdef", (0, 4, "textEntityTypeBold", {}), (2, 4, "textEntityTypeItalic", {})),
    },
    6: {"@type": "messageText", "text": ft("read https://example.com/a/1, and http://example.org.")},
    7: {"@type": "messageText", "text": ft("see #Tea", (4, 4, "textEntityTypeHashtag", {}))},
    8: {"@type": "tgsyncSelfDestructing", "was": "messageVideo"},
    9: {
        "@type": "messageText",
        "text": ft(
            "site\ncode",
            (0, 4, "textEntityTypeTextUrl", {"url": "https://a.b/?q=1&r=2"}),
            (5, 4, "textEntityTypePreCode", {"language": "py"}),
        ),
    },
    10: {
        "@type": "messageText",
        "text": ft("https://t.me/example_channel/1"),
        "link_preview": {
            "url": "https://t.me/example_channel/1",
            "site_name": "Telegram",
            "title": "A made-up channel",
            "type": {
                "@type": "linkPreviewTypeAlbum",
                "caption": "",
                "media": [
                    {
                        "@type": "linkPreviewAlbumMediaPhoto",
                        "photo": {
                            "sizes": [{"width": 800, "height": 600, "photo": {"remote": {"unique_id": f"ALBUM{i}"}}}]
                        },
                    }
                    for i in (1, 2)
                ],
            },
        },
    },
    11: {
        "@type": "messageText",
        "text": ft("https://example.com/post"),
        "link_preview": {
            "url": "https://example.com/post",
            "site_name": "Example",
            "title": "A made-up post",
            "has_large_media": False,
            "show_large_media": False,
            "type": {
                "@type": "linkPreviewTypeArticle",
                "photo": {"sizes": [{"width": 90, "height": 90, "photo": {"remote": {"unique_id": "FACE"}}}]},
            },
        },
    },
}
READ = {1: "first made-up cover", 2: "second made-up cover"}  # the text read in each album picture


@unittest.skipUnless(EDGE.exists(), "Microsoft Edge is not installed here")
class BrowserCardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)
        db = archive.connect()
        db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'private', "
            "'A made-up chat', '[]', '{}', '2026-12-16')",
            (CHAT,),
        )
        for n, content in MESSAGES.items():
            raw_messages.record(
                db,
                {
                    "@type": "message",
                    "id": n << 20,
                    "chat_id": CHAT,
                    "date": 1767225600 + n * 60,
                    "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
                    "content": content,
                },
                "history",
            )
        for i, said in READ.items():  # the album's pictures, stored, each with its own reading
            picture = Path(cls.tmp.name) / f"album{i}.jpg"
            picture.write_bytes(bytes([i]) * 64)
            sha = media.store(db, picture, MediaSettings(), mime="image/jpeg").sha256
            db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                "status, sha256, error, updated_at) VALUES (?, ?, ?, 'link_preview.type.media.photo', 64, "
                "'image/jpeg', ?, 'stored', ?, NULL, 'now')",
                (CHAT, 10 << 20, f"ALBUM{i}", i, sha),
            )
            db.execute(
                "INSERT INTO projections (resource_kind, resource_key, kind, producer, strength, version, status, "
                "value, made_at) VALUES ('file', ?, 'ocr', 'windows', 1, '1', 'ok', ?, 'now')",  # read in it (D249)
                (sha, said),
            )
        db.commit()
        from kept.store import ids

        cls.box = ids.container_of(db, CHAT)  # the chat's page names its container (D111)
        db.close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        # --dump-dom waits while a request is open, and the pages' event stream (D262) stays open: here it ends at
        # once, as when serve stops, and the page asks again 3 s later
        live.STOPPING.set()
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            profile = Path(cls.tmp.name) / "edge"

            def dump(path: str, drawn: str) -> str:
                # once more when the page was not drawn yet (`drawn` missing): on a busy machine a headless Edge now
                # and then ends before the cards are (twice in the whole suite on 2027-01-02); what it said goes into
                # the failure
                said = ""
                for _ in range(2):
                    done = subprocess.run(
                        [
                            str(EDGE),
                            "--headless=new",
                            "--disable-gpu",
                            f"--user-data-dir={profile}",
                            "--no-first-run",
                            "--virtual-time-budget=8000",
                            "--dump-dom",
                            f"http://127.0.0.1:{server.server_address[1]}{path}",
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=120,
                    )
                    if drawn in done.stdout:
                        return done.stdout
                    said = f"Edge ended with {done.returncode}: {done.stderr.strip()[-500:]}"
                cls.edge_said = said
                return ""

            dom = dump(f"/chat/{cls.box}", "<kept-message ")
            cls.search = re.sub(r"<!--.*?-->", "", dump("/search?q=example+and", '<mark class="hit">'), flags=re.S)
        finally:
            server.shutdown()
            server.server_close()
            live.STOPPING.clear()
        dom = re.sub(r"<!--.*?-->", "", dom, flags=re.S)  # lit's markers
        cls.cards = {
            int(m.group(1)) >> 20: m.group(2)
            for m in re.finditer(r'<kept-message [^>]*id="m(\d+)"[^>]*>(.*?)</kept-message>', dom, flags=re.S)
        }

    @classmethod
    def tearDownClass(cls):
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def test_every_card_is_drawn(self):
        self.assertEqual(sorted(self.cards), sorted(MESSAGES), getattr(self, "edge_said", ""))

    def test_search_marks_the_words_that_say_something(self):  # "it highlights irrelevant parts" (2026-12-22)
        marked = re.findall(r'<mark class="hit">(.*?)</mark>', self.search)
        self.assertIn("example", marked)  # "read https://example.com/a/1, and http://example.org."
        self.assertNotIn("and", [m.lower() for m in marked])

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
        self.assertRegex(self.cards[7], rf'class="hashtag" href="/chat/{self.box}\?tags=hashtag(:|%3A)tea"')

    def test_a_self_destructing_message_says_what_it_was(self):
        self.assertIn("Self-destructing video", self.cards[8])
        self.assertIn("not kept", self.cards[8])

    def test_text_links_and_code(self):
        self.assertIn('href="https://a.b/?q=1&amp;r=2"', self.cards[9])
        self.assertIn('<code class="language-py">code</code>', self.cards[9])

    def test_an_album_preview_shows_each_picture_with_its_own_reading(self):  # 2026-12-17: none were drawn
        items = re.findall(
            r'<div class="lp-album-item">(.*?)</div>\s*(?=<div class="lp-album-item">|</div>)',
            self.cards[10],
            flags=re.S,
        )
        self.assertEqual(len(items), 2)
        for item, said in zip(items, READ.values(), strict=True):
            self.assertIn("<img", item)
            self.assertIn(said, item)  # under its own picture, not in a list at the end

    def test_a_small_picture_stays_small_beside_the_text(self):  # 2027-01-01: an author's face filled the screen
        card = self.cards[11]
        self.assertIn('class="lp-media small"', card)
        self.assertLess(card.index("lp-media small"), card.index("lp-title"))  # first: floated to the top right
        self.assertIn('data-site="Example" data-picture="small"', card)  # what the user's own look aims at (Q318)


if __name__ == "__main__":
    unittest.main()
