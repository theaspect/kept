"""Numbers for people: sizes in human units, counts with thousands separators."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import units


class UnitsTest(unittest.TestCase):
    def test_sizes_read_as_people_say_them(self):
        self.assertEqual(
            [units.size(n) for n in (0, 12, 3400, 574e6, 9.47e9, 15.47e9, 154e9, 1.2e12)],
            ["0 B", "12 B", "3.4 KB", "574 MB", "9.5 GB", "15.5 GB", "154 GB", "1.2 TB"],
        )

    def test_counts_have_separators_and_singulars(self):
        self.assertEqual(units.count(3123, "message"), "3,123 messages")
        self.assertEqual(units.count(1, "message"), "1 message")
        self.assertEqual(units.count(1743), "1,743")
        self.assertEqual(units.count(2, "reply", "replies"), "2 replies")

    def test_a_count_at_a_glance(self):  # under a stage's circle (D197: "numbers are too big")
        self.assertEqual(
            [units.short(n) for n in (950, 1000, 2978, 46603, 999_000, 1_234_567, 12_345_678)],
            ["950", "1k", "3k", "47k", "999k", "1.2M", "12M"],
        )
        self.assertEqual(units.short(1640), "1.6k")
        self.assertEqual(units.brief(38_883, "file"), "39k files")  # the user: "38,000 should be ... 38k"
        self.assertEqual(units.brief(1, "link to retry", "links to retry"), "1 link to retry")

    def test_how_long_ago_short(self):
        minute, hour, day = 60, 3600, 86400
        self.assertEqual(
            [units.ago(s) for s in (-5, 30, 5 * minute, 3 * hour, 2 * day + hour, 13 * day, 45 * day, 800 * day)],
            ["now", "now", "5m ago", "3h ago", "2d ago", "1w ago", "1mo ago", "2y ago"],
        )


if __name__ == "__main__":
    unittest.main()
