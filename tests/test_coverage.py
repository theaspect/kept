"""History coverage: spans joined, gaps between them, the summary for a chat's status."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive, coverage
from kept.core import config  # noqa: E402


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.executemany("INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
                            "first_seen_at) VALUES (7, ?, ?, 'u', 0, 0, 'now')", [(i, 1000 + i) for i in range(1, 11)])

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def run_span(self, low, high, to_start=False, at_newest=True):
        run = coverage.start(self.db, 7, high, at_newest)
        coverage.extend(self.db, run, low, high, to_start=to_start, finished=True)

    def test_how_much_of_the_history_is_archived_by_time(self):  # "why 69 if there are 15k messages?", 2026-12-16
        # messages 1..10 sent at 1001..1010; the chat's first message at 1000 (older than anything archived)
        self.assertIsNone(coverage.share_of_time(self.db, 7, 0, 1010))       # no first date: nothing to measure
        self.run_span(7, 10)                                                  # read: 1007..1010 of 1000..1010
        self.assertAlmostEqual(coverage.share_of_time(self.db, 7, 1000, 1010), 0.3)
        self.run_span(3, 5)                                                   # and 1003..1005: two stretches
        self.assertAlmostEqual(coverage.share_of_time(self.db, 7, 1000, 1010), 0.5)
        self.run_span(1, 4, to_start=True)                                    # reached the start: from 1000
        self.assertAlmostEqual(coverage.share_of_time(self.db, 7, 1000, 1010), 0.8)

    def test_untracked_chat(self):
        self.assertEqual(coverage.summary(self.db, 7), {"tracked": False})

    def test_one_complete_read(self):
        self.run_span(1, 10, to_start=True)
        c = coverage.summary(self.db, 7)
        self.assertTrue(c["complete"])
        self.assertEqual((c["gaps"], c["untracked"]), (0, 0))

    def test_interrupted_runs_leave_a_gap_until_a_run_crosses_it(self):
        self.run_span(1, 4, to_start=True)   # an old run read the beginning
        self.run_span(7, 10)                 # a newer run stopped at 7
        found = coverage.spans(self.db, 7)
        self.assertEqual([(s.low, s.high) for s in found], [(1, 4), (7, 10)])
        self.assertTrue(coverage.gap_between(found, 4, 7))
        self.assertFalse(coverage.gap_between(found, 7, 9))
        self.assertFalse(coverage.gap_between(found, 4, 5))  # 5 is in no span: unknown, not a gap
        c = coverage.summary(self.db, 7)
        self.assertEqual((c["gaps"], c["complete"], c["untracked"]), (1, False, 2))
        self.run_span(3, 10)                 # a later run read through the hole
        self.assertEqual([(s.low, s.high, s.to_start) for s in coverage.spans(self.db, 7)], [(1, 10, True)])
        self.assertTrue(coverage.summary(self.db, 7)["complete"])

    def test_a_range_read_does_not_claim_the_beginning(self):
        self.run_span(5, 10)
        c = coverage.summary(self.db, 7)
        self.assertEqual((c["to_start"], c["low"], c["complete"]), (False, 5, False))


if __name__ == "__main__":
    unittest.main()
