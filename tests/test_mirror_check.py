"""A mirror's Test on the settings page (D088): links picked from the archive, Telegram's answers described, a site
that does not answer tried once; and the catalog of known mirrors. Telegram is never asked: `ask` stands in."""

import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core import settings as settings_file
from kept.sources.telegram import mirror_check
from kept.store import archive
from kept.viewer import settings_page

VIDEO = {
    "@type": "linkPreview",
    "url": "https://uuinstagram.com/reel/AbC/",
    "site_name": "InstaFix",
    "title": "someone",
    "description": {"@type": "formattedText", "text": "A made-up caption."},
    "type": {
        "@type": "linkPreviewTypeVideo",
        "video": {
            "duration": 91,
            "width": 720,
            "height": 1280,
            "minithumbnail": {"data": "AAAA"},
            "video": {"@type": "file", "size": 16_266_559},
        },
    },
}


class Refused(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class MirrorCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR, config.TDLIB_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        config.TDLIB_DIR = Path(self.tmp.name) / "telegram"
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")
        for i, url in enumerate(
            (
                "https://www.instagram.com/reel/AbC/?bqrl=MTExMQ==",
                "https://example.com/a",
                "https://www.instagram.com/p/DeF/",
                "https://www.instagram.com/reel/AbC/",
            )
        ):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, "
                "status) VALUES (-1001111, ?, ?, 'link_preview', ?, '2026-12-16', 'ok')",
                (i + 1, url, url),
            )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR, config.TDLIB_DIR = self.saved
        self.tmp.cleanup()

    def test_links_come_from_the_archive_clean_and_once(self):
        rule = mirror_check.rule_named("InstaFix")
        self.assertEqual(
            mirror_check.sample_links(self.db, rule),
            ["https://www.instagram.com/reel/AbC/", "https://www.instagram.com/p/DeF/"],
        )  # newest first

    def test_each_answer_is_described(self):
        asked = []
        found = mirror_check.check(self.db, "InstaFix", ask=lambda mirror: asked.append(mirror) or VIDEO)
        self.assertEqual(asked, ["https://uuinstagram.com/reel/AbC/", "https://uuinstagram.com/p/DeF/"])
        self.assertEqual(found["state"], "ok")
        self.assertIn("gave Telegram a preview for 2 of 2 links", found["detail"])
        sample = found["samples"][0]
        self.assertEqual(sample["what"], "a video, 1 min 31 s, 720×1280, 16.3 MB, with a title, a caption")
        self.assertEqual(sample["caption"], "A made-up caption.")
        self.assertEqual(sample["thumb"], "data:image/jpeg;base64,AAAA")

    def test_a_pasted_link_is_asked_about_instead(self):
        asked = []
        mirror_check.check(
            self.db,
            "kkinstagram",
            "https://www.instagram.com/p/GhI/?fqnt=MTExMQ==",
            ask=lambda mirror: asked.append(mirror) or VIDEO,
        )
        self.assertEqual(asked, ["https://kkinstagram.com/p/GhI/"])

    def test_a_site_that_does_not_answer_is_tried_once(self):
        def ask(mirror):
            raise Refused("Request timeout exceeded")

        found = mirror_check.check(self.db, "ddinstagram", ask=ask)
        self.assertEqual(found["state"], "warn")
        self.assertEqual(len(found["samples"]), 1)
        self.assertIn("does not answer", found["samples"][0]["what"])

    def test_what_cannot_be_tested_says_why(self):
        self.assertEqual(mirror_check.check(self.db, "no such")["state"], "warn")
        self.assertEqual(mirror_check.check(self.db, "FxBsky", ask=lambda m: VIDEO)["state"], "off")  # no link yet
        found = mirror_check.check(self.db, "InstaFix", "https://example.com/x", ask=lambda m: VIDEO)
        self.assertIn("does not match", found["detail"])

    def test_the_page_lists_every_known_mirror(self):
        known = settings_page.known_mirrors()
        names = [k["name"] for k in known]
        for name in ("FixupX", "InstaFix", "kkinstagram", "vxinstagram", "ddinstagram"):
            self.assertIn(name, names)
        self.assertEqual({k["name"]: k["works"] for k in known}["vxinstagram"], False)
        for k in known:  # every pattern compiles and fills its own template
            groups = set(re.compile(k["match"]).groupindex)
            self.assertTrue(set(re.findall(r"{(\w+)}", k["mirror"])) <= groups, k["name"])
        defaults = {(r.name, r.mirror) for r in settings_file.DEFAULT_MIRRORS}
        self.assertTrue(defaults <= {(k["name"], k["mirror"]) for k in known})  # the built-in ones are described


if __name__ == "__main__":
    unittest.main()
