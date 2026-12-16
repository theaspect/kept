"""Rendering: UTF-16 entity offsets, nesting, escaping, safe links, previews, search queries."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.viewer import render  # noqa: E402
from kept.viewer.viewer import fts_query  # noqa: E402


def ft(text, *entities):
    return {"@type": "formattedText", "text": text,
            "entities": [{"@type": "textEntity", "offset": o, "length": n, "type": {"@type": t, **extra}}
                         for o, n, t, extra in entities]}


class ImageTest(unittest.TestCase):
    def test_image_enlarges_on_the_page(self):
        html = render._image("/media/abc", "photo")
        self.assertIn('<a class="zoom" href="/media/abc"', html)  # the script opens it in place; the link is the fallback


class BareUrlTest(unittest.TestCase):
    def test_unmarked_addresses_become_links(self):
        out = render.formatted({"text": "see https://example.com/a/1, and 🙂 http://example.org.", "entities": []})
        self.assertIn('<a href="https://example.com/a/1"', out)
        self.assertIn('<a href="http://example.org"', out)            # the full stop is not part of it
        self.assertIn("1</a>, and", out)

    def test_marked_links_are_left_alone(self):
        text = "go https://example.com now"
        marked = [{"offset": 3, "length": 19, "type": {"@type": "textEntityTypeTextUrl", "url": "https://example.net"}}]
        self.assertEqual(render.bare_url_entities(text, marked), [])

    def test_the_link_rules_see_them(self):
        from kept.sources.telegram import links
        message = {"content": {"@type": "messageText", "text": {"text": "https://x.com/someone/status/1", "entities": []}}}
        self.assertEqual(links.urls_of(message), ["https://x.com/someone/status/1"])


class HashtagLinkTest(unittest.TestCase):
    def test_hashtag_links_to_a_filter(self):
        text = {"text": "see #Tea", "entities": [{"offset": 4, "length": 4,
                                                  "type": {"@type": "textEntityTypeHashtag"}}]}
        self.assertIn('<a class="hashtag" href="/search?q=%23tea"', render.formatted(text))
        token = render.HASHTAG_LINK.set(lambda tag: f"/chat/7?tags=hashtag:{tag}")
        try:
            self.assertIn('href="/chat/7?tags=hashtag:tea"', render.formatted(text))
        finally:
            render.HASHTAG_LINK.reset(token)


class SelfDestructingTest(unittest.TestCase):
    def test_placeholder_says_what_it_was(self):
        html = render.content({"content": {"@type": "tgsyncSelfDestructing", "was": "messageVideo"}}, lambda f: None)
        self.assertIn("Self-destructing video", html)
        self.assertIn("not archived", html)


class FormattedTextTest(unittest.TestCase):
    def test_offsets_are_utf16(self):
        # The emoji is 2 UTF-16 units: the mention starts at 27 for TDLib, at 26 in Python characters.
        text = "see https://example.com 🙂 @example_user"
        out = render.formatted(ft(text, (4, 19, "textEntityTypeUrl", {}), (27, 13, "textEntityTypeMention", {})))
        self.assertIn('<a href="https://example.com"', out)
        self.assertIn('href="https://t.me/example_user"', out)
        self.assertIn(">@example_user</a>", out)
        self.assertIn("🙂", out)

    def test_nesting(self):
        out = render.formatted(ft("bold italic", (0, 11, "textEntityTypeBold", {}), (5, 6, "textEntityTypeItalic", {})))
        self.assertEqual(out, "<strong>bold <em>italic</em></strong>")

    def test_overlap_is_closed_and_reopened(self):
        out = render.formatted(ft("abcdef", (0, 4, "textEntityTypeBold", {}), (2, 4, "textEntityTypeItalic", {})))
        self.assertEqual(out, "<strong>ab<em>cd</em></strong><em>ef</em>")

    def test_text_is_escaped(self):
        out = render.formatted(ft("<script>x</script> & co", (0, 8, "textEntityTypeBold", {})))
        self.assertEqual(out, "<strong>&lt;script&gt;</strong>x&lt;/script&gt; &amp; co")

    def test_unsafe_link_is_not_a_link(self):
        out = render.formatted(ft("click", (0, 5, "textEntityTypeTextUrl", {"url": "javascript:alert(1)"})))
        self.assertEqual(out, "click")
        self.assertIsNone(render.safe_url("data:text/html,x"))
        self.assertEqual(render.safe_url("example.com/a"), "https://example.com/a")

    def test_text_url_and_pre_code(self):
        out = render.formatted(ft("site\ncode", (0, 4, "textEntityTypeTextUrl", {"url": "https://a.b/?q=1&r=2"}),
                                  (5, 4, "textEntityTypePreCode", {"language": "py"})))
        self.assertIn('href="https://a.b/?q=1&amp;r=2"', out)
        self.assertIn('<pre><code class="language-py">code</code></pre>', out)

    def test_entities_past_the_end_are_clamped(self):
        self.assertEqual(render.formatted(ft("hi", (0, 99, "textEntityTypeBold", {}))), "<strong>hi</strong>")


class ContentTest(unittest.TestCase):
    def test_link_preview_card_with_local_photo(self):
        photo = {"@type": "photo", "sizes": [
            {"@type": "photoSize", "width": 90, "height": 90, "photo": {"remote": {"unique_id": "small"}}},
            {"@type": "photoSize", "width": 800, "height": 600, "photo": {"remote": {"unique_id": "big"}}}]}
        message = {"content": {"@type": "messageText", "text": ft("look https://x.org"), "link_preview": {
            "url": "https://x.org", "site_name": "X <Org>", "title": "Title", "has_large_media": True,
            "show_large_media": True, "description": ft("desc"),
            "type": {"@type": "linkPreviewTypeArticle", "photo": photo}}}}
        out = render.content(message, lambda unique_id: {"big": "/media/abc"}.get(unique_id))
        self.assertIn("X &lt;Org&gt;", out)
        self.assertIn('src="/media/abc"', out)
        self.assertIn('class="lp-media large"', out)
        self.assertLess(out.index("look"), out.index("link-preview"))  # card under the text by default

    def test_a_link_to_a_file_shows_the_file_telegram_kept(self):
        document = {"@type": "document", "file_name": "made-up-paper.pdf", "mime_type": "application/pdf",
                    "document": {"@type": "file", "id": 1, "size": 448916, "remote": {"unique_id": "pdf"}}}
        preview = {"url": "https://example.com/made-up-paper.pdf", "title": "made-up-paper.pdf",
                   "type": {"@type": "linkPreviewTypeDocument", "document": document}}
        out = render.link_preview(preview, lambda unique_id: "/media/pdf" if unique_id == "pdf" else None)
        self.assertIn('class="document" href="/media/pdf" target="_blank"', out)
        self.assertIn("📄 made-up-paper.pdf · ", out)
        self.assertIn("not downloaded", render.link_preview(preview, lambda unique_id: None))

    def test_a_picture_sent_as_a_file_is_shown_as_a_picture(self):  # InstaFix sends a post's picture as a JPEG file
        document = {"@type": "document", "file_name": "post.jpg", "mime_type": "image/jpeg",
                    "document": {"@type": "file", "id": 1, "size": 2089380, "remote": {"unique_id": "jpg"}}}
        preview = {"url": "https://uuinstagram.com/p/AbC/", "title": "someone", "site_name": "InstaFix",
                   "type": {"@type": "linkPreviewTypeDocument", "document": document}}
        out = render.link_preview(preview, lambda unique_id: "/media/jpg" if unique_id == "jpg" else None)
        self.assertIn('<img class="media" src="/media/jpg"', out)
        self.assertNotIn("📄", out)
        same = render.link_preview(preview, lambda unique_id: "/media/jpg", shown=frozenset({"/media/jpg"}))
        self.assertIn("the same picture as the message's own", same)

    def test_a_channels_preview_is_one_line_that_opens(self):
        photo = {"@type": "chatPhoto", "sizes": [
            {"@type": "photoSize", "width": 640, "height": 640, "photo": {"remote": {"unique_id": "face"}}}]}
        preview = {"url": "https://t.me/example_channel", "site_name": "Telegram", "title": "Example channel",
                   "description": ft("a made-up channel"), "type": {"@type": "linkPreviewTypeChat", "photo": photo}}
        out = render.link_preview(preview, lambda unique_id: "/media/face")
        self.assertTrue(out.startswith('<details class="link-preview lp-compact"'))  # folded: no open attribute
        self.assertIn('<img class="lp-face" src="/media/face"', out)
        self.assertIn('<span class="lp-name">Example channel</span>', out)
        self.assertIn("a made-up channel", out)                       # the full card inside, when opened

    def test_portrait_video_keeps_its_shape(self):
        message = {"content": {"@type": "messageVideo", "video": {
            "width": 480, "height": 852, "video": {"remote": {"unique_id": "v"}}}}}
        out = render.content(message, lambda _: "/media/v")
        self.assertIn("aspect-ratio:480/852", out)
        self.assertIn("width:min(100%,293px)", out)  # 520 px tall at most, narrow rather than letterboxed

    def test_missing_media_says_so(self):
        message = {"content": {"@type": "messageVideo", "video": {"video": {"remote": {"unique_id": "v"}}}}}
        self.assertIn("not downloaded", render.content(message, lambda _: None))


class StatsTest(unittest.TestCase):
    def test_compact_numbers(self):
        self.assertEqual([render.compact(n) for n in (0, 999, 1000, 1234, 15600, 123456, 1_250_000)],
                         ["0", "999", "1K", "1.2K", "15.6K", "123K", "1.2M"])

    def test_stats_parts(self):
        state = {"interaction_info": {"view_count": 1234, "forward_count": 3, "reply_info": {"reply_count": 2},
                                      "reactions": {"reactions": [
                                          {"type": {"@type": "reactionTypeEmoji", "emoji": "👍"}, "total_count": 5},
                                          {"type": {"@type": "reactionTypePaid"}, "total_count": 1}]}}}
        self.assertEqual(render.stats_parts(state), ["👁 1.2K", "↪ 3", "💬 2", "👍 5", "⭐ 1"])
        self.assertEqual(render.stats_parts({"interaction_info": None}), [])
        self.assertEqual(render.stats_parts({}), [])


class SearchQueryTest(unittest.TestCase):
    def test_words_are_quoted_and_last_is_a_prefix(self):
        self.assertEqual(fts_query('cat "dog'), '"cat" "dog"*')
        self.assertEqual(fts_query('a"b'), '"a""b"*')
        self.assertEqual(fts_query("   "), "")


if __name__ == "__main__":
    unittest.main()
