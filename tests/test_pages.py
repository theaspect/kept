"""Pages as resources (D252, 45-TRANSLATION step 5c): a capture's answer is the page's projection, once per page,
shown on every card linking it; the log keeps every attempt; a later "none" leaves an answer kept; the archive's
link previews moved by schema 52. Made-up messages and previews; no network."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, captures, projections
from kept.viewer import viewer

CHAT = -1001111111111
PAGE = "https://example.com/a"
PREVIEW = {"@type": "linkPreview", "url": PAGE, "site_name": "Example", "title": "A made-up page about gardens"}


def message(number: int, text: str) -> dict:
    return {
        "@type": "message", "id": number << 20, "chat_id": CHAT, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": CHAT},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }  # fmt: skip


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for number in (1, 2):
            raw_messages.record(self.db, message(number, f"look {PAGE}"), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def cards_captures(self) -> dict[int, list[dict]]:
        a = viewer.Archive(archive.path())
        try:
            return a.captures(CHAT, [1 << 20, 2 << 20])
        finally:
            a.close()

    def test_a_preview_is_the_pages_and_every_card_linking_it_shows_it(self):
        captures.record(self.db, message(1, ""), PAGE, "link_preview", PAGE, "ok", raw=PREVIEW)
        self.db.commit()
        logged = self.db.execute("SELECT status, raw FROM link_captures").fetchall()
        self.assertEqual([tuple(r) for r in logged], [("ok", None)])  # the attempt; its answer is the page's
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(k["value"])["title"] for k in kept], [PREVIEW["title"]])
        found = self.cards_captures()
        for number in (1, 2):  # the second message never captured it: the page is the same
            shown = [json.loads(c["raw"])["title"] for c in found[number << 20] if c["kind"] == "link_preview"]
            self.assertEqual(shown, [PREVIEW["title"]], number)

    def test_a_later_none_leaves_the_preview(self):
        captures.record(self.db, message(1, ""), PAGE, "link_preview", PAGE, "ok", raw=PREVIEW)
        captures.record(self.db, message(2, ""), PAGE, "link_preview", PAGE, "unavailable", "no preview now")
        self.db.commit()
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual(len(kept), 1)  # still the preview
        statuses = [r[0] for r in self.db.execute("SELECT status FROM link_captures ORDER BY id")]
        self.assertEqual(statuses, ["ok", "unavailable"])  # both attempts in the log

    def test_previews_kept_in_the_log_become_the_pages(self):
        """Schema 52: the newest preview of each page is its projection, an earlier different one in the history;
        the log's answers emptied."""
        from kept.transitional import archive_0052_preview_projections as upgrade

        older = {**PREVIEW, "title": "An older made-up title"}
        for number, raw, at in ((1, older, "2026-01-01T00:00:00Z"), (2, PREVIEW, "2026-01-02T00:00:00Z")):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
                "VALUES (?, ?, ?, 'link_preview', ?, ?, 'ok', ?)",
                (CHAT, number << 20, PAGE + "?utm_source=made-up" if number == 2 else PAGE, PAGE, at, json.dumps(raw)),
            )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(k["value"])["title"] for k in kept], [PREVIEW["title"]])
        earlier = projections.history(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(h["value"])["title"] for h in earlier], ["An older made-up title"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)
        shown = [json.loads(c["raw"])["title"] for c in self.cards_captures()[1 << 20] if c["kind"] == "link_preview"]
        self.assertEqual(shown, [PREVIEW["title"]])


