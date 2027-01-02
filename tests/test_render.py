"""The card's data (D100: previews, files, transcripts), bare addresses, safe links, numbers, search queries. How the browser draws
formatted text (UTF-16 offsets, nesting, escaping): test_browser."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import render
from kept.sources.telegram import links
from kept.store import items
from kept.viewer.viewer import fts_query


def ft(text, *entities):
    return {
        "@type": "formattedText",
        "text": text,
        "entities": [
            {"@type": "textEntity", "offset": o, "length": n, "type": {"@type": t, **extra}}
            for o, n, t, extra in entities
        ],
    }


class ImageTest(unittest.TestCase):
    def test_image_enlarges_on_the_page(self):
        from kept.sources.telegram import instant_view

        html = instant_view._image("/media/abc", "photo")
        self.assertIn(
            '<a class="zoom" href="/media/abc"', html
        )  # the script opens it in place; the link is the fallback


class AboutAuthorTest(unittest.TestCase):
    def test_a_thread_readers_author_card_is_folded(self):
        """The user: "annoying, irrelevant mostly and eats up space": from the "About author" header to the end, one
        folded line; its divider dropped; the thread itself as it was."""
        from kept.sources.telegram import instant_view

        def plain(text: str) -> dict:
            return {"@type": "richTextPlain", "text": text}

        blocks = [
            {"@type": "pageBlockParagraph", "text": plain("The last post of a made-up thread")},
            {"@type": "pageBlockDivider"},
            {"@type": "pageBlockHeader", "header": plain("About author")},
            {"@type": "pageBlockHeader", "header": plain("Someone Made Up")},
            {"@type": "pageBlockParagraph", "text": plain("A made-up bio of someone")},
        ]
        html = instant_view.page_blocks(blocks, lambda _: None)
        self.assertEqual(
            html,
            '<p>The last post of a made-up thread</p><details class="iv-about"><summary>About author</summary>'
            "<h2>Someone Made Up</h2><p>A made-up bio of someone</p></details>",
        )


class BareUrlTest(unittest.TestCase):
    def test_unmarked_addresses_are_found(self):
        text = "see https://example.com/a/1, and 🙂 http://example.org."
        found = links.bare_url_entities(text, [])
        utf16 = text.encode("utf-16-le")
        self.assertEqual(
            [utf16[2 * e["offset"] : 2 * (e["offset"] + e["length"])].decode("utf-16-le") for e in found],
            ["https://example.com/a/1", "http://example.org"],
        )  # the full stop is not part of it

    def test_marked_links_are_left_alone(self):
        text = "go https://example.com now"
        marked = [{"offset": 3, "length": 19, "type": {"@type": "textEntityTypeTextUrl", "url": "https://example.net"}}]
        self.assertEqual(links.bare_url_entities(text, marked), [])

    def test_the_link_rules_see_them(self):
        from kept.sources.telegram import links

        message = {
            "content": {"@type": "messageText", "text": {"text": "https://x.com/someone/status/1", "entities": []}}
        }
        self.assertEqual(links.urls_of(message), ["https://x.com/someone/status/1"])

    def test_unsafe_addresses_are_refused(self):
        self.assertIsNone(render.safe_url("javascript:alert(1)"))
        self.assertIsNone(render.safe_url("data:text/html,x"))
        self.assertEqual(render.safe_url("example.com/a"), "https://example.com/a")


class CardDataTest(unittest.TestCase):  # what Telegram gives the card (D100); test_browser checks what it draws
    def test_a_link_preview_with_its_photo(self):
        photo = {
            "@type": "photo",
            "sizes": [
                {"@type": "photoSize", "width": 90, "height": 90, "photo": {"remote": {"unique_id": "small"}}},
                {"@type": "photoSize", "width": 800, "height": 600, "photo": {"remote": {"unique_id": "big"}}},
            ],
        }
        message = {
            "content": {
                "@type": "messageText",
                "text": ft("look https://x.org"),
                "link_preview": {
                    "url": "https://x.org",
                    "site_name": "X <Org>",
                    "title": "Title",
                    "has_large_media": True,
                    "show_large_media": True,
                    "description": ft("desc"),
                    "type": {"@type": "linkPreviewTypeArticle", "photo": photo},
                },
            }
        }
        found = items.body(message, lambda unique_id: {"big": "/media/abc"}.get(unique_id))
        self.assertEqual(found["preview"]["site"], "X <Org>")  # escaped where it is drawn
        self.assertEqual(found["preview"]["file"], {"type": "photo", "url": "/media/abc", "width": 800, "height": 600})
        self.assertNotIn("large", found["preview"])  # a page's banner: small beside the text (D265), asked large or not
        self.assertNotIn("above", found)  # the card under the text by default
        post = items.preview(message["content"]["link_preview"], lambda unique_id: "/media/abc", post=True)
        self.assertTrue(post["large"])  # a post's own picture, through a mirror: as large as Telegram asks

    def test_an_embedded_players_picture_is_the_previews(self):  # 2027-01-02: 3,197 YouTube previews had none
        from kept.sources.telegram import files

        thumbnail = {"@type": "photo", "sizes": [
            {"width": 1280, "height": 720, "photo": {"@type": "file", "id": 5, "size": 9, "remote": {"unique_id": "yt"}}}
        ]}  # fmt: skip
        preview = {
            "url": "https://music.example.com/watch?v=made-up",
            "site_name": "Example Music",
            "title": "A made-up song",
            "show_large_media": True,
            "type": {"@type": "linkPreviewTypeEmbeddedVideoPlayer", "url": "https://music.example.com/embed/made-up",
                     "thumbnail": thumbnail, "duration": 200, "width": 1280, "height": 720},
        }  # fmt: skip
        found = items.preview(preview, lambda unique_id: "/media/yt" if unique_id == "yt" else None)
        self.assertEqual(found["file"]["url"], "/media/yt")
        self.assertNotIn("large", found)  # a page's picture: small beside the text (D265)
        message = {"content": {"@type": "messageText", "text": ft("listen"), "link_preview": preview}}
        self.assertEqual([r.unique_id for r in files.files_of(message)], ["yt"])  # downloaded as the preview's
        video_thumb = {"@type": "video", "thumbnail": {"@type": "thumbnail", "file": {"@type": "file", "id": 6,
                       "remote": {"unique_id": "small"}}}, "video": {"@type": "file", "id": 7, "remote": {"unique_id": "v"}}}  # fmt: skip
        self.assertEqual([r.unique_id for r in files.files_in(video_thumb)], ["v"])  # a video's own thumbnail: skipped

    def test_a_picture_telegram_shows_small_stays_small(self):
        """A site's icon or an author's face: Telegram lets no one enlarge it (has_large_media false) and shows it
        small beside the text; drawn across the card, a 90-pixel face filled the screen."""
        photo = {"@type": "photo", "sizes": [{"width": 90, "height": 90, "photo": {"remote": {"unique_id": "face"}}}]}
        preview = {
            "url": "https://example.com/post",
            "title": "A made-up post",
            "has_large_media": False,
            "show_large_media": False,
            "type": {"@type": "linkPreviewTypeArticle", "photo": photo},
        }
        found = items.preview(preview, lambda unique_id: "/media/face")
        self.assertNotIn("large", found)
        self.assertEqual(found["file"]["url"], "/media/face")

    def test_a_link_to_a_file_shows_the_file_telegram_kept(self):
        document = {
            "@type": "document",
            "file_name": "made-up-paper.pdf",
            "mime_type": "application/pdf",
            "document": {"@type": "file", "id": 1, "size": 448916, "remote": {"unique_id": "pdf"}},
        }
        preview = {
            "url": "https://example.com/made-up-paper.pdf",
            "title": "made-up-paper.pdf",
            "type": {"@type": "linkPreviewTypeDocument", "document": document},
        }
        found = items.preview(preview, lambda unique_id: "/media/pdf" if unique_id == "pdf" else None)
        self.assertEqual(
            found["file"], {"type": "document", "url": "/media/pdf", "name": "made-up-paper.pdf", "size": 448916}
        )
        self.assertNotIn("url", items.preview(preview, lambda unique_id: None)["file"])  # not downloaded

    def test_a_picture_sent_as_a_file_is_a_picture(self):  # InstaFix sends a post's picture as a JPEG file
        document = {
            "@type": "document",
            "file_name": "post.jpg",
            "mime_type": "image/jpeg",
            "document": {"@type": "file", "id": 1, "size": 2089380, "remote": {"unique_id": "jpg"}},
        }
        preview = {
            "url": "https://uuinstagram.com/p/AbC/",
            "title": "someone",
            "site_name": "InstaFix",
            "type": {"@type": "linkPreviewTypeDocument", "document": document},
        }
        found = items.preview(preview, lambda unique_id: "/media/jpg" if unique_id == "jpg" else None)
        self.assertEqual(found["file"], {"type": "picture", "url": "/media/jpg"})
        same = items.preview(preview, lambda unique_id: "/media/jpg", shown={"/media/jpg"})
        self.assertTrue(same["file"]["same"])  # the message's own picture again: said once

    def test_a_channels_preview_is_compact(self):
        photo = {
            "@type": "chatPhoto",
            "sizes": [{"@type": "photoSize", "width": 640, "height": 640, "photo": {"remote": {"unique_id": "face"}}}],
        }
        preview = {
            "url": "https://t.me/example_channel",
            "site_name": "Telegram",
            "title": "Example channel",
            "description": ft("a made-up channel"),
            "type": {"@type": "linkPreviewTypeChat", "photo": photo},
        }
        found = items.preview(preview, lambda unique_id: "/media/face")
        self.assertEqual(found["compact"], "channel or group")
        self.assertEqual(found["description"]["text"], "a made-up channel")

    def test_a_portrait_video_keeps_its_shape_and_a_missing_one_says_so(self):
        message = {
            "content": {
                "@type": "messageVideo",
                "video": {"width": 480, "height": 852, "video": {"remote": {"unique_id": "v"}}},
            }
        }
        self.assertEqual(
            items.body(message, lambda _: "/media/v")["file"],
            {"type": "video", "url": "/media/v", "width": 480, "height": 852},
        )
        self.assertNotIn("url", items.body(message, lambda _: None)["file"])

    def test_telegrams_transcript_of_a_voice_message(self):
        note = {
            "@type": "voiceNote",
            "speech_recognition_result": {"@type": "speechRecognitionResultText", "text": "made-up words"},
        }
        found = items.body({"content": {"@type": "messageVoiceNote", "voice_note": note}}, lambda u: None)
        self.assertEqual(found["transcript"], {"text": "made-up words"})

    def test_a_self_destructing_message_says_what_it_was(self):
        found = items.body({"content": {"@type": "tgsyncSelfDestructing", "was": "messageVideo"}}, lambda u: None)
        self.assertEqual(found, {"kind": "SelfDestructing", "was": "video"})


class StatsTest(unittest.TestCase):
    def test_compact_numbers(self):
        self.assertEqual(
            [render.compact(n) for n in (0, 999, 1000, 1234, 15600, 123456, 1_250_000)],
            ["0", "999", "1K", "1.2K", "15.6K", "123K", "1.2M"],
        )

    def test_stats_parts(self):
        state = {
            "interaction_info": {
                "view_count": 1234,
                "forward_count": 3,
                "reply_info": {"reply_count": 2},
                "reactions": {
                    "reactions": [
                        {"type": {"@type": "reactionTypeEmoji", "emoji": "👍"}, "total_count": 5},
                        {"type": {"@type": "reactionTypePaid"}, "total_count": 1},
                    ]
                },
            }
        }
        self.assertEqual(render.stats_parts(items.numbers(state)), ["👁 1.2K", "↪ 3", "💬 2", "👍 5", "⭐ 1"])
        self.assertEqual(render.stats_parts(items.numbers({"interaction_info": None})), [])
        self.assertEqual(render.stats_parts(items.numbers({})), [])


class SearchQueryTest(unittest.TestCase):
    def test_words_are_quoted_and_last_is_a_prefix(self):
        self.assertEqual(fts_query('cat "dog'), '"cat" "dog"*')
        self.assertEqual(fts_query('a"b'), '"a""b"*')
        self.assertEqual(fts_query("   "), "")


class LocalTimeTest(unittest.TestCase):  # "always show date local everywhere"
    def test_a_stored_utc_time_shows_as_this_pcs_clock(self):
        from datetime import UTC, datetime

        stamp = "2026-12-24T04:35:00+00:00"
        local = datetime(2026, 12, 24, 4, 35, tzinfo=UTC).astimezone()
        self.assertEqual(render.local(stamp), local.strftime("%Y-%m-%d %H:%M"))
        self.assertEqual(render.local(stamp, day=True), local.strftime("%Y-%m-%d"))
        self.assertEqual(render.local("2026-12-24T04:35:00"), render.local(stamp))  # no zone written: UTC
        self.assertEqual((render.local(""), render.local(None), render.local("soon")), ("", "", "soon"))


if __name__ == "__main__":
    unittest.main()
