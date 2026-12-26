"""Relinking the user's messages (D229): the link rule, the new text with its formatting moved, and a run against a
made-up Telegram that skips what changed or cannot be edited, logs each edit, tags it, and puts it back."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, urls
from kept.sources.telegram import relink
from kept.sources.telegram.tdjson import TdError


def entity(kind: str, offset: int, length: int, **extra) -> dict:
    return {"@type": "textEntity", "offset": offset, "length": length, "type": {"@type": kind, **extra}}


def text_of(text: str, *entities: dict) -> dict:
    return {"@type": "formattedText", "text": text, "entities": list(entities)}


class LinkRuleTest(unittest.TestCase):
    def test_x_posts_move_to_fixupx_and_trackers_go(self):
        self.assertEqual(urls.relinked("https://x.com/someone/status/1111?t=AbC_1&s=52"),
                         "https://fixupx.com/someone/status/1111")  # fmt: skip
        self.assertEqual(urls.relinked("https://mobile.twitter.com/someone/status/1111/photo/1"),
                         "https://fixupx.com/someone/status/1111/photo/1")  # fmt: skip
        self.assertEqual(urls.relinked("x.com/i/status/1111?s=20"), "fixupx.com/i/status/1111")  # no scheme stays so
        self.assertEqual(urls.relinked("https://x.com/someone/status/1111?AB=madeUp_1&s=52"),
                         "https://fixupx.com/someone/status/1111")  # a share tag under any name: a post needs no query  # fmt: skip
        self.assertEqual(urls.relinked("https://x.com/someone?s=21&t=x"), "https://x.com/someone")  # a profile: x.com
        self.assertEqual(urls.relinked("https://x.com/search?q=cats&s=1"), "https://x.com/search?q=cats")
        self.assertEqual(urls.relinked("https://youtu.be/abc?si=xyz&t=30"), "https://youtu.be/abc?t=30")
        self.assertEqual(urls.relinked("https://example.com/a?utm_source=tg#part"), "https://example.com/a#part")
        self.assertEqual(urls.relinked("https://www.instagram.com/p/abc/?igsh=1"), "https://www.instagram.com/p/abc/")
        same = "https://example.com/a?b=1&c=%20"
        self.assertIs(urls.relinked(same), same)  # nothing to change: exactly as written
        self.assertEqual(
            urls.relinked("https://fixupx.com/someone/status/1111"), "https://fixupx.com/someone/status/1111"
        )


class NewTextTest(unittest.TestCase):
    def test_entities_move_by_utf16_units_and_formatting_stretches(self):
        link = "https://x.com/someone/status/1111?s=20"
        text = f"😀 see {link} and https://example.com/a"
        start = 2 + 5  # "😀" is two UTF-16 units, then " see "
        old = text_of(
            text,
            entity("textEntityTypeBold", 0, start + len(link)),  # bold from the start over the link
            entity("textEntityTypeUrl", start, len(link)),
            entity("textEntityTypeUrl", start + len(link) + 5, len("https://example.com/a")),
            entity("textEntityTypeTextUrl", 0, 2, url="https://example.com/b?utm_medium=x"),
        )
        new = relink.relink_text(old)
        assert new is not None
        short = "https://fixupx.com/someone/status/1111"
        self.assertEqual(new["text"], f"😀 see {short} and https://example.com/a")
        bold, url, other, hidden = new["entities"]
        self.assertEqual((bold["offset"], bold["length"]), (0, start + len(short)))
        self.assertEqual((url["offset"], url["length"]), (start, len(short)))
        self.assertEqual(other["offset"], start + len(short) + 5)  # moved by what the link lost
        self.assertEqual(hidden["type"]["url"], "https://example.com/b")
        self.assertEqual(len(old["entities"][1]["type"]), 1)  # the archive's copy is untouched
        self.assertIsNone(
            relink.relink_text(text_of("plain https://example.com/a", entity("textEntityTypeUrl", 6, 21)))
        )

    def test_formatting_across_a_links_edge_is_left_alone(self):
        link = "https://x.com/someone/status/1111?s=20"
        crossing = text_of(link + " tail", entity("textEntityTypeUrl", 0, len(link)),
                           entity("textEntityTypeItalic", 10, len(link)))  # fmt: skip
        with self.assertRaises(relink.Overlap):
            relink.relink_text(crossing)
        self.assertIsNone(
            relink.change_of({"chat_id": 1, "id": 2, "content": {"@type": "messageText", "text": crossing}})
        )

    def test_a_caption_and_a_texts_preview_options(self):
        link = "https://x.com/someone/status/1111?t=a"
        photo = {"chat_id": 5, "id": 6, "content": {"@type": "messagePhoto", "show_caption_above_media": True,
                 "caption": text_of(link, entity("textEntityTypeUrl", 0, len(link)))}}  # fmt: skip
        change = relink.change_of(photo)
        assert change is not None
        self.assertEqual((change.field, change.caption_above, change.preview), ("caption", True, None))
        message = {"chat_id": 5, "id": 7, "content": {"@type": "messageText",
                   "text": text_of(link, entity("textEntityTypeUrl", 0, len(link))),
                   "link_preview_options": {"@type": "linkPreviewOptions", "url": link, "show_above_text": True}}}  # fmt: skip
        change = relink.change_of(message)
        assert change is not None
        self.assertEqual(change.preview["url"], "https://fixupx.com/someone/status/1111")
        self.assertTrue(change.preview["show_above_text"])


class LinkInKeptTest(unittest.TestCase):
    def test_a_messages_page_in_kept(self):
        from kept.store import archive

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "OUTPUT_DIR", Path(folder)):
            db = archive.connect()
            try:
                db.execute("PRAGMA foreign_keys = OFF")
                db.execute(
                    "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, first_seen_at) "
                    "VALUES (7, 9, 0, 'user:1111', 1, 'now')"
                )
                db.commit()
                change = relink.Change(7, 9, "text", text_of("a"), text_of("b"))
                first = relink._link(db, change)
                self.assertRegex(first, r"^http://localhost:\d+/message/\d+$")
                self.assertEqual(relink._link(db, change), first)  # the same page each time
            finally:
                db.close()


class DeletedTest(unittest.TestCase):
    def test_a_message_telegram_no_longer_has_is_recorded_deleted_once(self):
        from kept.store import archive

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "OUTPUT_DIR", Path(folder)):
            db = archive.connect()
            try:
                db.execute("PRAGMA foreign_keys = OFF")
                db.execute(
                    "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, first_seen_at) "
                    "VALUES (7, 9, 0, 'user:1111', 1, 'now')"
                )
                db.commit()
                change = relink.Change(7, 9, "text", text_of("a"), text_of("b"))
                relink._gone(db, change)
                relink._gone(db, change)  # again: one event
                rows = db.execute("SELECT event, details FROM message_events WHERE chat_id = 7").fetchall()
                self.assertEqual([r[0] for r in rows], ["deleted"])
                self.assertIn("relink", rows[0][1])
            finally:
                db.close()


class FakeTelegram:
    """Messages by (chat, id), each with its text and whether it can be edited; edits change the text."""

    def __init__(self, messages: dict) -> None:
        self.messages = messages
        self.edits: list[dict] = []

    def request(self, td, request: dict) -> dict:
        key = (request["chat_id"], request["message_id"])
        if key not in self.messages:
            raise TdError(404, "Not Found")  # as Telegram answers for a deleted message
        text, editable = self.messages[key]
        kind = request["@type"]
        if kind == "getMessage":
            return {"content": {"@type": "messageText", "text": text}}
        if kind == "getMessageProperties":
            return {"can_be_edited": editable}
        self.edits.append(request)
        self.messages[key] = (request["input_message_content"]["text"], editable)
        return {}


class ApplyTest(unittest.TestCase):
    def test_a_limit_tries_a_few_and_a_later_run_does_the_rest(self):
        import contextlib
        import io

        link = "https://x.com/someone/status/1111?s=20"
        old = text_of(f"look {link}", entity("textEntityTypeUrl", 5, len(link)))
        changes = [relink.change_of({"chat_id": 1, "id": n, "content": {"@type": "messageText", "text": old}})
                   for n in range(1, 6)]  # fmt: skip
        telegram = FakeTelegram({(1, n): (old, True) for n in range(1, 6)})
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "OUTPUT_DIR", Path(folder)), \
                mock.patch.object(relink, "EDIT_GAP_SECONDS", 0), mock.patch.object(relink, "_link", return_value=""), \
                mock.patch("kept.store.tags.set_custom"), mock.patch("kept.core.progress.Progress"), \
                contextlib.redirect_stdout(io.StringIO()):  # fmt: skip
            db = mock.Mock()
            db.execute.return_value.fetchall.return_value = []
            self.assertEqual(relink.apply(None, db, telegram, changes, limit=2)["edited"], 2)
            self.assertEqual([e["message_id"] for e in relink.applied()], [1, 2])  # the plan's first ones
            self.assertEqual(relink.apply(None, db, telegram, changes)["edited"], 3)  # then the rest, none twice
            self.assertEqual(relink.apply(None, db, telegram, [], undo=True, limit=1)["undone"], 1)
            self.assertEqual(telegram.messages[(1, 1)][0], old)  # undone in the log's order: the first edit first

    def test_apply_checks_logs_tags_and_undo_puts_back(self):
        link = "https://x.com/someone/status/1111?s=20"
        old = text_of(f"look {link}", entity("textEntityTypeUrl", 5, len(link)))
        raws = [{"chat_id": 1, "id": n, "content": {"@type": "messageText", "text": old}} for n in (1, 2, 3, 4)]
        changes = [relink.change_of(r) for r in raws]
        moved = text_of("changed since", entity("textEntityTypeUrl", 0, 7))
        telegram = FakeTelegram({(1, 1): (old, True), (1, 2): (moved, True), (1, 3): (old, False)})  # 4: gone
        page = "http://localhost:8765/message/42"  # made up: kept's page of the message
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "OUTPUT_DIR", Path(folder)), \
                mock.patch.object(relink, "EDIT_GAP_SECONDS", 0), mock.patch.object(relink, "_link", return_value=page), \
                mock.patch.object(relink, "_gone") as gone, \
                mock.patch("kept.store.tags.set_custom") as tag, mock.patch("kept.core.progress.Progress"):  # fmt: skip
            db = mock.Mock()
            db.execute.return_value.fetchall.return_value = [(1, "A made-up chat")]
            import contextlib
            import io

            with contextlib.redirect_stdout(io.StringIO()):
                tried = relink.apply(None, db, telegram, [changes[1]], limit=0)  # a limit of none: nothing looked at
            self.assertEqual(sum(tried.values()), 0)
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                counts = relink.apply(None, db, telegram, changes)
            self.assertEqual((counts["edited"], counts["skipped"]), (1, 3))
            shown = said.getvalue()  # the run's log: each message before and after, each skip and why
            self.assertIn(f"relinked: A made-up chat · message 1 · {page}", shown)
            self.assertIn(f"    before:\n      look {link}\n    after:\n      look https://fixupx.com/someone", shown)
            self.assertIn("skipped (it reads differently now than when planned): A made-up chat · message 2", shown)
            self.assertIn("skipped (Telegram no longer lets you edit it): A made-up chat · message 3", shown)
            self.assertIn(f"skipped ({relink.GONE}): A made-up chat · message 4", shown)
            self.assertEqual([c.args[1].message_id for c in gone.call_args_list], [4])  # recorded: is:deleted
            self.assertEqual(counts["deleted"], 1)
            self.assertEqual(telegram.messages[(1, 1)][0]["text"], "look https://fixupx.com/someone/status/1111")
            tag.assert_called_once_with(db, 1, 1, "relinked", True, "relink")
            logged = [json.loads(line) for line in relink.log_path().read_text(encoding="utf-8").splitlines()]
            self.assertEqual([(e["message_id"], e["old"]["text"]) for e in logged], [(1, old["text"])])
            self.assertEqual(relink.apply(None, db, telegram, changes)["edited"], 0)  # again: nothing twice
            counts = relink.apply(None, db, telegram, [], undo=True)
            self.assertEqual(counts["undone"], 1)
            self.assertEqual(telegram.messages[(1, 1)][0]["text"], old["text"])
            self.assertEqual(tag.call_args.args[4], False)  # the tag comes off
            self.assertEqual(relink.apply(None, db, telegram, [], undo=True)["undone"], 0)


if __name__ == "__main__":
    unittest.main()