class MirrorsTest(PagesTest):
    """A mirror's preview of a post (FixupX's of an x.com post) is the post's page `preview` by that mirror (5c.3)."""

    POST = "https://x.com/someone/status/1"
    MIRROR = "https://fixupx.com/someone/status/1"
    SAID = {"@type": "linkPreview", "url": MIRROR, "site_name": "FixupX", "title": "Someone's made-up post"}

    def setUp(self):
        super().setUp()
        for number in (3, 4):
            raw_messages.record(self.db, message(number, f"see {self.POST}"), "history")
        self.db.commit()

    def test_a_mirrors_preview_is_the_posts_page_and_every_card_shows_it(self):
        captures.record(self.db, message(3, ""), self.MIRROR, "mirror_preview", self.POST, "ok", "FixupX", self.SAID)
        self.db.commit()
        kept = self.db.execute(
            "SELECT resource_key, producer, strength FROM projections WHERE kind = 'preview'"
        ).fetchall()
        self.assertEqual([tuple(r) for r in kept], [(self.POST, "mirror:fixupx.com", 1)])
        a = viewer.Archive(archive.path())
        try:
            found = a.captures(CHAT, [3 << 20, 4 << 20])
        finally:
            a.close()
        for number in (3, 4):
            shown = [
                (c["detail"], json.loads(c["raw"])["title"])
                for c in found[number << 20]
                if c["kind"] == "mirror_preview"
            ]
            self.assertEqual(shown, [("FixupX", self.SAID["title"])], number)

    def test_mirrors_kept_in_the_log_become_the_pages(self):
        from kept.transitional import archive_0053_mirror_projections as upgrade

        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
            "VALUES (?, ?, ?, 'mirror_preview', ?, '2026-01-02T00:00:00Z', 'ok', 'FixupX', ?)",
            (CHAT, 3 << 20, self.MIRROR, self.POST, json.dumps(self.SAID)),
        )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = projections.made(self.db, "page", self.POST, "preview")
        self.assertEqual([(k["producer"], json.loads(k["value"])["title"]) for k in kept],
                         [("mirror:fixupx.com", self.SAID["title"])])  # fmt: skip
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


