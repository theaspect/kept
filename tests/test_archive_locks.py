"""Two jobs writing the archive at once (2026-12-16: the Saved Messages sync died with "database is locked" while the
offline steps wrote derived.sqlite). Write transactions take every file's lock at once, so a writer waits instead of
failing on a stale snapshot; a write still locked out is tried again, and the waits are logged. A temporary folder."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.store import archive


class LockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.sync, self.steps = archive.connect(), archive.connect()

    def tearDown(self):
        self.sync.close()
        self.steps.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_a_page_being_written_holds_derived_too_so_it_cannot_go_stale(self):
        # the sync's page: a message written, the text read in its pictures read (derived.sqlite)...
        self.sync.execute(
            "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
            "first_seen_at) VALUES (7, 1, 0, '', 0, 0, 'now')"
        )
        self.sync.execute("SELECT count(*) FROM media_info").fetchone()
        # ...the offline steps want to write derived meanwhile: they wait now (here: refused after 0.1 s)
        self.steps.execute("PRAGMA busy_timeout = 100")
        with self.assertRaises(sqlite3.OperationalError):
            self.steps.execute(
                "INSERT INTO media_info (sha256, format, codec, width, height, seconds, probed_at) "
                "VALUES ('a', 'made-up', 'made-up', 0, 0, 0, 'now')"
            )
        self.steps.rollback()
        # ...so the page's own write to derived goes through (deferred, it failed here at once)
        self.sync.execute("INSERT INTO message_search (rowid, text, chat_id, message_id) VALUES (1, 'x', 7, 1)")
        self.sync.commit()
        self.steps.execute(
            "INSERT INTO media_info (sha256, format, codec, width, height, seconds, probed_at) "
            "VALUES ('a', 'made-up', 'made-up', 0, 0, 0, 'now')"
        )  # its turn
        self.steps.commit()

    def test_a_write_locked_out_is_tried_again_and_the_wait_logged(self):
        tries, slept = [], []

        def write():
            tries.append(1)
            if len(tries) < 3:
                raise sqlite3.OperationalError("database is locked")
            return "kept"

        with self.assertLogs("kept.archive", "WARNING") as logged:
            self.assertEqual(archive.writing(self.sync, write, "test: a page", sleep=slept.append), "kept")
        self.assertEqual(len(tries), 3)
        self.assertTrue(1.5 <= slept[0] <= 2.5 and 3.0 <= slept[1] <= 5.0, slept)  # longer each time, varied
        self.assertIn("test: a page waits 2 s and tries again (try 2 of 6)", logged.output[0])

    def test_other_errors_and_failures_inside_a_transaction_are_raised(self):
        def broken():
            raise sqlite3.OperationalError("no such table: nowhere")

        with self.assertRaises(sqlite3.OperationalError):
            archive.writing(self.sync, broken, "test", sleep=lambda s: None)
        self.sync.execute(
            "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
            "first_seen_at) VALUES (7, 2, 0, '', 0, 0, 'now')"
        )  # a transaction with our work in it

        def locked():
            raise sqlite3.OperationalError("database is locked")

        with self.assertRaises(sqlite3.OperationalError), self.assertLogs("kept.archive", "WARNING"):
            archive.writing(self.sync, locked, "test", sleep=lambda s: None)  # not retried: it would drop our row
        self.assertTrue(self.sync.in_transaction)
        self.sync.rollback()

    def test_a_long_wait_for_the_lock_is_logged(self):
        times = iter([0.0, 3.5])
        with self.assertLogs("kept.archive", "INFO") as logged:
            archive.writing(self.sync, lambda: None, "test: a batch", clock=lambda: next(times))
        self.assertIn("archive busy: test: a batch took 3.5 s", logged.output[0])
        times = iter([0.0, 9.0])
        with self.assertNoLogs("kept.archive", "INFO"):  # it asked Telegram too: no lock to blame
            archive.writing(self.sync, lambda: None, "test: links", clock=lambda: next(times), timed=False)


if __name__ == "__main__":
    unittest.main()
