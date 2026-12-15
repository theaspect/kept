"""move-data (D074, Q80): the old layout beside the code into backup/, rebuildable/ and downloadable/; refused when
the target holds an archive or serve runs; moved back whole when a step fails. Made-up files only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import config, datamove  # noqa: E402

OLD_FILES = {
    "output/archive.sqlite": "archive", "output/archive.sqlite-wal": "wal", "output/media.sqlite": "small media",
    "output/media/ab/abcdef.jpg": "a picture", "output/derived.sqlite": "index", "output/viewer-cache.sqlite": "cache",
    "output/backups/archive-schema31-x.sqlite": "old copy", "output/live/1-1.json": "{}",
    "tdlib-data/td.binlog": "login", "tdlib-data/db.sqlite": "tdlib db", "tdlib-data/files/videos/v.mp4": "cached",
    "tdlib-data/tdlib.log": "log", "secrets/vault.json": "{}", "settings.toml": "[ocr]\n",
    "logs/tg-sync.log": "log", "third_party/models/made-up.gguf": "weights",
    "output-test/archive.sqlite": "test archive", "tdlib-data-test/td.binlog": "test login",
}

EXPECTED = {
    "backup/archive.sqlite": "archive", "backup/archive.sqlite-wal": "wal", "backup/media.sqlite": "small media",
    "backup/media/ab/abcdef.jpg": "a picture", "rebuildable/derived.sqlite": "index",
    "rebuildable/viewer-cache.sqlite": "cache", "rebuildable/before-upgrade/archive-schema31-x.sqlite": "old copy",
    "backup/telegram/td.binlog": "login", "backup/telegram/db.sqlite": "tdlib db",
    "rebuildable/telegram-files/videos/v.mp4": "cached", "rebuildable/logs/tdlib-old.log": "log",
    "backup/secrets/vault.json": "{}", "backup/settings.toml": "[ocr]\n", "rebuildable/logs/tg-sync.log": "log",
    "downloadable/models/made-up.gguf": "weights",
    "test/backup/archive.sqlite": "test archive", "test/backup/telegram/td.binlog": "test login",
}


class MoveDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, self.data = Path(self.tmp.name) / "repo", Path(self.tmp.name) / "data"
        for name, text in OLD_FILES.items():
            (self.old / name).parent.mkdir(parents=True, exist_ok=True)
            (self.old / name).write_text(text, encoding="utf-8")
        self.patches = [mock.patch.object(datamove, "_serve_running", return_value=False),
                        mock.patch.object(config, "home", return_value=Path(self.tmp.name) / "home"),
                        mock.patch.object(config, "program_settings_file",  # never the repo's own file
                                          return_value=Path(self.tmp.name) / "program" / "settings.toml")]
        (Path(self.tmp.name) / "program").mkdir()
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_everything_lands_by_what_it_takes_to_get_it_back(self):
        datamove.run(self.old, self.data, say=lambda *_: None)
        for name, text in EXPECTED.items():
            self.assertEqual((self.data / name).read_text(encoding="utf-8"), text, name)
        self.assertFalse((self.old / "output" / "archive.sqlite").exists())       # moved, not copied
        self.assertFalse((self.old / "tdlib-data").exists())                      # one copy of the login
        self.assertIn("COPY THIS FOLDER", (self.data / "README.txt").read_text(encoding="utf-8"))
        self.assertEqual(config.chosen_data_folder(), str(self.data.resolve()))  # not the default: noted (Q83)
        self.assertFalse(config.legacy_layout(self.old))

    def test_refused_when_the_target_has_an_archive_or_serve_runs(self):
        (self.data / "backup").mkdir(parents=True)
        (self.data / "backup" / "archive.sqlite").write_text("another", encoding="utf-8")
        with self.assertRaises(datamove.MoveError):
            datamove.run(self.old, self.data, say=lambda *_: None)
        (self.data / "backup" / "archive.sqlite").unlink()
        with mock.patch.object(datamove, "_serve_running", return_value=True), \
                self.assertRaises(datamove.MoveError):
            datamove.run(self.old, self.data, say=lambda *_: None)
        self.assertTrue((self.old / "output" / "archive.sqlite").exists())        # nothing moved

    def test_the_empty_archive_of_a_first_start_is_set_aside_not_in_the_way(self):
        import sqlite3
        (self.data / "backup").mkdir(parents=True)
        db = sqlite3.connect(self.data / "backup" / "archive.sqlite")  # Kept started once before the move
        db.execute("CREATE TABLE messages (id INTEGER)")
        db.commit()
        db.close()
        datamove.run(self.old, self.data, say=lambda *_: None)
        self.assertEqual((self.data / "backup" / "archive.sqlite").read_text(encoding="utf-8"), "archive")
        aside = [p for p in self.data.parent.iterdir() if p.name.startswith("data.first-start-")]
        self.assertEqual(len(aside), 1)                                           # kept, not deleted
        self.assertTrue((aside[0] / "backup" / "archive.sqlite").exists())

    def test_a_failure_half_way_moves_everything_back(self):
        real, calls = datamove._move, []

        def failing(source, target):
            calls.append(source)
            if source.name == "media" and len(calls) < 10:
                raise OSError("made-up disk error")
            real(source, target)
        with mock.patch.object(datamove, "_move", side_effect=failing), self.assertRaises(datamove.MoveError):
            datamove.run(self.old, self.data, say=lambda *_: None)
        for name, text in OLD_FILES.items():
            self.assertEqual((self.old / name).read_text(encoding="utf-8"), text, name)  # all back in place

    def test_nothing_to_move_is_said(self):
        with self.assertRaises(datamove.MoveError) as caught:
            datamove.run(Path(self.tmp.name) / "empty", self.data, say=lambda *_: None)
        self.assertIn("old layout", str(caught.exception))


class LayoutTest(unittest.TestCase):
    def test_the_layout_names_what_it_takes_to_get_it_back(self):
        with mock.patch.object(config, "OUTPUT_DIR", Path("D:/k")), mock.patch.object(config, "DATA_DIR", Path("D:/k")):
            self.assertEqual(config.backup_dir(), Path("D:/k/backup"))
            self.assertEqual(config.rebuild_dir(), Path("D:/k/rebuildable"))
            self.assertEqual(config.model_path("third_party/models/x.gguf").name, "x.gguf")  # an older setting
            self.assertEqual(config.model_path("C:/models/y.gguf"), Path("C:/models/y.gguf"))

    def test_the_data_folder_comes_from_the_programs_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "settings.toml"
            with mock.patch.object(config, "program_settings_file", return_value=program):
                with mock.patch.object(config, "INSTALLED", False):
                    self.assertEqual(config.default_data_dir(), config.ROOT / "dev-data")  # never the app's data
                with mock.patch.object(config, "INSTALLED", True):
                    self.assertEqual(config.default_data_dir(), config.home())
                program.write_text("[ocr]\nvideo_frames = 2\n", encoding="utf-8")
                config.write_data_folder(Path("E:/Kept data"))
                self.assertEqual(config.default_data_dir(), Path("E:/Kept data"))
                self.assertIn("video_frames = 2", program.read_text(encoding="utf-8"))    # the rest kept
                config.write_data_folder(Path("F:/k"))
                self.assertEqual(program.read_text(encoding="utf-8").count("folder ="), 1)  # replaced, not added
                config.write_data_folder(None)
                self.assertEqual(config.chosen_data_folder(), "")


if __name__ == "__main__":
    unittest.main()
