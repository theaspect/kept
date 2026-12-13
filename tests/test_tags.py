"""Generated tags over the viewer's test archive: membership and the filtered timeline."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from telegram_sync import tags  # noqa: E402


class ParseTest(unittest.TestCase):
    def test_known_keys_only_without_duplicates(self):
        self.assertEqual(tags.parse("video,bogus,from:-1009,video,from-user:77,from:abc"),
                         ["video", "from:-1009", "from-user:77"])
        self.assertEqual(tags.parse(None), [])

    def test_filter_sql_requires_every_tag(self):
        sql, args = tags.filter_sql(["video", "deleted"], 7)
        self.assertEqual(sql.count(" AND l.message_id IN ("), 2)
        self.assertEqual(args, [7, 7, 7])


if __name__ == "__main__":
    unittest.main()
