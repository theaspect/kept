"""Backup (5b.4, D260): a made-up data folder copied into a mirror apart; the login never; a second run copies what
changed alone; a stored file whose contents differ from its name is not copied; a mirror inside the data is refused."""

import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings
from kept.extensions.backup import backup
from kept.store import archive, media


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = root / "data"
        self.db = archive.connect()
        self.mirror = root / "mirror"
        self.rules = backup.BackupSettings(folder=str(self.mirror))
        login = config.crucial_dir() / "telegram"
        login.mkdir(parents=True)
        (login / "td.binlog").write_bytes(b"made-up login")  # never copied
        (config.crucial_dir() / "secrets").mkdir()
        (config.crucial_dir() / "secrets" / "vault.json").write_text('{"sealed": "made-up"}', encoding="utf-8")
        self.video = self.store("clip.mp4", b"a made-up video" * 100)
        self.quiet = mock.patch("kept.core.progress.Progress")
        self.quiet.start()

    def tearDown(self):
        self.quiet.stop()
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def store(self, name: str, data: bytes) -> media.Stored:
        source = Path(self.tmp.name) / name
        source.write_bytes(data)
        stored = media.store(self.db, source, settings.MediaSettings())
        self.db.commit()
        return stored

    def run_backup(self) -> backup.Result:
        with contextlib.redirect_stdout(io.StringIO()):
            return backup.run(self.db, self.rules, say=lambda line: None)

    def test_the_levels_copied_the_login_never(self):
        result = self.run_backup()
        self.assertEqual(result.counts["stored"], 1)
        self.assertGreaterEqual(result.counts["db"], 3)  # the archive, the media, the costly files
        copy = sqlite3.connect(self.mirror / "crucial" / "archive.sqlite")
        try:
            self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            copy.close()
        self.assertTrue((self.mirror / "crucial" / "secrets" / "vault.json").exists())
        self.assertFalse((self.mirror / "crucial" / "telegram").exists())
        stored = self.mirror / media.external_path(self.video.sha256, ".mp4").relative_to(config.DATA_DIR)
        self.assertEqual(stored.read_bytes(), b"a made-up video" * 100)
        self.assertTrue((self.mirror / "README.txt").exists())
        record = json.loads((self.mirror / backup.MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(record["levels"], ["crucial", "media", "costly"])
        self.assertFalse(list(self.mirror.rglob("*.tmp")))

    def test_a_second_run_copies_what_changed_alone(self):
        self.run_backup()
        again = self.run_backup()
        self.assertEqual((again.counts["db"], again.counts["stored"]), (0, 0))  # nothing written since
        self.store("other.mp4", b"another made-up video" * 50)
        later = self.run_backup()
        self.assertEqual(later.counts["stored"], 1)
        self.assertIn("media/media.sqlite", json.loads((self.mirror / backup.MANIFEST).read_text())["databases"])
        self.assertGreaterEqual(later.counts["db"], 1)  # media.sqlite was written

    def test_a_damaged_file_is_not_copied(self):
        media.external_path(self.video.sha256, ".mp4").write_bytes(b"damaged since")
        result = self.run_backup()
        self.assertEqual(len(result.mismatched), 1)
        self.assertFalse(list((self.mirror / "media").rglob("*.mp4")))

    def test_only_the_levels_chosen(self):
        self.rules = backup.BackupSettings(folder=str(self.mirror), media=False, costly=False)
        self.run_backup()
        self.assertTrue((self.mirror / "crucial" / "archive.sqlite").exists())
        self.assertFalse((self.mirror / "media").exists())
        self.assertFalse((self.mirror / "costly").exists())

    def test_a_mirror_in_or_around_the_data_is_refused(self):
        for inside in (config.DATA_DIR / "mirror", config.DATA_DIR, config.DATA_DIR.parent):
            with self.assertRaises(backup.Refused):
                backup.mirror(backup.BackupSettings(folder=str(inside)))
        with self.assertRaises(backup.Refused):
            backup.mirror(backup.BackupSettings())

    def test_a_database_written_meanwhile_is_copied_whole(self):
        """Copied in parts, a write between two parts started SQLite's backup again from the first page: media.sqlite
        never finished while the move and a sync wrote it (2027-01-01). In one step it reads one snapshot."""
        import threading

        source, copy = Path(self.tmp.name) / "busy.sqlite", Path(self.tmp.name) / "out" / "busy.sqlite"
        db = sqlite3.connect(source)
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, data BLOB)")
        db.executemany("INSERT INTO t (data) VALUES (?)", [(b"x" * 4000,) for _ in range(6000)])  # 6,000+ pages
        db.commit()
        db.close()
        stop = threading.Event()

        def write() -> None:
            writer = sqlite3.connect(source, timeout=5)
            while not stop.is_set():
                writer.execute("INSERT INTO t (data) VALUES (x'00')")
                writer.commit()
            writer.close()

        busy = threading.Thread(target=write, daemon=True)
        busy.start()
        copying = threading.Thread(target=backup.copy_db, args=(source, copy), daemon=True)
        copying.start()
        copying.join(timeout=60)
        stop.set()
        busy.join(timeout=10)
        self.assertFalse(copying.is_alive(), "the copy never finished while another connection wrote")
        check = sqlite3.connect(copy)
        try:
            self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertGreaterEqual(check.execute("SELECT count(*) FROM t").fetchone()[0], 6000)
        finally:
            check.close()

    def test_status_says_when_and_what_changed_since(self):
        self.assertEqual(backup.status(self.db, backup.BackupSettings())["state"], "off")
        self.assertEqual(backup.status(self.db, self.rules)["state"], "never")
        self.run_backup()
        found = backup.status(self.db, self.rules)
        self.assertEqual((found["state"], found["changed"], found["new_files"]), ("done", [], 0))
        self.store("new.mp4", b"a new made-up video" * 10)
        found = backup.status(self.db, self.rules)
        self.assertIn("media/media.sqlite", found["changed"])


if __name__ == "__main__":
    unittest.main()
