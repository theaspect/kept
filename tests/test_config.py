"""Where the program and its data are (D074, Q83): the layout names what it takes to get each part back; the data
folder comes from the program's settings.toml, else the default (never the app's data from the source tree)."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config


class LayoutTest(unittest.TestCase):
    def test_the_layout_names_what_it_takes_to_get_it_back(self):
        with mock.patch.object(config, "OUTPUT_DIR", Path("D:/k")), mock.patch.object(config, "DATA_DIR", Path("D:/k")):
            self.assertEqual(config.crucial_dir(), Path("D:/k/crucial"))
            self.assertEqual(config.media_level_dir(), Path("D:/k/media"))
            self.assertEqual(config.costly_dir(), Path("D:/k/costly"))
            self.assertEqual(config.rebuild_dir(), Path("D:/k/rebuildable"))
            self.assertEqual(config.scratch_dir(), Path("D:/k/scratch"))
            self.assertEqual(config.logs_dir(), Path("D:/k/scratch/logs"))
            self.assertEqual(config.models_dir(), Path("D:/k/downloadable/models"))
            self.assertEqual(config.model_path("x.gguf"), Path("D:/k/downloadable/models/x.gguf"))
            self.assertEqual(config.model_path("C:/models/y.gguf"), Path("C:/models/y.gguf"))

    def test_what_stopped_runs_left_in_temp_goes_after_a_day(self):  # 6.2 GB in two weeks (Q275)
        import os
        import time

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "OUTPUT_DIR", Path(tmp)):
            temp = config.temp_dir()
            old, fresh = temp / ".ocr-old", temp / ".speech-now"
            (old / "frames").mkdir(parents=True)
            (old / "frames" / "1.png").write_bytes(b"made-up")
            fresh.mkdir()
            (temp / ".part-old").write_bytes(b"made-up")
            two_days_ago = time.time() - 2 * 86400
            for path in (old, temp / ".part-old"):
                os.utime(path, (two_days_ago, two_days_ago))
            self.assertEqual(config.clean_temp(), 2)
            self.assertEqual([p.name for p in temp.iterdir()], [".speech-now"])  # one in use is never that old

    def test_the_readme_says_what_to_back_up_once(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "OUTPUT_DIR", Path(tmp) / "data"):
            config.write_readme()
            readme = Path(tmp) / "data" / "README.txt"
            self.assertIn("crucial\\       BACK IT UP", readme.read_text(encoding="utf-8"))
            self.assertIn("is your Telegram account", readme.read_text(encoding="utf-8"))  # the login's warning
            readme.write_text("kept's data\n(an older text)", encoding="utf-8")
            config.write_readme()
            self.assertEqual(readme.read_text(encoding="utf-8"), config.README)  # kept's own: updated
            readme.write_text("Kept's data\n(written before the name went lowercase)", encoding="utf-8")
            config.write_readme()
            self.assertEqual(readme.read_text(encoding="utf-8"), config.README)  # still kept's own
            readme.write_text("the user's own note", encoding="utf-8")
            config.write_readme()
            self.assertEqual(readme.read_text(encoding="utf-8"), "the user's own note")  # never overwritten

    def test_the_data_folder_comes_from_the_programs_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "settings.toml"
            with mock.patch.object(config, "program_settings_file", return_value=program):
                with mock.patch.object(config, "INSTALLED", False):
                    self.assertEqual(config.default_data_dir(), config.ROOT / "dev-data")  # never the app's data
                with mock.patch.object(config, "INSTALLED", True):
                    self.assertEqual(config.default_data_dir(), config.home())
                program.write_text("[ocr]\nvideo_frames = 2\n", encoding="utf-8")
                config.write_data_folder(Path("E:/kept data"))
                self.assertEqual(config.default_data_dir(), Path("E:/kept data"))
                self.assertIn("video_frames = 2", program.read_text(encoding="utf-8"))  # the rest kept
                config.write_data_folder(Path("F:/k"))
                self.assertEqual(program.read_text(encoding="utf-8").count("folder ="), 1)  # replaced, not added
                config.write_data_folder(None)
                self.assertEqual(config.chosen_data_folder(), "")


if __name__ == "__main__":
    unittest.main()
