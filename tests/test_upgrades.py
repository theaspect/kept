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
