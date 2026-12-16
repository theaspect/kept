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

class FileTypesTest(unittest.TestCase):  # Q120: has:document, has:audio, has:file, type:pdf
    def setUp(self):
        import tempfile
        from kept.core import config
        from kept.store import archive, versions
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

        def message(n, content_type, text=""):
            content = {"@type": content_type, "text": {"@type": "formattedText", "text": text or f"m{n}", "entities": []}}
            versions.record(self.db, {"@type": "message", "id": n << 20, "chat_id": 7, "date": 1767225600 + n,
                                      "sender_id": {"@type": "messageSenderChat", "chat_id": 7}, "content": content},
                            "history")
        message(1, "messageDocument")
        message(2, "messageText")     # a link preview holding a zip, kept
        message(3, "messageAudio")
        message(4, "messageText")     # nothing
        for n, role, mime, sha in ((1, "document.document", "application/pdf", None),
                                   (2, "link_preview.type.document.document", "application/x-zip-compressed", "aa"),
                                   (3, "audio.audio", "audio/mpeg", None)):
            self.db.execute("INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                            "status, sha256, updated_at) VALUES (7, ?, ?, ?, 3, ?, 1, ?, ?, 'now')",
                            (n << 20, f"U{n}", role, mime, "stored" if sha else "pending", sha))
        self.db.execute("INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) "
                        "VALUES ('aa', 3, 'application/zip', '.zip', 'inline', x'00', 'now')")
        self.db.commit()

    def tearDown(self):
        from kept.core import config
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def found(self, text):
        return sorted(m >> 20 for _, m in smart.find(self.db, smart.parse(text)).keys)

    def test_kinds_and_types_of_files(self):
        self.assertEqual(self.found("has:document"), [1, 2])     # the message's own, and one in its preview
        self.assertEqual(self.found("has:audio"), [3])
        self.assertEqual(self.found("has:file"), [1, 2, 3])
        self.assertEqual(self.found("-has:file"), [4])
        self.assertEqual(self.found("type:pdf"), [1])            # by its MIME type (not stored yet)
        self.assertEqual(self.found("type:.zip"), [2])           # by the stored file's extension
        self.assertEqual(self.found("type:mp3"), [3])            # audio/mpeg
        self.assertEqual(self.found("-type:pdf has:file"), [2, 3])
        self.assertEqual(smart.parse("type:p/df").problems, ["type:p/df is not a file extension (pdf, zip, mp3...)"])


if __name__ == "__main__":
    unittest.main()
