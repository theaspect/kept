"""Text in pictures: read once per picture, searchable, shown under the picture; the engine is a setting."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # cards.py
from cards import cards, flat
from kept.core import config
from kept.core.settings import Settings
from kept.sources.telegram import raw_messages
from kept.steps.ocr import ocr
from kept.steps.ocr.ocr import OcrSettings
from kept.store import archive, versions
from kept.viewer import viewer


class FakeEngine:
    name, version, languages = "fake", "1", ("ru",)

    def __init__(self, texts):
        self.texts, self.read_count = texts, 0

    def read(self, data):
        self.read_count += 1
        return self.texts.get(data, ""), "ru"


def photo_message(message_id, unique_id):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600 + message_id,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messagePhoto",
            "caption": {"@type": "formattedText", "text": "", "entities": []},
            "photo": {
                "@type": "photo",
                "sizes": [
                    {
                        "@type": "photoSize",
                        "width": 2,
                        "height": 2,
                        "photo": {"@type": "file", "id": 1, "size": 3, "remote": {"id": "R", "unique_id": unique_id}},
                    }
                ],
            },
        },
    }


class OcrTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def stored(self, message_id, data, role="photo"):
        raw_messages.record(self.db, photo_message(message_id, f"U{message_id}"), "history")
        sha = data.hex().ljust(64, "0")[:64]
        self.db.execute(
            "INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, data, created_at) "
            "VALUES (?, ?, 'image/jpeg', '.jpg', 'inline', ?, 'now')",
            (sha, len(data), data),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, ?, ?, 3, 'image/jpeg', 1, 'stored', ?, 'now')",
            (message_id, f"U{message_id}", role, sha),
        )
        self.db.commit()

    def test_the_rings_share_counts_messages(self):  # Q118: messages whose every picture is read, of those with any
        self.stored(1 << 20, b"\x01\x02\x03")
        self.stored(2 << 20, b"\x04\x05\x06")
        self.stored(3 << 20, b"\x07\x08\x09", role="sticker")  # stickers are not read: not counted
        engine = FakeEngine({b"\x01\x02\x03": "made-up"})
        step = ocr.OcrStep(engine, 7)
        self.assertEqual(step.message_share(self.db), 0.0)
        ocr.read_pending(self.db, engine, 7)
        self.assertEqual(step.message_share(self.db), 1.0)  # both read (one found nothing: still read)
        self.assertIsNone(ocr.OcrStep(engine, 8).message_share(self.db))  # a chat without pictures: no share

    def test_a_picture_is_read_once_and_its_text_searchable(self):
        self.stored(1 << 20, b"\x01\x02\x03")
        self.stored(2 << 20, b"\x01\x02\x03")  # the same picture saved again
        self.stored(3 << 20, b"\x04\x05\x06", role="sticker")  # stickers are not read
        engine = FakeEngine({b"\x01\x02\x03": "Made-up sign on a wall"})
        self.assertEqual(ocr.read_pending(self.db, engine, 7), 1)
        self.assertEqual(engine.read_count, 1)
        self.assertEqual(ocr.read_pending(self.db, engine, 7), 0)  # read already: not again
        found = self.db.execute(
            "SELECT message_id FROM message_search WHERE message_search MATCH 'wall' ORDER BY message_id"
        ).fetchall()
        self.assertEqual([r[0] for r in found], [1 << 20, 2 << 20])  # both messages holding it
        self.assertEqual(
            ocr.texts_of(self.db, 7, [1 << 20, 3 << 20]), {1 << 20: [("picture", "Made-up sign on a wall")]}
        )
        newer = FakeEngine({})
        newer.version = "2"
        self.assertEqual(ocr.read_pending(self.db, newer, 7), 1)  # a new engine version reads it again

    def test_kept_messages_get_shows_the_text_through_the_registry(self):  # lean core item 4: no import of OCR
        from kept.cli import archive_view

        self.stored(1 << 20, b"\x01\x02\x03")
        ocr.read_pending(self.db, FakeEngine({b"\x01\x02\x03": "Made-up sign"}), 7)
        found = archive_view.Reader(self.db).message(7, 1 << 20)
        self.assertEqual(found["text_in_media"], [{"in": "picture", "text": "Made-up sign"}])
        self.assertNotIn("transcripts", found)  # nothing heard

    def test_every_engines_reading_is_kept_and_the_best_one_counts(self):  # D090
        from kept.steps import vectors
        from kept.steps.ocr import readings

        readings._cache = (1e18, ("vision-4b", "vision-0.8b", "windows"))  # the user's order, as the settings say
        try:
            self.stored(1 << 20, b"\x01\x02\x03")
            self.stored(2 << 20, b"\x04\x05\x06")
            windows, vision = (
                FakeEngine({b"\x01\x02\x03": "Rnade-up slgn", b"\x04\x05\x06": "Second slgn"}),
                FakeEngine({b"\x01\x02\x03": "Made-up sign"}),
            )
            windows.name, vision.name = "windows", "vision-4b"
            ocr.read_pending(self.db, windows, 7)
            ocr.read_pending(self.db, vision, 7)  # it reached the first picture only (and found nothing elsewhere)
            self.db.execute(  # not read yet
                "DELETE FROM projections WHERE kind = 'ocr' AND producer = 'vision-4b' AND value = ''"
            )
            self.db.commit()
            kept = self.db.execute("SELECT count(*) FROM projections WHERE kind = 'ocr'").fetchone()[0]
            self.assertEqual(kept, 3)  # all kept (D249: each engine's reading a projection of the file)
            self.assertEqual(
                ocr.texts_of(self.db, 7, [1 << 20, 2 << 20]),  # the best reading of each picture
                {1 << 20: [("picture", "Made-up sign")], 2 << 20: [("picture", "Second slgn")]},
            )
            shown = ocr.texts_of(self.db, 7, [1 << 20], with_engine=True)[1 << 20]
            self.assertEqual(shown, [("picture", "Made-up sign", "Qwen 4B", [("Windows OCR", "Rnade-up slgn")])])
            self.assertEqual(versions.picture_texts(self.db, 7, 1 << 20), ["Made-up sign"])  # what search holds
            self.assertEqual(versions.picture_texts(self.db, 7, 2 << 20), ["Second slgn"])  # coverage while halfway
            documents = {ref: text for kind, ref, text in vectors.documents(self.db) if kind == "picture_text"}
            self.assertEqual(sorted(documents.values()), ["Made-up sign", "Second slgn"])
            read = viewer.picture_text(*shown[0])  # "📝 Text in the picture · Qwen 4B · 1 more reading"
            self.assertEqual((read["where"], read["by"]), ("picture", "Qwen 4B"))
            self.assertEqual(read["others"], [{"by": "Windows OCR", "text": "Rnade-up slgn"}])  # folded inside
            readings._cache = (1e18, ("windows", "vision-4b"))  # the user put Windows first
            self.assertEqual(versions.picture_texts(self.db, 7, 1 << 20), ["Rnade-up slgn"])
            readings._cache = (1e18, ("vision-4b", "vision-0.8b", "windows"))
            self.stored(3 << 20, b"\x0a\x0b\x0c")  # Q293 "a": a picture the better engine read first
            vision.texts[b"\x0a\x0b\x0c"] = "A third sign"
            ocr.read_pending(self.db, vision, 7)
            third = self.db.execute(
                "SELECT sha256 FROM message_files WHERE chat_id = 7 AND message_id = ?", (3 << 20,)
            ).fetchone()[0]
            self.assertNotIn(third, [w.key for w in ocr.OcrStep(windows, 7).pending(self.db)])  # left alone
        finally:
            readings._cache = None

    def test_readings_kept_in_derived_become_projections(self):
        """Schema 49 (D249): each engine's reading and each description, kept in derived.sqlite by 1.3.0, becomes a
        projection of its file in the archive, with its version and date; derived's tables are dropped."""
        from kept.transitional import archive_0049_ocr_projections as upgrade

        self.db.executescript(
            "CREATE TABLE derived.media_text (sha256 TEXT, engine TEXT, version TEXT, language TEXT, text TEXT, "
            "read_at TEXT, PRIMARY KEY (sha256, engine));"
            "CREATE TABLE derived.media_description (sha256 TEXT, engine TEXT, version TEXT, text TEXT, made_at TEXT, "
            "PRIMARY KEY (sha256, engine));"
            "INSERT INTO derived.media_text VALUES ('aa', 'vision-4b', '2:x', 'en', 'A made-up sign', '2026-01-02');"
            "INSERT INTO derived.media_text VALUES ('aa', 'windows', '1', 'en-US', 'A rnade-up slgn', '2026-01-01');"
            "INSERT INTO derived.media_text VALUES ('bb', 'windows', '1', '', '', '2026-01-01');"
            "INSERT INTO derived.media_description VALUES ('aa', 'vision-4b', '2:x', 'A sign on a door', '2026-01-02');"
        )
        with mock.patch.object(upgrade, "_order", return_value=("vision-4b", "windows")):  # Settings' order
            upgrade._upgrade(self.db)
        self.db.commit()
        kept = [
            tuple(r)
            for r in self.db.execute(
                "SELECT resource_key, kind, producer, strength, version, value, made_at FROM projections ORDER BY 1, 2, 3"
            )
        ]
        self.assertEqual(kept, [
            ("aa", "description", "vision-4b", 2, "2:x", "A sign on a door", "2026-01-02"),
            ("aa", "ocr", "vision-4b", 2, "2:x", "A made-up sign", "2026-01-02"),
            ("aa", "ocr", "windows", 1, "1", "A rnade-up slgn", "2026-01-01"),
            ("bb", "ocr", "windows", 1, "1", "", "2026-01-01"),  # read, no text: still a reading (D090)
        ])  # fmt: skip
        language = self.db.execute("SELECT language FROM texts WHERE text = 'A made-up sign'").fetchone()[0]
        self.assertEqual(language, "en")
        tables = {r[0] for r in self.db.execute("SELECT name FROM derived.sqlite_master")}
        self.assertFalse({"media_text", "media_description"} & tables)

    def test_the_text_shows_under_the_picture(self):
        self.stored(1 << 20, b"\x07\x08\x09")
        ocr.read_pending(self.db, FakeEngine({b"\x07\x08\x09": "a made-up caption in the picture"}), 7)
        a = viewer.Archive(archive.path())
        try:
            card = cards(flat(viewer.chat_list(a, 7, {})["items"]))[1 << 20]
        finally:
            a.close()
        read = card["files"][card["body"]["file"]["url"]]["read"]  # under the picture
        self.assertEqual(
            (read["by"], read["text"]), ("fake", "a made-up caption in the picture")
        )  # an unknown engine: its key
        self.assertEqual(ocr.ENGINE_NAMES["vision-4b"], "Qwen 4B")

    def test_each_text_sits_under_its_own_file(self):  # D094: in the tab that shows the file, not all at the bottom
        self.stored(1 << 20, b"\x07\x08\x09")
        page = b"\x0a\x0b\x0c"  # a page's photo (Instant View) the card does not draw
        sha = page.hex().ljust(64, "0")[:64]
        self.db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) "
            "VALUES (?, 3, 'image/jpeg', '.jpg', 'inline', ?, 'now')",
            (sha, page),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, 'PAGE', 'instant_view.photo', 3, 'image/jpeg', 2, "
            "'stored', ?, 'now')",
            (1 << 20, sha),
        )
        self.db.commit()
        ocr.read_pending(
            self.db,
            FakeEngine({b"\x07\x08\x09": "text of the own photo", b"\x0a\x0b\x0c": "text of the page photo"}),
            7,
        )
        a = viewer.Archive(archive.path())
        try:
            card = cards(flat(viewer.chat_list(a, 7, {})["items"]))[1 << 20]
        finally:
            a.close()
        url = card["body"]["file"]["url"]
        self.assertEqual(card["files"][url]["read"]["text"], "text of the own photo")  # right under the photo
        self.assertEqual([r["text"] for r in card["read"]], ["text of the page photo"])  # not drawn: at the bottom

    def test_engine_choice(self):
        self.assertIsNone(ocr.engine_from(Settings(ocr=OcrSettings(engines=()))))
        self.assertIsNone(ocr.engine_from(Settings(ocr=OcrSettings(engines=("no-such-engine",)))))
        try:  # this PC: the DLL is built, but Windows may have no OCR language installed
            engine = ocr.WindowsEngine(("ru",))
        except ocr.Unavailable as e:
            self.assertTrue("not built" in e.problem or "no OCR language" in e.problem)
            self.assertTrue(e.commands)
        else:
            self.assertTrue(engine.languages)

    def test_a_reading_in_the_wrong_alphabet_loses(self):
        russian = "3 часа назад\nВторое правило садовника: поливать\nутром и вечером, но не в полдень"
        misread = "3 qaca Ha3aa\nBTopoe npaBVIJlo caAOBHVIKa: noJlVIBaTb\nyTpOM VI BeqepOM, HO He B noJlAeHb"
        self.assertGreater(sum(ch.isalpha() for ch in misread), sum(ch.isalpha() for ch in russian) - 10)
        self.assertGreater(ocr.plausible_letters(russian), 2 * ocr.plausible_letters(misread))
        self.assertEqual(ocr.plausible_letters("Don't stop: e-mail, OK? x2"), len("DontstopemailOK"))
        same = "if it works, ship it"  # both recognizers read Latin text alike
        self.assertGreater(ocr.score(same, "en-US"), ocr.score(same, "ru"))

    def test_distinct_texts_drop_repeats_and_blanks(self):
        texts = ["Made-up caption on a clip", "", "Made-up caption on a cIip!", "Another line entirely"]
        self.assertEqual(ocr.distinct_texts(texts), ["Made-up caption on a clip", "Another line entirely"])

    def test_video_frames_are_read_and_only_new_texts_kept(self):
        self.stored(1 << 20, b"\x0a\x0b\x0c", role="video")
        self.db.execute("UPDATE media SET mime = 'video/mp4', extension = '.mp4'")
        self.db.commit()

        class FakeFrames:
            def __init__(self):
                self.asked = []

            def frames(self, video, work, every_seconds, count):
                self.asked.append((every_seconds, count))
                return [b"f1", b"f2", b"f3"][:count]

        frames = FakeFrames()
        engine = FakeEngine({b"f1": "Made-up caption", b"f2": "Made-up caption.", b"f3": "Second caption"})
        self.assertEqual(ocr.read_pending(self.db, engine, 7, frames=frames, every_seconds=2, frame_count=3), 1)
        self.assertEqual(frames.asked, [(2, 3)])
        self.assertEqual(
            ocr.texts_of(self.db, 7, [1 << 20]), {1 << 20: [("video", "Made-up caption\n\nSecond caption")]}
        )
        self.assertEqual(ocr.read_pending(self.db, engine, 7, frames=frames, every_seconds=2, frame_count=3), 0)
        self.assertEqual(ocr.read_pending(self.db, engine, 7, frames=frames, every_seconds=0, frame_count=1), 1)  # a
        # change of the frame settings reads the video again
        self.assertEqual(ocr.read_pending(self.db, engine, 7, frames=frames, frame_count=0), 0)  # 0 frames: no videos

    def test_install_commands(self):
        # the component names are the same in every Windows display language
        self.assertEqual(
            ocr.install_commands(("ru", "en-US", "en", "de")),
            (
                "dism /Online /Add-Capability /CapabilityName:Language.OCR~~~ru-RU~0.0.1.0",
                "dism /Online /Add-Capability /CapabilityName:Language.OCR~~~en-US~0.0.1.0",  # en and en-US: once
                "dism /Online /Add-Capability /CapabilityName:Language.OCR~~~de-DE~0.0.1.0",
            ),
        )

    def test_unavailable_carries_its_fix(self):
        e = ocr.Unavailable(
            "Windows has no OCR language installed", ocr.ADMIN_POWERSHELL, ocr.install_commands(("ru",))
        )
        self.assertEqual(e.problem, "Windows has no OCR language installed")
        self.assertIn("as administrator", str(e))  # the log line says where and what to run
        self.assertIn("Language.OCR~~~ru-RU~0.0.1.0", str(e))
        self.assertEqual(str(ocr.Unavailable("plain")), "plain")


if __name__ == "__main__":
    unittest.main()
