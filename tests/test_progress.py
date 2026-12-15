"""Progress lines: rate, percent, time left, counters; reported every few seconds, not per item."""

import logging
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync.progress import Progress  # noqa: E402


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.capture = Capture()
        self.logger = logging.getLogger("test.progress")
        self.logger.handlers = [self.capture]
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

    def test_reports_every_few_seconds_with_rate_and_time_left(self):
        p = Progress("Saved Messages", total=100, every_seconds=5, clock=lambda: self.now, logger=self.logger)
        # (every_seconds given explicitly: the default is 2 s)
        for _ in range(10):
            self.now += 1
            p.update(2, new_versions=1)
        self.assertEqual(len(self.capture.lines), 2)  # at 5 s and 10 s, not 10 lines
        self.assertEqual(self.capture.lines[-1],
                         "Saved Messages: 20 of 100 messages (20%) · 2.0/s · about 0:40 left · 10 new versions")

    def test_final_line_says_how_long_it_took(self):
        p = Progress("media", unit="files", clock=lambda: self.now, logger=self.logger)
        self.now = 125
        p.update(5)
        p.finish()
        self.assertIn("media: 5 files", self.capture.lines[-1])
        self.assertIn("took 2:05", self.capture.lines[-1])

    def test_counters_read_number_first_and_sizes_as_sizes(self):
        p = Progress("media", total=10, unit="files", clock=lambda: self.now, logger=self.logger)
        self.now = 10
        p.update(3, stored=2, failed=1, bytes=4_205_000_000)
        p.report()
        self.assertEqual(self.capture.lines[-1],
                         "media: 3 of 10 files (30%) · 18/min · about 0:23 left · 2 stored, 1 failed, 4.2 GB")


    def test_a_phase_is_published_for_the_viewer_and_removed_at_the_end(self):
        import json
        import os
        import tempfile
        from tg_sync import config
        saved = config.OUTPUT_DIR
        with tempfile.TemporaryDirectory() as tmp:
            config.OUTPUT_DIR = Path(tmp)
            try:
                p = Progress("media", total=4, unit="files", clock=lambda: self.now, logger=self.logger,
                             phase="downloading files", chat_id=7, total_bytes=4000)
                live = Path(tmp) / "rebuildable" / "live" / f"{p.live_name}.json"   # one file per step (D061)
                self.assertTrue(p.live_name.startswith(f"{os.getpid()}-"))
                self.assertTrue(live.exists())                    # at once: the bar shows before the first file
                self.now += 10
                p.update(1, stored=1, bytes=1000)
                self.now += 1
                p.current_file("a video, 3 KB", 1500, 3000)       # within 2 s of the last write: not yet
                self.assertIsNone(json.loads(live.read_text(encoding="utf-8"))["current"])
                self.now += 2
                p.current_file("a video, 3 KB", 1500, 3000)
                state = json.loads(live.read_text(encoding="utf-8"))
                self.assertEqual((state["chat_id"], state["phase"], state["done"], state["total"]),
                                 (7, "downloading files", 1, 4))
                self.assertEqual((state["bytes"], state["total_bytes"], state["current"]["got"]), (1000, 4000, 1500))
                self.assertAlmostEqual(state["left_seconds"], 13 * 1500 / 2500)  # by bytes, the file part included
                p.finish()
                self.assertFalse(live.exists())
                Progress("plain", logger=self.logger).update(1)   # no phase: nothing written
                self.assertFalse((Path(tmp) / "live").exists() and any((Path(tmp) / "live").iterdir()))
            finally:
                config.OUTPUT_DIR = saved

if __name__ == "__main__":
    unittest.main()
