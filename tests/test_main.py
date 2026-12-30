"""Command-line options."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import options
from kept.core import space
from kept.sources.telegram import commands as telegram
from kept.store import chat_settings


@mock.patch.object(space, "free", new=lambda: 10**15)  # whatever the disk running the tests has free (D247)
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
        self.assertEqual(chat_settings.loaded_chats(db), [-100, 7])

    def test_sync_without_chat_prints_usage(self):
        self.assertEqual(telegram.sync([]), 2)

    def test_sync_and_links_run_their_chats(self):
        """The commands from chat to the work (no Telegram: the session, the archive and the work stubbed)."""
        import contextlib
        import io
        import sqlite3
        from types import SimpleNamespace
        from unittest import mock

        counts = dict.fromkeys(
            (
                "messages",
                "new_versions",
                "unchanged",
                "files_stored",
                "files_reused",
                "files_failed",
                "space_short",  # falsy: no floor reached (D247)
                "files_gone",
                "files_replaced",
                "protected_skipped",
                "self_destructing",
            ),
            0,
        )
        done = []
        with (
            mock.patch("kept.sources.telegram.session.open_session"),
            mock.patch("kept.sources.telegram.session.close"),
            mock.patch("kept.store.archive.connect", side_effect=lambda: sqlite3.connect(":memory:")),
            mock.patch("kept.core.settings.load"),
            mock.patch("kept.core.throttle.Throttle"),
            mock.patch("kept.sources.telegram.chats.load_cache", return_value=None),
            mock.patch("kept.sources.telegram.chats.resolve", return_value=-1001111),
            mock.patch(
                "kept.sources.telegram.sync.sync_chat",
                side_effect=lambda td, db, chat_id, *a, **k: done.append(chat_id) or SimpleNamespace(**counts),
            ),
            mock.patch(
                "kept.sources.telegram.sync.capture_links",
                side_effect=lambda td, db, chat_id, *a, **k: done.append(chat_id) or SimpleNamespace(**counts),
            ),
            mock.patch("kept.sources.telegram.links.Asked"),  # what was asked, read once for the chats: the work's
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(telegram.sync(["--chat", "-1001111"]), 0)
            self.assertEqual(telegram.links(["--chat", "-1001111"]), 0)
        self.assertEqual(done, [-1001111, -1001111])

    def test_a_sync_closes_telegrams_session_before_its_offline_steps_end(self):
        """D150: Telegram's session is held while Telegram is asked; the last chat's steps finish after it is closed,
        an earlier chat's are stopped for the next chat's turn and run again after."""
        import contextlib
        import io
        import sqlite3
        from types import SimpleNamespace
        from unittest import mock

        counts = dict.fromkeys(
            (
                "messages",
                "new_versions",
                "unchanged",
                "files_stored",
                "files_reused",
                "files_failed",
                "space_short",  # falsy: no floor reached (D247)
                "files_gone",
                "files_replaced",
                "protected_skipped",
                "self_destructing",
            ),
            0,
        )
        order = []

        class Steps:
            def __init__(self, chat):
                self.chat = chat

            def stop(self):
                order.append(f"stop {self.chat}")

            def finish(self):
                order.append(f"finish {self.chat}")

            def again(self):
                order.append(f"again {self.chat}")

        def sync_chat(td, db, chat_id, *a, leftover=None, **k):
            order.append(f"sync {chat_id}")
            leftover.append(Steps(chat_id))
            return SimpleNamespace(**counts)

        chats = iter([-1001111, -1002222])
        with (
            mock.patch("kept.sources.telegram.session.open_session"),
            mock.patch("kept.sources.telegram.session.close", side_effect=lambda td: order.append("close")),
            mock.patch("kept.store.archive.connect", side_effect=lambda: sqlite3.connect(":memory:")),
            mock.patch("kept.core.settings.load"),
            mock.patch("kept.core.throttle.Throttle"),
            mock.patch("kept.sources.telegram.chats.load_cache", return_value=None),
            mock.patch("kept.sources.telegram.chats.resolve", side_effect=lambda td, spec: next(chats)),
            mock.patch("kept.sources.telegram.sync.sync_chat", side_effect=sync_chat),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(telegram.sync(["--chat", "one", "--chat", "two"]), 0)
        self.assertEqual(
            order, ["sync -1001111", "stop -1001111", "sync -1002222", "close", "finish -1002222", "again -1001111"]
        )


if __name__ == "__main__":
    unittest.main()
