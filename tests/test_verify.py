"""Checking stored files: a wrong size, a missing or corrupt file are found, and --repair queues them again."""

import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive, media
from kept.sources.telegram import verify
from kept.core import config  # noqa: E402


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")  # file rows without their messages: enough for these checks

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def stored(self, message_id, data, declared, on_disk=True, write=None):
        sha = hashlib.sha256(data).hexdigest()
        path = media.external_path(sha, ".jpg")
        if on_disk:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(write if write is not None else data)
        self.db.execute("INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, data, created_at) "
                        "VALUES (?, ?, 'image/jpeg', '.jpg', 'file', NULL, 'now')", (sha, len(data)))
        self.db.execute("INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                        "status, sha256, updated_at) VALUES (7, ?, ?, 'photo', ?, 'image/jpeg', 1, 'stored', ?, 'now')",
                        (message_id, f"U{message_id}", declared, sha))
        self.db.commit()

    def test_wrong_size_missing_and_corrupt_files_are_found_and_queued(self):
        self.stored(1 << 20, b"right size", 10)
        self.stored(2 << 20, b"some other file", 4)                  # declared 4 bytes, stored 15: wrong file
        self.stored(3 << 20, b"gone from disk", 14, on_disk=False)
        self.stored(4 << 20, b"original bytes", 14, write=b"damaged bytes!")
        quick = verify.check(self.db)
        self.assertEqual([r["message_id"] for r in quick["size"]], [2 << 20])
        self.assertEqual([r["message_id"] for r in quick["missing"]], [3 << 20])
        self.assertEqual(quick["corrupt"], [])                        # only with --deep
        deep = verify.check(self.db, deep=True)
        self.assertEqual([r["message_id"] for r in deep["corrupt"]], [4 << 20])
        self.assertIn("declared 4 B, stored 15 B", verify.report(deep, 4, True))
        self.assertEqual(verify.repair(self.db, deep), 3)
        self.db.commit()
        pending = [r[0] for r in self.db.execute("SELECT message_id FROM message_files WHERE status = 'pending' "
                                                 "ORDER BY message_id")]
        self.assertEqual(pending, [2 << 20, 3 << 20, 4 << 20])        # the right one stays stored


if __name__ == "__main__":
    unittest.main()
