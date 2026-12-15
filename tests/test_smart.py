"""Smart search: parsing words and filters into a query."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.viewer import smart  # noqa: E402


class ParseTest(unittest.TestCase):
    def test_words_filters_and_exclusions(self):
        q = smart.parse('cats has:video site:x -is:deleted from:"Новости канал" in:Saved after:2026-01-01 -dogs')
        self.assertEqual(q.words, ["cats"])
        self.assertEqual(q.not_words, ["dogs"])
        self.assertEqual(q.tags, [("video", False), ("twitter", False), ("deleted", True)])
        self.assertEqual(q.sources, [("Новости канал", False)])
        self.assertEqual(q.chats, [("Saved", False)])
        self.assertEqual(q.after, "2026-01-01")

    def test_forwarded_is_not_direct_and_from_direct_is_direct(self):
        self.assertEqual(smart.parse("is:forwarded").tags, [("direct", True)])
        self.assertEqual(smart.parse("-is:forwarded from:direct").tags, [("direct", False), ("direct", False)])

    def test_urls_stay_words_and_mistakes_are_reported(self):
        q = smart.parse("https://x.com/a has:nothing before:soon")
        self.assertEqual(q.words, ["https://x.com/a"])
        self.assertEqual(q.problems, ["unknown filter has:nothing", "before:soon is not a date (YYYY-MM-DD)"])

    def test_hashtags_are_filters(self):
        q = smart.parse("#Утро -#tea beans")
        self.assertEqual(q.tags, [("hashtag:утро", False), ("hashtag:tea", True)])
        self.assertEqual(q.words, ["beans"])

    def test_fts_quotes_safely(self):
        self.assertEqual(smart.fts(['a"b', "c"]), '"a""b" "c"*')
        self.assertEqual(smart.fts(["x", "y"], prefix_last=False, joiner=" OR "), '"x" OR "y"')

    def test_quote_for_the_search_box(self):
        self.assertEqual(smart.quote("Saved Messages"), '"Saved Messages"')
        self.assertEqual(smart.quote("Новости"), "Новости")



class OwnTagTerm(unittest.TestCase):
    def test_tag_term_finds_own_tags(self):
        q = smart.parse("cats tag:Read_Later -tag:done")
        self.assertEqual(q.tags, [("tag:read_later", False), ("tag:done", True)])
        self.assertEqual(q.words, ["cats"])

if __name__ == "__main__":
    unittest.main()
