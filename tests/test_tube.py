"""Videos the chats link to, downloaded with yt-dlp (D202, D232, Q199-Q201, Q270): which videos, sites and chats,
yt-dlp's words, its answers sorted (kept, never to be had, asked again), kept once for every message linking the
video, and drawn on the card. yt-dlp itself is never run: a fake stands in. Made-up chats, video ids and links."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, space
from kept.core.message_data import CardContext
from kept.extensions.tube import module, tube
from kept.sources.telegram import raw_messages
from kept.store import archive, captures, chat_settings

STARRED, HIDDEN = -1005550101, -1005550102
ONE, TWO, THREE = "aaaaaaaaa01", "bbbbbbbbb02", "ccccccccc03"  # made-up video ids
RU = f"https://rutube.ru/video/{'1' * 32}/"  # a made-up Rutube video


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


RULES = module.TubeSettings(enabled=True)
TOOLS = tube.Tools(Path("C:/kept/yt-dlp.exe"), Path("C:/kept/deno.exe"), Path("C:/kept/ffmpeg.exe"))


def ids(found: dict) -> list[str]:
    """YouTube's videos among those found, by id."""
    return sorted(v.file.removeprefix(tube.FILE_KEY) for v in found if v.kind == tube.CAPTURE)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        raw_messages.record(self.db, message(STARRED, 1, f"look https://www.youtube.com/watch?v={ONE}&t=5"), "history")
        raw_messages.record(
            self.db,
            message(STARRED, 2, f"again https://youtu.be/{ONE} and https://youtube.com/shorts/{TWO}"),
            "history",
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
        found = {v.file.removeprefix(tube.FILE_KEY): where for v, where in tube.wanted(self.db).items()}
        self.assertEqual(sorted(found), [ONE, TWO])
        self.assertEqual([(c, m >> 20) for c, m, _ in found[ONE]], [(STARRED, 1), (STARRED, 2)])
        self.assertEqual(found[ONE][0][2], f"https://www.youtube.com/watch?v={ONE}&t=5")  # the link as written
        self.assertEqual([(c, m >> 20) for c, m, _ in found[TWO]], [(STARRED, 2)])  # the hidden chat: not with ★

    def test_each_chat_chooses(self):  # "c configurable, start with stars"
        self.switch(HIDDEN, "on")
        self.switch(STARRED, "off")
        self.assertEqual({c for where in tube.wanted(self.db).values() for c, _, _ in where}, {HIDDEN})
        self.assertEqual(ids(tube.wanted(self.db, chat_id=HIDDEN)), [TWO])

    def test_links_in_its_preview_are_not_the_messages(self):
        """A message linking one video whose preview's description lists other channels' full videos: only its own
        link is fetched (7 of a description's videos, 7.1 GB, came with a message's 2: 2027-01-01)."""
        linked = message(STARRED, 4, f"a made-up talk https://youtu.be/{TWO}")
        linked["content"]["link_preview"] = {
            "@type": "linkPreview", "url": f"https://youtu.be/{TWO}", "title": "A made-up talk",
            "description": {"@type": "formattedText", "entities": [],
                            "text": f"Another made-up clip, part two: https://youtu.be/{THREE}?si=x"},
            "type": {"@type": "linkPreviewTypeVideo"},
        }  # fmt: skip
        raw_messages.record(self.db, linked, "history")
        self.db.commit()
        found = tube.wanted(self.db)
        self.assertNotIn(THREE, ids(found))
        self.assertIn((STARRED, 4 << 20), [(c, m) for c, m, _ in found[tube.youtube_video(TWO)]])
        deeper = tube.wanted(self.db, follow="previews")  # Settings > Links: also the links in its previews
        self.assertIn(THREE, ids(deeper))
        self.assertIn(TWO, ids(deeper))

    def test_its_limits_none_by_default(self):
        """Q304: "make limts configurable by default no limit": videos per message, minutes per video."""
        self.assertEqual((RULES.max_per_message, RULES.max_minutes), (0, 0))
        self.assertEqual(ids(tube.wanted(self.db)), [ONE, TWO])
        one_each = tube.wanted(self.db, max_per_message=1)  # message 2 links two: none of its videos
        self.assertEqual([(c, m >> 20) for c, m, _ in one_each[tube.youtube_video(ONE)]], [(STARRED, 1)])
        self.assertNotIn(TWO, ids(one_each))
        long_one = tube.youtube_video(ONE)
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail) "
            "VALUES (?, ?, ?, 'youtube', ?, '2026-01-01T00:00:00Z', 'unavailable', ?)",
            (STARRED, 1 << 20, long_one.url, long_one.url, "longer than 60 minutes (Settings > Tube videos)"),
        )
        self.db.commit()
        self.assertNotIn(ONE, ids(tube.wanted(self.db, max_minutes=60)))  # left out for its length
        self.assertNotIn(ONE, ids(tube.wanted(self.db, max_minutes=30)))
        self.assertIn(ONE, ids(tube.wanted(self.db, max_minutes=120)))  # the limit grew past it: asked again
        self.assertIn(ONE, ids(tube.wanted(self.db)))  # no limit
        words = tube.command(TOOLS, long_one.url, Path("C:/temp/.tube-1"), module.TubeSettings(max_minutes=60), None)
        self.assertEqual(words[words.index("--match-filters") + 1], "duration <=? 3600")
        self.assertNotIn("--match-filters", tube.command(TOOLS, long_one.url, Path("C:/temp/.tube-1"), RULES, None))

        def run(words, timeout):
            return 0, f"[youtube] {ONE}: A made-up talk does not pass filter (duration <=? 3600), skipping ..", ""

        status, detail, _, _ = tube.fetch(TOOLS, long_one.url, module.TubeSettings(max_minutes=60), run=run)
        self.assertEqual((status, detail), ("unavailable", "longer than 60 minutes (Settings > Tube videos)"))

    def test_a_video_telegram_gave_is_left_alone(self):
        raw_messages.record(self.db, message(STARRED, 3, f"https://youtu.be/{TWO}", preview_video=True), "history")
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at) VALUES (?, ?, 'PV1', 'link_preview.type.video.video', 10, 'video/mp4', 9, 'stored', 'now')",
            (STARRED, 3 << 20),
        )
        two = tube.youtube_video(TWO)
        self.assertNotIn((STARRED, 3 << 20), [(c, m) for c, m, _ in tube.wanted(self.db)[two]])

    def test_the_listed_sites_each_video_once_by_its_link(self):  # Q270: "b"
        raw_messages.record(
            self.db,
            message(STARRED, 4, f"part one {RU} and www.rutube.ru/video/{'1' * 32}/?utm_source=x, the site "
                    "https://rutube.ru/ and https://vimeo.com/123"),
            "history",
        )  # fmt: skip
        raw_messages.record(self.db, message(STARRED, 5, f"again {RU}#t=5"), "history")
        self.db.commit()
        found = tube.wanted(self.db)
        others = {v.url: where for v, where in found.items() if v.kind == tube.TUBE}
        self.assertEqual(list(others), [RU])  # one video; the site's bare address and an unlisted site are not
        self.assertEqual(
            [(c, m >> 20, link) for c, m, link in others[RU]], [(STARRED, 4, RU), (STARRED, 5, RU + "#t=5")]
        )
        self.assertEqual(ids(found), [ONE, TWO])

        only = tube.wanted(self.db, ("rutube.ru", "vimeo.com"))  # YouTube left out of the list: not asked
        self.assertEqual(sorted(v.url for v in only), [RU, "https://vimeo.com/123"])
        self.assertEqual(tube.wanted(self.db, ("youtube.com",)).keys(), found.keys() - {tube.site_video(RU)})

    def test_another_sites_video_kept_and_drawn(self):
        raw_messages.record(self.db, message(STARRED, 4, f"watch {RU}"), "history")
        self.db.commit()

        def run(words, timeout):
            self.assertEqual(words[-1], RU)
            path = self.video(Path(words[words.index("-o") + 1]).parent)
            facts = {"id": "1" * 32, "title": "A made-up episode", "extractor_key": "Rutube", "duration": 61,
                     "filepath": str(path)}  # fmt: skip
            return 0, json.dumps(facts) + "\n", ""

        step = tube.VideoStep(TOOLS, RULES, run=run)
        step.keep(self.db, step.process(self.db, [w for w in step.pending(self.db) if w.payload[0].kind == tube.TUBE]))
        video = tube.site_video(RU)
        row = self.db.execute("SELECT role, status FROM message_files WHERE unique_id = ?", (video.file,)).fetchone()
        self.assertEqual(tuple(row), ("tube.video", "stored"))
        capture = captures.answers(self.db, self.db.execute("SELECT * FROM link_captures WHERE kind = 'tube'"))[
            0
        ]  # its answer from the page (D252)
        self.assertEqual(capture["url"], RU)
        part = tube.card_part(capture, CardContext([], lambda key: f"/media/{key}", {}, set()))
        self.assertEqual((part["type"], part["site"], part["title"], part["file"]),
                         ("capture:tube", "Rutube", "A made-up episode", f"/media/{video.file}"))  # fmt: skip
        self.assertNotIn(video, tube.wanted(self.db))  # answered: never asked again

    def test_a_link_to_many_videos_is_never_asked_again(self):  # a channel: yt-dlp stops at its first entry
        raw_messages.record(self.db, message(STARRED, 4, "https://rutube.ru/channel/111/"), "history")
        self.db.commit()
        stopped = (101, "[download] Made-up video does not pass filter (!playlist_index), stopping\n", "")
        step = tube.VideoStep(TOOLS, RULES, run=lambda words, timeout: stopped)
        step.keep(self.db, step.process(self.db, [w for w in step.pending(self.db) if w.payload[0].kind == tube.TUBE]))
        said = self.db.execute("SELECT status, detail FROM link_captures WHERE kind = 'tube'").fetchone()
        self.assertEqual(tuple(said), ("unavailable", tube.NOT_ONE))
        gone = tube.card_part(self.db.execute("SELECT * FROM link_captures WHERE kind = 'tube'").fetchone())
        self.assertEqual((gone["type"], gone["site"]), ("capture:tube-gone", "rutube.ru"))

    def video(self, folder: Path) -> Path:
        path = folder / "video.mp4"
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42 made-up video")
        return path

    def test_archive_64_removes_the_videos_only_a_preview_named(self):
        """Q305 "a" (D255): a video fetched from a link preview's description goes, file and all; the message's own
        video, and one another message links itself, stay."""
        from kept.store import media
        from kept.transitional import archive_0064_unlinked_videos as upgrade

        linked = message(STARRED, 5, f"a made-up talk https://youtu.be/{TWO}")
        linked["content"]["link_preview"] = {
            "@type": "linkPreview", "url": f"https://youtu.be/{TWO}",
            "description": {"@type": "formattedText", "entities": [],
                            "text": f"A made-up sequel: https://youtu.be/{THREE}"},
            "type": {"@type": "linkPreviewTypeVideo"},
        }  # fmt: skip
        raw_messages.record(self.db, linked, "history")
        made: dict[str, Path] = {}
        for video, sha, chat, number, status in (
            (TWO, "2" * 64, STARRED, 5, "ok"),
            (THREE, "3" * 64, STARRED, 5, "ok"),
            (THREE, "3" * 64, STARRED, 5, "error"),  # an earlier failed try
        ):
            url = tube.WATCH.format(id=video)
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
                "VALUES (?, ?, ?, 'youtube', ?, 'now', ?)",
                (chat, number << 20, url, url, status),
            )
            if status != "ok":
                continue
            path = media.external_path(sha, ".mp4")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"made-up video")
            made[video] = path
            self.db.execute(
                "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) VALUES "
                "(?, 13, 'video/mp4', '.mp4', 'file', NULL, 'now')",
                (sha,),
            )
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (?, ?, ?, 'youtube.video', 13, 'video/mp4', 0, 'stored', ?, 'now')",
                (chat, number << 20, tube.FILE_KEY + video, sha),
            )
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        files = [r[0] for r in self.db.execute("SELECT unique_id FROM message_files WHERE role = 'youtube.video'")]
        self.assertEqual(files, [tube.FILE_KEY + TWO])
        self.assertEqual(self.db.execute("SELECT count(*) FROM media").fetchone()[0], 1)
        self.assertTrue(made[TWO].exists())
        self.assertFalse(made[THREE].exists())  # its file removed
        urls = [r[0] for r in self.db.execute("SELECT url FROM link_captures WHERE kind = 'youtube'")]
        self.assertEqual(urls, [tube.WATCH.format(id=TWO)])  # the preview's video's tries gone with it

    def test_kept_once_for_every_message_and_never_asked_again(self):
        def run(words, timeout):
            folder = Path(words[words.index("-o") + 1]).parent
            path = self.video(folder)
            facts = {"id": ONE, "title": "A made-up talk", "channel": "someone", "duration": 245, "height": 720,
                     "width": 1280, "filepath": str(path)}  # fmt: skip
            return 0, json.dumps(facts) + "\n", ""

        step = tube.VideoStep(TOOLS, RULES, run=run)
        work = [w for w in step.pending(self.db) if w.payload[0] == tube.youtube_video(ONE)]
        step.keep(self.db, step.process(self.db, work))
        rows = self.db.execute(
            "SELECT message_id >> 20, role, status, sha256 IS NOT NULL FROM message_files WHERE unique_id = ?",
            (tube.FILE_KEY + ONE,),
        ).fetchall()
        self.assertEqual(
            [tuple(r) for r in rows], [(1, "youtube.video", "stored", 1), (2, "youtube.video", "stored", 1)]
        )
        self.assertEqual(self.db.execute("SELECT count(*) FROM media").fetchone()[0], 1)  # stored once
        self.assertEqual(ids(tube.wanted(self.db)), [TWO])  # answered: never asked again
        self.assertEqual(list(Path(self.tmp.name).rglob(".tube-*")), [])  # yt-dlp's folder removed

        capture = captures.answers(
            self.db, self.db.execute("SELECT * FROM link_captures WHERE kind = 'youtube' LIMIT 1")
        )[0]  # its answer from the page (D252)
        part = tube.card_part(capture, CardContext([], lambda key: f"/media/{key}", {}, set()))
        self.assertEqual((part["type"], part["site"], part["title"], part["seconds"], part["file"]),
                         ("capture:tube", "YouTube", "A made-up talk", 245, f"/media/youtube:{ONE}"))  # fmt: skip

        # linked again later, as written before: the video's page shows it, its file found by its id (D252)
        from kept.viewer import viewer

        raw_messages.record(self.db, message(STARRED, 9, f"see https://youtu.be/{ONE} again"), "history")
        self.db.commit()
        a = viewer.Archive(archive.path())
        try:
            later = [c for c in a.captures(STARRED, [9 << 20])[9 << 20] if c["kind"] == "youtube"]
            self.assertEqual([json.loads(c["raw"])["title"] for c in later], ["A made-up talk"])
            self.assertTrue(a.stored_file(tube.FILE_KEY + ONE).startswith("/media/"))
        finally:
            a.close()

    def test_its_answers_sorted(self):
        answers = {
            ONE: (
                1,
                "",
                f"WARNING: slow\nERROR: [youtube] {ONE}: Private video. Sign in if you've been granted access",
            ),
            TWO: (1, "", "ERROR: unable to download video data: HTTP Error 503: Service Unavailable"),
        }
        step = tube.VideoStep(TOOLS, RULES, run=lambda words, timeout: answers[words[-1][-11:]])
        step.keep(self.db, step.process(self.db, step.pending(self.db)))
        said = dict(self.db.execute("SELECT url, status || ': ' || detail FROM link_captures").fetchall())
        self.assertEqual(
            said[tube.WATCH.format(id=ONE)], "unavailable: Private video. Sign in if you've been granted access"
        )
        self.assertIn("error: unable to download", said[tube.WATCH.format(id=TWO)])
        self.assertEqual(tube.wanted(self.db), {})  # neither asked again today
        self.db.execute("UPDATE link_captures SET captured_at = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(ids(tube.wanted(self.db)), [TWO])  # the error, a day later; never the private one

        capture = self.db.execute("SELECT * FROM link_captures WHERE status = 'unavailable' LIMIT 1").fetchone()
        self.assertEqual(tube.card_part(capture)["type"], "capture:tube-gone")

    def test_a_site_refusing_this_pc_ends_the_run(self):
        not_a_bot = (1, "", "ERROR: [youtube] x: Sign in to confirm you're not a bot.")
        step = tube.VideoStep(TOOLS, RULES, run=lambda words, timeout: not_a_bot)
        work = step.pending(self.db)
        step.process(self.db, work[:1])
        with self.assertRaises(RuntimeError):
            step.process(self.db, work[1:])


@mock.patch.object(space, "free", new=lambda: 10**15)  # whatever the disk running the tests has free (D247)
class WordsTest(unittest.TestCase):
    def test_every_way_a_video_is_linked(self):
        raw = json.dumps({"text": f"youtu.be/{ONE}?si=x youtube.com/watch?feature=share&v={TWO} "
                                  f"m.youtube.com/shorts/{ONE} youtube.com/live/{TWO} not youtube.com/@{ONE}xx"})  # fmt: skip
        self.assertEqual(tube.video_ids(raw), [ONE, TWO])

    def test_another_sites_link_as_asked(self):
        self.assertEqual(tube.address(f"http://www.rutube.ru/video/{'1' * 32}/?utm_source=x&r=wd#t=5"), RU + "?r=wd")
        self.assertEqual(tube.address(f"m.rutube.ru/video/{'1' * 32}/"), RU)
        self.assertEqual(tube.site_video(RU), tube.site_video(RU + "?utm_source=x"))
        self.assertEqual(tube.listed([" https://www.Rutube.ru/ ", "youtube.com", "rutube.ru", ""]),
                         ("rutube.ru", "youtube.com"))  # fmt: skip

    def test_yt_dlp_reasons_without_their_prefixes(self):
        self.assertEqual(tube._reason("ERROR: [Rutube] 1111: Video is gone"), "Video is gone")
        self.assertEqual(tube._reason(f"ERROR: [youtube] {ONE}: Private video"), "Private video")

    def test_yt_dlp_is_told_the_cap_the_tools_and_the_cookies(self):
        folder = Path("C:/temp/.tube-1")
        url = tube.WATCH.format(id=ONE)
        words = tube.command(TOOLS, url, folder, RULES, None)
        self.assertIn("bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]", words[words.index("-f") + 1])
        self.assertEqual(words[words.index("--js-runtimes") + 1], f"deno:{TOOLS.deno}")
        self.assertEqual(words[words.index("--ffmpeg-location") + 1], str(TOOLS.ffmpeg))
        self.assertEqual(words[words.index("--break-match-filters") + 1], "!playlist_index")  # one video, not many
        self.assertIn("--ignore-config", words)
        self.assertEqual(words[-2:], ["--", f"https://www.youtube.com/watch?v={ONE}"])
        self.assertNotIn("--cookies", words)
        self.assertNotIn("--proxy", words)  # the system's: yt-dlp looks it up itself
        direct = tube.command(TOOLS, url, folder, RULES, None, proxy="")
        self.assertEqual(direct[direct.index("--proxy") + 1], "")  # Settings, Network: none
        from kept.core.settings import ProxySettings

        self.assertEqual(tube.proxy_of(ProxySettings(web="http", web_url="http://127.0.0.1:8118")),
                         "http://127.0.0.1:8118")  # fmt: skip
        self.assertEqual(tube.proxy_of(ProxySettings()), "")  # direct by default (D203)
        self.assertIsNone(tube.proxy_of(ProxySettings(web="system")))  # yt-dlp looks it up itself
        self.assertNotIn("--cookies-from-browser", words)
        firefox = tube.command(TOOLS, url, folder, module.TubeSettings(cookies="firefox"), None)
        self.assertEqual(firefox[firefox.index("--cookies-from-browser") + 1], "firefox")
        jar = folder / "cookies.txt"
        own = tube.command(TOOLS, url, folder, module.TubeSettings(cookies="file"), jar)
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

                rules = module.TubeSettings(enabled=True, cookies="file", cookies_file=str(mine))
                tube.fetch(TOOLS, tube.WATCH.format(id=ONE), rules, run)
                self.assertNotEqual(given[0], mine)
                self.assertEqual(mine.read_text(encoding="utf-8"), "# Netscape HTTP Cookie File\n")
            finally:
                config.OUTPUT_DIR, config.DATA_DIR = saved

    def test_its_own_proxy_else_kepts(self):  # Q203: "a"
        from kept.core import settings

        current = settings.load()
        own = current.with_section("youtube", module.TubeSettings(enabled=True, proxy="http://127.0.0.1:8118"))
        self.assertEqual(module.through(own), "http://127.0.0.1:8118")
        self.assertEqual(module.through(current.with_section("youtube", RULES)), "")  # kept's: direct (D203)
        with mock.patch.object(module, "tools", return_value=TOOLS):
            self.assertEqual(module._steps(own)[0].proxy, "http://127.0.0.1:8118")
            self.assertIn("through http://127.0.0.1:8118", module.health(own)[0]["detail"])

    def test_its_circle_says_why_it_does_not_run(self):  # "don't see youtube"; "rename youtube bubble just to tube"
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
            s for s in module.MANIFEST.contributes["kept.stages"] if s.name == "downloading linked videos"
        )  # D212: its own circle
        self.assertEqual((stage.icon, stage.short, stage.off), ("▶", "Tube", module.stage_off))

    def test_settings_parse_and_are_held_in_range(self):
        found = module.parse_settings({"enabled": True, "max_height": 99999, "cookies": "chrome"})
        self.assertEqual((found.enabled, found.max_height, found.cookies), (True, 2160, "none"))
        self.assertEqual(found.sites, ("youtube.com", "rutube.ru"))  # at first
        self.assertEqual(module.parse_settings({"sites": "https://www.Rutube.ru/, vimeo.com"}).sites,
                         ("rutube.ru", "vimeo.com"))  # fmt: skip
        self.assertEqual(module.parse_settings({"sites": []}).sites, ("youtube.com", "rutube.ru"))  # emptied

    def test_off_or_without_its_downloads_no_step(self):
        from kept.core import settings

        current = settings.load()
        self.assertEqual(module._steps(current), [])  # off by default
        on = current.with_section("youtube", RULES)
        with mock.patch.object(module, "tools", return_value=None):
            self.assertEqual(module._steps(on), [])
            self.assertEqual(module.health(on)[0]["state"], "warn")
        with mock.patch.object(module, "tools", return_value=TOOLS):
            self.assertEqual([s.name for s in module._steps(on)], ["tube"])


if __name__ == "__main__":
    unittest.main()
