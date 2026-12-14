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


if __name__ == "__main__":
    unittest.main()
