"""Smart search: parsing words and filters into a query."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.sources.telegram import raw_messages
from kept.store import smart


class ParseTest(unittest.TestCase):
    def test_words_filters_and_exclusions(self):
        q = smart.parse('cats has:video site:x -is:deleted from:"Новости канал" in:Saved after:2026-01-01 -dogs')
        self.assertEqual(q.words, ["cats"])
        self.assertEqual(q.not_words, ["dogs"])
        self.assertEqual(q.tags, [("video", False), ("twitter", False), ("deleted", True)])
        self.assertEqual(q.sources, [("Новости канал", False)])
        self.assertEqual(q.chats, [("Saved", False)])
        self.assertEqual(q.after, "2026-01-01")

    def test_forwarded_is_not_direct_and_from_direct_is_direct(self):
        self.assertEqual(smart.parse("is:forwarded").tags, [("direct", True)])
        self.assertEqual(smart.parse("-is:forwarded from:direct").tags, [("direct", False), ("direct", False)])

    def test_urls_stay_words_and_mistakes_are_reported(self):
        q = smart.parse("https://x.com/a has:nothing before:soon")
        self.assertEqual(q.words, ["https://x.com/a"])
        self.assertEqual(
            q.problems,
            ["unknown filter has:nothing", "before:soon is not a date (YYYY-MM-DD) nor a time like 1M, 7d/d or now-2h"],
        )

    def test_relative_times_as_in_grafana(self):  # D226
        from datetime import datetime

        from kept.core import dates

        q = smart.parse("cats after:now-1M before:now/d")
        self.assertEqual((q.after, q.before, q.problems), ("now-1M", "now/d", []))  # kept as typed: stays relative
        self.assertEqual(smart.parse("after:now-1x").problems[0][:25], "after:now-1x is not a dat")
        now = datetime(2026, 3, 31, 15, 45, 30)  # a Tuesday
        at = lambda text, end=False: datetime.fromtimestamp(dates.moment(text, end, now))  # noqa: E731
        self.assertEqual(at("now"), now)
        self.assertEqual(at("now-1M"), datetime(2026, 2, 28, 15, 45, 30))  # by the calendar: no 31 February
        self.assertEqual(at("now-1y"), datetime(2025, 3, 31, 15, 45, 30))
        self.assertEqual(at("now-7d"), datetime(2026, 3, 24, 15, 45, 30))
        self.assertEqual(at("now-90m"), datetime(2026, 3, 31, 14, 15, 30))  # m: minutes, as Grafana's
        self.assertEqual(at("now+2h"), datetime(2026, 3, 31, 17, 45, 30))
        self.assertEqual(at("now-1M/M"), datetime(2026, 2, 1))  # since the first of last month
        self.assertEqual(at("now-1M/M", end=True), datetime(2026, 3, 1))  # before: to its end
        self.assertEqual(at("now/w"), datetime(2026, 3, 30))  # weeks start on Monday
        self.assertEqual(at("now/d", end=True), datetime(2026, 4, 1))
        self.assertEqual(at("now-1y/y"), datetime(2025, 1, 1))
        self.assertEqual(at("1M"), at("now-1M"))  # now and the minus implied
        self.assertEqual(at("-1M"), at("now-1M"))
        self.assertEqual(at("7d/d"), datetime(2026, 3, 24))
        self.assertEqual(at("+2h"), datetime(2026, 3, 31, 17, 45, 30))  # forward only when written
        self.assertEqual(at("/d"), datetime(2026, 3, 31))
        self.assertEqual(smart.parse("after:1M").after, "1M")
        for wrong in ("2026", "1", "M", "now-", "1MM", "/"):  # no unit, no number, nothing to round
            self.assertFalse(dates.valid_moment(wrong), wrong)
        self.assertEqual(at("2026-01-15"), datetime(2026, 1, 15))  # a date as before
        self.assertEqual(at("2026-01-15", end=True), datetime(2026, 1, 15))  # before:: that day's start, exclusive
        self.assertEqual(dates.moment(""), None)

    def test_source_by_the_chats_band(self):  # D227: source:telegram is every chat outside the other sources' bands
        import sqlite3
        from types import SimpleNamespace
        from unittest import mock

        sources = {"x": SimpleNamespace(band=(-900, -700)), "telegram": SimpleNamespace(band=None)}
        with mock.patch("kept.store.items.chat_sources", return_value=sources):
            q = smart.parse("cats source:Telegram -source:x source:mastodon")
            self.assertEqual(q.origins, [("telegram", False), ("x", True)])
            self.assertEqual(q.problems, ["source:mastodon: one of telegram, x"])
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE m (chat_id INTEGER, message_id INTEGER)")
            db.executemany("INSERT INTO m VALUES (?, 1)", [(7,), (-100,), (-800,)])
            pick = lambda text: [r[0] for r in db.execute(  # noqa: E731
                "SELECT chat_id FROM m WHERE 1" + smart.conditions(smart.parse(text))[0],
                smart.conditions(smart.parse(text))[1]).fetchall()]  # fmt: skip
            self.assertEqual(pick("source:telegram"), [7, -100])
            self.assertEqual(pick("source:x"), [-800])
            self.assertEqual(pick("-source:telegram"), [-800])

    def test_mine_and_editable_as_tdlib_decides(self):  # D228: TDLib's can_edit_message, as far as the archive knows
        import json
        import sqlite3
        import time

        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE messages (chat_id, message_id, date, is_outgoing)")
        db.execute("CREATE TABLE message_facts (chat_id, message_id, kind, forwarded)")
        db.execute("CREATE TABLE chats (chat_id, kind, raw)")
        db.execute("CREATE TABLE message_events (chat_id, message_id, event)")
        pin = json.dumps({"permissions": {"can_pin_messages": True}})
        db.executemany("INSERT INTO chats VALUES (?, ?, ?)", [(1, "saved", "{}"), (2, "private", "{}"),
            (3, "channel", "{}"), (4, "supergroup", "{}"), (5, "supergroup", pin), (6, "x-posts", "{}")])  # fmt: skip
        old, new = int(time.time()) - 30 * 86400, int(time.time()) - 3600
        rows = [  # chat, message, date, yours, kind, forwarded
            (1, 1, old, 1, "text", 0),  # Saved Messages: any time
            (1, 2, old, 1, "text", 1),  # a forward: never
            (1, 3, old, 1, "sticker", 0),  # nothing to edit
            (2, 4, old, 1, "text", 0),  # a private chat: too old
            (2, 5, new, 1, "photo", 0),  # within two days
            (2, 6, new, 0, "text", 0),  # theirs
            (3, 7, old, 1, "video", 0),  # your channel's post: any time
            (4, 8, old, 1, "text", 0),  # a supergroup where you may not pin: too old
            (5, 9, old, 1, "text", 0),  # members may pin: any time
            (6, 10, new, 1, "text", 0),  # an X archive's post: yours, not Telegram's
            (1, 11, old, 1, "text", 0),  # deleted in Telegram: gone (Q254)
        ]
        db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?)", [r[:4] for r in rows])
        db.executemany("INSERT INTO message_facts VALUES (?, ?, ?, ?)", [(r[0], r[1], r[4], r[5]) for r in rows])
        db.execute("INSERT INTO message_events VALUES (1, 11, 'deleted')")

        def pick(text):
            sql, args = smart.conditions(smart.parse(text))
            return [r[0] for r in db.execute(f"SELECT message_id FROM messages m WHERE 1{sql} ORDER BY 1", args)]

        self.assertEqual(pick("is:editable"), [1, 5, 7, 9])
        self.assertEqual(pick("is:mine"), [1, 2, 3, 4, 5, 7, 8, 9, 10, 11])
        self.assertEqual(pick("is:mine -is:editable"), [2, 3, 4, 8, 10, 11])

    def test_hashtags_are_filters(self):
        q = smart.parse("#Утро -#tea beans")
        self.assertEqual(q.tags, [("hashtag:утро", False), ("hashtag:tea", True)])
        self.assertEqual(q.words, ["beans"])

    def test_fts_quotes_safely(self):
        self.assertEqual(smart.fts(['a"b', "c"]), '"a""b" "c"*')
        self.assertEqual(smart.fts(["x", "y"], prefix_last=False, joiner=" OR "), '"x" OR "y"')

    def test_quote_for_the_search_box(self):
        self.assertEqual(smart.quote("Saved Messages"), '"Saved Messages"')
        self.assertEqual(smart.quote("Новости"), "Новости")


def message(number: int, text: str) -> dict:
    return {"@type": "message", "id": number, "chat_id": 7, "date": 1767225600 + number, "edit_date": 0,
            "is_outgoing": True, "sender_id": {"@type": "messageSenderUser", "user_id": 7},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}}  # fmt: skip


class WordFormsTest(unittest.TestCase):  # D184, Q188: a word found in its other forms, quoted ones as written
    def test_a_word_comes_back_to_what_its_forms_share(self):
        stems = {w: smart.stem(w) for w in ("проект", "проекта", "проектов", "дизайну", "кот", "videos", "glass")}
        self.assertEqual(
            stems,
            {"проект": "проект", "проекта": "проект", "проектов": "проект", "дизайну": "дизайн",
             "кот": "кот", "videos": "video", "glass": "glass"},
        )  # fmt: skip

    def test_quoted_words_stay_as_written_and_short_ones_whole(self):
        q = smart.parse('проекта "дизайну" кот dog')
        self.assertEqual(smart.fts(q.words, exact=q.exact), '"проект"* "дизайну" "кот" "dog"*')
        self.assertEqual(smart.highlights(q), smart.Marks(starts=["проект", "dog"], words=["дизайну", "кот"]))

    def test_words_that_say_nothing_alone_are_not_marked(self):  # "it highlights irrelevant parts" (2026-12-22)
        q = smart.parse("woman post this and wonder dawn of civilization")
        self.assertEqual(smart.highlights(q).starts, ["woman", "post", "wonder", "dawn", "civilization"])
        only = smart.highlights(smart.parse("this and that"))  # nothing but them: kept
        self.assertEqual(only, smart.Marks(starts=["this", "that"], words=["and"]))
        pattern = smart.mark_pattern(smart.Marks(starts=["civiliz"], words=["of"]))
        marked = pattern.findall("dawn of civilizations, offers of peace")
        self.assertEqual(marked, ["of", "civilizations", "of"])  # "of" whole: not "offers"

    def test_the_forms_are_found_in_the_archive(self):
        import tempfile

        from kept.core import config
        from kept.store import archive

        with tempfile.TemporaryDirectory() as folder:
            saved = config.OUTPUT_DIR, config.DATA_DIR
            config.OUTPUT_DIR = config.DATA_DIR = Path(folder)
            try:
                db = archive.connect()
                for n, text in enumerate(("про проект", "нет проекта", "много проектов", "проектинг"), 1):
                    raw_messages.record(db, message(n, text), "history")
                db.commit()
                found = lambda text: sorted(m for _, m in smart.find(db, smart.parse(text)).keys)  # noqa: E731
                self.assertEqual(found("проект"), [1, 2, 3, 4])  # every form, and words it begins
                self.assertEqual(found('"проект"'), [1])  # quoted: as written
                db.close()
            finally:
                config.OUTPUT_DIR, config.DATA_DIR = saved

    def test_a_passage_shows_around_the_words_marked(self):
        text = "начало " * 60 + "про проекты и прочее " + "конец " * 60
        shown = smart.passage_snippet(text, smart.Marks(["проект"], []))
        self.assertIn(f"{smart.MARK_START}проекты{smart.MARK_END}", shown)
        self.assertTrue(shown.startswith("…") and shown.endswith("…"))
        self.assertLessEqual(len(shown), smart.PASSAGE_SHOWN + 2 + 4)


class SearchOrderTest(unittest.TestCase):  # D186, D188: from: is the sender too; the words together come first
    def setUp(self):
        import tempfile

        from kept.core import config
        from kept.store import archive

        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.execute("INSERT INTO chats VALUES (-1005550009, 'channel', 'Made-up Channel', '[]', '{}', 'now')")
        own = message(1, "knock twice on the green door")  # the channel's own post: its sender is the channel
        own.update(chat_id=-1005550009, sender_id={"@type": "messageSenderChat", "chat_id": -1005550009})
        raw_messages.record(self.db, own, "history")
        raw_messages.record(self.db, message(2, "green paint, and a door for the night"), "history")
        raw_messages.record(self.db, message(3, "a note"), "history")
        self.db.commit()

    def tearDown(self):
        from kept.core import config

        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def found(self, text: str) -> list[int]:
        return [m for _, m in smart.find(self.db, smart.parse(text)).keys]

    def test_from_finds_what_a_chat_wrote_itself(self):
        self.assertEqual(self.found('from:"Made-up Channel"'), [1])
        self.assertEqual(self.found("from:-1005550009"), [1])
        self.assertEqual(sorted(self.found('-from:"Made-up Channel"')), [2, 3])

    def test_the_words_together_come_first(self):
        self.assertEqual(self.found("green door"), [1, 2])  # side by side before further apart
        self.assertEqual(self.found("door green"), [1, 2])  # together in any order


class OwnTagTerm(unittest.TestCase):
    def test_tag_term_finds_own_tags(self):
        q = smart.parse("cats tag:Read_Later -tag:done")
        self.assertEqual(q.tags, [("tag:read_later", False), ("tag:done", True)])
        self.assertEqual(q.words, ["cats"])


class FileTypesTest(unittest.TestCase):  # Q120: has:document, has:audio, has:file, type:pdf
    def setUp(self):
        import tempfile

        from kept.core import config
        from kept.sources.telegram import raw_messages
        from kept.store import archive

        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

        def message(n, content_type, text=""):
            content = {
                "@type": content_type,
                "text": {"@type": "formattedText", "text": text or f"m{n}", "entities": []},
            }
            raw_messages.record(
                self.db,
                {
                    "@type": "message",
                    "id": n << 20,
                    "chat_id": 7,
                    "date": 1767225600 + n,
                    "sender_id": {"@type": "messageSenderChat", "chat_id": 7},
                    "content": content,
                },
                "history",
            )

        message(1, "messageDocument")
        message(2, "messageText")  # a link preview holding a zip, kept
        message(3, "messageAudio")
        message(4, "messageText")  # nothing
        for n, role, mime, sha in (
            (1, "document.document", "application/pdf", None),
            (2, "link_preview.type.document.document", "application/x-zip-compressed", "aa"),
            (3, "audio.audio", "audio/mpeg", None),
        ):
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                "status, sha256, updated_at) VALUES (7, ?, ?, ?, 3, ?, 1, ?, ?, 'now')",
                (n << 20, f"U{n}", role, mime, "stored" if sha else "pending", sha),
            )
        self.db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) "
            "VALUES ('aa', 3, 'application/zip', '.zip', 'inline', x'00', 'now')"
        )
        self.db.commit()

    def tearDown(self):
        from kept.core import config

        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def found(self, text):
        return sorted(m >> 20 for _, m in smart.find(self.db, smart.parse(text)).keys)

    def test_kinds_and_types_of_files(self):
        self.assertEqual(self.found("has:document"), [1, 2])  # the message's own, and one in its preview
        self.assertEqual(self.found("has:audio"), [3])
        self.assertEqual(self.found("has:file"), [1, 2, 3])
        self.assertEqual(self.found("-has:file"), [4])
        self.assertEqual(self.found("type:pdf"), [1])  # by its MIME type (not stored yet)
        self.assertEqual(self.found("type:.zip"), [2])  # by the stored file's extension
        self.assertEqual(self.found("type:mp3"), [3])  # audio/mpeg
        self.assertEqual(self.found("-type:pdf has:file"), [2, 3])
        self.assertEqual(smart.parse("type:p/df").problems, ["type:p/df is not a file extension (pdf, zip, mp3...)"])


class SeenTest(unittest.TestCase):  # Q119, D105: where the words were found
    def setUp(self):
        import tempfile

        from kept.core import config
        from kept.store import archive, versions

        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.versions = versions

        def record(n, content):
            raw_messages.record(
                self.db,
                {
                    "@type": "message",
                    "id": n << 20,
                    "chat_id": 7,
                    "date": 1767225600 + n,
                    "sender_id": {"@type": "messageSenderChat", "chat_id": 7},
                    "content": content,
                },
                "history",
            )

        text = lambda words: {"@type": "formattedText", "text": words, "entities": []}  # noqa: E731
        record(1, {"@type": "messageText", "text": text("made-up cats here")})
        record(
            2,
            {
                "@type": "messageVoiceNote",
                "caption": text(""),
                "voice_note": {
                    "speech_recognition_result": {"@type": "speechRecognitionResultText", "text": "cats said aloud"}
                },
            },
        )  # Telegram's own transcript
        record(3, {"@type": "messagePhoto", "caption": text("a sign")})
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, 'U3', 'photo', 3, 'image/jpeg', 1, 'stored', 'bb', "
            "'now')",
            (3 << 20,),
        )
        self.db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, producer, strength, version, status, value, "
            "made_at) VALUES ('file', 'bb', 'ocr', 'windows', 1, '1', 'ok', 'cats crossing', 'now')"
        )  # read in its picture
        versions.reindex(self.db, 7, 3 << 20)
        self.db.commit()

    def tearDown(self):
        from kept.core import config

        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def found(self, text):
        return sorted(m >> 20 for _, m in smart.find(self.db, smart.parse(text)).keys)

    def test_where_the_words_were_found(self):
        hits = smart.find(self.db, smart.parse("cats"))
        self.assertEqual(
            {m >> 20: where for (_, m), where in hits.seen.items()}, {1: ["text"], 2: ["transcript"], 3: ["ocr"]}
        )
        self.assertEqual(self.found("cats seen:ocr"), [3])
        self.assertEqual(self.found("cats seen:speech"), [2])  # an alias of transcript
        self.assertEqual(self.found("cats seen:text seen:ocr"), [1, 3])
        self.assertEqual(self.found("cats -seen:ocr"), [1, 2])
        self.assertEqual(self.found("sign seen:ocr"), [])  # the caption is its own text, not the picture's

    def test_mistakes_are_said(self):
        self.assertIn("seen: says where to look for words: add the words", smart.parse("seen:ocr").problems)
        self.assertTrue(smart.parse("cats seen:nose").problems[0].startswith("seen:nose: one of text, "))

    def test_an_older_one_column_index_is_made_again(self):
        from kept.store import archive

        self.db.execute("DROP TABLE derived.message_search")
        self.db.execute(
            "CREATE VIRTUAL TABLE derived.message_search USING fts5(text, chat_id UNINDEXED, message_id UNINDEXED)"
        )  # as an older build made it, empty
        self.db.commit()
        self.db.close()
        self.db = archive.connect()  # the next start
        columns = [r[1] for r in self.db.execute("PRAGMA derived.table_info(message_search)")]
        self.assertEqual(columns, [*archive.search_columns(), "chat_id", "message_id"])
        self.assertEqual(self.found("cats seen:ocr"), [3])  # filled again at once

    def test_a_new_kind_without_texts_is_added_empty_and_the_rest_carried_over(self):
        from unittest import mock

        from kept.store import archive

        columns = [c for c in archive.search_columns() if c != "translation"]
        kept = ", ".join([*columns, "chat_id", "message_id"])
        self.db.execute("ALTER TABLE derived.message_search RENAME TO before")
        self.db.execute(
            f"CREATE VIRTUAL TABLE derived.message_search USING fts5({', '.join(columns)}, chat_id UNINDEXED, "
            "message_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2')"
        )  # as the build before translation made it
        self.db.execute(f"INSERT INTO derived.message_search (rowid, {kept}) SELECT rowid, {kept} FROM before")
        self.db.execute("DROP TABLE derived.before")
        self.db.commit()
        self.db.close()
        with mock.patch.object(archive, "rebuild_search", side_effect=AssertionError("read every message again")):
            self.db = archive.connect()  # the next start: no translation kept yet
        columns = [r[1] for r in self.db.execute("PRAGMA derived.table_info(message_search)")]
        self.assertEqual(columns, [*archive.search_columns(), "chat_id", "message_id"])
        self.assertEqual(self.found("cats"), [1, 2, 3])
        self.assertEqual(self.found("cats seen:ocr"), [3])


if __name__ == "__main__":
    unittest.main()
