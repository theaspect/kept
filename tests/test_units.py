"""Numbers for people: sizes in human units, counts with thousands separators."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import units  # noqa: E402


class UnitsTest(unittest.TestCase):
    def test_sizes_read_as_people_say_them(self):
        self.assertEqual([units.size(n) for n in (0, 12, 3400, 574e6, 9.47e9, 15.47e9, 154e9, 1.2e12)],
                         ["0 B", "12 B", "3.4 KB", "574 MB", "9.5 GB", "15.5 GB", "154 GB", "1.2 TB"])

    def test_counts_have_separators_and_singulars(self):
        self.assertEqual(units.count(3123, "message"), "3,123 messages")
        self.assertEqual(units.count(1, "message"), "1 message")
        self.assertEqual(units.count(1743), "1,743")
        self.assertEqual(units.count(2, "reply", "replies"), "2 replies")


if __name__ == "__main__":
    unittest.main()
