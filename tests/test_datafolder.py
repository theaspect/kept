"""Moving the data folder (Q78): asked for on the settings page, done when Kept starts next (the archive is open
now); the data's parts move, Kept's own run/ stays; a failure moves everything back. Made-up files only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.store import datafolder  # noqa: E402


class MoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home, self.target = base / "home", base / "elsewhere" / "Kept"
        for name, text in {"backup/archive.sqlite": "archive", "backup/telegram/td.binlog": "login",
                           "rebuildable/derived.sqlite": "index", "downloadable/models/m.gguf": "weights",
                           "README.txt": "Kept's data", "run/agent.json": "{}"}.items():
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text(text, encoding="utf-8")
        self.patches = [mock.patch.object(config, "DATA_DIR", self.home),
                        mock.patch.object(config, "home", return_value=self.home),
                        mock.patch.object(config, "INSTALLED", True),
                        mock.patch.object(config, "program_settings_file", return_value=base / "settings.toml")]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_a_target_must_be_somewhere_else_and_free(self):
        self.assertIn("full path", datafolder.check_target(Path("Kept")))
        self.assertIn("already there", datafolder.check_target(self.home))
        self.assertIn("inside", datafolder.check_target(self.home / "backup" / "x"))
        (self.target / "backup").mkdir(parents=True)
        self.assertIn("already holds backup", datafolder.check_target(self.target))
        (self.target / "backup").rmdir()
        self.assertEqual(datafolder.check_target(self.target), "")

    def test_a_move_is_asked_for_then_done_at_the_next_start(self):
        datafolder.request_move(self.target)
        self.assertEqual(config.pending_move(), str(self.target.resolve()))
        self.assertTrue((self.home / "backup" / "archive.sqlite").exists())  # nothing moves yet
        self.assertTrue(datafolder.move_pending(say=lambda *_: None))
        for name, text in {"backup/archive.sqlite": "archive", "backup/telegram/td.binlog": "login",
                           "rebuildable/derived.sqlite": "index", "downloadable/models/m.gguf": "weights"}.items():
            self.assertEqual((self.target / name).read_text(encoding="utf-8"), text, name)
        self.assertFalse((self.home / "backup").exists())                      # moved, never copied
        self.assertTrue((self.home / "run" / "agent.json").exists())           # Kept's own, stays
        self.assertEqual(config.chosen_data_folder(), str(self.target.resolve()))
        self.assertEqual(config.pending_move(), "")
        self.assertEqual(config.DATA_DIR, self.target.resolve())

    def test_cancel_takes_the_request_back(self):
        datafolder.request_move(self.target)
        datafolder.cancel_move()
        self.assertEqual(config.pending_move(), "")
        self.assertFalse(datafolder.move_pending(say=lambda *_: None))

    def test_a_failure_moves_everything_back(self):
        datafolder.request_move(self.target)
        real = datafolder._move

        def failing(source, target, say):
            if source.name == "downloadable":
                raise OSError("made-up disk error")
            real(source, target, say)
        with mock.patch.object(datafolder, "_move", side_effect=failing):
            self.assertFalse(datafolder.move_pending(say=lambda *_: None))
        self.assertEqual((self.home / "backup" / "archive.sqlite").read_text(encoding="utf-8"), "archive")
        self.assertEqual((self.home / "rebuildable" / "derived.sqlite").read_text(encoding="utf-8"), "index")
        self.assertEqual(config.chosen_data_folder(), "")                      # still the default
        self.assertEqual(config.pending_move(), str(self.target.resolve()))    # the request stays, said why


if __name__ == "__main__":
    unittest.main()
