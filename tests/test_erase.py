"""A removed chat's data deleted (Q319, D266): refused while the chat is in kept; its messages, files' records, tags,
search rows and what was read in its files go; the files no other chat holds go to the Recycle Bin (one inside
media.sqlite written out first), a file another chat holds stays; the archive is copied first; the chat stays known
and removed."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import MediaSettings
from kept.store import archive, chat_settings, erase, ids, media

GONE_CHAT, OTHER = 10, 20


class EraseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name) / "data"
        self.db = archive.connect()
        db = self.db
        for chat in (GONE_CHAT, OTHER):
            db.execute(
                "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'channel', ?, '[]', "
                "'{}', 'now')",
                (chat, f"Made-up {chat}"),
            )
        big = MediaSettings(inline_max_bytes=1024)  # files over 1 KB beside the database
        self.shared = self.store("shared.jpg", b"\xff\xd8 a made-up picture both chats hold" * 100, big)
        self.alone = self.store("alone.mp4", b"\x00\x00\x00\x18ftypmp42 a made-up video" * 100, big)
        self.small = self.store("small.jpg", b"\xff\xd8 a small made-up picture", MediaSettings())
        self.message(GONE_CHAT, 1, [self.shared, self.alone])
        self.message(GONE_CHAT, 2, [self.small])
        self.message(OTHER, 1, [self.shared])
        db.execute(
            "INSERT INTO overlay_message_tags (item_id, tag, added, at, how) VALUES (?, 'made-up', 1, 'now', 'test')",
            (ids.item(db, GONE_CHAT, 1 << 20),),
        )
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('file', ?, 'ocr', '', 'made-up', 1, 1, 'ok', '', 'words', 'now')",
            (self.alone,),
        )
        db.commit()
        self.bin: list[Path] = []

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def store(self, name: str, data: bytes, rules: MediaSettings) -> str:
        source = Path(self.tmp.name) / name
        source.write_bytes(data)
        return media.store(self.db, source, rules).sha256

    def message(self, chat: int, number: int, files: list[str]) -> None:
        self.db.execute(
            "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, first_seen_at) "
            "VALUES (?, ?, 0, 'user:1111', 0, 0, 'now')",
            (chat, number << 20),
        )
        for n, sha in enumerate(files):
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (?, ?, ?, 'photo', 10, 'image/jpeg', 0, 'stored', ?, 'now')",
                (chat, number << 20, f"u{chat}-{number}-{n}", sha),
            )
        ids.item(self.db, chat, number << 20)

    def recycle(self, path: Path) -> bool:  # stands for the Recycle Bin: the file moved away, remembered
        self.bin.append(path.name)
        path.unlink()
        return True

    def test_refused_while_the_chat_is_in_kept(self):
        with self.assertRaises(ValueError):
            erase.erase(self.db, GONE_CHAT, self.recycle)
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], 3)

    def test_its_data_and_its_own_files_go_the_rest_stays(self):
        chat_settings.change(self.db, GONE_CHAT, "kept", False, "test")
        self.db.commit()
        plan = erase.plan(self.db, GONE_CHAT)
        self.assertEqual((plan["messages"], plan["files"], plan["shared"], plan["removed"]), (2, 2, 1, True))
        done = erase.erase(self.db, GONE_CHAT, self.recycle)
        self.assertEqual(done["left"], [])
        db = self.db
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_id = ?", (GONE_CHAT,)).fetchone()[0], 0)
        self.assertEqual(
            db.execute("SELECT count(*) FROM message_files WHERE chat_id = ?", (GONE_CHAT,)).fetchone()[0], 0
        )
        self.assertEqual(db.execute("SELECT count(*) FROM overlay_message_tags").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT count(*) FROM projections").fetchone()[0], 0)  # read in its own file
        left = {r[0] for r in db.execute("SELECT sha256 FROM media")}
        self.assertEqual(left, {self.shared})  # the other chat's file stays
        self.assertTrue(media.verify(db, self.shared))
        self.assertEqual(sorted(self.bin), sorted([f"{self.alone}.mp4", f"{self.small}.jpg"]))  # the small one too
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_id = ?", (OTHER,)).fetchone()[0], 1)
        self.assertIn(GONE_CHAT, chat_settings.removed(db))  # still known, still removed
        self.assertTrue(db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (GONE_CHAT,)).fetchone())
        self.assertTrue(list(archive.backup_dir().glob("archive-schema*.sqlite")))  # copied first
        self.assertEqual(erase.plan(db, GONE_CHAT)["messages"], 0)


if __name__ == "__main__":
    unittest.main()
