"""Pages as resources (D252, 45-TRANSLATION step 5c): a capture's answer is the page's projection, once per page,
shown on every card linking it; the log keeps every attempt; a later "none" leaves an answer kept; the archive's
link previews moved by schema 52. Made-up messages and previews; no network."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, captures, projections
from kept.viewer import viewer

CHAT = -1001111111111
PAGE = "https://example.com/a"
PREVIEW = {"@type": "linkPreview", "url": PAGE, "site_name": "Example", "title": "A made-up page about gardens"}


def message(number: int, text: str) -> dict:
    return {
        "@type": "message", "id": number << 20, "chat_id": CHAT, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": CHAT},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }  # fmt: skip


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for number in (1, 2):
            raw_messages.record(self.db, message(number, f"look {PAGE}"), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def cards_captures(self) -> dict[int, list[dict]]:
        a = viewer.Archive(archive.path())
        try:
            return a.captures(CHAT, [1 << 20, 2 << 20])
        finally:
            a.close()

    def test_a_preview_is_the_pages_and_every_card_linking_it_shows_it(self):
        captures.record(self.db, message(1, ""), PAGE, "link_preview", PAGE, "ok", raw=PREVIEW)
        self.db.commit()
        logged = self.db.execute("SELECT status, raw FROM link_captures").fetchall()
        self.assertEqual([tuple(r) for r in logged], [("ok", None)])  # the attempt; its answer is the page's
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(k["value"])["title"] for k in kept], [PREVIEW["title"]])
        found = self.cards_captures()
        for number in (1, 2):  # the second message never captured it: the page is the same
            shown = [json.loads(c["raw"])["title"] for c in found[number << 20] if c["kind"] == "link_preview"]
            self.assertEqual(shown, [PREVIEW["title"]], number)

    def test_a_later_none_leaves_the_preview(self):
        captures.record(self.db, message(1, ""), PAGE, "link_preview", PAGE, "ok", raw=PREVIEW)
        captures.record(self.db, message(2, ""), PAGE, "link_preview", PAGE, "unavailable", "no preview now")
        self.db.commit()
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual(len(kept), 1)  # still the preview
        statuses = [r[0] for r in self.db.execute("SELECT status FROM link_captures ORDER BY id")]
        self.assertEqual(statuses, ["ok", "unavailable"])  # both attempts in the log

    def test_previews_kept_in_the_log_become_the_pages(self):
        """Schema 52: the newest preview of each page is its projection, an earlier different one in the history;
        the log's answers emptied."""
        from kept.transitional import archive_0052_preview_projections as upgrade

        older = {**PREVIEW, "title": "An older made-up title"}
        for number, raw, at in ((1, older, "2026-01-01T00:00:00Z"), (2, PREVIEW, "2026-01-02T00:00:00Z")):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
                "VALUES (?, ?, ?, 'link_preview', ?, ?, 'ok', ?)",
                (CHAT, number << 20, PAGE + "?utm_source=made-up" if number == 2 else PAGE, PAGE, at, json.dumps(raw)),
            )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = projections.made(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(k["value"])["title"] for k in kept], [PREVIEW["title"]])
        earlier = projections.history(self.db, "page", PAGE, "preview")
        self.assertEqual([json.loads(h["value"])["title"] for h in earlier], ["An older made-up title"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)
        shown = [json.loads(c["raw"])["title"] for c in self.cards_captures()[1 << 20] if c["kind"] == "link_preview"]
        self.assertEqual(shown, [PREVIEW["title"]])


class MirrorsTest(PagesTest):
    """A mirror's preview of a post (FixupX's of an x.com post) is the post's page `preview` by that mirror (5c.3)."""

    POST = "https://x.com/someone/status/1"
    MIRROR = "https://fixupx.com/someone/status/1"
    SAID = {"@type": "linkPreview", "url": MIRROR, "site_name": "FixupX", "title": "Someone's made-up post"}

    def setUp(self):
        super().setUp()
        for number in (3, 4):
            raw_messages.record(self.db, message(number, f"see {self.POST}"), "history")
        self.db.commit()

    def test_a_mirrors_preview_is_the_posts_page_and_every_card_shows_it(self):
        captures.record(self.db, message(3, ""), self.MIRROR, "mirror_preview", self.POST, "ok", "FixupX", self.SAID)
        self.db.commit()
        kept = self.db.execute(
            "SELECT resource_key, producer, strength FROM projections WHERE kind = 'preview'"
        ).fetchall()
        self.assertEqual([tuple(r) for r in kept], [(self.POST, "mirror:fixupx.com", 1)])
        a = viewer.Archive(archive.path())
        try:
            found = a.captures(CHAT, [3 << 20, 4 << 20])
        finally:
            a.close()
        for number in (3, 4):
            shown = [
                (c["detail"], json.loads(c["raw"])["title"])
                for c in found[number << 20]
                if c["kind"] == "mirror_preview"
            ]
            self.assertEqual(shown, [("FixupX", self.SAID["title"])], number)

    def test_mirrors_kept_in_the_log_become_the_pages(self):
        from kept.transitional import archive_0053_mirror_projections as upgrade

        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
            "VALUES (?, ?, ?, 'mirror_preview', ?, '2026-01-02T00:00:00Z', 'ok', 'FixupX', ?)",
            (CHAT, 3 << 20, self.MIRROR, self.POST, json.dumps(self.SAID)),
        )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = projections.made(self.db, "page", self.POST, "preview")
        self.assertEqual([(k["producer"], json.loads(k["value"])["title"]) for k in kept],
                         [("mirror:fixupx.com", self.SAID["title"])])  # fmt: skip
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_captures WHERE raw IS NOT NULL").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
