"""The viewer over a temporary archive: every page answers, search finds, media streams with ranges."""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # cards.py
from unittest import mock as _mock

from cards import cards, flat, unfold
from kept.core import (
    config,
    progress,
)
from kept.sources.telegram import (
    captured,
    raw_messages,
)
from kept.steps import vectors as _vectors
from kept.store import archive, captures, items, media, versions
from kept.viewer import viewer

_mock.patch.object(_vectors, "engine_from", return_value=None).start()  # tests never run the real model
from kept.core.settings import MediaSettings


def message(message_id, text, date, edit_date=0, unique_id=None):
    content = {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}
    if unique_id:
        content = {
            "@type": "messageVideo",
            "caption": {"@type": "formattedText", "text": text, "entities": []},
            "video": {"video": {"@type": "file", "id": 1, "size": 10, "remote": {"unique_id": unique_id}}},
        }
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": date,
        "edit_date": edit_date,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 7},
        "content": content,
    }


class ViewerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved_output = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(cls.tmp.name)
        db = archive.connect()
        raw_messages.record(db, message(1, "first cats", 1767225600), "history")
        raw_messages.record(db, message(2, "draft about dogs", 1767229200), "history")
        raw_messages.record(db, message(2, "final about dogs", 1767229200, edit_date=1767232800), "update")
        raw_messages.record(db, message(3, "a clip", 1767240000, unique_id="VID"), "history")
        clip = Path(cls.tmp.name) / "clip.mp4"
        clip.write_bytes(bytes(range(256)) * 4)
        stored = media.store(db, clip, MediaSettings())
        cls.sha = stored.sha256
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, error, updated_at) VALUES (7, 3, 'VID', 'video.video', 1024, 'video/mp4', "
            "1, 'stored', ?, NULL, 'now')",
            (stored.sha256,),
        )
        db.execute("INSERT INTO chats VALUES (7, 'saved', 'Saved Messages', '[]', '{}', 'now')")
        forwarded = message(4, "quoted", 1767250000)
        forwarded["forward_info"] = {
            "date": 1767200000,
            "origin": {"@type": "messageOriginUser", "sender_user_id": 777},
        }
        raw_messages.record(db, forwarded, "history")
        db.execute("INSERT INTO users VALUES (777, 'Ann', 'Lee', 'ann', '{}', 'now')")
        tweet = message(5, "https://x.com/a/status/1", 1767260000)
        tweet["content"]["link_preview"] = {
            "url": "https://x.com/a/status/1",
            "title": "X post",
            "type": {"@type": "linkPreviewTypePhoto"},
        }
        raw_messages.record(db, tweet, "history")
        raw_messages.record(db, message(6, "https://gone.example/page", 1767270000), "history")
        mirror = {
            "url": "https://fixupx.com/a/status/1",
            "title": "Mirror title",
            "instant_view_version": 1,
            "type": {"@type": "linkPreviewTypeArticle"},
        }
        iv = {"blocks": [{"@type": "pageBlockParagraph", "text": {"@type": "richTextPlain", "text": "IV body <x>"}}]}
        for message_id, url, kind, status, raw in [
            (5, mirror["url"], "mirror_preview", "ok", json.dumps(mirror)),
            (5, mirror["url"], "instant_view", "ok", json.dumps(iv)),
            (6, "https://gone.example/page", "link_preview", "unavailable", None),
        ]:
            db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, "
                "raw) VALUES (7, ?, ?, ?, ?, '2026-12-14T00:00:00+00:00', ?, ?)",
                (message_id, url, kind, url, status, raw),
            )
        cls.iv_id = db.execute("SELECT id FROM link_captures WHERE kind = 'instant_view'").fetchone()[0]
        repost = message(8, "repost", 1767280000)
        repost["forward_info"] = {
            "date": 1767200000,
            "origin": {"@type": "messageOriginChannel", "chat_id": -1009, "message_id": 5 << 20},
        }
        raw_messages.record(db, repost, "history")
        lost = message(9, "lost repost", 1767290000)
        lost["forward_info"] = {
            "date": 1767200000,
            "origin": {"@type": "messageOriginChannel", "chat_id": -1009, "message_id": 6 << 20},
        }
        raw_messages.record(db, lost, "history")
        db.executemany(
            "INSERT INTO forward_origins (chat_id, message_id, origin_chat_id, origin_message_id, status, "
            "link, checked_at) VALUES (7, ?, -1009, ?, ?, ?, '2026-12-14T00:00:00+00:00')",
            [(8, 5 << 20, "exists", "https://t.me/c/9/5"), (9, 6 << 20, "deleted", "")],
        )
        popular = message(10, "popular post", 1767295000)
        popular["interaction_info"] = {"view_count": 900, "forward_count": 0, "reactions": {"reactions": []}}
        raw_messages.record(db, popular, "history")
        popular["interaction_info"] = {
            "view_count": 15600,
            "forward_count": 4,
            "reactions": {"reactions": [{"type": {"@type": "reactionTypeEmoji", "emoji": "👍"}, "total_count": 7}]},
        }
        raw_messages.record(db, popular, "update")  # a second snapshot: the numbers grew
        db.execute(
            "UPDATE forward_origins SET state = ? WHERE status = 'exists'",
            (json.dumps({"interaction_info": {"view_count": 12345}}),),
        )
        versions.record_deletion(db, 7, [1])
        details = {"by": "copies", "set": "posts", "copy_in": [7, 2]}
        versions.record_deletion(db, 7, [6], by_cleanup=True, details=details)  # removed as a copy (D258)
        db.commit()
        db.close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        config.OUTPUT_DIR = cls.saved_output
        cls.tmp.cleanup()

    @staticmethod
    def linked(path: str) -> str:
        """A path naming a chat or message by Telegram's ids, as the viewer links it (D111): /chat/<container id>,
        /api/list/chat/<container id>, /message/<item id>. The tests name chats as the fixtures made them."""
        from kept.store import ids

        db = archive.connect()
        try:
            if m := re.match(r"^(/api/list)?/chat/(-?\d+)(?=$|[?#])", path):
                box = ids.container_of(db, int(m.group(2)))
                return f"{m.group(1) or ''}/chat/{box}{path[m.end() :]}" if box else path
            if m := re.fullmatch(r"/message/(-?\d+)/(\d+)", path):
                box = ids.container_of(db, int(m.group(1)))
                item = ids.known(db, box, [int(m.group(2))]).get(int(m.group(2))) if box else None
                return f"/message/{item}" if item else path
            return path
        finally:
            db.close()

    def box(self, chat_id: int) -> int:
        """The chat's container id (D111): its links name it."""
        from kept.store import ids

        db = archive.connect()
        try:
            return ids.container_of(db, chat_id)
        finally:
            db.close()

    def get(self, path, headers=None):
        request = urllib.request.Request(self.base + self.linked(path), headers=headers or {})
        with urllib.request.urlopen(request) as response:
            return response.status, dict(response.headers), response.read()

    def home(self) -> dict:
        """What the home page's list draws (/api/home, D095)."""
        return json.loads(self.get("/api/home")[2])

    def chat_on_home(self, chat_id: int = 7) -> dict:
        return next(c for c in self.home()["chats"] if c["chat_id"] == chat_id)

    def test_home_lists_the_chat_with_an_avatar(self):
        body = self.get("/")[2].decode()
        self.assertIn("<kept-home></kept-home>", body)  # a component drawing /api/home
        self.assertIn("/static/components/home.js", body)
        chat = self.chat_on_home()
        self.assertEqual((chat["title"], chat["messages"], chat["videos"], chat["images"]), ("Saved Messages", 9, 1, 0))
        self.assertIn('class="avatar"', chat["avatar"])
        self.assertIn("🔖", chat["avatar"])  # Saved Messages without a photo
        self.assertRegex(chat["size"], r"^[0-9.]+.[KMGT]?B$")
        self.assertEqual(chat["from"], "2026-01-01")

    def test_chat_shows_newest_versions_deleted_mark_and_video(self):
        body = self.seen("/chat/7")
        self.assertIn("final about dogs", body)
        shown = self.cards_in("/chat/7")[2]["versions"]  # tabs, the newest selected (last)
        self.assertTrue(shown[-1]["body"]["text"]["text"].startswith("final about dogs"))
        self.assertTrue(shown[0]["body"]["text"]["text"].startswith("draft about dogs"))  # in the v1 tab
        self.assertIn({"t": "versions", "n": 2}, self.heads_in("/chat/7"))
        self.assertEqual(
            self.cards_in("/chat/7")[1]["deletion"][0], "deleted"
        )  # "Deleted in Telegram, not by this archive"
        files = [c["body"]["file"] for c in self.cards_in("/chat/7").values() if (c["body"] or {}).get("file")]
        self.assertIn(("video", f"/media/{self.sha}"), [(f["type"], f.get("url")) for f in files])

    def test_version_kind_names_a_rebuilt_link_preview(self):
        from kept.store import items

        def m(edit_date: int, unique_id: str, text: str = "https://example.com/v/1111") -> dict:
            video = {"@type": "file", "id": 1, "size": 3, "remote": {"unique_id": unique_id}}
            return {
                "id": 1,
                "chat_id": 1,
                "edit_date": edit_date,
                "content": {
                    "@type": "messageText",
                    "text": {"@type": "formattedText", "text": text, "entities": []},
                    "link_preview": {
                        "url": "https://example.com/v/1111",
                        "type": {"@type": "linkPreviewTypeVideo", "video": {"video": video}},
                    },
                },
            }

        self.assertEqual(items.change(m(0, "A"), None), "first seen")
        self.assertEqual(items.change(m(0, "B"), m(0, "A")), "link preview rebuilt by Telegram")
        self.assertEqual(items.change(m(5, "A", "new text"), m(0, "A")), "edited by the sender")
        self.assertEqual(items.change(m(0, "A", "more"), m(0, "A")), "filled in by Telegram")

    def listed(self, path: str) -> dict:
        """A page of a list (D099): /api/list/chat/<id> or /api/list/all."""
        return json.loads(self.get(path)[2])

    def cards_in(self, path: str) -> dict[int, dict]:
        """The view models of the cards a chat page or the Timeline shows first (D100), by message id."""
        url = urllib.parse.urlsplit(path)
        api = "/api/list/all" if url.path == "/all" else url.path.replace("/chat/", "/api/list/chat/", 1)
        page = json.loads(self.get(api + ("?" + url.query if url.query else ""))[2])
        return cards(flat(page["items"]))

    def heads_in(self, path: str) -> list[dict]:
        """Every mark in the headers of those cards."""
        return [h for c in self.cards_in(path).values() for h in c["head"]]

    def all_chats(self) -> dict:
        """What the All chats page draws (all-chats.js): /api/chats/all."""
        return json.loads(self.get("/api/chats/all")[2])

    def known_chat(self, chat_id: int) -> dict:
        return next(c for c in self.all_chats()["chats"] if c["chat_id"] == chat_id)

    @staticmethod
    def view_of(page: str, tag: str) -> dict:
        """What a page's component <tag> draws: its data-view, read back."""
        import html as _html
        import re as _re

        return json.loads(_html.unescape(_re.search(rf'<{tag}[^>]* data-view="([^"]*)"', page).group(1)))

    def head(self, page: str) -> dict:
        return self.view_of(page, "kept-chat-head")

    def tags_view(self, page: str) -> dict:
        return self.view_of(page, "kept-tags")

    @staticmethod
    def rail(page: str) -> dict:
        """What a page's <kept-rail> draws (rail.js): its ticks and the newest messages' address."""
        import html as _html
        import re as _re

        return json.loads(_html.unescape(_re.search(r'<kept-rail[^>]* data-view="([^"]*)"', page).group(1)))

    @staticmethod
    def menu(page: str) -> dict:
        """What a page's <kept-menu> draws (menu.js): its links, the background levels and the one in force."""
        import html as _html
        import re as _re

        return json.loads(_html.unescape(_re.search(r'<kept-menu data-view="([^"]*)"', page).group(1)))

    @staticmethod
    def bar(page: str, chat: int | None = None) -> dict:
        """What a page's <kept-status-bar> starts from (its first reading; status-bar.js draws it)."""
        import html as _html
        import re as _re

        found = _re.search(
            r"<kept-status-bar [^>]*" + (f'chat="{chat}" ' if chat is not None else "") + r'[^>]*data-view="([^"]*)"',
            page,
        )
        return json.loads(_html.unescape(found.group(1)))

    def seen(self, path: str) -> str:
        """A chat page or the Timeline as the browser shows it (D099): the page, with its list's first page in place."""
        body = self.get(path)[2].decode()
        url = urllib.parse.urlsplit(path)
        api = "/api/list/all" if url.path == "/all" else url.path.replace("/chat/", "/api/list/chat/", 1)
        page = json.loads(self.get(api + ("?" + url.query if url.query else ""))[2])
        return unfold(body + flat(page["items"]))

    def search(self, query: str, more: str = "") -> dict:
        """What the Search page draws (/api/search, D095)."""
        return json.loads(self.get("/api/search?q=" + urllib.parse.quote(query) + more)[2])

    @staticmethod
    def shown(found: dict) -> str:
        """The results as the page shows them: snippets with their marks, the cards, the problems."""
        marked = "".join("".join(f"<mark>{t}</mark>" if m else t for t, m in r["snippet"]) for r in found["items"])
        return marked + unfold(flat(found["items"])) + " ".join(found["problems"])

    def test_search_merges_meaning_with_words(self):
        from kept.steps import vectors

        meant = [(7, 2, "", "final about dogs"), (7, 1, "", "first cats")]  # (chat, message, kind, passage)
        with _mock.patch.object(vectors, "_searched", return_value=meant):
            found = self.search("cats")
        how = {r["message_id"]: r["how"] for r in found["items"]}
        self.assertIn("both", how.values())  # "first cats": words and meaning
        self.assertIn("meaning", how.values())  # dogs, by meaning
        dogs = next(r for r in found["items"] if r["how"] == "meaning")  # D184: why it came, its passage
        self.assertEqual("".join(text for text, _ in dogs["snippet"]), "final about dogs")
        plain = self.search("cats")  # no model here: words alone, and why
        self.assertTrue(plain["meaning_note"])
        self.assertEqual({r["how"] for r in plain["items"]}, {""})

    def test_the_search_page_is_a_component_with_the_query_in_the_box(self):
        body = self.get("/search?q=cats")[2].decode()
        self.assertIn("<kept-search></kept-search>", body)
        self.assertIn("/static/components/search.js", body)
        self.assertIn('value="cats"', body)

    def test_history_shows_every_version(self):
        body = self.get("/message/7/2")[2].decode()
        self.assertIn("draft about dogs", body)
        self.assertIn("final about dogs", body)
        self.assertIn("edited by the sender", body)

    def test_search_finds_newest_text_by_prefix(self):
        found = self.search("fin")
        self.assertEqual(found["count"], 1)
        self.assertIn("<mark>final</mark>", self.shown(found))
        card = flat(found["items"][:1])  # each hit is its message's card, as in the chat
        self.assertIn('class="msg', card)
        self.assertEqual(cards(card)[2]["head"][0]["t"], "in_chat")  # naming its chat
        self.assertIn("final about dogs", card)
        self.assertEqual(self.search("draft")["count"], 0)

    def test_search_sorts_by_best_match_or_by_date(self):  # the user, 2026-12-17
        def order(sort):
            return [i["message_id"] for i in self.search("repost", f"&sort={sort}")["items"]]

        self.assertEqual(order("relevance"), [8, 9])  # "repost" alone matches best
        self.assertEqual(order("newest"), [9, 8])
        self.assertEqual(order("oldest"), [8, 9])
        self.assertEqual(self.search("repost", "&sort=sideways")["sort"], "relevance")  # unknown: the default

        def no_words(sort):
            return [i["message_id"] for i in self.search("is:direct", f"&sort={sort}")["items"]]

        self.assertEqual(no_words("oldest"), sorted(no_words("oldest")))
        self.assertEqual(no_words("newest"), list(reversed(no_words("oldest"))))

    def test_smart_search_filters_across_chats(self):
        def count(q):
            return self.search(q)["count"]

        def results(q):
            return self.shown(self.search(q))

        self.assertEqual(count("has:video"), 1)
        self.assertIn("a clip", results("has:video"))
        self.assertIn("final about dogs", results("is:edited"))
        self.assertIn("quoted", results("from:Ann"))  # a person, by name
        both = results("from:-1009")
        self.assertIn("lost repost", both)
        self.assertIn("repost", both)
        self.assertIn("<mark>lost</mark> repost", results("from:-1009 -is:deleted lost"))
        self.assertEqual(count("from:-1009 -repost"), 0)  # excluded word
        self.assertEqual(count("cats"), 1)
        self.assertEqual(count("cats -is:deleted"), 0)  # message 1 is deleted in Telegram
        self.assertIn("<mark>final</mark>", results('in:"Saved Messages" fin'))
        self.assertEqual(count("site:x.com"), 1)  # any site, by part of its address
        self.assertEqual(count("site:threadreader"), 0)
        wrong = self.search("site:no/such")  # the mistake, not the empty help
        self.assertTrue(wrong["empty"])
        self.assertIn("unknown filter site:no/such", " ".join(wrong["problems"]))
        self.assertEqual(count("fin after:2030-01-01"), 0)
        self.assertIn("is not a date", results("fin before:soon"))
        self.assertEqual(count("https://x.com/a"), 1)  # a URL is a phrase, not a filter
        self.assertTrue(self.search("")["empty"])  # the page shows the filters' help

    def test_search_results_load_page_by_page_with_their_words_to_highlight(self):  # D099
        with _mock.patch.object(viewer, "SEARCH_PAGE", 1):
            first = self.search("from:-1009")
            self.assertEqual(first["count"], 2)  # the repost, and the one deleted since
            self.assertEqual(first["newer"], "/api/search?q=from%3A-1009&page=1")  # the list loads it while scrolling
            second = json.loads(self.get(first["newer"])[2])
        self.assertEqual((first["page"], second["page"], second["newer"]), (0, 1, ""))
        self.assertEqual((len(first["items"]), len(second["items"])), (1, 1))
        self.assertNotEqual(first["items"][0]["message_id"], second["items"][0]["message_id"])
        self.assertEqual(
            (first["highlight"], first["mode"], first["older"]), ({"starts": [], "words": []}, "top", "")
        )  # filters: nothing to mark
        self.assertEqual(self.search("about dogs")["highlight"], {"starts": ["dogs"], "words": []})  # not "about"
        page = self.get("/search?q=dogs")[2].decode()
        self.assertIn('<kept-message-list kind="search" src="/api/search?q=dogs">', page)

    def test_list_pages_carry_only_the_messages(self):  # for scrolling and dragging the rail: fast to render
        page = self.listed("/api/list/chat/7?after=0&limit=2")
        body = flat(page["items"])
        self.assertTrue(page["newer"])
        self.assertNotIn('id="rail"', body)
        self.assertNotIn('id="tags"', body)
        self.assertNotIn('class="muted status-bar', body)
        self.assertEqual(len(re.findall(r'class="msg[^"]*" id="m', body)), 2)

    def test_chat_page_can_return_an_id_range(self):  # for refreshing the loaded stretch after a block change
        body = self.seen("/chat/7?first=3&last=5")
        self.assertIn('id="m3"', body)
        self.assertIn('id="m5"', body)
        self.assertNotIn('id="m6"', body)
        self.assertNotIn('id="m2"', body)

    def test_gaps_and_coverage_are_shown(self):
        self.assertIn("History coverage unknown", self.seen("/chat/7"))
        db = archive.connect()
        db.executemany(
            "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, finished, "
            "started_at, updated_at) VALUES (7, ?, ?, ?, 1, 1, 'now', '2026-12-14T00:00:00+00:00')",
            [(1, 5, 1), (6, 10, 0)],
        )
        db.commit()
        try:
            body = self.seen("/chat/7")
            self.assertIn("⚠ 1 gap (marked in the timeline)", body)
            gap = body.index("<gap ")
            self.assertLess(body.index('id="m5"'), gap)
            self.assertLess(gap, body.index('id="m6"'))
            local = lambda ts: time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))  # noqa: E731 (CI runs in UTC)
            self.assertIn(f'<gap first="6" chat="7" from="{local(1767260000)}" to="{local(1767270000)}"', body)  # the
            # note's text (kept telegram sync --chat 7 --from ... --to ...) is message-parts.js's
            self.assertIn('<gap first="6"', self.seen("/chat/7?after=5"))  # at a page edge
            db.execute("UPDATE sync_coverage SET low_id = 1 WHERE low_id = 6")
            db.commit()
            self.assertIn("✓ Complete history", self.seen("/chat/7"))
        finally:
            db.execute("DELETE FROM sync_coverage")
            db.commit()
            db.close()

    def test_rail_ticks_span_whole_periods_of_one_kind(self):
        saved = viewer.RAIL_MAX_TICKS
        viewer.RAIL_MAX_TICKS = 1  # force weeks: the fixture's days (Thu 2026-01-01, Fri 2026-01-02) share one
        try:
            body = self.seen("/chat/7")
        finally:
            viewer.RAIL_MAX_TICKS = saved
        tick = self.rail(body)["ticks"][0]
        self.assertEqual((tick["start"], tick["end"]), ("2025-12-29", "2026-01-04"))
        self.assertTrue(tick["label"].startswith("week of 2025-12-29 · 9 messages"))
        self.assertEqual(tick["month"], "Dec 2025")  # named by its first day with messages: the reposts stand at their
        # originals' time, 2025-12-31 (D165)
        viewer.RAIL_MAX_TICKS = 0  # force every level: weeks, months, quarters, then years (2026-12-17)
        try:
            body = self.seen("/chat/7")
        finally:
            viewer.RAIL_MAX_TICKS = saved
        tick = self.rail(body)["ticks"][0]  # one: the week of New Year, merged first, keeps its first day's year
        self.assertEqual((tick["start"], tick["end"], tick["month"]), ("2025-01-01", "2025-12-31", "2025"))
        self.assertTrue(tick["label"].startswith("2025 · 9 messages"))

    def test_all_chats_page_lists_known_chats_with_the_command_to_archive(self):
        db = archive.connect()
        db.execute(
            "INSERT INTO chats VALUES (-1005550001, 'channel', 'Made-up channel', '[\"main\", \"News\"]', '{}', 'now')"
        )
        db.commit()
        try:
            self.assertGreaterEqual(self.home()["known"], 2)  # "All your chats (N)"
            self.assertIn("<kept-all-chats>", self.get("/chats")[2].decode())  # drawn from /api/chats/all
            found = self.all_chats()
            channel = self.known_chat(-1005550001)
            self.assertEqual(
                (channel["title"], channel["archived"], channel["timer"]), ("made-up channel", False, "")
            )  # not archived: Sync, and ★ it
            self.assertIn({"name": "News", "count": 1}, found["folders"])  # the user's own folder
            self.assertEqual((channel["telegram"], channel["folders"]), ("active", ["News"]))
            order = [c["chat_id"] for c in found["chats"]]
            self.assertLess(order.index(7), order.index(-1005550001))  # archived chats first
            self.assertTrue(all(c["active"] >= 0 and c["order"] == i for i, c in enumerate(found["chats"])))  # sorts
        finally:
            db.execute("DELETE FROM chats WHERE chat_id = -1005550001")
            db.commit()
            db.close()

    def test_all_chats_opens_on_yours_and_names_a_deleted_account(self):
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (1111, 'private', '', '[\"archive\"]', '{}', 'now')")
        db.execute("INSERT INTO chats VALUES (-1005550003, 'channel', 'Made-up forwarded channel', '[]', '{}', 'now')")
        db.commit()
        try:
            deleted, forwarded = self.known_chat(1111), self.known_chat(-1005550003)
            self.assertEqual(deleted["title"], "deleted account")  # not its id: Telegram gives no name
            self.assertEqual(
                (deleted["kind"], deleted["telegram"]), ("private", "gone")
            )  # an account deleted: its own group
            self.assertEqual((forwarded["kind"], forwarded["telegram"]), ("channel", "none"))  # only a forward's origin
            self.assertEqual(viewer.telegram_place(-1005550003, "channel", [], True), "deleted")  # kept holds it
        finally:
            db.execute("DELETE FROM chats WHERE chat_id IN (1111, -1005550003)")
            db.commit()
            db.close()

    def post_home(self, action: str, body: dict) -> dict:
        request = urllib.request.Request(
            self.base + f"/api/home/{action}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read())

    def test_two_chats_with_one_name_say_which_is_which(self):
        db = archive.connect()
        db.executemany(
            "INSERT INTO chats VALUES (?, 'private', 'Made-up twin', '[\"main\"]', '{}', 'now')",
            [(1111111,), (2222222,)],
        )
        db.execute(
            "INSERT INTO users (user_id, first_name, last_name, username, raw, fetched_at) VALUES "
            "(1111111, 'Made-up', 'twin', 'someone', '{}', 'now')"
        )
        db.commit()
        try:
            self.assertIn(">@someone</span>", self.known_chat(1111111)["name_html"])  # its username, when known
            self.assertIn(">id 2222222</span>", self.known_chat(2222222)["name_html"])  # its id otherwise
            self.assertNotIn("same-name", self.known_chat(7)["name_html"])  # a unique name: as is
        finally:
            db.execute("DELETE FROM chats WHERE chat_id IN (1111111, 2222222)")
            db.execute("DELETE FROM users WHERE user_id = 1111111")
            db.commit()
            db.close()

    def test_an_unstarred_chat_goes_under_hidden_and_stays_everywhere_else(self):
        self.assertTrue(self.chat_on_home()["favourite"])  # archived: ★ unless unstarred (D130)
        self.assertTrue(self.known_chat(7)["starred"])
        self.post_home("star", {"chat_id": 7, "on": False})
        try:
            self.assertFalse(self.chat_on_home()["favourite"])  # the page lists it under Hidden chats
            self.assertFalse(self.known_chat(7)["starred"])
            self.assertIn("leave out the 1 chat without ★", self.get("/all")[2].decode())  # still in the Timeline
            listed = json.loads(self.get("/api/list/all")[2])["items"]
            left_out = json.loads(self.get("/api/list/all?hidden=0")[2])["items"]
            self.assertTrue(listed[0]["parts"])
            self.assertEqual(sum(len(i["parts"]) for i in left_out), 0)  # chat 7 is the only one with messages
            self.assertIn("show the 1 chat without ★", self.get("/all?hidden=0")[2].decode())
        finally:
            self.post_home("star", {"chat_id": 7, "on": True})
        self.assertTrue(self.chat_on_home()["favourite"])

    def test_a_file_not_here_has_a_download_on_its_card_that_queues_it_first(self):  # download on demand
        from kept.runs import jobs

        db = archive.connect()
        db.execute("UPDATE message_files SET status = 'pending' WHERE unique_id = 'VID'")  # as a chat's Files leaves it
        db.commit()
        try:
            card = self.cards_in("/chat/7")[3]
            self.assertEqual(card["fetch"], ["VID"])
            self.assertEqual(card["body"]["file"]["fetch"], "VID")
            with _mock.patch.object(jobs, "submit", return_value={"run": 41}) as submit:
                answer = self.post_json("/api/files/download", {"chat": 7, "message": 3, "files": ["VID", "OTHER"]})
            self.assertEqual(answer, {"run": 41})
            submit.assert_called_once()
            self.assertEqual(submit.call_args.args[1:], ("download", {"files": ["7:3:VID"]}))  # what is there only
        finally:
            db.execute("UPDATE message_files SET status = 'stored' WHERE unique_id = 'VID'")
            db.commit()
            db.close()
        self.assertNotIn("fetch", self.cards_in("/chat/7")[3]["body"]["file"])  # kept: nothing to ask for
        self.assertEqual(self.cards_in("/chat/7")[3]["fetch"], [])

    def post_json(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    def test_every_open_page_hears_a_chat_hidden_on_the_main_page(self):  # D262: "the archived isn't increased"
        from kept.core import events

        before = events.bounds()[1]
        self.post_home("star", {"chat_id": 7, "on": False})
        self.post_home("star", {"chat_id": 7, "on": True})
        told = [(e.topic, e.properties["chat"], e.properties["what"]) for e in events.since(before)]
        self.assertEqual(told, [("kept/chat/changed", 7, "main page star")] * 2)

    def test_a_chat_removed_from_kept_is_hidden_everywhere_its_jobs_cancelled_until_kept_again(self):  # Q217
        from kept.runs import jobs
        from kept.store import chat_settings

        db = archive.connect()
        try:
            db.execute(
                "INSERT INTO job_queue (place, job, params, how, queued_at) VALUES (1, 'sync', ?, 'web page', 'now')",
                (json.dumps({"chats": [7]}),),
            )
            db.commit()
            done = jobs.remove_chat(db, 7, how="test")
            self.assertEqual(done["cancelled"], 1)  # its queued sync gone (no run of it was going)
            self.assertEqual(db.execute("SELECT count(*) FROM job_queue").fetchone()[0], 0)
            home = json.loads(self.get("/api/home")[2])["chats"]
            self.assertNotIn(7, [c["chat_id"] for c in home])  # off the main page
            listed = json.loads(self.get("/api/list/all")[2])["items"]
            self.assertEqual(sum(len(i["parts"]) for i in listed), 0)  # out of the Timeline: chat 7 is the only one
            self.assertTrue(self.known_chat(7)["removed"])  # All chats says so, with Keep
            self.assertGreater(db.execute("SELECT count(*) FROM messages WHERE chat_id = 7").fetchone()[0], 0)  # kept
        finally:
            jobs.keep_chat(db, 7, how="test")
            chat_settings.star(db, 7, True)
            db.commit()
            db.close()
        self.assertFalse(self.known_chat(7)["removed"])
        self.assertTrue(self.chat_on_home()["favourite"])  # back

    def test_a_chat_starred_before_it_is_archived_is_on_the_main_page(self):
        db = archive.connect()
        db.execute(
            "INSERT INTO chats VALUES (-1005550003, 'channel', 'Made-up starred channel', '[\"main\"]', '{}', 'now')"
        )
        db.commit()
        try:
            self.post_home("star", {"chat_id": -1005550003, "on": True})
            home = self.home()
            row = next(c for c in home["chats"] if c["chat_id"] == -1005550003)
            self.assertEqual((row["favourite"], row["archived"], row["messages"]), (True, False, 0))
            self.assertEqual(home["chats"][-1]["chat_id"], -1005550003)  # at the bottom of the ★ list
            self.assertEqual(home["timeline"], None)  # it adds no chat to the Timeline
        finally:
            self.post_home("star", {"chat_id": -1005550003, "on": False})
            db.execute("DELETE FROM chats WHERE chat_id = -1005550003")
            db.commit()
            db.close()

    def test_chats_with_an_auto_delete_timer_are_marked_not_offered(self):
        from kept.core import render

        self.assertEqual(
            [render.duration(s) for s in (604800, 2678400, 86400, 43200, 1800)],
            ["7 days", "31 days", "1 day", "12 hours", "30 minutes"],
        )
        db = archive.connect()
        db.execute(
            "INSERT INTO chats VALUES (-1005550002, 'group', 'Made-up timed group', '[\"main\"]', "
            "'{\"message_auto_delete_time\": 604800}', 'now')"
        )
        db.commit()
        try:
            timed = self.known_chat(-1005550002)
            self.assertEqual((timed["timer"], timed["archived"]), ("7 days", False))  # said; no Archive offered
        finally:
            db.execute("DELETE FROM chats WHERE chat_id = -1005550002")
            db.commit()
            db.close()

    def test_all_messages_says_when_the_chat_was_last_synced(self):
        db = archive.connect()
        low, high = db.execute("SELECT min(message_id), max(message_id) FROM messages WHERE chat_id = 7").fetchone()
        db.execute(
            "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, finished, started_at, "
            "updated_at) VALUES (7, ?, ?, 1, 1, 1, '2026-12-17T20:00:00+00:00', '2026-12-17T20:10:00+00:00')",
            (low, high),
        )
        db.commit()
        try:
            part = next(p for p in self.chat_on_home()["badge"] if p[0] == "complete")
            self.assertIn("Last synced 2026-12-1", part[2])  # on hover, in this PC's time
        finally:
            db.execute("DELETE FROM sync_coverage WHERE chat_id = 7")
            db.commit()
            db.close()

    def test_each_running_sync_says_its_chat_and_what_it_does(self):  # "why sync log three times?" (D150)
        import os
        from unittest import mock

        from kept.core import limits
        from kept.runs import jobs

        db = archive.connect()
        try:
            run = jobs.record_start(
                db, jobs.JOBS["sync"], ["kept", "telegram", "sync", "--chat", "7"], "test", pid=os.getpid()
            )
            db.execute("UPDATE job_runs SET log = 'made-up.log' WHERE id = ?", (run,))
            db.commit()
            with mock.patch.object(config, "DATA_DIR", Path(self.tmp.name)):  # the limits' record: not the real one
                a = viewer.Archive(archive.path())
                try:
                    self.assertEqual([r["what"] for r in viewer.running_jobs(a)], ["Saved Messages · offline steps"])
                    with mock.patch.object(limits, "_run", return_value=run):
                        held = limits.take("source:telegram", f"run {run}", wait=0)
                    try:
                        self.assertEqual(
                            [r["what"] for r in viewer.running_jobs(a)], ["Saved Messages · asking Telegram"]
                        )
                    finally:
                        held.release()
                finally:
                    a.close()
        finally:
            db.execute("DELETE FROM job_runs")
            db.commit()
            db.close()

    def test_the_menu_sets_the_background_level(self):  # "both in the tray and on the site" (D132)
        menu = self.menu(self.get("/")[2].decode())
        self.assertEqual([item["level"] for item in menu["levels"]], ["off", "low", "full"])
        self.assertIn("/secrets", [item["href"] for item in menu["links"]])
        self.assertEqual(menu["source"]["href"], "https://github.com/theaspect/kept")  # "a link to GitHub" (2026-12-20)
        request = urllib.request.Request(
            self.base + "/api/background-level",
            data=json.dumps({"level": "low"}).encode(),
            headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request) as response:
                self.assertEqual(json.loads(response.read()), {"level": "low"})
            self.assertEqual(self.menu(self.get("/")[2].decode())["level"], "low")
        finally:
            db = archive.connect()
            from kept.runs import mend

            mend.switch(db, "full", how="test")
            db.close()

    def test_home_shows_each_chats_state(self):
        home = self.home()
        self.assertIn(["unknown", "coverage unknown"], self.chat_on_home()["badge"])
        self.assertEqual(
            home["tips"]["unknown"], "synced before history coverage was recorded; the next sync records it"
        )
        data = json.loads(self.get("/status.json")[2])
        self.assertIn(["unknown", "coverage unknown"], next(c for c in data["chats"] if c["chat_id"] == 7)["badge"])

    def test_a_running_sync_shows_its_progress_bar(self):
        import time

        live = config.scratch_dir() / "live"
        live.mkdir(parents=True, exist_ok=True)
        state = {
            "pid": 1111,
            "updated": time.time(),
            "chat_id": 7,
            "phase": "downloading files",
            "done": 312,
            "total": 1568,
            "unit": "files",
            "bytes": 1_800_000_000,
            "total_bytes": 9_000_000_000,
            "left_seconds": 4800,
            "current": {"what": "video, 230 MB", "got": 100_000_000, "of": 230_000_000},
        }
        (live / "1111.json").write_text(json.dumps(state), encoding="utf-8")
        (live / "2222.json").write_text(
            json.dumps({**state, "pid": 4_000_000, "chat_id": 8, "updated": time.time() - 600}), encoding="utf-8"
        )  # a process that stopped: ignored
        import os

        (live / "3333.json").write_text(
            json.dumps(
                {
                    **state,
                    "pid": os.getpid(),
                    "chat_id": 9,
                    "phase": "reading messages",
                    "updated": time.time() - 600,
                    "activity": "checking links",
                }
            ),
            encoding="utf-8",
        )  # still running, its count standing still: shown
        try:
            self.assertIn(
                "Downloading files: 312 of 1,568 files · 1.9 GB of 9.0 GB (21%) · about 1:20:00 left · "
                "now video, 230 MB: 100 MB of 230 MB",
                self.chat_on_home()["progress"]["text"],
            )
            data = json.loads(self.get("/status.json")[2])
            seven = next(c for c in data["chats"] if c["chat_id"] == 7)
            self.assertTrue(seven["syncing"])  # running counts as syncing, writes or not
            self.assertAlmostEqual(seven["progress"]["percent"], 100 * 1.9e9 / 9e9)
            self.assertNotIn(8, [c["chat_id"] for c in data["chats"] if c.get("progress")])
            live_now = progress.live_states()
            self.assertNotIn(8, live_now)
            self.assertEqual(live_now[9]["activity"], "checking links")
            self.assertIn("now checking links", viewer.progress_view(live_now[9])["text"])
            index = {
                "pid": os.getpid(),
                "updated": time.time(),
                "chat_id": None,
                "phase": "making the search index",
                "done": 17,
                "total": 17,
                "unit": "passages",
            }
            reader = {
                **index,
                "updated": time.time() - 30,
                "phase": "reading text in pictures",
                "done": 28,
                "total": 6361,
                "unit": "pictures",
            }
            (live / "4444-1.json").write_text(json.dumps(index), encoding="utf-8")
            (live / "4444-2.json").write_text(json.dumps(reader), encoding="utf-8")
            main = progress.live_states()[None]
            self.assertEqual(main["phase"], "reading text in pictures")  # the step with work left, not the one at 100%
            self.assertEqual([s["phase"] for s in main["others"]], ["making the search index"])
        finally:
            for f in live.iterdir():
                f.unlink()
        self.assertIsNone(self.chat_on_home()["progress"])  # its bar drawn hidden, for live updates

    def test_history_of_unknown_length_says_how_far_back_not_a_share(self):
        """Reading history no sync has read: without the chat's first date, the count and the date reached; never a
        made-up percentage (it said 99% for 8,669 of a 12,819-message chat, 2026-12-16)."""
        view = viewer.progress_view(
            {"done": 8669, "unit": "messages", "phase": "reading messages", "reached": "2024-06-03"}
        )
        self.assertIn("8,669 messages so far, back to 2024-06-03", view["text"])
        self.assertIsNone(view["percent"])
        view = viewer.progress_view(
            {"done": 8669, "unit": "messages", "phase": "reading messages", "fraction": 0.4, "reached": "2024-06-03"}
        )
        self.assertIn("about 40% of the history", view["text"])  # by time, when the first date is known

    def test_the_files_bar_counts_the_whole_chat(self):  # the user, 2026-12-16: "estimate compared to all chat"
        view = viewer.progress_view(
            {
                "done": 312,
                "total": 1568,
                "unit": "files",
                "phase": "downloading files",
                "bytes": int(1.9e9),
                "total_bytes": int(9e9),
                "earlier": {"done": 2656, "bytes": int(3e9)},
            }
        )
        self.assertIn("2,968 of 4,224 files of this chat", view["text"])  # stored before this run, and now
        self.assertIn("4.9 GB of 12.0 GB (41%)", view["text"])
        self.assertAlmostEqual(view["percent"], 100 * 4.9 / 12, places=0)

    def test_a_chats_card_shows_what_the_run_does_for_it_alone(self):  # D201, Q197: "tell truth to users"
        pipeline = [  # the background run's strip, with its whole figures
            {"stage": "reading messages", "state": "done", "why": "", "chats": {}},
            {"stage": "checking links", "state": "running", "why": "", "done": 10, "total": 2700,
             "left": "2.7k left", "chats": {"2222": 300}},
            {"stage": "downloading files", "state": "running", "why": "", "left": "68.2 GB left"},
            {"stage": "reading text in pictures", "state": "running", "why": ""},
            {"stage": "transcribing", "state": "off", "why": "turned off"},
        ]  # fmt: skip
        ocr = {"phase": "reading text in pictures", "done": 264, "total": 36_767, "unit": "pictures", "mode": "",
               "chats": {"1111": 40, "2222": 7}, "on": [1111], "pipeline": pipeline, "updated": 2}  # fmt: skip
        run = {**ocr, "others": []}
        links = {"phase": "checking links", "done": 1869, "total": 2034, "unit": "messages", "chat_id": 1111,
                 "pipeline": pipeline, "updated": 1, "others": []}  # fmt: skip
        mine = {"chat_id": 1111, "messages": 2034, "pending": 3, "pending_mb": 1.5}
        view = viewer.chat_progress(links, run, mine)
        by = {s["stage"]: s for s in view["pipeline"]}
        self.assertEqual((by["checking links"]["state"], by["checking links"]["left"]), ("running", "165 left"))
        self.assertEqual(by["reading text in pictures"]["state"], "running")  # its batch is this chat's
        self.assertEqual(by["reading text in pictures"]["left"], "40 left")  # not the run's 36k
        self.assertEqual(by["downloading files"]["state"], "waiting")  # not this chat's files now
        self.assertEqual(by["downloading files"]["left"], "1.5 MB left")  # its own, not the run's 68.2 GB
        self.assertEqual(by["downloading files"]["link"], "pending")  # opens those messages, as the badge did (Q290)
        self.assertNotIn("link", by["checking links"])
        self.assertEqual(by["transcribing"]["state"], "off")
        self.assertEqual(by["reading messages"]["state"], "done")

        other = {"chat_id": 2222, "messages": 50, "pending": 0, "pending_mb": 0.0}
        files = {"phase": "downloading files", "done": 1, "total": 2, "unit": "files", "chat_id": 2222,
                 "pipeline": pipeline, "updated": 1, "others": []}  # fmt: skip
        by = {s["stage"]: s for s in viewer.chat_progress(files, run, other)["pipeline"]}
        self.assertEqual(by["reading text in pictures"]["state"], "waiting")  # 7 left, the run on another chat
        self.assertEqual(
            by["reading text in pictures"]["tip"],
            "waits its turn · 7 pictures of this chat left · the run is on other chats now",
        )
        self.assertEqual((by["checking links"]["state"], by["checking links"]["left"]), ("waiting", "300 left"))
        self.assertEqual(by["downloading files"]["state"], "running")  # its own sync's
        other_waiting = {**other, "pending": 4, "pending_mb": 0.29}  # its sync counts files; the circle says bytes
        by = {s["stage"]: s for s in viewer.chat_progress(files, run, other_waiting)["pipeline"]}
        self.assertEqual(by["downloading files"]["left"], "290 KB left")  # as every Files circle: a size
        unsized = {**other, "pending": 38_066, "pending_mb": 0.0}  # X's liked posts: no size known yet
        by = {s["stage"]: s for s in viewer.chat_progress(files, run, unsized)["pipeline"]}
        self.assertEqual(by["downloading files"]["left"], "38k left")  # not "0 B left"

        idle = {"chat_id": 3333, "messages": 9, "pending": 0, "pending_mb": 0.0}
        self.assertIsNone(viewer.chat_progress(None, run, idle))  # nothing works on it: no strip
        run["on"] = [3333]
        by = {s["stage"]: s for s in viewer.chat_progress(None, run, idle)["pipeline"]}
        self.assertEqual(by["reading text in pictures"]["state"], "running")
        self.assertEqual(by["checking links"]["state"], "done")  # nothing of it left in this chat
        run["mode"] = "blocked"  # waiting for the card: on no chat
        self.assertIsNone(viewer.chat_progress(None, run, idle))

    def test_a_circle_says_how_much_is_left_and_its_tip_the_rest(self):  # D197
        pipeline = [
            {"stage": "downloading files", "state": "running", "why": "", "done": 412_000, "total": 458_603,
             "failed": 506, "unit": "files", "left": "87 GB left", "seconds_left": 3600 * 30,
             "detail": "46,097 files (86.7 GB) to download"},
            {"stage": "reading text in pictures", "state": "running", "why": ""},
            {"stage": "making the search index", "state": "done", "why": ""},
        ]  # fmt: skip
        state = {
            "phase": "reading text in pictures", "done": 1234, "total": 52_404, "unit": "pictures",
            "counters": {"failed": 12}, "left_seconds": 7800, "mode": "blocked",
            "activity": "waits for the card: the search index holds it", "pipeline": pipeline, "updated": 1,
        }  # fmt: skip
        files, pictures, index = viewer.progress_view(state)["pipeline"]
        self.assertEqual(files["left"], "87 GB left")  # the track's own
        self.assertAlmostEqual(files["failed_percent"], 100 * 506 / 458_603)
        self.assertEqual(
            files["tip"],
            "running · 412,000 of 458,603 files (89%) · 506 failed · about 30:00:00 left · "
            "46,097 files (86.7 GB) to download",
        )
        self.assertEqual((pictures["state"], pictures["left"]), ("blocked", "51k left"))  # waits for the card
        self.assertEqual(
            pictures["tip"],
            "waits its turn · 1,234 of 52,404 pictures (2%) · 12 failed · about 2:10:00 left · "
            "waits for the card: the search index holds it",
        )
        self.assertEqual((index["left"], index["percent"], index["tip"]), ("done", 100.0, "done"))
        caught_up = {"stage": "transcribing", "state": "sleeping", "why": "", "done": 7653, "total": 7653,
                     "unit": "videos", "failed": 1, "seconds_left": 0.0}  # fmt: skip
        state["pipeline"] = [caught_up]
        (shown,) = viewer.progress_view(state)["pipeline"]
        self.assertEqual((shown["state"], shown["left"]), ("done", "done"))  # nothing left now: ticked, not grey
        self.assertEqual(shown["tip"], "done · 7,653 of 7,653 videos (100%) · 1 failed · waits for new ones")
        almost = {"stage": "making the search index", "state": "running", "why": "", "done": 384_578,
                  "total": 384_679, "unit": "passages"}  # fmt: skip
        state["pipeline"] = [almost]
        (shown,) = viewer.progress_view(state)["pipeline"]
        self.assertIn("(99%)", shown["tip"])  # 101 left is not 100% (rounded down)

    def test_a_job_of_no_stages_never_hides_the_runs_circles(self):  # "no bubbles and i see the long text instead"
        pipeline = [{"stage": "reading text in pictures", "state": "running", "why": ""}]
        state = {"phase": "reading text in pictures", "done": 5, "total": 10, "unit": "pictures", "pipeline": pipeline,
                 "updated": 1,
                 "others": [{"phase": "comparing a folder", "done": 3, "total": 9, "unit": "files", "updated": 2}]}  # fmt: skip
        view = viewer.progress_view(state)
        self.assertEqual([s["stage"] for s in view["pipeline"]], ["reading text in pictures"])  # the newer has none
        self.assertIn("also comparing a folder: 3 of 9 files", view["text"])

    def test_each_stage_has_its_own_share_for_its_ring(self):  # the user, 2026-12-16: a filling circle per step
        pipeline = [
            {"stage": "reading text in pictures", "state": "running", "why": ""},
            {"stage": "transcribing", "state": "done", "why": ""},
            {"stage": "making the search index", "state": "running", "why": ""},
        ]
        state = {
            "phase": "reading text in pictures",
            "done": 360,
            "total": 7057,
            "unit": "pictures",
            "pipeline": pipeline,
            "updated": 2,
            "others": [
                {
                    "phase": "making the search index",
                    "done": 449,
                    "total": 451,
                    "unit": "passages",
                    "earlier": {"done": 8000, "of": "the archive"},
                    "updated": 1,
                }
            ],
        }
        view = viewer.progress_view(state)
        shares = {s["stage"]: s.get("percent") for s in view["pipeline"]}
        self.assertAlmostEqual(shares["reading text in pictures"], 100 * 360 / 7057)
        self.assertEqual(shares["transcribing"], 100.0)
        self.assertAlmostEqual(shares["making the search index"], 100 * 8449 / 8451)
        self.assertIn("also making the search index: 8,449 of 8,451 passages of the archive", view["text"])
        state["others"][0]["done"] = 451  # its work done while it still runs (2026-12-21: "what does mean, 10 of 10")
        view = viewer.progress_view(state)
        self.assertIn(
            "also making the search index: done for all 8,451 passages of the archive; waits for new ones", view["text"]
        )

    def test_progress_reads_as_a_sentence_with_its_step(self):
        base = {"done": 1102, "unit": "messages", "phase": "reading messages", "step": 1, "steps": 4}
        view = viewer.progress_view({**base, "estimate": 3073, "left_seconds": 125})
        self.assertEqual(
            view["text"], "Step 1 of 4 · Reading messages: 1,102 of about 3,073 messages (36%) · about 2:05 left"
        )
        self.assertAlmostEqual(view["percent"], 100 * 1102 / 3073)
        self.assertEqual(viewer.progress_view({**base, "estimate": 1000})["percent"], 99.0)  # an estimate: not done
        view = viewer.progress_view({**base, "fraction": 0.25})  # a first sync
        self.assertEqual(
            (view["percent"], view["text"]),
            (25.0, "Step 1 of 4 · Reading messages: 1,102 messages, about 25% of the history"),
        )
        view = viewer.progress_view({**base, "steps": 1}, archived=3073)  # a sync that sent no total
        self.assertEqual(view["text"], "Reading messages: 1,102 of about 3,073 messages (36%)")
        view = viewer.progress_view({**base, "steps": 1})  # no measure, a lone step
        self.assertEqual((view["percent"], view["text"]), (None, "Reading messages: 1,102 messages so far"))
        self.assertIsNone(view["percent"])  # no bar: the sentence alone

    def test_failed_count_opens_the_failed_messages(self):
        import sqlite3

        from kept.store import archive as _archive

        db = sqlite3.connect(_archive.path())
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "error, updated_at) VALUES (7, 3, 'FAILEDLINK', 'video.video', 10, 'video/mp4', 1, 'failed', "
            "'TDLib error 400: boom', 'now')"
        )
        db.commit()
        db.close()
        try:
            self.assertIn("failed", [part[0] for part in self.chat_on_home()["badge"]])  # a link to them on the page
            page = self.seen("/chat/7")
            self.assertEqual(self.head(page)["container"], self.box(7))  # the link to them, by container
            bar = self.head(page)["status"]
            self.assertEqual(bar["failed"], 1)
            self.assertNotIn("failed", bar["line"])  # the count is the link, not in the plain line too
        finally:
            db = sqlite3.connect(_archive.path())
            db.execute("DELETE FROM message_files WHERE unique_id = 'FAILEDLINK'")
            db.commit()
            db.close()

    def test_linked_post_is_shown_inside_the_card(self):
        info = {
            "@type": "messageLinkInfo",
            "chat_id": -1001111111111,
            "tgsync_chat_title": "Example channel",
            "message": {
                "@type": "message",
                "id": 5 << 20,
                "date": 1767225600,
                "content": {
                    "@type": "messageText",
                    "text": {"@type": "formattedText", "text": "post text", "entities": []},
                },
            },
        }
        part = captured.linked_part(info, "https://t.me/example_channel/5", lambda _: None, "2026-12-14T00:00:00")
        self.assertEqual((part["type"], part["where"], part["words"]), ("capture:post", "Example channel", "post text"))
        self.assertEqual(part["body"]["text"]["text"], "post text")  # opens to its content
        self.assertIsNone(part["jump"])  # not in the archive: no way there

        def archived(chat, number):
            return 3 if (chat, number) == (-1001111111111, 5 << 20) else None  # its container

        part = captured.linked_part(
            info, "https://t.me/example_channel/5", lambda _: None, "2026-12-14T00:00:00", archived
        )
        self.assertEqual(part["jump"], {"chat": -1001111111111, "id": 5 << 20, "container": 3})

    def test_chat_tag_shows_as_a_search_term(self):
        body = self.seen("/chat/7?tags=video")
        self.assertIn('value="in:&quot;Saved Messages&quot; has:video "', body)

    def test_chat_page_searches_in_the_chat(self):
        self.assertIn('value="in:&quot;Saved Messages&quot; "', self.seen("/chat/7"))
        self.assertIn('value=""', self.get("/all")[2].decode())  # elsewhere: empty

    def test_media_streams_whole_and_by_range(self):
        status, headers, body = self.get(f"/media/{self.sha}")
        self.assertEqual((status, len(body), headers["Content-Type"]), (200, 1024, "video/mp4"))
        status, headers, body = self.get(f"/media/{self.sha}", {"Range": "bytes=10-19"})
        self.assertEqual((status, body, headers["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/1024"))

    def test_forward_shows_the_cached_name(self):
        found = self.cards_in("/chat/7")[4]["forward"]
        self.assertEqual((found["key"], found["name"]), ("user:777", "Ann Lee (@ann)"))
        self.assertIn(">AL</span>", found["avatar"])  # initials (no photo stored)

    def test_newest_page_links_to_older_by_cursor(self):
        body = self.seen("/chat/7?limit=1")
        self.assertIn("popular post", body)
        self.assertNotIn("a clip", body)
        page = self.listed("/api/list/chat/7?limit=1")
        self.assertEqual(page["older"], f"/api/list/chat/{self.box(7)}?limit=1&before=10")  # older page
        self.assertEqual(page["newer"], "")  # already the newest
        self.assertEqual(page["mode"], "newest")
        self.assertIn(
            f'<kept-message-list kind="chat" chat="7" src="/api/list/chat/{self.box(7)}?limit=1">',
            self.get("/chat/7?limit=1")[2].decode(),
        )  # the page loads its list

    def test_after_reads_forward_from_a_point(self):
        body = self.seen("/chat/7?after=1&limit=1")
        self.assertIn("final about dogs", body)
        self.assertNotIn("quoted", body)
        page = self.listed("/api/list/chat/7?after=1&limit=1")
        self.assertEqual(page["mode"], "after")
        self.assertIn("after=2", page["newer"])  # newer page continues after message 2

    def test_skip_still_works(self):  # counted from the newest, in the order shown (by place, D165)
        db = archive.connect()
        try:
            order = [
                r[0]
                for r in db.execute(
                    "SELECT message_id FROM messages WHERE chat_id = 7 ORDER BY place DESC, message_id DESC"
                )
            ]
        finally:
            db.close()
        for skip in (6, 7):
            page = self.listed(f"/api/list/chat/7?skip={skip}&limit=1")
            shown = [p["card"]["id"] for p in page["items"][0]["parts"] if p.get("t") == "message"]
            self.assertIn(order[skip], shown)

    def test_date_rail_lists_days_oldest_first(self):
        rail = self.rail(self.seen("/chat/7"))
        self.assertEqual([t["start"] for t in rail["ticks"]], sorted(t["start"] for t in rail["ticks"]))
        self.assertTrue(rail["ticks"][0]["month"])  # a month's first tick names it
        self.assertEqual(rail["now"], f"/chat/{self.box(7)}")
        db = archive.connect()
        try:
            first = db.execute(
                "SELECT message_id FROM messages WHERE chat_id = 7 ORDER BY place, message_id"
            ).fetchone()[0]
        finally:
            db.close()
        # the first day starts at the message standing first that day (a repost, at its original's time: D165)
        self.assertEqual(rail["ticks"][0]["href"], f"/chat/{self.box(7)}?after={first - 1}")

    def test_dates_are_optional_filters(self):
        empty = self.listed("/api/list/chat/7?from=2030-01-01")  # nothing in that window: the page, no messages
        self.assertEqual((empty["items"], empty["mode"], empty["older"]), ([{"parts": []}], "newest", ""))
        self.assertIn("lost repost", self.seen("/chat/7?to=2030-01-01"))
        self.assertIn("lost repost", self.seen("/chat/7?from=not-a-date"))  # ignored
        self.assertEqual(self.search("fin", "&from=2030-01-01")["count"], 0)

    def test_captures_show_mirror_instant_view_link_and_unavailable_mark(self):
        body = self.seen("/chat/7")
        shown = self.cards_in("/chat/7")[5]["body"]  # Telegram's preview, then the tabs
        self.assertEqual([v["name"] for v in shown["variants"]], ["fixupx.com"])  # no rule name stored: the host
        mirror = shown["variants"][0]["preview"]
        self.assertEqual((mirror["title"], mirror["iv_href"]), ("Mirror title", f"/iv/{self.iv_id}"))
        self.assertIn(
            {"type": "capture:none", "what": "preview", "url": None, "day": "2026-12-14"},
            self.cards_in("/chat/7")[6]["notes"],
        )  # "No preview: Telegram has none for this link"
        self.assertNotIn("⚠ No preview", body)  # neutral, not a warning

    def test_versions_are_tabs_with_the_newest_selected(self):
        shown = self.cards_in("/chat/7")[2]["versions"]
        self.assertEqual([v["label"] for v in shown], ["v1", "v2"])  # v1 then v2; the last one selected
        self.assertTrue(all(v["tip"].startswith("captured ") for v in shown))

    def test_instant_view_page(self):
        body = self.get(f"/iv/{self.iv_id}")[2].decode()
        self.assertIn("<p>IV body &lt;x&gt;</p>", body)
        self.assertIn("← Back to the message", body)  # beside "← All chats"

    def test_forward_links_to_the_original_or_marks_it_deleted(self):
        found = self.cards_in("/chat/7")
        self.assertEqual(found[8]["forward"]["telegram"], "https://t.me/c/9/5")
        self.assertEqual(found[9]["forward"]["deleted"]["source"], "the source chat")  # names the chat when known

    def test_archived_original_gets_both_links(self):
        class Fake:
            chat_title = staticmethod(lambda _: "Chan")
            avatar = staticmethod(lambda chat, size: "")
            original = staticmethod(lambda m: {"local": "/chat/-1009?before=6#m5", "telegram": "https://t.me/c/9/0"})

        found = viewer.forward(
            Fake(),
            {
                "forward_info": {
                    "date": 1,
                    "origin": {"@type": "messageOriginChannel", "chat_id": -1009, "message_id": 5},
                }
            },
        )
        self.assertEqual((found["key"], found["name"]), ("chat:-1009", "Chan"))
        self.assertEqual((found["local"], found["telegram"]), ("/chat/-1009?before=6#m5", "https://t.me/c/9/0"))

    def test_channel_post_links(self):
        self.assertEqual(items.web_link(-1001234567890, 5 << 20), "https://t.me/c/1234567890/5")
        self.assertIsNone(items.web_link(42, 5 << 20))  # private chats and Saved Messages: no web link

    def test_a_chat_opens_in_telegram_where_its_ids_say(self):  # D173: the home page's ↗
        db = archive.connect()
        try:
            db.execute(
                "INSERT INTO chats VALUES (2222, 'private', 'Made-up', '[]', ?, 'now')",
                ('{"type": {"@type": "chatTypePrivate", "user_id": 2222}}',),
            )
            db.execute(
                "INSERT INTO chats VALUES (3333, 'private', 'Made-up', '[]', ?, 'now')",
                ('{"type": {"@type": "chatTypePrivate", "user_id": 3333}}',),
            )
            db.execute("INSERT INTO users VALUES (3333, 'Made', 'Up', 'someone', '{}', 'now')")
            db.execute("INSERT INTO chats VALUES (-1001111222233, 'channel', 'Made-up', '[]', '{}', 'now')")
            raw_messages.record(db, {**message(9 << 20, "newest", 1767225600), "chat_id": -1001111222233}, "history")
            self.assertEqual(items.chat_link(db, 2222), "tg://user?id=2222")  # no @username: the app
            self.assertEqual(items.chat_link(db, 3333), "https://t.me/someone")
            self.assertEqual(items.chat_link(db, -1001111222233), "https://t.me/c/1111222233/9")  # its newest
            self.assertEqual(items.chat_link(db, 7), "")  # Saved Messages: none
            self.assertEqual(items.chat_link(db, 404), "")  # not known
        finally:
            db.rollback()
            db.close()

    def test_deletion_marks_differ_for_cleanup_and_elsewhere(self):
        found = self.cards_in("/chat/7")
        self.assertEqual(found[1]["deletion"][0], "deleted")  # message 1: seen deleted (🗑, "not by this archive")
        self.assertIn('class="msg deleted elsewhere"', self.seen("/chat/7"))  # cleanup's own (📦) is "deleted cleanup"

    def test_a_copy_removed_from_telegram_links_the_copy_that_stays_and_starts_collapsed(self):
        card = self.cards_in("/chat/7")[6]
        event, _, copy = card["deletion"]
        self.assertEqual(event, "deleted_by_cleanup")
        self.assertRegex(copy["href"], r"^/message/\d+$")  # message 2 of the same made-up chat
        self.assertTrue(copy["where"])
        self.assertTrue(card["collapsed"])  # folded in the chat's history (Q314)
        self.assertIsNone(self.cards_in("/chat/7")[1]["deletion"][2])  # seen deleted: no copy named

    def test_statistics_page_and_its_sections(self):
        self.assertIn("<title>Statistics", self.get("/status")[2].decode())
        found = json.loads(self.get("/api/statistics")[2])
        for section in ("sources", "places", "levels", "databases", "left", "counted", "counting"):
            self.assertIn(section, found)
        self.assertEqual(found["sources"][0]["source"], "telegram")
        self.assertEqual(found["places"][0]["title"], "This PC")
        request = urllib.request.Request(self.base + "/api/statistics/count", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as refused:  # Recount needs the page's token
            urllib.request.urlopen(request)
        self.assertEqual(refused.exception.code, 403)

    def test_cards_show_the_latest_numbers(self):
        self.seen("/chat/7")
        stats = [c["stats"] for c in self.cards_in("/chat/7").values() if c["stats"]]
        self.assertIn(["👁 15.6K", "↪ 4", "👍 7"], [x["parts"] for x in stats])
        self.assertTrue(all(x["at"] for x in stats))  # "as of" when they were read
        self.assertEqual(self.cards_in("/chat/7")[8]["forward"]["stats"]["parts"], ["👁 12.3K"])  # the original's

    def test_history_page_shows_numbers_over_time(self):
        body = self.get("/message/7/10")[2].decode()
        self.assertIn("Views, forwards and reactions over time", body)
        self.assertIn("<td>900</td>", body)
        self.assertIn("<td>15600</td>", body)

    def test_best_preview_tab_is_opened(self):
        own = {"url": "https://x.com/a/status/1", "title": "own"}
        caps = [
            {
                "id": 1,
                "kind": "mirror_preview",
                "status": "ok",
                "url": "https://fixupx.com/a/status/1",
                "source_url": "https://x.com/a/status/1",
                "detail": "FixupX",
                "captured_at": "2026-12-14T00:00:00",
                "raw": '{"title": "mirror"}',
            }
        ]
        message = {"content": {"@type": "messageText", "link_preview": own}}

        def video_wins(preview, url):
            return (1, 720 * 1280) if preview.get("title") == "own" else (1, 480 * 852)

        self.assertEqual(items.capture_parts(message, caps, lambda u: None, video_wins)[3], 0)  # Telegram's 720p

        def mirror_wins(preview, url):
            return (1, 1) if preview.get("title") == "mirror" else (0, 999999)

        self.assertEqual(items.capture_parts(message, caps, lambda u: None, mirror_wins)[3], 1)  # video beats photo

        def tie(preview, url):
            return (0, 0)

        self.assertEqual(items.capture_parts(message, caps, lambda u: None, tie)[3], 1)  # tie: the newest

    def test_a_captions_preview_shows_neither_the_posts_video_again_nor_twice(self):
        """A video reposted with a link to its source: the preview carries the very file (same SHA-256, one URL);
        the link asked as written and as cleaned brought the same preview twice."""

        def video(uid):
            return {
                "video": {"@type": "file", "id": 1, "size": 6694796, "remote": {"unique_id": uid, "id": uid}},
                "width": 480,
                "height": 852,
            }

        message = {
            "content": {
                "@type": "messageVideo",
                "video": video("OWN"),
                "caption": {"text": "https://fixupx.com/someone/status/1111?s=20"},
            }
        }
        preview = {
            "url": "https://fixupx.com/someone/status/1111",
            "title": "Someone on X",
            "type": {"@type": "linkPreviewTypeVideo", "video": video("PREVIEW")},
        }

        def cap(i, url):
            return {
                "id": i,
                "kind": "link_preview",
                "status": "ok",
                "url": url,
                "source_url": url,
                "detail": "",
                "captured_at": "2026-12-14T00:00:00",
                "raw": json.dumps(preview),
            }

        caps = [cap(1, "https://fixupx.com/someone/status/1111"), cap(2, "https://fixupx.com/someone/status/1111?s=20")]

        def same_file(uid):
            return "/media/" + "a" * 64  # both unique ids name one stored file

        notes = items.capture_parts(message, caps, same_file)[2]
        self.assertEqual([n["type"] for n in notes], ["capture:caption-preview"])  # once, not per spelling
        self.assertEqual(notes[0]["preview"]["title"], "Someone on X")
        self.assertTrue(notes[0]["preview"]["file"]["same"])  # "the same video as the message's own, shown above"

    def test_each_further_link_has_its_own_tabs_under_its_address(self):
        """Q93: the post's own preview keeps the tabs under the text; another link's captures go below it."""
        own = {"url": "https://example.com/one", "title": "own"}

        def cap(i, kind, url, source, raw):
            return {
                "id": i,
                "kind": kind,
                "status": "ok",
                "url": url,
                "source_url": source,
                "detail": "",
                "captured_at": "2026-12-14T00:00:00",
                "raw": raw,
            }

        caps = [
            cap(1, "link_preview", "https://example.org/two", "https://example.org/two", '{"title": "Second link"}'),
            cap(
                2,
                "mirror_preview",
                "https://fixupx.com/a/status/1",
                "https://x.com/a/status/1",
                '{"title": "Third link mirrored"}',
            ),
        ]
        message = {"content": {"@type": "messageText", "link_preview": own}}
        _, variants, _, _, more = items.capture_parts(message, caps, lambda u: None)
        self.assertEqual(variants, [])  # nothing joins the own preview's tabs
        self.assertEqual([m["link"] for m in more], ["https://example.org/two", "https://x.com/a/status/1"])
        self.assertEqual(
            [[t["preview"]["title"] for t in m["tabs"]] for m in more], [["Second link"], ["Third link mirrored"]]
        )

    def test_an_x_thread_shows_under_its_post(self):
        posts = [
            {
                "id": str(i),
                "url": f"https://x.com/someone/status/{i}",
                "text": f"part {i} of a made-up thread",
                "created_timestamp": 1767225600 + i,
                "author": {"name": "Someone", "screen_name": "someone"},
                "replying_to": None,
                "media": {"photos": 0, "videos": 0},
            }
            for i in (1111, 1112)
        ]
        caps = [
            {
                "id": 1,
                "kind": "thread",
                "status": "ok",
                "url": "https://api.fxtwitter.com/2/thread/1111",
                "source_url": "https://x.com/someone/status/1111",
                "detail": "2 posts by the author",
                "captured_at": "2026-12-14T00:00:00",
                "raw": json.dumps({"posts": posts}),
            }
        ]
        message = {"content": {"@type": "messageText", "text": {"text": "https://x.com/someone/status/1111"}}}
        thread = items.capture_parts(message, caps, lambda u: None)[2][0]
        self.assertEqual((thread["type"], thread["who"], len(thread["posts"])), ("capture:thread", "someone", 2))
        self.assertEqual(thread["posts"][1]["text"], "part 1112 of a made-up thread")  # the other post, by its text
        self.assertTrue(thread["posts"][0]["this"])  # the linked one only marked
        caps.append(
            {
                "id": 2,
                "kind": "thread_post",
                "status": "ok",
                "url": "https://fixupx.com/someone/status/1112",
                "source_url": "https://x.com/someone/status/1111",
                "detail": "",
                "captured_at": "2026-12-14T00:00:00",
                "raw": json.dumps({"title": "Someone's second post"}),
            }
        )
        thread = items.capture_parts(message, caps, lambda u: None)[2][0]
        self.assertEqual(thread["posts"][1]["preview"]["title"], "Someone's second post")  # Telegram's preview of it

    def test_tag_sidebar_has_a_filter_and_names_to_match(self):
        found = [t for s in self.tags_view(self.seen("/chat/7"))["sections"] for t in s["tags"]]
        self.assertTrue(found and all(t["key"] and t["name"] and t["href"] and t["tip"] for t in found))  # to match

    def test_live_refresh_asks_for_the_rail_only(self):
        found = json.loads(self.get("/chat/7?part=rail")[2])  # not the whole page: its data
        self.assertTrue(found["rail"]["ticks"])
        self.assertIn('class="coverage', found["coverage"])

    def test_all_chats_timeline_reads_every_chat_by_date(self):
        body = self.seen("/all")
        head = self.view_of(body, "kept-timeline-head")  # its head (chat-head.js)
        self.assertIn("Σ</span>", head["avatar"])
        self.assertEqual((head["total"], head["chats"]), (9, 1))
        self.assertTrue(all(c["head"][0]["t"] == "in_chat" for c in self.cards_in("/all").values()))  # names its chat
        self.assertIn('<kept-message-list kind="all" src="/api/list/all">', body)
        self.assertNotIn('class="handle"', body)  # read-only: no handles
        self.assertIsNone(self.home()["timeline"])  # one archived chat here: no timeline row (it would repeat it)
        self.assertIsNone(viewer._timeline_cursor("1_2"))
        self.assertEqual(viewer._timeline_cursor("1767225600_-1001_5"), (1767225600, -1001, 5))

    def test_timeline_has_the_date_rail_and_a_tick_opens_its_first_message(self):
        rail = self.rail(self.seen("/all"))
        self.assertEqual(rail["now"], "/all")
        first = rail["ticks"][0]["href"]
        self.assertRegex(first, rf"^/all\?after=-?[0-9]+_{viewer.TIMELINE_EVERY}_{viewer.TIMELINE_EVERY}$")
        page = self.listed(first.replace("/all", "/api/list/all", 1))
        oldest = self.listed("/api/list/all?after=0_0_0&limit=1")
        self.assertEqual(flat(page["items"]).split('id="m', 1)[1][:8], flat(oldest["items"]).split('id="m', 1)[1][:8])
        self.assertTrue(self.rail(self.seen("/all?hidden=0"))["ticks"][0]["href"].startswith("/all?hidden=0&after="))

    def test_timeline_collapses_a_lone_forward_of_a_post_archived_elsewhere(self):
        db = archive.connect()

        def made(chat, mid, text, origin=None, album="0"):
            return {
                "@type": "message",
                "id": mid,
                "chat_id": chat,
                "date": 1767225600 + mid,
                "is_outgoing": False,
                "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
                "media_album_id": album,
                "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
                **(
                    {
                        "forward_info": {
                            "date": 1,
                            "origin": {"@type": "messageOriginChannel", "chat_id": origin[0], "message_id": origin[1]},
                        }
                    }
                    if origin
                    else {}
                ),
            }

        posts = [
            made(-1009990001, 41 << 20, "the made-up original post"),
            made(-1009990002, 42 << 20, "forwarded copy", origin=(-1009990001, 41 << 20)),
            made(-1009990002, 43 << 20, "forwarded from a chat not archived", origin=(-1009990003, 1 << 20)),
        ]
        try:
            for m in posts:
                raw_messages.record(db, m, "history")
            db.commit()
            timeline = self.home()["timeline"]  # several chats: a row
            self.assertEqual((timeline["chats"], timeline["messages"]), (3, 12))
            body = self.seen("/all")
            self.assertIn(f'class="msg collapsed" id="m{42 << 20}"', body)  # the copy: collapsed
            self.assertIn("original", [h["t"] for h in self.heads_in("/all")])  # "↪ original in ..."
            self.assertNotIn(f'class="msg collapsed" id="m{43 << 20}"', body)  # its original is not archived
            self.assertNotIn(f'class="msg collapsed" id="m{41 << 20}"', body)  # the original stays open
            # an album forwarded whole, its originals one album there: every part collapsed
            album = [made(-1009990001, (50 + i) << 20, f"original part {i}", album="777") for i in range(2)]
            copies = [
                made(
                    -1009990002,
                    (60 + i) << 20,
                    f"forwarded part {i}",
                    origin=(-1009990001, (50 + i) << 20),
                    album="888",
                )
                for i in range(2)
            ]
            # two separate posts forwarded as one album here: their originals are not one group, it stays open
            loose = [made(-1009990001, (70 + i) << 20, f"separate post {i}") for i in range(2)]
            mixed = [
                made(
                    -1009990002, (80 + i) << 20, f"put together {i}", origin=(-1009990001, (70 + i) << 20), album="999"
                )
                for i in range(2)
            ]
            for m in [*album, *copies, *loose, *mixed]:
                m["date"] = 1767300000 + (m["id"] >> 20) * 100  # parts of each album in one second, posts apart
                if m["media_album_id"] != "0":
                    m["date"] = 1767300000 + int(m["media_album_id"])
                raw_messages.record(db, m, "history")
            db.commit()
            posts += [*album, *copies, *loose, *mixed]
            body = self.seen("/all")
            for i in range(2):
                self.assertIn(f'class="msg collapsed" id="m{(60 + i) << 20}"', body)
                self.assertNotIn(f'class="msg collapsed" id="m{(80 + i) << 20}"', body)
        finally:
            db.execute("DELETE FROM message_search WHERE chat_id IN (-1009990001, -1009990002)")
            db.execute("DELETE FROM message_states WHERE chat_id IN (-1009990001, -1009990002)")
            db.execute("DELETE FROM message_versions WHERE chat_id IN (-1009990001, -1009990002)")
            db.execute("DELETE FROM messages WHERE chat_id IN (-1009990001, -1009990002)")
            db.commit()
            db.close()

    def test_translation_tab_has_its_label_and_never_opens_first_on_a_tie(self):
        own = {"url": "https://x.com/a/status/1", "title": "own"}
        caps = [
            {
                "id": 1,
                "kind": "translation",
                "status": "ok",
                "url": "https://fixupx.com/a/status/1/ru",
                "source_url": "https://x.com/a/status/1",
                "detail": "🇷🇺 Russian",
                "captured_at": "2026-12-14T00:00:00",
                "raw": '{"title": "перевод"}',
            }
        ]
        message = {"content": {"@type": "messageText", "link_preview": own}}
        _, variants, _, best, _ = items.capture_parts(message, caps, lambda u: None, lambda p, u: (0, 0))
        self.assertEqual([v[0] for v in variants], ["🇷🇺 Russian"])
        self.assertEqual(best, 0)  # the original stays open

    def test_sync_noise_recalculates_at_most_every_half_minute(self):
        from unittest import mock

        calls = []

        def compute():
            return calls.append(1) or len(calls)

        stamps = iter([(("m1",), ("f1",)), (("m1",), ("f2",)), (("m2",), ("f2",)), (("m2",), ("f2",))])
        with mock.patch.object(viewer, "chat_stamp", lambda db, chat: next(stamps)):
            viewer._memo.pop(("test", str(archive.path()), 99), None)
            self.assertEqual(viewer.remembered(None, 99, "test", compute), 1)
            self.assertEqual(viewer.remembered(None, 99, "test", compute), 1)  # a download finished: held
            self.assertEqual(viewer.remembered(None, 99, "test", compute), 2)  # a new message: at once
            viewer._memo.clear()  # a restart: from the cache file
            self.assertEqual(viewer.remembered(None, 99, "test", compute), 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(viewer._decode(viewer._encode(([[1, 2]], {5: 6}))), [[[1, 2]], {5: 6}])

    def test_a_card_names_its_sender_in_a_group_not_in_a_channel(self):  # D163
        from kept.store import items

        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (-1005550007, 'supergroup', 'Made-up group', '[]', '{}', 'now')")
        db.execute(
            "INSERT INTO users (user_id, first_name, last_name, username, raw, fetched_at) VALUES "
            "(1111117, 'Someone', '', '', '{}', 'now')"
        )
        db.commit()
        a = viewer.Archive(archive.path())
        try:

            def said(chat, sender):
                return a.sender(
                    items.Item(chat=chat, id=1 << 20, time=0, edited=0, kind="text", text="", sender=sender)
                )

            self.assertEqual(
                {k: v for k, v in said(-1005550007, "user:1111117").items() if k != "avatar"},
                {"t": "sender", "key": "user:1111117", "name": "Someone"},
            )
            self.assertEqual(said(-1005550007, "chat:-1005550007")["name"], "Made-up group")  # posting as the group
            self.assertIsNone(said(7, "user:1111117"))  # Saved Messages: it is you
            self.assertIsNone(said(-1005550007, ""))  # the source does not say
        finally:
            a.close()
            db.execute("DELETE FROM chats WHERE chat_id = -1005550007")
            db.execute("DELETE FROM users WHERE user_id = 1111117")
            db.commit()
            db.close()

    def test_a_result_under_way_is_waited_for_not_computed_again(self):  # D161
        from unittest import mock

        started, release, calls = threading.Event(), threading.Event(), []

        def slow():
            calls.append(1)
            started.set()
            release.wait(5)
            return "made"

        found = []
        with mock.patch.object(viewer, "chat_stamp", lambda db, chat: (("m",), ("f",))):
            viewer._memo.pop(("slow", str(archive.path()), 98), None)
            first = threading.Thread(target=lambda: found.append(viewer.remembered(None, 98, "slow", slow)))
            first.start()
            started.wait(5)
            second = threading.Thread(target=lambda: found.append(viewer.remembered(None, 98, "slow", slow)))
            second.start()
            release.set()
            first.join(5)
            second.join(5)
        self.assertEqual((found, len(calls)), (["made", "made"], 1))

    def test_serve_makes_the_chats_results_ahead_of_their_visit(self):  # D161
        viewer._memo.clear()
        db = viewer._cache_db()
        db.execute("DELETE FROM memo")
        db.commit()
        db.close()
        warmer = viewer.Warmer()
        self.assertGreater(warmer.round(), 0)  # nothing made yet: chat 7's grouping, tags and counts
        self.assertEqual(warmer.round(), 0)  # nothing changed since: nothing to make
        before = viewer.computed
        self.seen("/chat/7")  # its page finds them ready
        self.assertEqual(viewer.computed, before)

    def test_deleted_post_is_marked_and_collapsed_when_nothing_is_left(self):
        tweet = "https://x.com/someone/status/1111?s=52&t=AbCd"
        gone = {
            "id": 1,
            "kind": "mirror_preview",
            "status": "unavailable",
            "url": "https://fixupx.com/someone/status/1111",
            "source_url": tweet,
            "detail": "404 Not Found",
            "captured_at": "2026-12-13T00:00:00",
            "raw": None,
        }
        text = {
            "@type": "formattedText",
            "text": tweet,
            "entities": [
                {"@type": "textEntity", "offset": 0, "length": len(tweet), "type": {"@type": "textEntityTypeUrl"}}
            ],
        }
        bare = {"chat_id": 7, "id": 1 << 20, "content": {"@type": "messageText", "text": text}}
        self.assertEqual(list(captures.dead_posts([gone])), ["https://x.com/someone/status/1111"])
        self.assertEqual(viewer.dead_mark(captures.dead_posts([gone]))["n"], 1)  # "🚫 post deleted"
        self.assertEqual(items.capture_parts(bare, [gone], lambda u: None)[2], [])  # the header says it: no note
        self.assertTrue(viewer.nothing_left(bare, [gone]))
        historical = {**bare, "content": {**bare["content"], "link_preview": {"url": tweet, "title": "kept"}}}
        self.assertFalse(viewer.nothing_left(historical, [gone]))  # a historical preview keeps it open
        commented = {**bare, "content": {"@type": "messageText", "text": {**text, "text": tweet + " look"}}}
        self.assertFalse(viewer.nothing_left(commented, [gone]))  # so does text of its own
        cached = {**gone, "id": 2, "kind": "link_preview", "status": "ok", "url": tweet, "raw": '{"title": "old"}'}
        self.assertFalse(viewer.nothing_left(bare, [gone, cached]))  # and Telegram's old cached preview
        alive = {**gone, "id": 3, "status": "ok", "raw": '{"title": "back"}'}
        self.assertEqual(captures.dead_posts([gone, alive]), {})  # FixupX has it again: not deleted

    def test_status_bar_page_and_json(self):
        import json as _json

        home = self.get("/")[2].decode()
        self.assertNotIn("messages", self.bar(home)["short"])  # the counts are in the rows and the Timeline row
        timeline = json.loads(self.get("/api/home")[2])["timeline"]
        if timeline:  # the Timeline row carries the strip and the status (Q204): the bar only polls
            self.assertIn('strip="timeline"', home)
            self.assertEqual(set(timeline["status"]), {"syncing", "problems", "runs"})
        else:  # one chat: no Timeline row, the bar as before
            self.assertNotIn('strip="timeline"', home)
        status = self.get("/status")[2].decode()  # a component drawing /status.json (D095)
        self.assertIn("<kept-status></kept-status>", status)
        self.assertIn("/static/components/status.js", status)
        data = _json.loads(self.get("/status.json")[2])
        self.assertEqual(data["totals"]["messages"], 9)
        self.assertEqual(data["totals"]["videos"], 1)
        self.assertIn("syncing", data["totals"])
        self.assertTrue(data["totals"]["line"].startswith("9 messages"))
        self.assertNotIn("messages", data["totals"]["short"])  # the home bar's live line

    def test_big_counts_read_at_a_glance_the_exact_in_the_tip(self):  # the user, 2026-12-23
        from kept.store import status

        t = {"messages": 374_827, "images": 55_618, "videos": 12_488, "files": 1184, "stored_mb": 133_000.0,
             "pending": 38_883, "pending_mb": 66_000.0, "failed": 711, "captures_error": 1176}  # fmt: skip
        self.assertEqual(
            status.status_line(t, counts=False, brief=True),
            "39k files to download (66.0 GB) · 711 failed · 1.2k links to retry".replace(" ", " ").replace(
                " · ", " · "
            ),
        )
        self.assertIn("38,883", status.status_line(t, counts=False))  # its tip
        self.assertIn("375k messages", status.status_line(t, brief=True))
        a = viewer.Archive(archive.path())
        try:
            pending, failed = viewer.chat_badge(a, {"chat_id": 7, **t})[:2]
        finally:
            a.close()
        self.assertEqual(pending[1].replace(" ", " "), "39k to download (66.0 GB)")
        self.assertEqual(pending[2], "38,883 files (66.0 GB)")  # the page joins the general tip after it
        self.assertEqual((failed[1], failed[2]), ("711 failed", "711 files failed"))

        # Q290: while its strip's Files circle says what is left (and opens those messages), the badge does not
        strip = {"pipeline": [{"stage": "downloading files", "state": "waiting", "left": "66.0 GB left"}]}
        a = viewer.Archive(archive.path())
        try:
            shown = [part[0] for part in viewer.chat_badge(a, {"chat_id": 7, **t, "progress": strip})]
            strip["pipeline"][0]["state"] = "off"
            off = [part[0] for part in viewer.chat_badge(a, {"chat_id": 7, **t, "progress": strip})]
        finally:
            a.close()
        self.assertNotIn("pending", shown)
        self.assertIn("failed", shown)
        self.assertIn("pending", off)  # a Files circle crossed out says nothing of them

    def test_the_coverage_opens_the_log_of_the_sync_that_read_it(self):  # "all messages isn't clickable"
        db = archive.connect()
        try:
            rows = [
                (901, "sync", '["kept", "telegram", "sync", "--chat", "7"]', "2026-01-01T00:00:00+00:00",
                 "2026-01-01T01:00:00+00:00", "logs/jobs/901.log"),
                (902, "mend", '["kept", "doctor", "mend"]', "2026-01-01T02:00:00+00:00", None, "logs/jobs/902.log"),
                (903, "sync", '["kept", "telegram", "sync"]', "2026-01-01T02:30:00+00:00", None, ""),  # a terminal's
            ]  # fmt: skip
            db.executemany(
                "INSERT INTO job_runs (id, job, argv, how, started_at, finished_at, log) VALUES (?, ?, ?, 'test', ?, ?, ?)",
                rows,
            )
            db.commit()
        finally:
            db.close()
        a = viewer.Archive(archive.path())
        try:
            self.assertEqual(a.run_log(7, "2026-01-01T00:30:00+00:00"), "/jobs/901/log")  # its own sync
            self.assertEqual(a.run_log(8, "2026-01-01T00:30:00+00:00"), "")  # that sync was of chat 7 alone
            self.assertEqual(a.run_log(8, "2026-01-01T03:00:00+00:00"), "/jobs/902/log")  # every chat's, still running
        finally:
            a.close()

    def test_the_syncing_mark_opens_the_runs_log(self):  # the user: "make syncing now opens log"
        running = [{"run": 5, "title": "Mend the archive", "what": "", "chats": None},
                   {"run": 6, "title": "Sync", "what": "someone", "chats": {7}}]  # fmt: skip
        self.assertEqual([r["run"] for r in viewer.chat_runs(running, 7)], [6, 5])  # its own run first
        self.assertEqual([r["run"] for r in viewer.chat_runs(running, 8)], [5])

    def test_cards_show_the_message_number(self):
        self.assertEqual(self.heads_in("/chat/7")[0]["t"], "date")  # the date, then "#<number>" (the id >> 20)

    def test_rail_marks_days_with_pending_or_failed_files(self):
        import sqlite3

        from kept.store import archive as _archive

        db = sqlite3.connect(_archive.path())
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at) VALUES (7, 9, 'WAITING', 'photo', 10, 'image/jpeg', 1, 'pending', 'now')"
        )
        db.commit()
        db.close()
        try:
            tick = self.rail(self.seen("/chat/7"))["ticks"][0]  # message 9, a repost: at its original's day (D165)
            self.assertEqual((tick["pending"], tick["failed"]), (1, 0))  # drawn as pending (rail.js)
            self.assertIn("1 file to download", tick["label"])
        finally:
            db = sqlite3.connect(_archive.path())
            db.execute("DELETE FROM message_files WHERE unique_id = 'WAITING'")
            db.commit()
            db.close()

    def test_failed_file_is_named_on_the_rail_and_shown_in_place(self):
        import sqlite3

        from kept.store import archive as _archive

        db = sqlite3.connect(_archive.path())
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "error, updated_at) VALUES (7, 3, 'VIDBAD', 'video.video', 10, 'video/mp4', 1, 'failed', "
            "'TDLib error 400: File download has failed or was canceled', 'now')"
        )
        db.execute(
            "UPDATE message_files SET status = 'failed', error = 'TDLib error 400: boom' WHERE unique_id = 'VID'"
        )
        db.commit()
        db.close()
        try:
            body = self.seen("/chat/7")
            self.assertIn("2 failed: video #0, video #0", body)  # the rail tooltip names them
            files = [c["body"]["file"] for c in self.cards_in("/chat/7").values() if (c["body"] or {}).get("file")]
            self.assertIn(("video", "400: boom"), [(f["type"], f.get("failed")) for f in files])  # said in its place
        finally:
            db = sqlite3.connect(_archive.path())
            db.execute("DELETE FROM message_files WHERE unique_id = 'VIDBAD'")
            db.execute("UPDATE message_files SET status = 'stored', error = NULL WHERE unique_id = 'VID'")
            db.commit()
            db.close()

    def post(self, body, token=None, host=None):
        headers = {"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN if token is None else token}
        if host:
            headers["Host"] = host
        request = urllib.request.Request(
            self.base + "/api/blocks", data=json.dumps(body).encode(), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def post_tag(self, body, token=None):
        headers = {"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN if token is None else token}
        request = urllib.request.Request(
            self.base + "/api/tags", data=json.dumps(body).encode(), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_cards_show_their_tags_as_filters(self):
        clip = {t["key"]: t for t in self.cards_in("/chat/7")[3]["tags"]}  # the clip
        self.assertEqual((clip["video"]["href"], clip["video"]["kind"]), (f"/chat/{self.box(7)}?tags=video", "fixed"))

    def test_own_tags_are_added_filtered_suggested_and_removed(self):
        self.assertEqual(self.post_tag({"chat_id": 7, "message_id": 1, "tag": "x"}, token="guess")[0], 403)
        self.assertEqual(self.post_tag({"chat_id": 7, "message_id": 999, "tag": "x"})[0], 400)  # no such message
        status, data = self.post_tag({"chat_id": 7, "message_id": 1, "tag": "#Read Later"})
        self.assertEqual((status, data["key"], data["name"], data["count"]), (200, "tag:read_later", "read_later", 1))
        try:
            body = self.seen("/chat/7")
            self.assertIn(
                {
                    "key": "tag:read_later",
                    "label": "🏷 read_later",
                    "href": f"/chat/{self.box(7)}?tags=tag%3Aread_later",
                    "kind": "custom",
                },
                self.cards_in("/chat/7")[1]["tags"],
            )  # on the card, removable
            self.assertIn("My tags", [s["title"] for s in self.tags_view(body)["sections"]])  # and in the sidebar
            filtered = self.seen("/chat/7?tags=tag:read_later")
            self.assertIn("first cats", filtered)
            self.assertNotIn("final about dogs", filtered)
            self.assertIn("read_later", json.loads(self.get("/api/tag-names")[2])["names"])
        finally:
            status, data = self.post_tag({"chat_id": 7, "message_id": 1, "tag": "read_later", "add": False})
        self.assertEqual((status, data["count"]), (200, 0))
        self.assertNotIn('data-key="tag:read_later"', self.seen("/chat/7"))

    def test_block_changes_need_the_token_and_this_host(self):
        self.assertIn(f'<meta name="kept-token" content="{viewer.WRITE_TOKEN}">', self.seen("/chat/7"))
        self.assertEqual(self.post({"action": "undo", "chat_id": 7}, token="guess")[0], 403)
        self.assertEqual(self.post({"action": "undo", "chat_id": 7}, host="evil.example:80")[0], 403)
        with self.assertRaises(urllib.error.HTTPError) as caught:  # pages too: a DNS-rebinding page names its host
            self.get("/chat/7", headers={"Host": "evil.example"})
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(self.post({"action": "join", "chat_id": 7, "messages": [3], "target": 999})[0], 400)

    def test_every_request_is_logged_at_trace(self):
        with self.assertLogs("kept.viewer", "TRACE") as logged:
            self.get("/status.json")
        self.assertRegex(logged.output[0], r"viewer: GET /status.json -> 200, \d+ (B|KB), \d+ ms")

    def test_block_changes_and_searches_are_logged(self):
        with self.assertLogs("kept.viewer", "INFO") as logged:
            self.post({"action": "join", "chat_id": 7, "messages": [3], "target": 10})
            self.post({"action": "undo", "chat_id": 7})
            self.get("/api/search?q=cats")
        text = "\n".join(logged.output)
        self.assertIn("viewer: join #0 onto #0 (after) in chat 7 -> joined 1 message", text)
        self.assertIn("undo in chat 7 -> undone", text)
        self.assertIn("viewer: search 'cats': 1 result", text)
        # every action is in the log however fast it was, not only the slow ones
        self.assertEqual(len([line for line in logged.output if "viewer: POST /api/blocks -> 200" in line]), 2)

    def test_a_change_while_the_archive_is_locked_says_busy(self):
        self.server.RequestHandlerClass.write_wait_ms = 100
        holder = archive.connect()
        holder.execute("BEGIN IMMEDIATE")  # a sync in the middle of a write
        try:
            status, result = self.post({"action": "join", "chat_id": 7, "messages": [3], "target": 10})
            self.assertEqual(status, 503)
            self.assertIn("busy", result["error"])
        finally:
            holder.rollback()
            holder.close()
            self.server.RequestHandlerClass.write_wait_ms = 15000

    def test_join_shows_a_block_at_the_drop_and_a_placeholder_that_jumps(self):
        status, result = self.post({"action": "join", "chat_id": 7, "messages": [3], "target": 10, "place": "after"})
        try:
            self.assertEqual((status, result["changed"], result["focus"]), (200, True, 10))
            body = self.seen("/chat/7")
            self.assertIn('<block kind="manual" members="10,3" first="10" last="10"', body)
            self.assertIn(f'<moved id="3" chat="7" container="{self.box(7)}" kind="manual" anchor="10"', body)  # to m10
            self.assertIsNotNone(self.cards_in("/chat/7")[3]["grip"])  # its handle
            self.assertIn('data-pos="10"', body)  # the member's card knows where its block stands
            self.assertEqual(body.count('id="m3"'), 1)  # shown once, inside the block
            # or opened right here (the placeholder's button, message-parts.js):
            card = json.loads(self.get("/api/card/7/3")[2])  # its card's data, fetched by the toggle
            self.assertIn("msg", card["attrs"]["class"])
            self.assertEqual(card["attrs"]["id"], "m3")
            with self.assertRaises(urllib.error.HTTPError):  # not in the archive: 404
                self.get("/api/card/7/999")
        finally:
            self.post({"action": "undo", "chat_id": 7})
        body = self.seen("/chat/7")
        self.assertNotIn("<block ", body)
        self.assertNotIn("<moved ", body)

    def test_cards_tinted_by_pending_and_failed_downloads(self):
        db = archive.connect()
        db.executemany(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at) VALUES (7, ?, ?, 'photo', 10, 'image/jpeg', 1, ?, 'now')",
            [(1, "P1", "pending"), (2, "P2", "pending"), (2, "F2", "failed")],
        )
        db.commit()
        try:
            body = self.seen("/chat/7")
            self.assertRegex(body, r'class="msg[^"]* download-pending" id="m1"')  # m1 is also deleted
            self.assertRegex(body, r'class="msg download-failed" id="m2"')  # a failure outweighs a pending file
            self.assertRegex(body, r'class="msg" id="m3"')
        finally:
            db.execute("DELETE FROM message_files WHERE unique_id IN ('P1', 'P2', 'F2')")
            db.commit()
            db.close()

    def test_tag_sidebar_and_filters(self):
        labels = [t["label"] for s in self.tags_view(self.seen("/chat/7"))["sections"] for t in s["tags"]]
        self.assertIn(
            '<span class="tag-icon">🎬</span><span class="tag-text">video</span>', labels
        )  # icons in a column
        self.assertIn('<span class="tag-icon">✏️</span><span class="tag-text">edited</span>', labels)
        self.assertIn('<span class="tag-icon">✍️</span><span class="tag-text">written directly</span>', labels)
        video = self.seen("/chat/7?tags=video")
        self.assertIn("a clip", video)
        self.assertNotIn("final about dogs", video)
        self.assertIn('class="active-filter"', self.head(video)["filter"])
        edited = self.seen("/chat/7?tags=edited")
        self.assertIn("final about dogs", edited)
        self.assertNotIn("a clip", edited)
        source = self.seen("/chat/7?tags=from:-1009")
        self.assertIn("lost repost", source)
        self.assertNotIn("popular post", source)
        self.assertIn("lost repost", self.seen("/chat/7?tags=from:-1009,deleted"))  # one tag: the first
        self.assertIn(
            f"/chat/{self.box(7)}?tags=edited",  # another tag switches, not adds
            [t["href"] for s in self.tags_view(video)["sections"] for t in s["tags"]],
        )
        self.assertIn("tags=from%3A-1009", source)  # sentinels and rail keep the filter

    def test_chat_page_has_its_own_status_line(self):
        head = self.head(self.seen("/chat/7"))  # its head draws it (chat-head.js)
        self.assertEqual(head["chat"], 7)
        self.assertIn("9 messages · 0 images · 1 video", head["status"]["line"])

    def test_errors_page_lists_failed_downloads_and_capture_errors(self):
        import sqlite3

        from kept.store import archive as _archive

        db = sqlite3.connect(_archive.path())
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "error, updated_at) VALUES (7, 2, 'BROKEN', 'photo', 2000000, 'image/jpeg', 1, 'failed', "
            "'TDLib error 400: FILE_REFERENCE_EXPIRED', '2026-12-14T01:00:00+00:00')"
        )
        db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail) "
            "VALUES (7, 6, 'https://flaky.example/', 'link_preview', 'https://flaky.example/', "
            "'2026-12-14T02:00:00+00:00', 'error', '500 Internal')"
        )
        db.commit()
        db.close()
        try:
            import json as _json

            self.assertIn("<kept-errors></kept-errors>", self.get("/errors")[2].decode())  # a component (D095)
            data = _json.loads(self.get("/api/errors")[2])
            self.assertEqual(len(data["failed"]), 1)
            failed = data["failed"][0]
            self.assertIn("FILE_REFERENCE_EXPIRED", failed["error"])
            self.assertEqual((failed["number"], failed["file"]), (0, "photo"))  # the message number; the file in words
            self.assertEqual([c["error"] for c in data["captures"]], ["500 Internal"])
            self.assertEqual(data["retry_chats"], [7])  # Retry now: one sync of chat 7
            self.assertEqual(self.bar(self.get("/")[2].decode())["problems"], 2)  # only what can still be fixed
            db2 = sqlite3.connect(_archive.path())
            db2.execute(
                "INSERT INTO download_recoveries (chat_id, message_id, unique_id, role, error, failed_at, "
                "recovered_at) VALUES (7, 2, 'HEALED', 'photo', 'File download has failed or was canceled', "
                "'2026-12-13T20:37:43+00:00', '2026-12-14T03:00:00+00:00')"
            )
            db2.commit()
            db2.close()
            data = _json.loads(self.get("/api/errors")[2])  # default: unrecovered only
            self.assertEqual((data["recovered_count"], data["recovered"]), (1, []))
            data = _json.loads(self.get("/api/errors?show=all")[2])
            self.assertEqual([r["was"] for r in data["recovered"]], ["File download has failed or was canceled"])
        finally:
            db = sqlite3.connect(_archive.path())
            db.execute("DELETE FROM message_files WHERE unique_id = 'BROKEN'")
            db.execute("DELETE FROM link_captures WHERE url = 'https://flaky.example/'")
            db.execute("DELETE FROM download_recoveries")
            db.commit()
            db.close()

    def test_log_problems_join_tracebacks(self):
        import tempfile

        from kept.core import log as logfile

        saved = logfile.LOG_FILE
        with tempfile.TemporaryDirectory() as tmp:
            logfile.LOG_FILE = Path(tmp) / "t.log"
            logfile.LOG_FILE.write_text(
                "\n".join(
                    [
                        "2026-12-14 01:00:00.000 INFO    kept: fine",
                        "2026-12-14 01:00:01.000 WARNING kept.sync: file photo failed",
                        "2026-12-14 01:00:02.000 ERROR   kept: command failed",
                        "Traceback (most recent call last):",
                        "  boom",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            try:
                problems = logfile.problems()
            finally:
                logfile.LOG_FILE = saved
        self.assertEqual([p[1] for p in problems], ["ERROR", "WARNING"])  # newest first, INFO left out
        self.assertIn("Traceback", problems[0][2])

    def test_pages_link_back_to_all_chats(self):
        self.assertIn("<kept-chat-head", self.get("/chat/7")[2].decode())  # its head draws the link (chat-head.js)
        for path in ("/message/7/2", f"/iv/{self.iv_id}"):
            self.assertIn('class="back" href="/"', self.get(path)[2].decode(), path)

    def test_the_status_follows_each_change_though_its_totals_are_kept(self):  # D113
        before = json.loads(self.get("/status.json")[2])["totals"]
        self.assertEqual(json.loads(self.get("/status.json")[2])["totals"], before)  # asked again: the same
        db = archive.connect()
        try:
            raw_messages.record(
                db,
                {
                    "@type": "message",
                    "id": 900 << 20,
                    "chat_id": 7,
                    "date": 1767300000,
                    "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                    "content": {"@type": "messageText", "text": {"text": "a new one"}},
                },
                "history",
            )
            db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                "status, sha256, error, updated_at) VALUES (7, ?, 'NEW', 'photo', 10, 'image/jpeg', 9, "
                "'failed', NULL, 'made-up', '2026-12-17T00:00:00')",
                (900 << 20,),
            )
            db.commit()
            after = json.loads(self.get("/status.json")[2])["totals"]
            self.assertEqual(after["messages"], before["messages"] + 1)  # a new message
            self.assertEqual(after["failed"], before["failed"] + 1)  # a file that failed
        finally:
            db.execute("DELETE FROM message_files WHERE unique_id = 'NEW'")
            for table in ("message_versions", "message_states", "messages"):
                db.execute(f"DELETE FROM {table} WHERE chat_id = 7 AND message_id = ?", (900 << 20,))
            db.execute("DELETE FROM message_search WHERE message_id = ?", (900 << 20,))
            db.commit()
            db.close()

    def test_chats_and_messages_are_linked_by_their_stable_ids(self):  # D111
        box = self.box(7)
        self.assertEqual(self.get(f"/chat/{box}")[0], 200)
        card = self.cards_in("/chat/7")
        some = next(iter(card.values()))
        self.assertEqual(some["container"], box)
        self.assertTrue(self.get(f"/message/{some['item']}")[0] == 200)  # a message's page by its item id
        with self.assertRaises(urllib.error.HTTPError) as caught:  # Telegram's chat id is not a page
            urllib.request.urlopen(self.base + "/chat/7")
        self.assertEqual(caught.exception.code, 404)

    def test_unknown_paths_are_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/nope")
        self.assertEqual(caught.exception.code, 404)

    def test_a_request_that_breaks_is_logged_and_answered(self):
        """Not a dropped connection the browser calls "Failed to fetch", with nothing in the log."""
        with (
            _mock.patch.object(viewer, "chat_list", side_effect=AttributeError("made-up")),
            self.assertLogs("kept.viewer", "ERROR") as logged,
            self.assertRaises(urllib.error.HTTPError) as caught,
        ):
            self.get("/api/list/chat/7")
        with caught.exception as answer:
            self.assertEqual(answer.code, 500)
            self.assertIn("AttributeError", json.loads(answer.read())["error"])
        self.assertIn("Traceback", logged.output[0])


class FirstConnectTest(unittest.TestCase):  # 2026-12-21: a run still ending as kept starts again
    def test_a_transient_error_is_tried_again_another_is_raised(self):
        import sqlite3

        busy = sqlite3.OperationalError("disk I/O error")
        made = object()
        with _mock.patch.object(archive, "connect", side_effect=[busy, busy, made]):
            self.assertIs(viewer._first_connect(sleep=lambda _: None), made)
        other = sqlite3.OperationalError("no such table: x")
        with _mock.patch.object(archive, "connect", side_effect=other), self.assertRaises(sqlite3.OperationalError):
            viewer._first_connect(sleep=lambda _: None)
        with (
            _mock.patch.object(archive, "connect", side_effect=[busy] * 3),
            self.assertRaises(sqlite3.OperationalError),
        ):
            viewer._first_connect(tries=3, sleep=lambda _: None)


if __name__ == "__main__":
    unittest.main()