class ArticlesTest(unittest.TestCase):
    """An Instant View article is the page's `article` (5c.4): every version kept, each capture showing its own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for number in (1, 2):
            raw_messages.record(self.db, message(number, f"read {PAGE}"), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    @staticmethod
    def page(words: str) -> dict:
        return {"@type": "webPageInstantView", "blocks": [{"@type": "pageBlockParagraph", "text": rich(words)}]}

    def words(self, capture: int) -> str:
        found = captures.article(self.db, capture)
        return json.loads(found["raw"])["blocks"][0]["text"]["text"]

    def test_every_version_is_kept_and_each_capture_shows_its_own(self):
        captures.record(self.db, message(1, ""), PAGE, "instant_view", PAGE, "ok", "", self.page("first words"))
        captures.record(self.db, message(2, ""), PAGE, "instant_view", PAGE, "ok", "a copy", self.page("first words"))
        captures.record(self.db, message(1, ""), PAGE, "instant_view", PAGE, "ok", "changed", self.page("edited words"))
        self.db.commit()
        first, copy, edited = (r[0] for r in self.db.execute("SELECT id FROM link_captures ORDER BY id"))
        self.assertEqual([self.words(n) for n in (first, copy, edited)], ["first words", "first words", "edited words"])
        self.assertEqual([n for n, _ in captures.article(self.db, copy)["versions"]], [first, edited])
        self.assertEqual(len(projections.history(self.db, "page", PAGE, "article")), 1)  # the first version

    def test_articles_kept_in_the_log_become_the_pages(self):
        from kept.transitional import archive_0054_article_projections as upgrade

        for number, words, at in ((1, "first words", "2026-01-01T00:00:00Z"), (2, "first words", "2026-01-02T00:00:00Z"),
                                  (1, "edited words", "2026-01-03T00:00:00Z")):  # fmt: skip
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
                "VALUES (?, ?, ?, 'instant_view', ?, ?, 'ok', ?)",
                (CHAT, number << 20, PAGE, PAGE, at, json.dumps(self.page(words))),
            )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        first, copy, edited = (r[0] for r in self.db.execute("SELECT id FROM link_captures ORDER BY id"))
        self.assertEqual([self.words(n) for n in (first, copy, edited)], ["first words", "first words", "edited words"])
        earlier = projections.history(self.db, "page", PAGE, "article")
        self.assertEqual(
            [(h["made_at"], h["replaced_at"]) for h in earlier], [("2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z")]
        )
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


class ThreadsTest(unittest.TestCase):
    """A thread is its posts' (5c.5, Q298): a message linking any post shows the whole thread, its post marked; a
    post's preview is its page's, shared with a separate link to it; a post archived apart is marked, in its place."""

    WHO = "someone"

    def post(self, number: int) -> str:
        return f"https://x.com/{self.WHO}/status/{number}"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for number, linked in ((1, 101), (2, 102), (3, 103)):  # messages linking the thread's first, middle, last post
            raw_messages.record(self.db, message(number, f"see {self.post(linked)}"), "history")
        self.db.commit()
        self.thread = {"posts": [
            {"id": str(n), "author": {"screen_name": self.WHO}, "created_timestamp": 1767225600 + n, "text": f"Post {n}"}
            for n in (101, 102, 103)
        ]}  # fmt: skip

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def captured(self) -> dict[int, list[dict]]:
        a = viewer.Archive(archive.path())
        try:
            return a.captures(CHAT, [1 << 20, 2 << 20, 3 << 20])
        finally:
            a.close()

    def test_a_message_linking_a_middle_post_shows_the_thread_its_post_marked(self):
        from kept.sources.x import module, threads

        api = "https://api.fxtwitter.com/2/thread/101"
        captures.record(self.db, message(1, ""), api, "thread", self.post(101), "ok", "3 posts", self.thread)
        threads.keep_on_each_post(self.db, self.thread["posts"])
        mirror = f"https://fixupx.com/{self.WHO}/status/103"
        said = {"@type": "linkPreview", "url": mirror, "site_name": "FixupX", "title": "Post 103 as FixupX shows it"}
        captures.record(self.db, message(1, ""), mirror, "thread_post", self.post(101), "ok", "", said)
        # message 3 linked the last post itself: FixupX's preview of it is the same page's
        captures.record(self.db, message(3, ""), mirror, "mirror_preview", self.post(103), "ok", "FixupX", said)
        self.db.commit()
        pages = [r[0] for r in self.db.execute(
            "SELECT resource_key FROM projections WHERE kind = 'preview' AND producer = 'mirror:fixupx.com'")]  # fmt: skip
        self.assertEqual(pages, [self.post(103)])  # one answer, whichever way it came
        middle = [c for c in self.captured()[2 << 20] if c["kind"] in ("thread", "thread_post")]
        thread = next(c for c in middle if c["kind"] == "thread")
        self.assertEqual(thread["source_url"], self.post(102))  # its own post
        self.assertIn(self.post(103), thread["elsewhere"])  # archived apart: message 3
        card = captured_card(middle)
        drawn = module.thread_part(thread, card)
        self.assertIsNone(module.thread_part(thread, card))  # the post linked again (a mirror's address): shown once
        self.assertEqual([p.get("this", False) for p in drawn["posts"]], [False, True, False])
        self.assertEqual(drawn["posts"][2]["preview"]["title"], said["title"])  # in its place, its preview
        self.assertTrue(drawn["posts"][2]["elsewhere"])

    def test_threads_kept_in_the_log_become_their_posts_pages(self):
        from kept.transitional import archive_0055_thread_projections as upgrade

        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
            "VALUES (?, ?, 'https://api.fxtwitter.com/2/thread/101', 'thread', ?, '2026-01-02T00:00:00Z', 'ok', ?)",
            (CHAT, 1 << 20, self.post(101), json.dumps(self.thread)),
        )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        pages = sorted(r[0] for r in self.db.execute("SELECT resource_key FROM projections WHERE kind = 'thread'"))
        self.assertEqual(pages, [self.post(n) for n in (101, 102, 103)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


class CaptionsTest(PagesTest):
    """A linked post's video captions are its page's `captions` (5c.6)."""

    def test_captions_kept_in_the_log_become_the_posts_page(self):
        from kept.transitional import archive_0056_caption_projections as upgrade

        said = {"videos": [{"tracks": [{"label": "English", "text": "A made-up line of captions"}]}]}
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
            "VALUES (?, ?, 'https://api.fxtwitter.com/2/status/1', 'captions', ?, '2026-01-02T00:00:00Z', 'ok', ?)",
            (CHAT, 1 << 20, PAGE, json.dumps(said)),
        )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = projections.made(self.db, "page", PAGE, "captions")
        self.assertEqual([json.loads(k["value"]) for k in kept], [said])
        shown = [c["raw"] for c in self.cards_captures()[2 << 20] if c["kind"] == "captions"]  # the other message too
        self.assertEqual([json.loads(r) for r in shown], [said])


class FxEmbedTranslationsTest(MirrorsTest):
    """FxEmbed's translation of a linked post is the post's page `translation` by `fxembed:<language>` (5c.8)."""

    def test_a_translation_is_the_posts_page_a_language_each(self):
        said = {"@type": "linkPreview", "url": "https://fxtwitter.com/someone/status/1/ru", "title": "Выдуманный пост"}
        captures.record(self.db, message(3, ""), said["url"], "translation", self.POST, "ok", "🇷🇺 Russian", said)
        self.db.commit()
        kept = self.db.execute("SELECT resource_key, producer FROM projections WHERE kind = 'translation'").fetchall()
        self.assertEqual([tuple(r) for r in kept], [(self.POST, "fxembed:ru")])
        a = viewer.Archive(archive.path())
        try:
            found = a.captures(CHAT, [4 << 20])[4 << 20]  # the other message linking the post
        finally:
            a.close()
        self.assertEqual([json.loads(c["raw"])["title"] for c in found if c["kind"] == "translation"], [said["title"]])


class XPostsTest(PagesTest):
    """FxEmbed's record of a liked X post is the post's page `x-post` (5c.9)."""

    def test_records_kept_in_the_log_become_the_posts_page(self):
        from kept.transitional import archive_0059_x_post_projections as upgrade

        post = "https://x.com/i/web/status/1"
        said = {"post": {"text": "A made-up liked post", "author": {"screen_name": "someone"}}}
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) VALUES "
            "(?, ?, 'https://api.fxtwitter.com/2/status/1', 'x_post', ?, '2026-01-02T00:00:00Z', 'ok', ?)",
            (CHAT, 1 << 20, post, json.dumps(said)),
        )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        self.assertEqual([json.loads(k["value"]) for k in projections.made(self.db, "page", post, "x-post")], [said])
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


class LinkedTest(PagesTest):
    """A Telegram post a message links, and a story, are their address's page projection (5c.11)."""

    def test_linked_posts_and_stories_kept_in_the_log_become_pages(self):
        from kept.transitional import archive_0060_linked_projections as upgrade

        post, story = "https://t.me/somechannel/123", "story:-1001111111111/42"
        for url, kind, said in ((post, "message_link", {"id": 123}), (story, "story", {"id": 42})):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
                "VALUES (?, ?, ?, ?, ?, '2026-01-02T00:00:00Z', 'ok', ?)",
                (CHAT, 1 << 20, url, kind, url, json.dumps(said)),
            )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        self.assertEqual([json.loads(k["value"]) for k in projections.made(self.db, "page", post, "linked-message")],
                         [{"id": 123}])  # fmt: skip
        self.assertEqual(
            [json.loads(k["value"]) for k in projections.made(self.db, "page", story, "story")], [{"id": 42}]
        )
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


def captured_card(caps: list[dict]):
    from kept.core.message_data import CardContext

    return CardContext(caps, lambda unique_id: None, {}, set())


def rich(text: str) -> dict:
    return {"@type": "richTextPlain", "text": text}


if __name__ == "__main__":
    unittest.main()
