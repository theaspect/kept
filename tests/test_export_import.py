"""A Telegram Desktop export into the archive (D233, Q271): the messages the archive lacks added to their chat as
Telegram messages, marked imported and, where a sync went through their number, deleted; never twice, whatever the
order or how often; an interrupted import goes on. Made-up exports, chats and words only."""

import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import export_import, exports, raw_messages
from kept.store import archive, tags

CHAT = -1001111111111
TITLE = "A made-up channel"
OTHER = -1002222222222  # an archived channel a post is forwarded from
PICTURE = b"\xff\xd8\xff\xe0 a made-up picture"


def html(title: str = TITLE) -> str:
    def message(number: int, inner: str, minute: int) -> str:
        return (
            f'<div class="message default clearfix" id="message{number}"><div class="body">'
            f'<div class="pull_right date details" title="01.01.2026 10:{minute:02d}:00 UTC+07:00">10:{minute:02d}</div>'
            f'<div class="from_name">{title}</div>{inner}</div></div>'
        )

    return (
        f'<html><body><div class="page_header"><div class="content"><div class="text bold">{title}</div></div></div>'
        '<div class="history"><div class="message service" id="message-1"><div class="body details">1 January 2026'
        "</div></div>"
        + message(1, '<div class="text">first <a href="https://example.com/a">https://example.com/a</a></div>', 0)
        + message(
            2,
            '<div class="media_wrap clearfix"><a class="photo_wrap clearfix pull_left" href="photos/photo_1.jpg">'
            '<img class="photo" src="photos/photo_1_thumb.jpg" style="width: 260px; height: 195px"/></a></div>'
            '<div class="text">a picture</div>',
            1,
        )
        + message(
            3,
            '<div class="forwarded body"><div class="from_name">Someone Else<span class="date details" '
            'title="31.12.2025 09:00:00 UTC+07:00"> 31.12.2025</span></div><div class="text">forwarded words</div>'
            "</div>",
            2,
        )
        + message(
            4,
            '<div class="reply_to details">In reply to <a href="#go_to_message1" onclick="return GoToMessage(1)">'
            'this message</a></div><div class="text">an answer</div>',
            3,
        )
        + "</div></body></html>"
    )


class ExportImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = root / "data"
        self.db = archive.connect()
        self.db.row_factory = sqlite3.Row
        for chat, title in ((CHAT, TITLE), (OTHER, "Someone Else")):
            self.db.execute(
                "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'channel', ?, '[]', '{}', "
                "'now')",
                (chat, title),
            )
        raw_messages.record(self.db, self.synced(1, "first https://example.com/a"), "history")
        self.db.execute(  # the sync went through numbers 1 to 3 (2 and 3 deleted since), not 4
            "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, finished, started_at, "
            "updated_at) VALUES (?, ?, ?, 1, 1, 1, 'now', 'now')",
            (CHAT, 1 << 20, 3 << 20),
        )
        self.db.commit()
        self.export = root / "ChatExport_2026-01-02"
        (self.export / "photos").mkdir(parents=True)
        (self.export / "messages.html").write_text(html(), encoding="utf-8")
        (self.export / "photos" / "photo_1.jpg").write_bytes(PICTURE)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def synced(self, number: int, text: str) -> dict:
        return {
            "@type": "message", "id": number << 20, "chat_id": CHAT, "date": 1767236400 + number, "edit_date": 0,
            "is_outgoing": False, "is_channel_post": True, "sender_id": {"@type": "messageSenderChat", "chat_id": CHAT},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
        }  # fmt: skip

    def run_import(self, path: Path | None = None, chat: int | None = None) -> dict:
        with exports.Export(path or self.export) as export:
            target = export_import.chat_of(self.db, export, chat)
            return export_import.Importer(self.db, export, target, say=lambda line: None).run()

    def tagged(self, key: str) -> set[int]:
        sql = tags._template(key).format(cols="chat_id, message_id", chat="chat_id = ?")
        return {r[1] >> 20 for r in self.db.execute(sql, (CHAT,))}

    def numbers(self) -> list[int]:
        return [
            r[0] >> 20 for r in self.db.execute("SELECT message_id FROM messages WHERE chat_id = ? ORDER BY 1", (CHAT,))
        ]

    def test_a_dry_run_says_what_it_would_add(self):
        with exports.Export(self.export) as export:
            found = export_import.look(self.db, export)
        self.assertEqual(
            {k: found[k] for k in ("chat", "messages", "in_archive", "new", "new_deleted", "files_new")},
            {"chat": CHAT, "messages": 4, "in_archive": 1, "new": 3, "new_deleted": 2, "files_new": 1},
        )
        self.assertEqual(self.numbers(), [1])  # nothing written

    def test_the_missing_ones_added_and_marked(self):
        counts = self.run_import()
        self.assertEqual(
            (counts["messages added"], counts["already in the archive"], counts["marked deleted"]), (3, 1, 2)
        )
        self.assertEqual(self.numbers(), [1, 2, 3, 4])
        self.assertEqual(self.tagged("imported"), {2, 3, 4})  # is:imported
        self.assertEqual(self.tagged("deleted"), {2, 3})  # is:deleted: the sync went through them; 4 it did not reach
        first = self.db.execute(
            "SELECT source, count(*) FROM message_versions WHERE message_id = ?", (1 << 20,)
        ).fetchone()
        self.assertEqual(tuple(first), ("history", 1))  # the synced one left as it was

        raw = json.loads(
            self.db.execute("SELECT raw FROM latest_versions WHERE message_id = ?", (2 << 20,)).fetchone()[0]
        )
        self.assertEqual(raw["content"]["@type"], "messagePhoto")
        self.assertEqual(raw["content"]["caption"]["text"], "a picture")
        self.assertEqual(raw["sender_id"], {"@type": "messageSenderChat", "chat_id": CHAT})
        self.assertEqual(raw["@export"]["from"], "ChatExport_2026-01-02")
        row = self.db.execute(
            "SELECT unique_id, role, status, sha256 FROM message_files WHERE message_id = ?", (2 << 20,)
        ).fetchone()
        self.assertEqual((row["role"], row["status"]), ("photo", "stored"))
        self.assertEqual(row["unique_id"], f"export:{row['sha256']}")
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM media WHERE sha256 = ?", (row["sha256"],)).fetchone())

        forward = json.loads(
            self.db.execute("SELECT raw FROM latest_versions WHERE message_id = ?", (3 << 20,)).fetchone()[0]
        )
        self.assertEqual(forward["forward_info"]["origin"]["chat_id"], OTHER)  # an archived chat of that title
        reply = json.loads(
            self.db.execute("SELECT raw FROM latest_versions WHERE message_id = ?", (4 << 20,)).fetchone()[0]
        )
        self.assertEqual(reply["reply_to"]["message_id"], 1 << 20)
        self.assertEqual((Path(self.export) / "photos" / "photo_1.jpg").read_bytes(), PICTURE)  # the export untouched

    def test_never_twice(self):  # "важно чтобы сообщения не задублировались"
        self.run_import()
        before = [self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("messages", "message_versions", "message_events", "message_files", "media")]  # fmt: skip
        again = self.run_import()
        self.assertEqual(again, {"already in the archive": 4})
        after = [self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                 for t in ("messages", "message_versions", "message_events", "message_files", "media")]  # fmt: skip
        self.assertEqual(after, before)
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 2)  # each import said

    def test_a_forwards_original_post_from_its_published_copy(self):  # Q272: "a", linked
        published = -1003333333333
        when = 1767146400  # 31.12.2025 09:00 UTC+07:00, the original's time the export gives
        copy = {
            **self.synced(9, "forwarded words"), "chat_id": published,
            "forward_info": {"@type": "messageForwardInfo", "date": when,
                             "origin": {"@type": "messageOriginChannel", "chat_id": OTHER, "message_id": 77 << 20}},
        }  # fmt: skip
        raw_messages.record(self.db, copy, "history")  # the draft, forwarded on: it names the channel's post
        self.db.commit()
        counts = self.run_import()
        self.assertEqual(counts["forwards given their original post"], 1)
        version = self.db.execute(
            "SELECT raw, count(*) OVER () FROM message_versions WHERE chat_id = ? AND message_id = ?", (CHAT, 3 << 20)
        ).fetchone()
        self.assertEqual(json.loads(version[0])["forward_info"]["origin"]["message_id"], 77 << 20)
        self.assertEqual(version[1], 1)  # completed in place: not an edit
        from kept.store import items

        self.assertEqual(items.item(json.loads(version[0])).forward.original, (OTHER, 77 << 20))  # its card links it
        self.assertEqual(self.run_import().get("forwards given their original post"), None)  # nothing left to do

    def test_a_later_sync_of_an_imported_message_is_its_next_version_not_a_copy(self):
        self.run_import()
        raw_messages.record(self.db, self.synced(4, "an answer, as Telegram has it"), "history")
        self.assertEqual(self.numbers(), [1, 2, 3, 4])
        sources = [
            r[0]
            for r in self.db.execute(
                "SELECT source FROM message_versions WHERE message_id = ? ORDER BY version_no", (4 << 20,)
            )
        ]
        self.assertEqual(sources, ["export", "history"])

    def test_an_interrupted_import_goes_on(self):
        from kept.store import media

        real = media.store
        with mock.patch.object(media, "store", side_effect=OSError(5, "made-up read error")):
            counts = self.run_import()
        self.assertEqual(counts["not imported"], 1)  # the picture's message, all or nothing
        self.assertEqual(self.numbers(), [1, 3, 4])
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_files").fetchone()[0], 0)
        with mock.patch.object(media, "store", side_effect=real):
            again = self.run_import()
        self.assertEqual((again["messages added"], again["already in the archive"]), (1, 3))
        self.assertEqual(self.numbers(), [1, 2, 3, 4])

    def test_the_chat_by_its_title_else_named(self):
        other = Path(self.tmp.name) / "renamed"
        other.mkdir()
        (other / "messages.html").write_text(html("A title no chat has"), encoding="utf-8")
        with self.assertRaises(export_import.NoChat):
            self.run_import(other)
        self.assertEqual(self.run_import(other, chat=CHAT)["already in the archive"], 1)

    def test_a_json_export_in_a_zip_of_a_chat_not_archived(self):
        bare = 3333333333
        data = {
            "name": "Another made-up channel", "type": "public_channel", "id": bare,
            "messages": [
                {"id": 7, "type": "message", "date_unixtime": "1767236400", "from": "Another made-up channel",
                 "from_id": f"channel{bare}", "text_entities": [{"type": "plain", "text": "a file"}],
                 "file": "files/notes.pdf", "file_name": "notes.pdf", "mime_type": "application/pdf"},
                {"id": 8, "type": "service", "date_unixtime": "1767236401", "action": "pin_message"},
            ],
        }  # fmt: skip
        path = Path(self.tmp.name) / "export.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("ChatExport_2026-01-03/result.json", json.dumps(data))
            z.writestr("ChatExport_2026-01-03/files/notes.pdf", b"%PDF-1.4 made-up")
        counts = self.run_import(path)
        chat = -1000000000000 - bare
        self.assertEqual((counts["messages added"], counts.get("marked deleted", 0)), (1, 0))  # no sync reached it
        self.assertEqual(
            self.db.execute("SELECT kind, title FROM chats WHERE chat_id = ?", (chat,)).fetchone()[0], "channel"
        )
        row = self.db.execute("SELECT role, mime FROM message_files WHERE chat_id = ?", (chat,)).fetchone()
        self.assertEqual(tuple(row), ("document.document", "application/pdf"))
        self.assertEqual(list((config.rebuild_dir() / "temp").glob(".export-*")), [])  # the zip's copy removed


if __name__ == "__main__":
    unittest.main()
