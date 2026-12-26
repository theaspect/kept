"""The privacy check before a commit (scripts/privacy_scan.py): the archive's names, handles, links and messages'
words are found in a line, a verdict lets a term through, and a PC without an archive lets everything through.
A made-up archive only."""

import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import privacy_scan


def made_up_data_folder(root: Path) -> Path:
    (root / "backup").mkdir(parents=True)
    (root / "rebuildable").mkdir()
    db = sqlite3.connect(root / "backup" / "archive.sqlite")
    db.execute("CREATE TABLE chats (chat_id INTEGER, title TEXT)")
    db.execute("CREATE TABLE users (user_id INTEGER, first_name TEXT, last_name TEXT, username TEXT)")
    db.execute("CREATE TABLE link_captures (url TEXT)")
    db.executemany("INSERT INTO chats VALUES (?, ?)", [(1, "Lantern Club"), (2, "Quillfeather")])
    db.execute("INSERT INTO users VALUES (1, 'Someone', 'Madeupovich', 'someone_madeup')")
    db.execute("INSERT INTO link_captures VALUES ('https://t.me/madeupchannel/1111')")
    db.execute("INSERT INTO link_captures VALUES ('https://example.com/a/made-up/page')")
    db.commit()
    db.close()
    db = sqlite3.connect(root / "rebuildable" / "derived.sqlite")
    db.execute("CREATE VIRTUAL TABLE message_search USING fts5(text, tokenize = 'unicode61 remove_diacritics 2')")
    db.execute("INSERT INTO message_search VALUES ('the lighthouse keeper counted seven ships before dawn today')")
    db.commit()
    db.close()
    return root


class PrivacyScanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.terms = privacy_scan.Terms([made_up_data_folder(Path(cls.tmp.name))])

    @classmethod
    def tearDownClass(cls):
        cls.terms.close()
        cls.tmp.cleanup()

    def kinds(self, line: str) -> dict[str, str]:
        return dict(self.terms.found(line))

    def test_names_and_handles_of_the_archive(self):
        self.assertEqual(self.kinds("a post of the lantern club, said"), {"lantern club": "chat title"})
        self.assertEqual(self.kinds("Quillfeather wrote"), {"quillfeather": "chat title"})
        self.assertIn("someone madeupovich", self.kinds("Someone Madeupovich asked"))
        self.assertIn("someone_madeup", self.kinds("from @someone_madeup"))
        self.assertEqual(self.kinds("see t.me/madeupchannel/2222")["madeupchannel"], "t.me or X handle")

    def test_a_kept_link(self):
        self.assertEqual(self.kinds("https://example.com/a/made-up/page.")["example.com/a/made-up/page"], "kept link")

    def test_a_run_of_a_messages_words(self):
        found = self.kinds('quote: "The lighthouse keeper counted seven ships before dawn"')
        self.assertIn("the lighthouse keeper counted seven ships before dawn", found)
        self.assertEqual(self.kinds("the lighthouse keeper counted six ships before dawn"), {})  # not as written
        self.assertEqual(self.kinds("the lighthouse keeper counted seven ships"), {})  # too short to tell

    def test_nothing_in_ordinary_text(self):
        self.assertEqual(self.kinds("def lantern(x): return quill + feather  # the club's lantern"), {})

    def test_a_quote_the_repository_holds_already_is_not_new(self):
        line = "The lighthouse keeper counted seven ships before dawn"
        old = {hash(" ".join(privacy_scan.words(line)))}
        with mock.patch.object(self.terms, "committed", lambda: old):
            self.assertEqual(self.kinds(line), {})
            found = self.kinds("so: the lighthouse keeper counted seven ships before dawn today")
            self.assertIn("lighthouse keeper counted seven ships before dawn today", found)  # its new part

    def test_a_verdict_lets_a_term_through_where_it_covers(self):
        decisions = [{"term": "quillfeather", "where": "docs/*", "verdict": "not a leak"}]
        self.assertTrue(privacy_scan.allowed(decisions, "quillfeather", "docs/a.md"))
        self.assertFalse(privacy_scan.allowed(decisions, "quillfeather", "src/a.py"))
        decisions.append({"term": "quillfeather", "where": "*", "verdict": "leak"})  # the latest verdict wins
        self.assertFalse(privacy_scan.allowed(decisions, "quillfeather", "docs/a.md"))

    def made_up_list(self):  # the user's real list stays out of the tests
        return mock.patch.object(
            privacy_scan, "shared_words", return_value=privacy_scan.Shared({"words": [r"\bzorblaxian\b"]})
        )

    def test_no_archive_still_checks_the_list(self):  # D221: only the archive may be missing, and it is said
        args = mock.Mock(staged=True, history=False, message=None, push=None, shown=3)
        err, out = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(privacy_scan, "data_folders", return_value=[]),
            mock.patch.object(privacy_scan, "staged", return_value=iter([("notes.md", "plain words")])),
            self.made_up_list(),
            redirect_stderr(err),
        ):
            self.assertEqual(privacy_scan.scan(args), 0)
        self.assertIn("no kept archive", err.getvalue())
        with (
            mock.patch.object(privacy_scan, "data_folders", return_value=[]),
            mock.patch.object(privacy_scan, "staged", return_value=iter([("notes.md", "the Zorblaxian plan")])),
            self.made_up_list(),
            redirect_stderr(err),
            redirect_stdout(out),
        ):
            self.assertEqual(privacy_scan.scan(args), 1)
        self.assertIn("zorblaxian", out.getvalue())

    def test_a_staged_leak_stops_the_commit(self):
        args = mock.Mock(staged=True, history=False, message=None, push=None, shown=3)
        out = io.StringIO()
        with (
            self.made_up_list(),
            mock.patch.object(privacy_scan, "data_folders", return_value=[Path(self.tmp.name)]),
            mock.patch.object(privacy_scan, "staged", return_value=iter([("notes.md", "Quillfeather's post")])),
            mock.patch.object(privacy_scan, "read_decisions", return_value=[]),
            redirect_stdout(out),
        ):
            self.assertEqual(privacy_scan.scan(args), 1)
        self.assertIn("notes.md: Quillfeather's post", out.getvalue())


if __name__ == "__main__":
    unittest.main()
