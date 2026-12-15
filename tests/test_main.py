"""Command-line options."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import options, telegram  # noqa: E402


class OptionsTest(unittest.TestCase):
    def test_chat_repeats(self):
        argv = ["--chat", "saved", "--from", "2026-01-01", "--chat", "@channel", "--chat", "-1001234"]
        self.assertEqual(options.options(argv, "--chat"), ["saved", "@channel", "-1001234"])
        self.assertEqual(options.option(argv, "--from"), "2026-01-01")
        self.assertEqual(options.options(["--chat"], "--chat"), [])  # a dangling option has no value

    def test_loaded_chats_are_the_archived_ones(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE messages (chat_id, message_id)")
        db.execute("CREATE TABLE chat_settings (chat_id, name, value)")
        db.executemany("INSERT INTO messages VALUES (?, ?)", [(7, 1), (-100, 1), (-100, 2), (7, 3), (-100, 4), (9, 1)])
        db.execute("INSERT INTO chat_settings VALUES (9, 'in_all', '0')")  # switched out of "all chats" (D080)
        self.assertEqual(telegram.loaded_chats(db), [-100, 7])

    def test_sync_without_chat_prints_usage(self):
        self.assertEqual(telegram.sync([]), 2)


if __name__ == "__main__":
    unittest.main()
