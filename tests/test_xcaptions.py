"""X's captions of a linked post's video: parsed from the HLS playlists, once per post, searchable. No network: the
servers are faked."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import ThrottleSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import raw_messages
from kept.sources.x import module, xcaptions
from kept.store import archive, captures

MASTER = "https://video.twimg.com/amplify_video/1111/pl/MasterKey.m3u8?tag=29"
TRACK = "https://video.twimg.com/amplify_video/1111/pl/s0/SubsKey.m3u8"
SEGMENT = "https://video.twimg.com/subtitles/amplify_video/1111/0/SegmentKey.vtt"
PAGES = {
    MASTER: "#EXTM3U\n"
    '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="en (auto-generated)",DEFAULT=NO,'
    'URI="/amplify_video/1111/pl/s0/SubsKey.m3u8",LANGUAGE="en",'
    'CHARACTERISTICS="twitter.show-text-when-muted,twitter.auto-generated"\n'
    '#EXT-X-MEDIA:NAME="Audio",TYPE=AUDIO,GROUP-ID="audio",URI="/amplify_video/1111/pl/mp4a/a.m3u8"\n',
    TRACK: "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:108.000,\n/subtitles/amplify_video/1111/0/SegmentKey.vtt\n"
    "#EXT-X-ENDLIST\n",
    SEGMENT: "WEBVTT\n\n00:00:00.280 --> 00:00:01.381\n<X-word-ms ms=60,160 index=1>A made-up first line</X-word-ms>"
    "\n\n00:00:01.461 --> 00:00:04.302\n<X-word-ms ms=79 index=2>and a second one &amp; more</X-word-ms>\n",
}


def answer(with_video=True):
    media = {
        "videos": [
            {
                "type": "video",
                "formats": [
                    {"container": "m3u8", "url": MASTER},
                    {"container": "mp4", "url": "https://video.twimg.com/x.mp4"},
                ],
            }
        ]
    }
    return {"code": 200, "status": {"id": "1111", "media": media if with_video else {}}}


def message(message_id, url="https://x.com/someone/status/1111"):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messageText",
            "text": {
                "@type": "formattedText",
                "text": url,
                "entities": [
                    {"@type": "textEntity", "offset": 0, "length": len(url), "type": {"@type": "textEntityTypeUrl"}}
                ],
            },
        },
    }


class XCaptionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.throttle = Throttle(ThrottleSettings(), clock=lambda: 0.0, sleep=lambda s: None)
        self.asked = []

        def fake_get(url):
            self.asked.append(url)
            return PAGES[url]

        patcher = mock.patch.object(xcaptions, "_get_text", side_effect=fake_get)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def captured(self):
        return [tuple(r) for r in self.db.execute("SELECT kind, status FROM link_captures WHERE kind = 'captions'")]

    def test_playlists_and_webvtt_are_read(self):
        tracks = xcaptions.parse_tracks(PAGES[MASTER], MASTER)
        self.assertEqual(
            tracks, [{"language": "en", "label": "en (auto-generated)", "auto_generated": True, "playlist": TRACK}]
        )
        self.assertEqual(xcaptions.parse_segments(PAGES[TRACK], TRACK), [SEGMENT])
        self.assertEqual(xcaptions.vtt_text(PAGES[SEGMENT]), "A made-up first line\nand a second one & more")

    def test_captions_are_kept_once_and_searchable(self):
        m = message(1 << 20)
        raw_messages.record(self.db, m, "history")
        xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle, answer())
        self.assertEqual(self.captured(), [("captions", "ok")])
        self.assertEqual(self.asked, [MASTER, TRACK, SEGMENT])
        found = self.db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'second'").fetchone()
        self.assertEqual(found[0], 1)  # the captions joined the search
        xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle, answer())
        self.assertEqual(len(self.asked), 3)  # once per post, ever
        logged = self.db.execute("SELECT * FROM link_captures WHERE kind = 'captions'")
        raw = json.loads(captures.answers(self.db, logged)[0]["raw"])  # the post page's captions (D252)
        part = module.captions_part({"raw": json.dumps(raw)})
        self.assertEqual(part["tracks"][0]["label"], "en (auto-generated)")  # "💬 Captions · en (auto-generated)"
        self.assertIn("A made-up first line", part["tracks"][0]["text"])

    def with_fxembed_captions(self, captions):
        found = answer()
        if captions is not None:
            found["status"]["media"]["videos"][0]["captions"] = captions
        return found

    def test_fxembed_captions_skip_the_playlists(self):
        m = message(1 << 20)
        raw_messages.record(self.db, m, "history")
        tracks = [
            {
                "language": "en",
                "label": "en (auto-generated)",
                "auto_generated": True,
                "format": "vtt",
                "url": SEGMENT,
                "segments": [SEGMENT],
            }
        ]
        xcaptions.capture(
            self.db,
            m,
            "https://x.com/someone/status/1111",
            self.throttle,
            self.with_fxembed_captions(tracks),
            order=("fxembed", "x"),
        )
        self.assertEqual(self.asked, [SEGMENT])  # only the text: no master, no track playlist
        found = captures.answers(self.db, self.db.execute("SELECT * FROM link_captures WHERE kind = 'captions'"))[0]
        detail, raw = found["detail"], found["raw"]  # its answer from the post's page (D252)
        self.assertEqual(detail, "captions (via FxEmbed)")
        self.assertIn("A made-up first line", raw)

    def test_without_fxembed_captions_the_next_source_reads_them(self):
        m = message(1 << 20)
        raw_messages.record(self.db, m, "history")
        xcaptions.capture(
            self.db,
            m,
            "https://x.com/someone/status/1111",
            self.throttle,
            self.with_fxembed_captions(None),
            order=("fxembed", "x"),
        )  # FxEmbed left the field out
        self.assertEqual(self.asked, [MASTER, TRACK, SEGMENT])
        self.assertEqual(
            self.db.execute("SELECT detail FROM link_captures WHERE kind = 'captions'").fetchone()[0],
            "captions (via X)",
        )

    def test_fxembed_saying_none_is_a_known_none(self):
        m = message(1 << 20)
        raw_messages.record(self.db, m, "history")
        xcaptions.capture(
            self.db,
            m,
            "https://x.com/someone/status/1111",
            self.throttle,
            self.with_fxembed_captions([]),
            order=("fxembed", "x"),
        )
        self.assertEqual(self.asked, [])  # nothing asked of X at all
        self.assertEqual(self.captured(), [("captions", "unavailable")])

    def test_a_post_without_video_costs_nothing(self):
        m = message(2 << 20)
        raw_messages.record(self.db, m, "history")
        with mock.patch.object(xcaptions.threads, "fetch") as fetch:  # no video in Telegram's preview
            self.assertEqual(xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle), {})
            fetch.assert_not_called()
        xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle, answer(with_video=False))
        self.assertEqual(self.captured(), [("captions", "unavailable")])
        self.assertEqual(self.asked, [])

    def test_a_failed_request_is_retried_another_run(self):
        m = message(3 << 20)
        raw_messages.record(self.db, m, "history")
        with mock.patch.object(xcaptions, "_get_text", side_effect=OSError("no route")):
            xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle, answer())
        self.assertEqual(self.captured(), [("captions", "error")])
        xcaptions.capture(self.db, m, "https://x.com/someone/status/1111", self.throttle, answer())
        self.assertIn(("captions", "ok"), self.captured())


if __name__ == "__main__":
    unittest.main()
