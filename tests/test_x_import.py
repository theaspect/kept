"""Importing X data exports (D115): reading one, importing it beside the Telegram chats, merging several whatever
their order without losing anything. Made-up exports (x_export.py) in a temporary data folder."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import x_export as fx
from kept.core import config
from kept.sources.x import importer, posts
from kept.sources.x.export import Export
from kept.store import archive, chat_settings, items

T2020, T2021, T2025, T2026 = 1577880000, 1609502400, 1735700000, 1767236400  # made-up times
OLD = "1234567"  # an id from before late 2010: no time in it
PHOTO, REPLY, REPOST, ALBUM = (fx.snowflake(T2020 + i) for i in (1, 2, 3, 4))
GONE = fx.snowflake(T2021)  # in the older export only: deleted on X since
PNG = b"\x89PNG\r\n\x1a\n" + b"made-up picture" * 10


def posts_of(edited: bool = False) -> list[dict]:
    first = "a made-up post #tea https://t.co/aaa" if not edited else "a made-up post, edited #tea https://t.co/aaa"
    return [
        fx.tweet(
            OLD,
            1230000000,
            first,
            urls=[("https://t.co/aaa", "https://example.com/a", "example.com/a")],
            hashtags=["tea"],
            likes=9 if edited else 3,
        ),
        fx.tweet(PHOTO, T2020 + 1, "look https://t.co/media", media=[("photo", "Pic1.png")]),
        fx.tweet(REPLY, T2020 + 2, "@someone and more", reply_to=PHOTO, reply_user=fx.ACCOUNT),
        fx.tweet(REPOST, T2020 + 3, "RT @other: made-up words of another"),
        fx.tweet(ALBUM, T2020 + 4, "two https://t.co/media", media=[("photo", "Pic2.png"), ("photo", "Pic3.png")]),
    ]


LIKES = [
    {
        "tweetId": fx.snowflake(T2021 + 5),
        "fullText": "a liked made-up post",
        "expandedUrl": "https://twitter.com/i/web/status/1",
    }
]
CONVERSATION = {
    "conversationId": "1111-2222",
    "messages": [
        {
            "messageCreate": {
                "id": fx.snowflake(T2021 + 10),
                "senderId": "2222",
                "recipientId": fx.ACCOUNT,
                "text": "hello there",
                "createdAt": "2021-01-01T12:00:10.000Z",
                "urls": [],
                "mediaUrls": [],
            }
        },
        {
            "messageCreate": {
                "id": fx.snowflake(T2021 + 20),
                "senderId": fx.ACCOUNT,
                "recipientId": "2222",
                "text": "hi back",
                "createdAt": "2021-01-01T12:00:20.000Z",
                "urls": [],
                "mediaUrls": [],
            }
        },
    ],
}
MEDIA = {f"{PHOTO}-Pic1.png": PNG, f"{ALBUM}-Pic2.png": PNG + b"2", f"{ALBUM}-Pic3.png": PNG + b"3"}


class XImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.row_factory = sqlite3.Row

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def export(self, name: str, generated: int, edited: bool = False, with_gone: bool = False) -> Path:
        tweets = posts_of(edited) + ([fx.tweet(GONE, T2021, "a post deleted later")] if with_gone else [])
        return fx.make(Path(self.tmp.name) / name, generated, tweets, LIKES, [CONVERSATION], media=MEDIA)

    def run_import(self, path: Path) -> dict:
        with Export(path) as export:
            return importer.Importer(self.db, export, say=lambda *_: None).run()

    def latest(self, x_id: str) -> dict:
        posts_chat, _ = posts.chat_ids(
            1 if False else self.db.execute("SELECT source_no FROM sources WHERE kind = 'x'").fetchone()[0]
        )
        row = self.db.execute(
            "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?",
            (posts_chat, posts.message_id_of(x_id)),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def test_an_export_is_read_without_importing_it(self):
        with Export(self.export("a.zip", T2026)) as export:
            found = export.summary()
        self.assertEqual(found["posts"], {"posts": 3, "replies": 1, "reposts": 1})
        self.assertEqual(
            (found["likes"], found["conversations"], found["messages"], found["media_files"]), (1, 1, 2, 3)
        )
        self.assertEqual(found["first"], 1230000000)

    def test_posts_likes_and_messages_come_in_beside_telegram(self):
        counts = self.run_import(self.export("a.zip", T2026))
        self.assertEqual(counts["posts new"], 5)
        self.assertEqual(counts["files stored"], 3)
        titles = {r["kind"]: r["title"] for r in self.db.execute("SELECT kind, title FROM chats")}
        self.assertEqual(titles["x-posts"], "X · @someone")
        self.assertEqual(titles["x-dm"], "X · @someone ↔ user 2222")
        first = self.latest(OLD)
        body = items.body(first, lambda key: None)
        self.assertEqual(body["text"]["text"], "a made-up post #tea example.com/a")  # links as X shows them
        kinds = {e["type"]: e for e in body["text"]["entities"]}
        self.assertEqual(kinds["TextUrl"]["url"], "https://example.com/a")
        self.assertEqual(items.item(first).hashtags, ("tea",))
        reply = items.item(self.latest(REPLY))
        self.assertEqual(reply.reply.id, posts.message_id_of(PHOTO))  # a thread of one's own
        repost = items.item(self.latest(REPOST))
        self.assertEqual((repost.forward.name, repost.text), ("@other", "made-up words of another"))
        album = items.body(self.latest(ALBUM), lambda key: f"/media/{key}")
        self.assertEqual(
            [f["url"] for f in album["files"]], [f"/media/x:{ALBUM}-Pic2.png", f"/media/x:{ALBUM}-Pic3.png"]
        )
        stored = self.db.execute("SELECT count(*) FROM message_files WHERE status = 'stored' AND role = 'x.photo'")
        self.assertEqual(stored.fetchone()[0], 3)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM message_versions WHERE content_type = 'xdm'").fetchone()[0], 2
        )
        self.assertNotIn(posts.chat_ids(1)[0], chat_settings.loaded_chats(self.db))  # never a Telegram sync's
        self.assertEqual(items.source_of_chat(posts.chat_ids(1)[0]), "x")

    def test_an_imported_chat_shows_as_an_import(self):
        from kept.viewer import viewer

        self.run_import(self.export("a.zip", T2026))
        chat = posts.chat_ids(1)[0]
        self.db.commit()
        a = viewer.Archive(archive.path())
        try:
            self.assertIn(">X</span>", a.avatar(chat))  # "X · @someone": X, not "X·"
            badge = viewer.chat_badge(a, {"chat_id": chat, "syncing": True})
            self.assertEqual(badge, [("syncing", "● importing now")])  # no Telegram coverage for an export
            self.assertNotIn("coverage unknown", viewer.coverage_line(a, chat))
        finally:
            a.db.close()
        self.assertEqual(viewer.live_word(7), "● syncing now")

    def test_a_post_opens_on_x_and_shows_its_own_number(self):
        post = {"@source": "x", "kind": "post", "x_id": "1111111111111111111", "record": {}}
        self.assertEqual(
            items.message_link(post),
            {"number": "1111111111111111111", "site": "X", "href": "https://x.com/i/web/status/1111111111111111111"},
        )
        like = {**post, "kind": "like"}
        self.assertTrue(items.message_link(like)["href"].endswith("/status/1111111111111111111"))
        self.assertEqual(items.message_link({**post, "kind": "dm"})["href"], "")  # no public address
        self.assertEqual(
            items.message_link({"@type": "message", "chat_id": 1111, "id": 1048576}),
            {"number": "1", "href": "", "site": "Telegram"},
        )  # each source its own target
        self.assertEqual(
            items.message_link({"@type": "message", "chat_id": -1001111111111, "id": 2 << 20})["href"],
            "https://t.me/c/1111111111/2",
        )

    def test_the_import_reads_hears_and_indexes_its_chats(self):
        from unittest import mock

        from kept.core import registry
        from kept.sources.x import imports_page

        path = self.export("a.zip", T2026)
        with mock.patch.object(registry, "steps", return_value=[]) as asked, mock.patch("builtins.print"):
            imports_page.import_command([str(path)])  # no step can run here: said, and nothing run
        chats = {call.args[1]: call.args[2] for call in asked.call_args_list}
        self.assertEqual(chats[posts.chat_ids(1)[0]], "X · @someone")  # every source as Telegram (2026-12-18)
        with mock.patch.object(registry, "steps") as asked, mock.patch("builtins.print"):
            imports_page.import_command([str(path), "--no-steps"])
        asked.assert_not_called()

    def test_the_same_export_again_changes_nothing(self):
        path = self.export("a.zip", T2026)
        self.run_import(path)
        before = self.db.execute("SELECT count(*) FROM message_versions").fetchone()[0]
        again = self.run_import(path)
        self.assertEqual(again.get("posts new", 0) + again.get("posts changed", 0), 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_versions").fetchone()[0], before)

    def test_exports_merge_whatever_their_order_and_lose_nothing(self):
        newer = self.export("newer.zip", T2026, edited=True)  # the post edited, the deleted one gone
        older = self.export("older.zip", T2025, with_gone=True)
        self.run_import(newer)
        self.run_import(older)  # the older one after it
        self.assertIn("edited", items.item(self.latest(OLD)).text)  # the newer text stays the latest
        earlier = self.db.execute("SELECT details FROM message_events WHERE event = 'x_earlier_content'").fetchall()
        self.assertEqual(len(earlier), 1)  # the older text kept beside it
        self.assertNotIn("edited", json.loads(earlier[0][0])["raw"]["record"]["full_text"])
        numbers = json.loads(
            self.db.execute(
                "SELECT state FROM message_states WHERE message_id = ? ORDER BY id DESC LIMIT 1",
                (posts.message_id_of(OLD),),
            ).fetchone()[0]
        )
        self.assertEqual(numbers["likes"], 9)  # the older export's 3 never over the newer 9
        gone = self.latest(GONE)
        self.assertIsNotNone(gone)  # only the older export had it: kept
        seen = self.db.execute(
            "SELECT first_seen, last_seen FROM import_items WHERE message_id = ?", (posts.message_id_of(GONE),)
        ).fetchone()
        self.assertLess(seen[1], self.db.execute("SELECT max(generated_at) FROM imports").fetchone()[0])
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 2)

    def test_the_import_page_looks_into_an_export_before_importing_it(self):
        from kept.core import registry

        path = self.export("a.zip", T2026)
        from kept.viewer import viewer

        look = viewer.module_route("GET", "/api/x/preview")
        first = look(self.db, {"path": str(path)})
        self.assertEqual((first["new"]["posts"], first["new"]["likes"], first["earlier"]), (5, 1, []))
        self.run_import(path)
        again = look(self.db, {"path": str(path)})
        self.assertEqual(
            (again["new"], [e["file"] for e in again["earlier"]]), ({"posts": 0, "likes": 0, "messages": 0}, ["a.zip"])
        )  # nothing new: imported before
        with self.assertRaises(registry.Refused):
            look(self.db, {"path": str(Path(self.tmp.name) / "missing.zip")})
        not_an_export = Path(self.tmp.name) / "other.zip"
        import zipfile

        with zipfile.ZipFile(not_an_export, "w") as z:
            z.writestr("readme.txt", "made-up")
        with self.assertRaises(registry.Refused):
            look(self.db, {"path": str(not_an_export)})

    def test_ids_hold_in_a_browser_and_keep_the_order(self):
        ids_ = [posts.message_id_of(OLD), posts.message_id_of(PHOTO), posts.message_id_of(REPLY)]
        self.assertEqual(ids_, sorted(ids_))
        self.assertTrue(all(i < 2**53 for i in ids_))
        self.assertLess(min(posts.chat_ids(1)), -(10**15))  # far below any Telegram chat
        self.assertGreater(min(posts.chat_ids(1)), -(2**53))


if __name__ == "__main__":
    unittest.main()
