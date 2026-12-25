"""Generated tags over the viewer's test archive: membership and the filtered timeline."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, blocks, tags


class ParseTest(unittest.TestCase):
    def test_known_keys_only_without_duplicates(self):
        self.assertEqual(
            tags.parse("video,bogus,from:-1009,video,from-user:77,from:abc"), ["video", "from:-1009", "from-user:77"]
        )
        self.assertEqual(tags.parse(None), [])

    def test_filter_sql_requires_every_tag(self):
        sql, args = tags.filter_sql(["video", "deleted"], 7)
        self.assertEqual(sql.count(" AND l.message_id IN ("), 2)
        self.assertEqual(args, [7, 7, 7])


def links_message(message_id: int, text: str, preview_url: str | None = None) -> tuple[int, int, str]:
    content = {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}
    if preview_url:
        content["link_preview"] = {"url": preview_url}
    return 7, message_id, json.dumps({"content": content})


def add_facts(db: sqlite3.Connection) -> None:
    """The facts the tag queries read (facts.py), made from the test's latest_versions rows."""
    from kept.store import facts

    db.execute(f"CREATE TABLE message_facts (chat_id, message_id, version_no, derived, {', '.join(facts.COLUMNS)})")
    for chat_id, message_id, raw in db.execute("SELECT chat_id, message_id, raw FROM latest_versions").fetchall():
        found = facts.of({"id": message_id, "chat_id": chat_id, **json.loads(raw)})
        db.execute(
            f"INSERT INTO message_facts VALUES (?, ?, 1, ?, {', '.join('?' * len(facts.COLUMNS))})",
            (chat_id, message_id, facts.DERIVED, *(found[c] for c in facts.COLUMNS)),
        )


class LinkTagsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        tags.install(self.db)
        self.db.execute("CREATE TABLE latest_versions (chat_id, message_id, raw)")
        self.db.executemany(
            "INSERT INTO latest_versions VALUES (?, ?, ?)",
            [
                links_message(1, "see https://x.com/a/status/1"),
                links_message(2, "mirror fixupx.com/a/status/1 and mobile.twitter.com/b"),
                links_message(3, "https://www.youtube.com/watch?v=abc"),
                links_message(4, "short youtu.be/abc, shorts: https://m.youtube.com/shorts/xyz"),
                links_message(5, "no link, just netflix.com-ish words and x.community"),
                links_message(6, "photo", preview_url="https://music.youtube.com/watch?v=q"),
                links_message(7, "https://example.org/page"),
            ],
        )
        add_facts(self.db)

    def ids(self, key: str) -> list[int]:
        sql, n = tags.tag_sql(key)
        return sorted(r[0] for r in self.db.execute(sql, [7] * n))

    def test_sites_by_any_of_their_hosts(self):
        self.assertEqual(self.ids("twitter"), [1, 2])
        self.assertEqual(self.ids("youtube"), [3, 4, 6])

    def test_has_link(self):
        self.assertEqual(self.ids("link"), [1, 3, 4, 6, 7])  # bare hosts without an entity are not links

    def test_broken_link_until_a_later_capture_succeeds(self):
        self.db.execute(
            "CREATE TABLE link_captures (id INTEGER PRIMARY KEY, chat_id, message_id, url, kind, status, detail)"
        )
        self.db.executemany(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, status, detail) VALUES (7, ?, ?, ?, ?, ?)",
            [
                (7, "https://example.org/page", "link_preview", "unavailable", None),
                (1, "https://fixupx.com/a/status/1", "mirror_preview", "unavailable", None),
                (1, "https://fixupx.com/a/status/1", "mirror_preview", "ok", None),
                (3, "https://www.youtube.com/watch?v=abc", "instant_view", "unavailable", None),
                (4, "https://example.org/slow", "link_preview", "unavailable", "skipped after 3 tries: 500 Internal"),
            ],
        )
        self.assertEqual(self.ids("broken"), [7])  # not 4: it could not be asked, it may well be there


class HashtagTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        tags.install(self.db)
        self.db.execute("CREATE TABLE latest_versions (chat_id, message_id, raw)")

        def tagged(message_id, text, *spans, key="text"):
            entities = [{"offset": o, "length": n, "type": {"@type": "textEntityTypeHashtag"}} for o, n in spans]
            content = {key: {"text": text, "entities": entities}}
            return 7, message_id, json.dumps({"content": content})

        self.db.execute("CREATE TABLE block_members (chat_id, message_id, block_id, position)")  # the view (D111)
        self.db.execute("CREATE TABLE messages (chat_id, message_id, date, sender_id)")  # each its own second
        self.db.executemany("INSERT INTO messages VALUES (7, ?, ?, 'u')", [(i, i) for i in range(1, 5)])
        self.db.executemany(
            "INSERT INTO latest_versions VALUES (?, ?, ?)",
            [
                tagged(1, "день #Утро и #tea", (5, 5), (13, 4)),
                tagged(2, "🙂 #tea", (3, 4)),  # an emoji: two UTF-16 units before the tag
                tagged(3, "a caption #tea", (10, 4), key="caption"),
                tagged(4, "not marked #tea"),  # no entity: not a hashtag for Telegram
            ],
        )
        add_facts(self.db)

    def test_hashtags_from_entities(self):
        from kept.store import items

        marked = {
            "@type": "messageText",
            "text": {
                "text": "день #Утро и #tea",
                "entities": [
                    {"offset": 5, "length": 5, "type": {"@type": "textEntityTypeHashtag"}},
                    {"offset": 13, "length": 4, "type": {"@type": "textEntityTypeHashtag"}},
                ],
            },
        }
        self.assertEqual(items.item({"content": marked}).hashtags, ("утро", "tea"))  # Telegram's marks, lowercase
        sql, n = tags.tag_sql("hashtag:TEA")
        self.assertEqual(sorted(r[0] for r in self.db.execute(sql, [7] * n)), [1, 2, 3])

    def test_the_filters_read_the_facts_narrow_index(self):  # D113: not the wide rows
        import tempfile
        from pathlib import Path

        from kept.core import config
        from kept.store import archive

        saved = config.OUTPUT_DIR, config.DATA_DIR
        with tempfile.TemporaryDirectory() as tmp:
            config.OUTPUT_DIR = config.DATA_DIR = Path(tmp)
            try:
                db = archive.connect()
                try:
                    plan = " ".join(
                        r[3]
                        for r in db.execute("EXPLAIN QUERY PLAN " + tags.tag_sql("photo")[0].split(" UNION ")[0], (7,))
                    )
                    self.assertIn(f"COVERING INDEX {archive.FACTS_INDEX}", plan)
                finally:
                    db.close()
            finally:
                config.OUTPUT_DIR, config.DATA_DIR = saved

    def test_facts_made_by_an_older_build_are_made_again(self):  # D109: the table's columns changed
        with tempfile.TemporaryDirectory() as tmp:
            saved, config.OUTPUT_DIR = config.OUTPUT_DIR, Path(tmp)
            try:
                db = archive.connect()
                raw_messages.record(
                    db,
                    {
                        "@type": "message",
                        "id": 1 << 20,
                        "chat_id": 7,
                        "date": 1767225600,
                        "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
                        "content": {
                            "@type": "messageText",
                            "text": {
                                "text": "made-up #tea",
                                "entities": [{"offset": 8, "length": 4, "type": {"@type": "textEntityTypeHashtag"}}],
                            },
                        },
                    },
                    "history",
                )
                db.execute("DROP TABLE derived.message_facts")
                db.execute(
                    "CREATE TABLE derived.message_facts (chat_id, message_id, version_no, derived, "
                    "content_type, PRIMARY KEY (chat_id, message_id))"
                )  # an older build's
                db.commit()
                db.close()
                db = archive.connect()
                row = db.execute("SELECT kind, time, hashtags FROM message_facts").fetchone()
                db.close()
            finally:
                config.OUTPUT_DIR = saved
        self.assertEqual(tuple(row), ("text", 1767225600, ",tea,"))

    def test_joined_messages_carry_their_parts_hashtags(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved, config.OUTPUT_DIR = config.OUTPUT_DIR, Path(tmp)
            try:
                db = archive.connect()
                tags.install(db)
                for _, message_id, raw in self.db.execute("SELECT * FROM latest_versions"):
                    message = {"id": message_id, "chat_id": 7, "date": message_id, **json.loads(raw)}
                    raw_messages.record(db, message, "history")

                def plain(message_id, date):
                    return {
                        "id": message_id,
                        "chat_id": 7,
                        "date": date,
                        "content": {"@type": "messageText", "text": {"text": "x"}},
                    }

                raw_messages.record(db, plain(20, 300), "history")  # in a manual block with #tea message 1
                raw_messages.record(db, plain(30, 2), "history")  # sent in the same second as #tea message 2
                blocks.save(db, 7, {"blocks": [{"anchor": 1, "members": [1, 20]}], "separated": []})
                sql, n = tags.tag_sql("hashtag:tea")
                found = sorted(r[0] for r in db.execute(sql, [7] * n))
                db.close()
            finally:
                config.OUTPUT_DIR = saved
        self.assertEqual(found, [1, 2, 3, 20, 30])

    def test_sidebar_counts(self):  # on a real archive: counts runs every tag's query
        with tempfile.TemporaryDirectory() as tmp:
            saved, config.OUTPUT_DIR = config.OUTPUT_DIR, Path(tmp)
            try:
                db = archive.connect()
                tags.install(db)
                for _, message_id, raw in self.db.execute("SELECT * FROM latest_versions"):
                    message = {"id": message_id, "chat_id": 7, "date": message_id, **json.loads(raw)}
                    raw_messages.record(db, message, "history")
                found = {t["key"]: t["count"] for t in tags.counts(db, 7, []) if t["section"] == "Hashtags"}
                db.close()
            finally:
                config.OUTPUT_DIR = saved
        self.assertEqual(found, {"hashtag:tea": 3, "hashtag:утро": 1})


if __name__ == "__main__":
    unittest.main()
