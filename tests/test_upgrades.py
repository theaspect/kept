"""Upgrades keep everything (D064): a backup before migrating, a newer archive refused, a migration never applied twice."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import archive, config  # noqa: E402


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        db = archive.connect()                                   # a new archive: no backup, nothing to keep
        db.execute("INSERT INTO meta (key, value) VALUES ('kept', 'yes')")
        db.commit()
        db.close()
        self.assertFalse(archive.backup_dir().exists())

    def tearDown(self):
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def as_older_version(self):
        """The archive as the previous release left it: every migration but the newest, with data in it."""
        archive.path().unlink()
        db = sqlite3.connect(archive.path())
        for number, script in enumerate(archive.MIGRATIONS[:-1], start=1):
            db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
        db.execute("INSERT INTO meta (key, value) VALUES ('kept', 'yes')")
        db.commit()
        db.close()

    def test_an_upgrade_backs_up_first_and_keeps_the_data(self):
        self.as_older_version()
        db = archive.connect()
        try:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], len(archive.MIGRATIONS))
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
        finally:
            db.close()
        copies = list(archive.backup_dir().glob("archive-schema*.sqlite"))
        self.assertEqual(len(copies), 1)
        self.assertIn(f"schema{len(archive.MIGRATIONS) - 1}", copies[0].name)
        old = sqlite3.connect(copies[0])
        try:
            self.assertEqual(old.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
        finally:
            old.close()

    def test_an_older_single_file_archive_is_split_without_losing_anything(self):
        archive.path().unlink()
        for name in (archive.MEDIA_FILE, archive.DERIVED_FILE):
            (config.OUTPUT_DIR / name).unlink(missing_ok=True)
        db = sqlite3.connect(archive.path())                    # the old layout: every table in one file
        single = [m for m in archive.MIGRATIONS if "derived." in m][:1]  # the old layout ends before the split
        last = archive.MIGRATIONS.index(single[0]) if single else len(archive.MIGRATIONS)
        for number, script in enumerate(archive.MIGRATIONS[:last], start=1):
            db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
        db.execute("INSERT INTO media VALUES ('aa', 3, 'image/jpeg', '.jpg', 'inline', x'010203', 'now')")
        db.execute("INSERT INTO media_text VALUES ('aa', 'windows', '1', 'en', 'made-up sign', 'now')")
        db.execute("INSERT INTO messages VALUES (7, 1048576, 1767225600, 'user:1', 1, 0, 'now')")
        db.execute("INSERT INTO message_versions (chat_id, message_id, version_no, captured_at, edit_date, content_type, "
                   "content_hash, text, source, raw) VALUES (7, 1048576, 1, 'now', 0, 'messagePhoto', 'h', 'cats', "
                   "'history', '{\"content\": {\"@type\": \"messagePhoto\", \"caption\": {\"text\": \"cats\"}}}')")
        db.execute("INSERT INTO message_files VALUES (7, 1048576, 'U1', 'photo', 3, 'image/jpeg', 1, 'stored', 'aa', "
                   "NULL, 'now', '')")
        db.execute("INSERT INTO message_search (rowid, text, chat_id, message_id) VALUES (1, 'cats', 7, 1048576)")
        db.commit()
        db.close()
        db = archive.connect()
        try:
            self.assertEqual(db.execute("SELECT data FROM media_db.media WHERE sha256 = 'aa'").fetchone()[0], b"")
            self.assertEqual(db.execute("SELECT text FROM derived.media_text").fetchone()[0], "made-up sign")
            self.assertEqual(db.execute("SELECT sha256 FROM main.message_files").fetchone()[0], "aa")
            self.assertIsNone(db.execute("SELECT 1 FROM main.sqlite_master WHERE name = 'media'").fetchone())
            found = db.execute("SELECT m.message_id FROM message_search s JOIN messages m ON m.rowid = s.rowid "
                               "WHERE message_search MATCH 'sign'").fetchall()   # rebuilt with the picture's text
            self.assertEqual([r[0] for r in found], [1048576])
        finally:
            db.close()
        reader = archive.connect_readonly()                    # the viewer's way in sees all three files
        try:
            self.assertEqual(reader.execute("SELECT count(*) FROM media").fetchone()[0], 1)
        finally:
            reader.close()

    def test_an_archive_from_a_newer_version_is_refused_untouched(self):
        db = sqlite3.connect(archive.path())
        db.execute(f"PRAGMA user_version = {len(archive.MIGRATIONS) + 5}")
        db.commit()
        db.close()
        with self.assertRaises(archive.ArchiveError) as caught:
            archive.connect()
        self.assertIn("newer tg-sync", str(caught.exception))
        db = sqlite3.connect(archive.path())
        try:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], len(archive.MIGRATIONS) + 5)
        finally:
            db.close()

    def test_only_the_last_copies_are_kept(self):
        for _ in range(archive.BACKUPS_KEPT + 2):
            db = archive.connect()
            try:
                path = archive.backup(db, "a test")
            finally:
                db.close()
            path.touch()
        self.assertEqual(len(list(archive.backup_dir().glob("archive-schema*.sqlite"))), archive.BACKUPS_KEPT)


if __name__ == "__main__":
    unittest.main()
