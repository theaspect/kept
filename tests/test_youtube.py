"""YouTube videos the chats link to, downloaded with yt-dlp (D202, Q199-Q201): which videos and chats, yt-dlp's
words, its answers sorted (kept, never to be had, asked again), kept once for every message linking the video, and
drawn on the card. yt-dlp itself is never run: a fake stands in. Made-up chats and video ids."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.message_data import CardContext
from kept.extensions.youtube import module, youtube
from kept.sources.telegram import raw_messages
from kept.store import archive, chat_settings

STARRED, HIDDEN = -1005550101, -1005550102
ONE, TWO = "aaaaaaaaa01", "bbbbbbbbb02"  # made-up video ids


def message(chat: int, number: int, text: str, preview_video: bool = False) -> dict:
    found = {
        "@type": "message", "id": number << 20, "chat_id": chat, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }  # fmt: skip
    if preview_video:  # Telegram's own preview of the link, with its video
        video = {"@type": "file", "id": 9, "size": 10, "remote": {"@type": "remoteFile", "id": "r", "unique_id": "PV1"}}
        found["content"]["link_preview"] = {
            "@type": "linkPreview", "url": f"https://youtu.be/{ONE}",
            "type": {"@type": "linkPreviewTypeVideo", "video": {"@type": "video", "mime_type": "video/mp4", "video": video}},
        }  # fmt: skip
    return found


RULES = module.YouTubeSettings(enabled=True)
TOOLS = youtube.Tools(Path("C:/kept/yt-dlp.exe"), Path("C:/kept/deno.exe"), Path("C:/kept/ffmpeg.exe"))


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        raw_messages.record(self.db, message(STARRED, 1, f"look https://www.youtube.com/watch?v={ONE}&t=5"), "history")
        raw_messages.record(
            self.db, message(STARRED, 2, f"again youtu.be/{ONE} and https://youtube.com/shorts/{TWO}"), "history"
        )
        raw_messages.record(self.db, message(HIDDEN, 1, f"https://youtu.be/{TWO}"), "history")
        chat_settings.star(self.db, HIDDEN, False)  # unstarred: under Hidden chats
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def switch(self, chat: int, value: str) -> None:
        chat_settings.change(self.db, chat, "youtube", value)
        self.db.commit()

    def test_each_video_once_with_the_messages_linking_it(self):
        found = youtube.wanted(self.db)
        self.assertEqual(sorted(found), [ONE, TWO])
        self.assertEqual([(c, m >> 20) for c, m, _ in found[ONE]], [(STARRED, 1), (STARRED, 2)])
        self.assertEqual(found[ONE][0][2], f"https://www.youtube.com/watch?v={ONE}&t=5")  # the link as written
        self.assertEqual([(c, m >> 20) for c, m, _ in found[TWO]], [(STARRED, 2)])  # the hidden chat: not with ★

    def test_each_chat_chooses(self):  # "c configurable, start with stars"
        self.switch(HIDDEN, "on")
        self.switch(STARRED, "off")
        self.assertEqual({c for where in youtube.wanted(self.db).values() for c, _, _ in where}, {HIDDEN})
        self.assertEqual(sorted(youtube.wanted(self.db, chat_id=HIDDEN)), [TWO])

    def test_a_video_telegram_gave_is_left_alone(self):
        raw_messages.record(self.db, message(STARRED, 3, f"https://youtu.be/{TWO}", preview_video=True), "history")
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at) VALUES (?, ?, 'PV1', 'link_preview.type.video.video', 10, 'video/mp4', 9, 'stored', 'now')",
            (STARRED, 3 << 20),
        )
        self.assertNotIn((STARRED, 3 << 20), [(c, m) for c, m, _ in youtube.wanted(self.db)[TWO]])

    def video(self, folder: Path) -> Path:
        path = folder / "video.mp4"
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42 made-up video")
        return path

    def test_kept_once_for_every_message_and_never_asked_again(self):
        def run(words, timeout):
            folder = Path(words[words.index("-o") + 1]).parent
            path = self.video(folder)
            facts = {"id": ONE, "title": "A made-up talk", "channel": "someone", "duration": 245, "height": 720,
                     "width": 1280, "filepath": str(path)}  # fmt: skip
            return 0, json.dumps(facts) + "\n", ""

        step = youtube.VideoStep(TOOLS, RULES, run=run)
        work = [w for w in step.pending(self.db) if w.payload[0] == ONE]
        step.keep(self.db, step.process(self.db, work))
        rows = self.db.execute(
            "SELECT message_id >> 20, status, sha256 IS NOT NULL FROM message_files WHERE unique_id = ?",
            (youtube.FILE_KEY + ONE,),
        ).fetchall()
        self.assertEqual([tuple(r) for r in rows], [(1, "stored", 1), (2, "stored", 1)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM media").fetchone()[0], 1)  # stored once
        self.assertNotIn(ONE, youtube.wanted(self.db))  # answered: never asked again
        self.assertEqual(list(Path(self.tmp.name).rglob(".youtube-*")), [])  # yt-dlp's folder removed

        capture = self.db.execute("SELECT * FROM link_captures WHERE kind = 'youtube' LIMIT 1").fetchone()
        part = youtube.card_part(capture, CardContext([], lambda key: f"/media/{key}", {}, set()))
        self.assertEqual((part["type"], part["title"], part["seconds"], part["file"]),
                         ("capture:youtube", "A made-up talk", 245, f"/media/youtube:{ONE}"))  # fmt: skip

    def test_its_answers_sorted(self):
        answers = {
            ONE: (
                1,
                "",
                f"WARNING: slow\nERROR: [youtube] {ONE}: Private video. Sign in if you've been granted access",
            ),
            TWO: (1, "", "ERROR: unable to download video data: HTTP Error 503: Service Unavailable"),
        }
        step = youtube.VideoStep(TOOLS, RULES, run=lambda words, timeout: answers[words[-1][-11:]])
        step.keep(self.db, step.process(self.db, step.pending(self.db)))
        said = dict(self.db.execute("SELECT url, status || ': ' || detail FROM link_captures").fetchall())
        self.assertEqual(
            said[youtube.WATCH.format(id=ONE)], "unavailable: Private video. Sign in if you've been granted access"
        )
        self.assertIn("error: unable to download", said[youtube.WATCH.format(id=TWO)])
        self.assertEqual(youtube.wanted(self.db), {})  # neither asked again today
        self.db.execute("UPDATE link_captures SET captured_at = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(sorted(youtube.wanted(self.db)), [TWO])  # the error, a day later; never the private one

        capture = self.db.execute("SELECT * FROM link_captures WHERE status = 'unavailable' LIMIT 1").fetchone()
        self.assertEqual(youtube.card_part(capture)["type"], "capture:youtube-gone")

    def test_youtube_refusing_this_pc_ends_the_run(self):
        not_a_bot = (1, "", "ERROR: [youtube] x: Sign in to confirm you're not a bot.")
        step = youtube.VideoStep(TOOLS, RULES, run=lambda words, timeout: not_a_bot)
        work = step.pending(self.db)
        step.process(self.db, work[:1])
        with self.assertRaises(RuntimeError):
            step.process(self.db, work[1:])


class WordsTest(unittest.TestCase):
    def test_every_way_a_video_is_linked(self):
        raw = json.dumps({"text": f"youtu.be/{ONE}?si=x youtube.com/watch?feature=share&v={TWO} "
                                  f"m.youtube.com/shorts/{ONE} youtube.com/live/{TWO} not youtube.com/@{ONE}xx"})  # fmt: skip
        self.assertEqual(youtube.video_ids(raw), [ONE, TWO])

    def test_yt_dlp_is_told_the_cap_the_tools_and_the_cookies(self):
        folder = Path("C:/temp/.youtube-1")
        words = youtube.command(TOOLS, ONE, folder, RULES, None)
        self.assertIn("bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]", words[words.index("-f") + 1])
        self.assertEqual(words[words.index("--js-runtimes") + 1], f"deno:{TOOLS.deno}")
        self.assertEqual(words[words.index("--ffmpeg-location") + 1], str(TOOLS.ffmpeg))
        self.assertIn("--ignore-config", words)
        self.assertEqual(words[-2:], ["--", f"https://www.youtube.com/watch?v={ONE}"])
        self.assertNotIn("--cookies", words)
        self.assertNotIn("--proxy", words)  # the system's: yt-dlp looks it up itself
        direct = youtube.command(TOOLS, ONE, folder, RULES, None, proxy="")
        self.assertEqual(direct[direct.index("--proxy") + 1], "")  # Settings, Network: none
        from kept.core.settings import ProxySettings

        self.assertEqual(youtube.proxy_of(ProxySettings(web="http", web_url="http://127.0.0.1:8118")),
                         "http://127.0.0.1:8118")  # fmt: skip
        self.assertEqual(youtube.proxy_of(ProxySettings()), "")  # direct by default (D203)
        self.assertIsNone(youtube.proxy_of(ProxySettings(web="system")))  # yt-dlp looks it up itself
        self.assertNotIn("--cookies-from-browser", words)
        firefox = youtube.command(TOOLS, ONE, folder, module.YouTubeSettings(cookies="firefox"), None)
        self.assertEqual(firefox[firefox.index("--cookies-from-browser") + 1], "firefox")
        jar = folder / "cookies.txt"
        own = youtube.command(TOOLS, ONE, folder, module.YouTubeSettings(cookies="file"), jar)
        self.assertEqual(own[own.index("--cookies") + 1], str(jar))

    def test_the_cookies_file_is_read_from_a_copy(self):  # yt-dlp writes its cookie jar back into the file
        with tempfile.TemporaryDirectory() as tmp:
            saved = config.OUTPUT_DIR, config.DATA_DIR
            config.OUTPUT_DIR = config.DATA_DIR = Path(tmp)
            try:
                mine = Path(tmp) / "mine.txt"
                mine.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
                given = []

                def run(words, timeout):
                    given.append(Path(words[words.index("--cookies") + 1]))
                    given[-1].write_text("changed by yt-dlp", encoding="utf-8")
                    return 1, "", "ERROR: no"

                rules = module.YouTubeSettings(enabled=True, cookies="file", cookies_file=str(mine))
                youtube.fetch(TOOLS, ONE, rules, run)
                self.assertNotEqual(given[0], mine)
                self.assertEqual(mine.read_text(encoding="utf-8"), "# Netscape HTTP Cookie File\n")
            finally:
                config.OUTPUT_DIR, config.DATA_DIR = saved

    def test_its_own_proxy_else_kepts(self):  # Q203: "a"
        from kept.core import settings

        current = settings.load()
        own = current.with_section("youtube", module.YouTubeSettings(enabled=True, proxy="http://127.0.0.1:8118"))
        self.assertEqual(module.through(own), "http://127.0.0.1:8118")
        self.assertEqual(module.through(current.with_section("youtube", RULES)), "")  # kept's: direct (D203)
        with mock.patch.object(module, "tools", return_value=TOOLS):
            self.assertEqual(module._steps(own)[0].proxy, "http://127.0.0.1:8118")
            self.assertIn("through http://127.0.0.1:8118", module.health(own)[0]["detail"])

    def test_its_circle_says_why_it_does_not_run(self):  # "don't see youtube"
        from kept.core import settings

        current = settings.load()
        self.assertIn("turns it on", module.stage_off(current))
        on = current.with_section("youtube", RULES)
        with mock.patch.object(module, "tools", return_value=None):
            self.assertIn("downloads are missing", module.stage_off(on))
        with mock.patch.object(module, "tools", return_value=TOOLS):
            self.assertEqual(module.stage_off(on), "")  # it runs: its circle is a running one
            self.assertEqual(module.stage_off(on, {"youtube": "off"}), "off in this chat's settings")
        stage = next(
            s for s in module.MANIFEST.contributes["kept.stages"] if s.name == "downloading YouTube videos"
        )  # D212: its own circle
        self.assertEqual((stage.icon, stage.short, stage.off), ("▶", "YouTube", module.stage_off))

    def test_settings_parse_and_are_held_in_range(self):
        found = module.parse_settings({"enabled": True, "max_height": 99999, "cookies": "chrome"})
        self.assertEqual((found.enabled, found.max_height, found.cookies), (True, 2160, "none"))

    def test_off_or_without_its_downloads_no_step(self):
        from kept.core import settings

        current = settings.load()
        self.assertEqual(module._steps(current), [])  # off by default
        on = current.with_section("youtube", RULES)
        with mock.patch.object(module, "tools", return_value=None):
            self.assertEqual(module._steps(on), [])
            self.assertEqual(module.health(on)[0]["state"], "warn")
        with mock.patch.object(module, "tools", return_value=TOOLS):
            self.assertEqual([s.name for s in module._steps(on)], ["youtube"])


if __name__ == "__main__":
    unittest.main()
