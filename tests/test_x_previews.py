"""Liked X posts previewed (D138): FxEmbed's answer kept as a newer version of the like (author, full text, files to
download), a later import of the same export seeing nothing new, deleted posts not asked again, errors asked again
later, and the files downloaded from X's servers or FxEmbed's copy. Made-up exports and answers; no network."""

import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import x_export as fx
from kept.core import config
from kept.sources.x import importer, posts, previews
from kept.store import archive

LIKED = fx.snowflake(1609502400 + 5)
LIKES = [
    {
        "tweetId": LIKED,
        "fullText": "a liked made-up post, cut sho…",
        "expandedUrl": "https://twitter.com/i/web/status/1",
    }
]
POST = {
    "type": "status",
    "id": LIKED,
    "url": f"https://x.com/someone/status/{LIKED}",
    "text": "a liked made-up post, cut short in the export but whole here",
    "created_timestamp": 1609502405,
    "author": {"name": "Some One", "screen_name": "someone"},
    "media": {
        "photos": [{"type": "photo", "url": "https://pbs.twimg.com/media/made-up.jpg", "width": 800, "height": 600}],
        "videos": [
            {
                "type": "video",
                "url": "https://video.twimg.com/made-up/low.mp4",
                "width": 1280,
                "height": 720,
                "filesize": 1000,
                "formats": [
                    {"container": "mp4", "bitrate": 100, "url": "https://video.twimg.com/a.mp4"},
                    {"container": "mp4", "bitrate": 900, "url": "https://video.twimg.com/b.mp4"},
                    {"container": "m3u8", "url": "https://video.twimg.com/c.m3u8"},
                ],
            }
        ],
    },
}
JPEG = b"\xff\xd8\xff\xe0" + b"made-up picture" * 20
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"made-up video" * 20


class XPreviewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.zip = fx.make(Path(self.tmp.name) / "twitter-made-up.zip", 1767236400, [], LIKES, [], media={})
        importer.run(self.zip, with_media=False, say=lambda _: None)
        self.like = self.db.execute(
            "SELECT chat_id, message_id FROM latest_versions WHERE json_extract(raw, '$.kind') = 'like'"
        ).fetchone()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def latest(self) -> dict:
        return json.loads(
            self.db.execute(
                "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", self.like
            ).fetchone()[0]
        )

    def test_a_liked_post_gets_its_author_full_text_and_files(self):
        step = previews.PreviewStep()
        self.assertEqual(len(step.pending(self.db)), 1)
        with mock.patch.object(previews, "ask", return_value=("ok", "", POST)):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        raw = self.latest()
        self.assertEqual(posts.rich_text(raw)["text"], POST["text"])  # the whole text, not the export's cut
        self.assertEqual(posts.item_of(raw).forward.name, "Some One (@someone)")  # its author, as the card's header
        urls = [f["url"] for f in raw["files"]]
        self.assertEqual(urls, ["https://pbs.twimg.com/media/made-up.jpg?name=orig", "https://video.twimg.com/b.mp4"])
        pending = self.db.execute("SELECT count(*) FROM message_files WHERE status = 'pending'").fetchone()[0]
        self.assertEqual(pending, 2)
        self.assertEqual(step.pending(self.db), [])  # asked once
        self.assertEqual(importer.run(self.zip, with_media=False, say=lambda _: None).get("likes same"), 1)
        self.assertEqual(self.latest().get("preview", {}).get("text"), POST["text"])  # the import kept it

    def test_a_picture_is_asked_at_its_original_size_once(self):  # name=orig twice: X answered 404 (2026-12-24)
        for given in ("https://pbs.twimg.com/media/made-up.jpg", "https://pbs.twimg.com/media/made-up.jpg?name=orig",
                      "https://pbs.twimg.com/media/made-up.jpg?name=orig&name=orig",
                      "https://pbs.twimg.com/media/made-up.jpg?format=jpg&name=small"):  # fmt: skip
            self.assertEqual(previews.original_size(given).count("name="), 1, given)
            self.assertTrue(previews.original_size(given).endswith("name=orig"), given)
        self.assertIn("format=jpg", previews.original_size("https://pbs.twimg.com/media/made-up.jpg?format=jpg"))

    def test_a_kept_address_with_name_twice_is_asked_once_whatever_its_type(self):  # the entries name no type
        twice, video = "https://pbs.twimg.com/media/made-up.png?name=orig&name=orig", "https://video.twimg.com/b.mp4"
        files = [{"key": "a", "url": twice}, {"key": "b", "url": video}]
        db = mock.Mock()
        db.execute.return_value.fetchone.return_value = (json.dumps({"files": files}),)
        step = previews.FileStep()
        self.assertEqual(step.sources(db, 1, 2, "a"), ["https://pbs.twimg.com/media/made-up.png?name=orig"])
        self.assertEqual(step.sources(db, 1, 2, "b"), [video])  # a video's address as it is

    def test_a_deleted_post_is_not_asked_again_and_an_error_is_asked_a_day_later(self):
        step = previews.PreviewStep()
        with mock.patch.object(previews, "ask", return_value=("error", "503 Service Unavailable", None)):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        self.assertEqual(step.pending(self.db), [])  # not again within a day
        self.db.execute("UPDATE link_captures SET captured_at = '2020-01-01T00:00:00+00:00'")
        self.assertEqual(len(step.pending(self.db)), 1)  # a day later: again
        with mock.patch.object(previews, "ask", return_value=("unavailable", "deleted: gone", None)):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        self.db.execute("UPDATE link_captures SET captured_at = '2020-01-01T00:00:00+00:00'")
        self.assertEqual(step.pending(self.db), [])  # deleted: never again
        self.db.commit()
        from kept.store import items
        from kept.viewer import viewer

        a = viewer.Archive(archive.path())
        try:
            caps = a.captures(self.like[0], [self.like[1]]).get(self.like[1], [])
        finally:
            a.close()
        notes = items.capture_parts(self.latest(), caps, lambda unique_id: None, None, lambda chat, number: None)[2]
        self.assertEqual([(n["what"], n["why"]) for n in notes], [("liked post", "deleted: gone")])  # said on its card

    def test_a_post_shown_only_when_logged_in_is_not_asked_again(self):  # 133 of 159 answers were 401 (2026-12-25)
        import io
        import urllib.error

        for code in (401, 403):
            refused = urllib.error.HTTPError(
                "https://api.fxtwitter.com/2/status/1",
                code,
                "Unauthorized",
                {},
                io.BytesIO(b'{"message": "PRIVATE_TWEET"}'),
            )
            with mock.patch.object(previews.web, "get", side_effect=refused):
                status, detail, post = previews.ask("1111111111111111111")
            self.assertEqual((status, post), ("unavailable", None))  # not an error: never asked again
            self.assertIn("logged in", detail)
            self.assertIn("PRIVATE_TWEET", detail)  # FxEmbed's own word kept

    def test_after_three_tries_a_post_or_a_file_is_skipped(self):  # "after few retries mark as skipped and go on"
        step = previews.PreviewStep()
        for _ in range(previews.TRIES):
            self.db.execute("UPDATE link_captures SET captured_at = '2020-01-01T00:00:00+00:00'")  # a day later
            with mock.patch.object(previews, "ask", return_value=("error", "503 Service Unavailable", None)):
                step.keep(self.db, step.process(self.db, step.pending(self.db)))
        status, detail = self.db.execute("SELECT status, detail FROM link_captures ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((status, detail), ("unavailable", "skipped after 3 tries: 503 Service Unavailable"))
        self.db.execute("UPDATE link_captures SET captured_at = '2020-01-01T00:00:00+00:00'")
        self.assertEqual(step.pending(self.db), [])  # never again
        with mock.patch.object(previews, "ask", return_value=("ok", "", POST)):
            self.db.execute("DELETE FROM link_captures")
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        files = previews.FileStep()
        work = files.pending(self.db)[:1]
        for n in range(1, previews.TRIES + 1):
            files.keep(self.db, [mock.Mock(result=(*work[0].payload, None, "x.com: 503"))])
            status, error = self.db.execute(
                "SELECT status, error FROM message_files WHERE unique_id = ?", (work[0].payload[2],)
            ).fetchone()
            self.assertEqual(status, "gone" if n == previews.TRIES else "failed")
        self.assertEqual(error, "skipped after 3 tries: x.com: 503")

    def test_five_errors_in_a_row_end_the_step_for_the_run(self):
        step = previews.PreviewStep()
        step.errors = previews.IN_A_ROW
        with self.assertRaises(RuntimeError):
            step.process(self.db, step.pending(self.db))

    def test_the_files_come_from_x_then_fxembed_when_allowed(self):
        with mock.patch.object(previews, "ask", return_value=("ok", "", POST)):
            step = previews.PreviewStep()
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        files = previews.FileStep(via_fxembed=True)
        work = files.pending(self.db)
        self.assertEqual(len(work), 2)
        asked = []

        def get(url, headers, site, timeout=20):
            asked.append(url)
            if "pbs.twimg.com" in url:
                raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
            return JPEG if "photo" in url else MP4

        with mock.patch.object(previews.web, "get", side_effect=get):
            files.keep(self.db, files.process(self.db, work))
        self.assertIn(f"https://d.fxtwitter.com/i/status/{LIKED}/photo/1", asked)  # X refused: FxEmbed's copy
        stored = self.db.execute("SELECT count(*) FROM message_files WHERE status = 'stored'").fetchone()[0]
        self.assertEqual(stored, 2)
        without = previews.FileStep(via_fxembed=False)
        self.assertEqual(without.sources(self.db, *self.like, work[0].payload[2])[1:], [])  # off: X's servers only

    def test_off_in_settings_no_steps(self):
        from kept.core.settings import LinkSettings, Settings

        self.assertEqual(previews.steps(Settings(links=LinkSettings(x_previews=False, translations=()))), [])
        self.assertEqual([s.name for s in previews.steps(Settings())], ["x-previews", "x-files", "x-translations"])


if __name__ == "__main__":
    unittest.main()
