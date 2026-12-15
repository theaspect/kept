"""Upgrades keep everything (D064): a new archive is made at SCHEMA_VERSION in three files; a release's migration
runs after a backup and keeps the data; an archive from a newer Kept, or from before the first release, is refused
untouched; only the last copies are kept. The migration here is made up: none has shipped yet."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import archive, config  # noqa: E402


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        db = archive.connect()                                   # a new archive: no backup, nothing to keep
        db.execute("INSERT INTO meta (key, value) VALUES ('kept', 'yes')")
        db.commit()
        db.close()

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def version(self) -> int:
        db = sqlite3.connect(archive.path())
        try:
            return db.execute("PRAGMA user_version").fetchone()[0]
        finally:
            db.close()

    def set_version(self, number: int) -> None:
        db = sqlite3.connect(archive.path())
        db.execute(f"PRAGMA user_version = {number}")
        db.commit()
        db.close()

    def test_a_new_archive_is_made_whole_in_three_files(self):
        self.assertEqual(self.version(), archive.SCHEMA_VERSION)
        self.assertFalse(archive.backup_dir().exists())          # nothing to back up
        db = archive.connect()
        try:
            for alias, table in (("main", "messages"), ("media_db", "media"), ("derived", "message_search")):
                found = db.execute(f"SELECT 1 FROM {alias}.sqlite_master WHERE name = ?", (table,)).fetchone()
                self.assertIsNotNone(found, f"{alias}.{table}")
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
        finally:
            db.close()
        self.assertTrue((config.backup_dir() / archive.MEDIA_FILE).exists())
        self.assertTrue((config.rebuild_dir() / archive.DERIVED_FILE).exists())

    def test_a_release_migration_backs_up_first_and_keeps_the_data(self):
        nxt = archive.SCHEMA_VERSION + 1
        with mock.patch.object(archive, "MIGRATIONS", {nxt: "CREATE TABLE made_up_feature (x INTEGER)"}):
            db = archive.connect()
            try:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], nxt)
                self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
                db.execute("SELECT x FROM made_up_feature")
            finally:
                db.close()
            archive.connect().close()                            # already there: neither run nor copied again
        copies = list(archive.backup_dir().glob("archive-schema*.sqlite"))
        self.assertEqual(len(copies), 1)
        self.assertIn(f"schema{archive.SCHEMA_VERSION}-", copies[0].name)
        old = sqlite3.connect(copies[0])
        try:
            self.assertEqual(old.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
        finally:
            old.close()

    def test_a_failed_migration_leaves_the_archive_as_it_was(self):
        nxt = archive.SCHEMA_VERSION + 1
        with mock.patch.object(archive, "MIGRATIONS", {nxt: "CREATE TABLE half (x); NOT SQL AT ALL"}), \
                self.assertRaises(sqlite3.Error):
            archive.connect()
        self.assertEqual(self.version(), archive.SCHEMA_VERSION)
        db = archive.connect()
        try:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone())
        finally:
            db.close()

    def test_an_archive_from_a_newer_version_is_refused_untouched(self):
        self.set_version(archive.SCHEMA_VERSION + 5)
        with self.assertRaises(archive.ArchiveError) as caught:
            archive.connect()
        self.assertIn("newer Kept", str(caught.exception))
        self.assertEqual(self.version(), archive.SCHEMA_VERSION + 5)

    def test_an_archive_from_before_the_first_release_is_refused_untouched(self):
        self.set_version(5)
        with self.assertRaises(archive.ArchiveError) as caught:
            archive.connect()
        self.assertIn("before the first release", str(caught.exception))
        self.assertEqual(self.version(), 5)

    def test_the_derived_file_deleted_comes_back_and_search_is_made_again(self):
        from tg_sync import versions
        db = archive.connect()
        message = {"chat_id": 7, "id": 1 << 20, "date": 1, "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                   "content": {"@type": "messageText", "text": {"text": "a made-up word: zebrafinch"}}}
        versions.record(db, message, "history")
        db.commit()
        db.close()
        for name in ("derived.sqlite", "derived.sqlite-wal", "derived.sqlite-shm"):  # "safe to delete" (README)
            (config.rebuild_dir() / name).unlink(missing_ok=True)
        db = archive.connect()
        try:
            self.assertTrue(archive.search_missing(db))
            self.assertEqual(archive.rebuild_search(db), 1)
            db.commit()
            self.assertFalse(archive.search_missing(db))
            found = db.execute("SELECT message_id FROM message_search WHERE message_search MATCH 'zebrafinch'")
            self.assertEqual([r[0] for r in found], [1 << 20])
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
