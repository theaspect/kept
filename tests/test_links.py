"""Link capture against a fake Telegram: Instant View, missing previews, x.com mirrors, unavailable links."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unittest import mock as _mock

from kept.core import config, urls
from kept.core.settings import DEFAULT_MIRRORS, ThrottleSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import (
    links,
    raw_messages,
)
from kept.sources.telegram.tdjson import TdError, TdTimeout
from kept.sources.x import threads as _threads
from kept.sources.x import translations
from kept.store import archive

# Tests never call an outside site: any attempt fails the test that made it
_mock.patch.object(_threads, "_get_json", side_effect=AssertionError("tests never call outside sites")).start()
from kept.sources.x import xcaptions as _xcaptions

_mock.patch.object(_xcaptions, "_get_text", side_effect=AssertionError("tests never call outside sites")).start()
from kept.steps import vectors as _vectors

_mock.patch.object(_vectors, "engine_from", return_value=None).start()  # tests never run the real model


def photo(unique_id: str, file_id: int) -> dict:
    return {
        "@type": "photo",
        "sizes": [
            {
                "@type": "photoSize",
                "width": 800,
                "height": 600,
                "photo": {"@type": "file", "id": file_id, "size": 100, "remote": {"unique_id": unique_id}},
            }
        ],
    }


def text_message(message_id: int, text: str, preview: dict | None = None) -> dict:
    url_len = len(text.encode("utf-16-le")) // 2
    content = {
        "@type": "messageText",
        "text": {
            "@type": "formattedText",
            "text": text,
            "entities": [
                {"@type": "textEntity", "offset": 0, "length": url_len, "type": {"@type": "textEntityTypeUrl"}}
            ],
        },
    }
    if preview:
        content["link_preview"] = preview
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 5,
        "date": 1767225600,
        "edit_date": 0,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 5},
        "content": content,
    }


class FakeTelegram:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.previews: dict[str, dict] = {}
        self.pages: dict[str, dict] = {}
        self.posts: dict[str, dict] = {}  # t.me link -> the linked message

    def request(self, request, timeout=120.0, expected_errors=frozenset()):
        kind = request["@type"]
        if kind == "getWebPageInstantView":
            self.calls.append((kind, request["url"]))
            if request["url"] in self.pages:
                return self.pages[request["url"]]
            raise TdError(404, "Not Found")
        if kind == "getLinkPreview":
            url = request["text"]["text"]
            self.calls.append((kind, url))
            if url in self.previews:
                return self.previews[url]
            if url in getattr(self, "timeouts", ()):
                raise getattr(self, "timeout", TdError(500, "Request timeout exceeded"))  # Telegram's server waited
            raise TdError(404, "Not Found")
        if kind == "getMessageLinkInfo":
            self.calls.append((kind, request["url"]))
            post = self.posts.get(request["url"])
            return {
                "@type": "messageLinkInfo",
                "is_public": True,
                "chat_id": post["chat_id"] if post else 0,
                "message": post,
            }
        if kind == "getChat":
            return {"@type": "chat", "id": request["chat_id"], "title": "Example channel"}
        raise AssertionError(kind)


class LinksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_output = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.td = FakeTelegram()
        self.throttle = Throttle(ThrottleSettings(), clock=lambda: 0.0, sleep=lambda s: None)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved_output
        self.tmp.cleanup()

    def capture(self, message, **options):
        from kept.core.settings import LinkSettings

        raw_messages.record(self.db, message, "history")
        options.setdefault("x_threads", False)  # threads have their own tests (test_threads)
        return links.capture(self.td, self.db, message, self.throttle, options=LinkSettings(**options))

    def captures(self):
        return [(r[0], r[1], r[2]) for r in self.db.execute("SELECT kind, url, status FROM link_captures ORDER BY id")]

    def roles(self):
        return sorted(r[0] for r in self.db.execute("SELECT role FROM message_files"))

    def test_a_short_link_gets_the_mirrors_of_where_it_leads(self):  # "expand short twitter links ... fixupx"
        from kept.store import captures

        self.db.execute("PRAGMA foreign_keys = OFF")  # a capture alone, no message behind it
        message = {"chat_id": 7, "id": 1 << 20}
        short = "https://t.co/madeup1"
        self.assertEqual(links.short_target(self.db, short), "")  # Telegram not asked yet: nothing known
        captures.record(self.db, message, short, "link_preview", short, "ok", "",
                        {"url": short, "display_url": "x.com/someone/status/1111111111111111111"})  # fmt: skip
        self.assertEqual(links.short_target(self.db, short), "https://x.com/someone/status/1111111111111111111")
        found = [mirror for _, mirror in links._mirrors(self.db, short, DEFAULT_MIRRORS)]
        self.assertEqual(found, ["https://fixupx.com/someone/status/1111111111111111111"])
        self.assertEqual(links.short_target(self.db, "https://example.com/madeup"), "")  # not a shortener

    def test_mirror_of_tweets(self):
        self.assertEqual(
            urls.mirror_of("https://x.com/someone/status/1111111111111111111?a=2&s=20"),
            "https://fixupx.com/someone/status/1111111111111111111",
        )
        self.assertEqual(urls.mirror_of("https://mobile.twitter.com/a_b/status/1"), "https://fixupx.com/a_b/status/1")
        self.assertIsNone(urls.mirror_of("https://x.com/someone"))
        self.assertIsNone(urls.mirror_of("https://example.com/x/status/1"))
        for front_end in ("vxtwitter.com", "fixvx.com", "twittpr.com", "xcancel.com", "nitter.net"):  # other previewers
            self.assertEqual(
                urls.mirror_of(f"https://{front_end}/someone/status/2"), "https://fixupx.com/someone/status/2"
            )
        self.assertIsNone(urls.mirror_of("https://fxtwitter.com/someone/status/2"))  # FixupX already

    def test_a_thread_reader_page_is_asked_about_as_its_x_post(self):  # D097
        self.assertEqual(
            urls.mirror_of("https://threadreaderapp.com/thread/1111111111111111111.html"),
            "https://fixupx.com/i/status/1111111111111111111",
        )
        self.assertIsNone(urls.mirror_of("https://threadreaderapp.com/"))

    def test_a_thread_reader_page_is_kept_whole_as_our_templates_instant_view(self):  # D098
        page = "https://threadreaderapp.com/thread/1111111111111111111.html"
        iv_link = (
            "https://t.me/iv?url=https%3A%2F%2Fthreadreaderapp.com%2Fthread%2F1111111111111111111.html"
            "&rhash=18b43263d5276e"
        )
        self.assertIn(iv_link, [m for _, m in urls.mirrors_of(page, DEFAULT_MIRRORS)])
        built = "https://t.me/iv?rhash=18b43263d5276e&url=https%3A%2F%2Fthreadreaderapp.com%2Fthread%2F1111"
        self.td.previews[iv_link] = {
            "@type": "linkPreview",
            "url": built,
            "instant_view_version": 1,
            "site_name": "Thread Reader App",
            "type": {"@type": "linkPreviewTypePhoto", "photo": photo("FIRST", 61)},
        }
        self.td.pages[built] = {
            "@type": "webPageInstantView",
            "is_full": True,
            "blocks": [{"@type": "pageBlockParagraph"}, {"@type": "pageBlockPhoto", "photo": photo("POST", 62)}],
        }
        self.capture(text_message(30, page))
        self.assertIn(("mirror_preview", iv_link, "ok"), self.captures())
        self.assertIn(("instant_view", built, "ok"), self.captures())  # asked by the address Telegram's preview gave
        self.assertIn("mirror_preview.instant_view.photo", self.roles())  # the post's picture, to keep

    def test_no_instant_view_from_a_template_does_not_make_the_post_deleted(self):
        page = "https://threadreaderapp.com/thread/1111111111111111111.html"
        fixupx = "https://fixupx.com/i/status/1111111111111111111"
        self.capture(text_message(31, page))  # nothing anywhere; FixupX's answer an error, retried next time
        self.db.execute("UPDATE link_captures SET status = 'error' WHERE url = ?", (fixupx,))
        self.td.calls.clear()
        self.capture(text_message(31, page))
        self.assertIn(("getLinkPreview", fixupx), self.td.calls)  # the template's "nothing" did not end it
        self.assertTrue(links.tells_deleted(fixupx))
        self.assertFalse(links.tells_deleted("https://t.me/iv?url=https%3A%2F%2Fexample.com&rhash=1111"))

    def test_mirror_of_instagram_posts(self):
        vx = "https://uuinstagram.com/"
        self.assertEqual(
            urls.mirror_of(urls.clean_url("https://www.instagram.com/reel/AbC1_d-E/?bqrl=MTExMQ==")),
            vx + "reel/AbC1_d-E/",
        )
        self.assertEqual(
            urls.mirror_of(urls.clean_url("https://www.instagram.com/p/AbC-1/?fqnt=MTExMQ==")), vx + "p/AbC-1/"
        )
        self.assertEqual(urls.mirror_of("https://instagram.com/someone.else/p/AbC"), vx + "someone.else/p/AbC/")
        self.assertEqual(urls.mirror_of("https://m.instagram.com/reels/AbC"), vx + "reels/AbC/")
        self.assertEqual(urls.mirror_of("https://kkinstagram.com/tv/AbC"), vx + "tv/AbC/")
        self.assertIsNone(urls.mirror_of("https://www.instagram.com/someone/"))  # a profile: no post
        self.assertIsNone(urls.mirror_of("https://uuinstagram.com/p/AbC/"))  # the mirror already
        self.assertIsNone(urls.mirror_of("https://www.example.com/p/AbC/"))  # Instagram only

    def test_instant_view_is_captured_with_its_photos(self):
        url = "https://example.com/article"
        self.td.pages[url] = {
            "@type": "webPageInstantView",
            "blocks": [
                {"@type": "pageBlockTitle", "title": {"@type": "richTextPlain", "text": "Title"}},
                {"@type": "pageBlockPhoto", "photo": photo("IVPHOTO", 31), "caption": {}},
            ],
        }
        counts = self.capture(text_message(1, url, {"url": url, "instant_view_version": 2, "title": "T"}))
        self.assertEqual(self.captures(), [("instant_view", url, "ok")])
        self.assertEqual(self.roles(), ["instant_view.photo"])
        self.assertEqual(counts["instant_view_ok"], 1)

    def test_missing_preview_is_built(self):
        url = "https://example.com/page"
        self.td.previews[url] = {
            "@type": "linkPreview",
            "url": url,
            "title": "Built later",
            "type": {"@type": "linkPreviewTypeArticle", "photo": photo("LP", 41)},
        }
        self.capture(text_message(2, url))
        self.assertEqual(self.captures(), [("link_preview", url, "ok")])
        self.assertEqual(self.roles(), ["link_preview.type.photo"])

    def test_every_link_of_a_post_gets_its_preview_and_instant_view(self):
        """Q93: not only the link Telegram shows a preview of: each link, short preview and full (Instant View)."""
        first, second, third = "https://example.com/one", "https://example.org/two", "https://example.net/three"
        text = f"{first} and {second} and {third}"
        entities = [
            {"@type": "textEntity", "offset": text.index(u), "length": len(u), "type": {"@type": "textEntityTypeUrl"}}
            for u in (first, second, third)
        ]
        message = text_message(3, first, {"url": first, "title": "Shown by Telegram"})
        message["content"]["text"] = {"@type": "formattedText", "text": text, "entities": entities}
        self.td.previews[second] = {
            "@type": "linkPreview",
            "url": second,
            "title": "Two",
            "instant_view_version": 2,
            "type": {"@type": "linkPreviewTypeArticle"},
        }
        self.td.pages[second] = {"@type": "webPageInstantView", "blocks": []}
        self.capture(message)
        self.assertEqual(
            self.captures(),
            [("link_preview", second, "ok"), ("instant_view", second, "ok"), ("link_preview", third, "unavailable")],
        )
        self.assertNotIn(("getLinkPreview", first), self.td.calls)  # the post shows that one already

    def test_tweet_gets_a_mirror_preview_and_its_instant_view(self):
        tweet = "https://x.com/someone/status/1111111111111111111"
        mirror = "https://fixupx.com/someone/status/1111111111111111111"
        self.td.previews[mirror] = {
            "@type": "linkPreview",
            "url": mirror,
            "instant_view_version": 1,
            "type": {
                "@type": "linkPreviewTypeVideo",
                "video": {"video": {"@type": "file", "id": 51, "size": 9, "remote": {"unique_id": "VID"}}},
            },
        }
        self.td.pages[mirror] = {"@type": "webPageInstantView", "blocks": []}
        self.capture(text_message(3, tweet, {"url": tweet, "title": "X post"}))
        self.assertEqual(
            self.captures(),
            [
                ("mirror_preview", mirror, "ok"),
                ("instant_view", mirror, "ok"),
                ("link_preview", tweet, "unavailable"),  # refreshed original (FixupX rule)
                ("translation", mirror + "/ru", "unavailable"),
            ],
        )
        self.assertIn("mirror_preview.type.video.video", self.roles())
        from kept.store import captures

        logged = self.db.execute("SELECT * FROM link_captures WHERE kind = 'mirror_preview'")
        raw = json.loads(captures.answers(self.db, logged)[0]["raw"])  # the page's answer (D252)
        self.assertEqual(raw["url"], mirror)

    def test_configured_rules_replace_the_default(self):
        from kept.core.settings import MirrorRule

        rules = (MirrorRule("rx", r"https?://(?:www\.)?reddit\.com/(?P<path>r/[^?#]+)", "https://rxddit.com/{path}"),)
        self.assertEqual(
            urls.mirror_of("https://www.reddit.com/r/example/comments/1/x/?a=b", rules),
            "https://rxddit.com/r/example/comments/1/x/",
        )
        self.assertIsNone(urls.mirror_of("https://x.com/a/status/1", rules))
        broken = (MirrorRule("bad", r"https?://a\.b/(?P<x>\d+)", "https://c.d/{y}"),)
        self.assertIsNone(urls.mirror_of("https://a.b/1", broken))  # a template naming a missing group is skipped

    def test_refreshed_preview_of_the_original(self):
        tweet = "https://x.com/u/status/9"
        self.td.previews[tweet] = {
            "@type": "linkPreview",
            "url": tweet,
            "type": {
                "@type": "linkPreviewTypeVideo",
                "video": {
                    "video": {"@type": "file", "id": 61, "size": 5, "remote": {"unique_id": "NEWVID", "id": "rv"}}
                },
            },
        }
        self.capture(text_message(8, tweet, {"url": tweet, "type": {"@type": "linkPreviewTypePhoto"}}))
        self.assertIn(("link_preview", tweet, "ok"), self.captures())
        self.assertIn("link_preview.type.video.video", self.roles())

    def test_unavailable_links_are_recorded_and_not_asked_again(self):
        url = "https://gone.example/deleted"
        self.capture(text_message(4, url))
        self.capture(text_message(5, url))
        self.assertEqual(self.captures(), [("link_preview", url, "unavailable")])
        self.assertEqual(self.td.calls, [("getLinkPreview", url)])

    def test_previews_telegram_does_not_show_are_asked_once_behind_a_toggle(self):
        video = text_message(9, "https://example.com/clip")
        video["content"] = {"@type": "messageVideo", "caption": video["content"]["text"]}
        disabled = text_message(10, "https://example.com/quiet")
        disabled["content"]["link_preview_options"] = {"@type": "linkPreviewOptions", "is_disabled": True}
        self.capture(video, hidden_previews=False)
        self.capture(disabled, hidden_previews=False)
        self.assertEqual(self.td.calls, [])  # off: not asked
        self.td.previews["https://example.com/clip"] = {"@type": "linkPreview", "url": "https://example.com/clip"}
        self.capture(video)
        self.capture(disabled)
        self.assertEqual(
            self.captures(),
            [
                ("link_preview", "https://example.com/clip", "ok"),
                ("link_preview", "https://example.com/quiet", "unavailable"),
            ],
        )
        self.td.calls.clear()
        self.capture(video)
        self.capture(disabled)
        self.assertEqual(self.td.calls, [])  # once: neither the answer nor the none is asked again

    def article(self, message_id: int, url: str, kind: str = "messagePhoto") -> dict:
        """A message linking an article in a caption: Telegram shows no preview there."""
        message = text_message(message_id, url)
        message["content"] = {"@type": kind, "caption": message["content"]["text"]}
        return message

    def test_an_article_site_is_kept_whole_whatever_the_message_shows(self):  # D117
        url = "https://articles.example/Some-Article-12-17"
        self.td.pages[url] = {
            "@type": "webPageInstantView",
            "blocks": [{"@type": "pageBlockPhoto", "photo": photo("ARTPHOTO", 51), "caption": {}}],
        }
        self.capture(self.article(20, url), hidden_previews=False, articles=("articles.example",))
        self.assertEqual(self.captures(), [("instant_view", url, "ok")])  # no preview asked: the article itself
        self.assertEqual(self.roles(), ["instant_view.photo"])
        self.assertTrue(links.is_article("https://telegra.ph/Some-Article-12-17", ("telegra.ph",)))
        self.assertFalse(links.is_article("https://telegra.ph/file/0000.jpg", ("telegra.ph",)))  # a picture
        self.assertFalse(links.is_article("https://telegra.ph/", ("telegra.ph",)))
        self.assertFalse(links.is_article(url, ()))

    def test_an_article_shared_again_is_copied_to_the_second_message(self):  # D117
        url = "https://articles.example/Shared-Twice"
        self.td.pages[url] = {
            "@type": "webPageInstantView",
            "blocks": [{"@type": "pageBlockPhoto", "photo": photo("SHARED", 52), "caption": {}}],
        }
        self.capture(self.article(21, url), articles=("articles.example",))
        self.td.calls.clear()
        counts = self.capture(self.article(22, url, "messageVideo"), articles=("articles.example",))
        self.assertEqual(self.td.calls, [])  # not asked again: copied
        self.assertEqual(counts.get("instant_view_copied"), 1)
        rows = self.db.execute(
            "SELECT message_id, detail FROM link_captures WHERE kind = 'instant_view' ORDER BY id"
        ).fetchall()
        self.assertEqual([r[0] for r in rows], [21, 22])
        self.assertIn("the same page as capture", rows[1][1])
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM message_files WHERE unique_id = 'SHARED'").fetchone()[0], 2
        )  # its files: found in the archive by unique id
        self.capture(self.article(22, url, "messageVideo"), articles=("articles.example",))
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM link_captures WHERE kind = 'instant_view'").fetchone()[0], 2
        )  # once per message

    def test_an_article_looked_at_again_keeps_each_version(self):  # Q133
        url = "https://articles.example/Edited-Later"
        first = {
            "@type": "webPageInstantView",
            "view_count": 3,
            "blocks": [{"@type": "pageBlockParagraph", "text": {"@type": "richTextPlain", "text": "first words"}}],
        }
        self.td.pages[url] = first
        self.capture(self.article(23, url), articles=("articles.example",))
        capture = self.db.execute("SELECT id FROM link_captures").fetchone()[0]
        self.td.pages[url] = {**first, "view_count": 9}  # only seen more often: unchanged
        self.assertFalse(links.look_again(self.td, self.throttle, self.db, capture)["changed"])
        self.td.pages[url] = {
            **first,
            "blocks": [{"@type": "pageBlockParagraph", "text": {"@type": "richTextPlain", "text": "edited words"}}],
        }
        found = links.look_again(self.td, self.throttle, self.db, capture)
        self.assertTrue(found["changed"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE status = 'ok'").fetchone()[0], 2)
        self.assertFalse(links.look_again(self.td, self.throttle, self.db, capture)["changed"])  # against the newest
        del self.td.pages[url]  # gone from Telegram: the copies stay
        self.assertFalse(links.look_again(self.td, self.throttle, self.db, capture)["changed"])
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM link_captures WHERE kind = 'instant_view'").fetchone()[0], 2
        )
        with self.assertRaises(ValueError):
            links.look_again(self.td, self.throttle, self.db, 999)

    def test_the_doctor_finds_an_article_without_its_copy(self):  # D117
        from dataclasses import replace

        from kept.core.settings import Settings

        url = "https://articles.example/Not-Yet"
        message = self.article(24, url)
        raw_messages.record(self.db, message, "history")
        rules = Settings()
        rules = replace(rules, links=replace(rules.links, articles=("articles.example",)))
        self.db.commit()
        self.assertEqual(links.never_asked(self.db, rules, set()), {5: 1})
        self.td.pages[url] = {"@type": "webPageInstantView", "blocks": []}
        self.td.previews[url] = {"@type": "linkPreview", "url": url}
        self.capture(message, articles=("articles.example",))
        self.assertEqual(links.never_asked(self.db, rules, set()), {})

    def test_a_site_that_times_out_twice_is_not_asked_again(self):
        url = "https://www.example.com/p/slow"
        self.td.timeouts = {url}
        self.capture(text_message(20, url))
        self.assertEqual(self.captures()[-1], ("link_preview", url, "error"))  # once may be a bad moment
        self.capture(text_message(20, url))
        self.assertEqual(self.captures()[-1], ("link_preview", url, "unavailable"))  # twice: settled
        self.td.calls.clear()
        self.capture(text_message(20, url))
        self.assertEqual(self.td.calls, [])

    def test_no_answer_from_tdlib_is_a_timeout_too(self):  # it ended a whole sync (2026-12-17)
        url = "https://www.example.com/p/silent"
        self.td.timeouts, self.td.timeout = {url}, TdTimeout("getLinkPreview", 120)
        self.capture(text_message(21, url))
        self.assertEqual(self.captures()[-1], ("link_preview", url, "error"))
        self.capture(text_message(21, url))
        self.assertEqual(self.captures()[-1], ("link_preview", url, "unavailable"))

    def test_a_post_already_in_russian_is_not_translated(self):
        self.assertTrue(translations.reads_as_russian("примерно так выглядит обычный день в саду, когда идёт дождь"))
        self.assertFalse(translations.reads_as_russian("це українською мовою, і все зрозуміло тепер"))
        self.assertFalse(translations.reads_as_russian("plain English text with one слово"))
        tweet = "https://fxtwitter.com/someone/status/1212"
        own = {"url": tweet, "title": "Someone", "description": {"text": "примерно так выглядит обычный день"}}
        self.capture(text_message(18, tweet, own))
        self.assertNotIn("translation", [c[0] for c in self.captures()])  # Russian already: not asked
        english = "https://fxtwitter.com/someone/status/1313"
        self.capture(text_message(19, english, {"url": english, "description": {"text": "this is English"}}))
        self.assertIn(("translation", english + "/ru", "unavailable"), self.captures())

    def test_fxembed_translation_is_one_more_capture(self):
        tweet = "https://fxtwitter.com/someone/status/1111"
        self.td.previews[tweet + "/ru"] = {"@type": "linkPreview", "url": tweet + "/ru", "title": "перевод"}
        self.capture(text_message(16, tweet, {"url": tweet, "title": "own"}))
        self.assertIn(("translation", tweet + "/ru", "ok"), self.captures())
        label = self.db.execute("SELECT detail FROM link_captures WHERE kind = 'translation'").fetchone()[0]
        self.assertEqual(label, "🇷🇺 Russian")
        self.td.calls.clear()
        self.capture(text_message(17, tweet, {"url": tweet, "title": "own"}), translations=())
        self.assertEqual(self.td.calls, [])  # none configured (and the rest settled)

    def test_link_to_a_telegram_post_loads_the_post(self):
        self.assertTrue(links.is_message_link("https://t.me/example_channel/434"))
        self.assertTrue(links.is_message_link("https://t.me/c/1111111111/22?single"))
        self.assertTrue(links.is_message_link("https://t.me/s/example_channel/434"))
        self.assertFalse(links.is_message_link("https://t.me/examplebot"))
        self.assertFalse(links.is_message_link("https://t.me/+AbCdEf123"))
        self.assertFalse(links.is_message_link("https://example.com/a/434"))
        url = "https://t.me/example_channel/434"
        post = {
            "@type": "message",
            "id": 434 << 20,
            "chat_id": -1001111111111,
            "date": 1767225600,
            "content": {
                "@type": "messagePhoto",
                "photo": photo("POSTPHOTO", 71),
                "caption": {"@type": "formattedText", "text": "a caption", "entities": []},
            },
        }
        self.td.posts[url] = post
        quiet = text_message(11, url)
        quiet["content"]["link_preview_options"] = {"@type": "linkPreviewOptions", "is_disabled": True}
        self.capture(quiet)  # loaded even with the preview turned off
        self.assertEqual(self.captures(), [("message_link", url, "ok")])
        self.assertEqual(self.roles(), ["linked_message.photo"])
        from kept.store import captures

        raw = json.loads(captures.answers(self.db, self.db.execute("SELECT * FROM link_captures"))[0]["raw"])  # D252
        self.assertEqual(raw["tgsync_chat_title"], "Example channel")
        self.capture(text_message(12, url))  # asked once
        self.assertEqual([c for c in self.td.calls if c[0] == "getMessageLinkInfo"], [("getMessageLinkInfo", url)])

    def test_post_the_account_cannot_see_is_unavailable(self):
        url = "https://t.me/c/1111111111/5"
        self.capture(text_message(13, url))
        self.assertEqual(self.captures(), [("message_link", url, "unavailable")])

    def test_deleted_post_is_not_asked_about_again(self):
        tweet = "https://x.com/someone/status/1111?s=52&t=AbCd"
        self.capture(text_message(15, tweet))  # nothing anywhere: FixupX has nothing, so it is deleted
        self.assertIn(("mirror_preview", "https://fixupx.com/someone/status/1111", "unavailable"), self.captures())
        asked = [c[1] for c in self.td.calls if c[0] == "getLinkPreview"]
        self.assertEqual(
            asked,
            [
                "https://x.com/someone/status/1111",
                tweet,
                "https://fixupx.com/someone/status/1111",
                "https://fixupx.com/someone/status/1111/ru",
            ],
        )
        self.td.calls.clear()
        self.db.execute("UPDATE link_captures SET status = 'error' WHERE kind = 'link_preview'")
        self.capture(text_message(15, tweet))  # even the errors are not retried: it is gone
        self.assertEqual(self.td.calls, [])

    def test_links_are_asked_about_without_share_trackers(self):
        self.assertEqual(
            urls.clean_url("https://fixupx.com/someone/status/1111?s=52&t=AbCd"),
            "https://fixupx.com/someone/status/1111",
        )
        self.assertEqual(
            urls.clean_url("https://www.instagram.com/reel/AbC/?igsh=MXyz=="), "https://www.instagram.com/reel/AbC/"
        )
        for tag in ("bqrl=MTExMQ==", "fqnt=MTExMQ==", "anything=1&utm_source=ig"):  # its share tag changes its name
            self.assertEqual(
                urls.clean_url(f"https://www.instagram.com/p/AbC-1_d/?{tag}"), "https://www.instagram.com/p/AbC-1_d/"
            )
        self.assertEqual(urls.clean_url("https://youtu.be/abc?si=XYZ&t=42"), "https://youtu.be/abc?t=42")
        self.assertEqual(urls.clean_url("https://example.com/a?id=5&utm_source=tg#top"), "https://example.com/a?id=5")
        url = "https://example.com/page?utm_source=share"
        self.td.previews["https://example.com/page"] = {"@type": "linkPreview", "url": "https://example.com/page"}
        self.capture(text_message(14, url))  # the clean link, then the link as shared
        self.assertEqual(
            self.captures(), [("link_preview", "https://example.com/page", "ok"), ("link_preview", url, "unavailable")]
        )

    def test_errors_are_retried(self):
        url = "https://example.com/flaky"
        original = self.td.request
        self.td.request = lambda request, **kw: (_ for _ in ()).throw(TdError(500, "Internal"))
        self.capture(text_message(6, url))
        self.td.request = original
        self.td.previews[url] = {"@type": "linkPreview", "url": url}
        self.capture(text_message(7, url))
        self.assertEqual([c[2] for c in self.captures()], ["error", "ok"])

    def test_an_error_on_three_days_is_skipped_not_a_deleted_post(self):  # "after few retries mark as skipped"
        from kept.store import captures

        url = "https://x.com/someone/status/1111111111111111111"
        original = self.td.request
        self.td.request = lambda request, **kw: (_ for _ in ()).throw(TdError(500, "Internal"))
        for day, message in ((3, 6), (3, 7), (2, 8)):  # two syncs on one day count as one try
            self.capture(text_message(message, url))
            self.db.execute(  # what this run asked, made as long ago as its day
                "UPDATE link_captures SET captured_at = datetime(captured_at, ?) WHERE chat_id = ? AND message_id = ?",
                (f"-{day} days", 5, message),
            )  # fmt: skip
            self.db.commit()
        self.assertNotIn("unavailable", [c[2] for c in self.captures()])  # three tries on two days: asked again
        self.capture(text_message(10, url))  # today: the third day
        self.td.request = original
        last = self.db.execute("SELECT status, detail FROM link_captures WHERE url = ? AND kind = 'link_preview' "
                               "ORDER BY id DESC LIMIT 1", (url,)).fetchone()  # fmt: skip
        self.assertEqual(last[0], "unavailable")
        self.assertTrue(last[1].startswith("skipped after 3 tries: 500 Internal"), last[1])
        self.assertTrue(captures.settled(self.db, url, "link_preview"))
        asked = len(self.captures())
        self.capture(text_message(11, url))
        self.assertEqual(len(self.captures()), asked)  # settled: not asked again
        caps = self.db.execute("SELECT * FROM link_captures").fetchall()
        self.assertEqual(captures.dead_posts(caps), {})  # not a deleted post: it could not be asked
        self.assertFalse(links._gone(self.db, url, DEFAULT_MIRRORS))


if __name__ == "__main__":
    unittest.main()
