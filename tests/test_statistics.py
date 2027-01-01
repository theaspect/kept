"""Statistics (Q303, D261): each source's numbers, where the stored files are, what the Doctor left, and the slow
numbers counted in the background: what was made, how files are kept, what deduplication saved. Made-up data only."""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings
from kept.store import archive, items, media, statistics


class StatisticsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "data"
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = root
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")
        source = Path(self.tmp.name) / "clip.mp4"
        source.write_bytes(b"a made-up video" * 100)
        self.video = media.store(self.db, source, settings.MediaSettings())
        for chat, message in ((7, 1), (7, 2), (8, 1)):  # one file, three messages, two chats
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (?, ?, ?, 'video', 1500, 'video/mp4', 0, 'stored', ?, 'now')",
                (chat, message, f"u{chat}{message}", self.video.sha256),
            )
        self.db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, status, "
            "value, made_at) VALUES ('file', ?, 'ocr', '', 'windows', 1, '1', 'ok', 'made-up text', 'now')",
            (self.video.sha256,),
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_the_slow_numbers(self):
        found = statistics.count(self.db)
        self.assertEqual(found["dedup"], {"files": 1, "messages": 2, "across_chats": 1, "bytes": 2 * 1500})
        self.assertEqual(found["projections"], [{"kind": "ocr", "producer": "windows", "count": 1}])
        self.assertIn({"storage": "file", "files": 1, "bytes": 1500}, found["storage"])
        self.assertIn({"title": "Search by meaning", "by": "vectors", "count": 0}, found["made"])

    def test_where_the_files_are(self):
        self.db.execute("INSERT INTO media (sha256, size, mime, extension, storage, created_at, place) "
                        "VALUES ('b' || hex(randomblob(31)), 900, 'video/mp4', '.mp4', 'file', 'now', '\\\\nas\\kept')")  # fmt: skip
        with mock.patch("kept.store.otherdisk.reachable", return_value=False):
            found = statistics.places(self.db)
        self.assertEqual((found[0]["title"], found[0]["files"], found[0]["bytes"]), ("This PC", 1, 1500))
        self.assertIsNotNone(found[0]["free"])
        self.assertEqual((found[1]["files"], found[1]["bytes"], found[1]["reachable"], found[1]["free"]),
                         (1, 900, False, None))  # an away share is never asked  # fmt: skip

    def test_each_source(self):
        x = next(iter(items.chat_bands().values()))[0]  # a chat in another source's band
        chats = [
            {"chat_id": 7, "messages": 10, "versions": 12, "images": 1, "videos": 2, "files": 3, "stored_mb": 1.5},
            {"chat_id": 8, "messages": 5, "versions": 5, "images": 0, "videos": 1, "files": 1, "stored_mb": 0.5},
            {"chat_id": x, "messages": 3, "versions": 3, "images": 0, "videos": 0, "files": 0, "stored_mb": 0},
        ]
        found = statistics.sources(chats)
        self.assertEqual((found[0]["source"], found[0]["chats"], found[0]["messages"], found[0]["stored_mb"]),
                         ("telegram", 2, 15, 2.0))  # fmt: skip
        self.assertEqual(found[1]["messages"], 3)

    def test_what_is_left_comes_from_the_doctor(self):
        self.assertEqual(statistics.left(), {})
        from kept.runs import doctor

        doctor.save(self.db, [doctor.Finding("ocr", "pictures never read", "file", doctor.WORK, {7: 4}, 4),
                              doctor.Finding("links", "links never asked", "link", doctor.LINKS)], None, 1.0)  # fmt: skip
        found = statistics.left()
        self.assertEqual([k["key"] for k in found["kinds"]], ["ocr"])  # nothing left of the other: not listed
        self.assertTrue(found["checked_at"])

    def test_counted_in_the_background_and_again_when_stale(self):
        self.assertTrue(statistics.stale(None))
        self.assertTrue(statistics.recount())
        deadline = time.monotonic() + 30
        while statistics.counting() and time.monotonic() < deadline:
            time.sleep(0.05)
        saved = statistics.load()
        self.assertEqual(saved["dedup"]["files"], 1)
        self.assertFalse(statistics.stale(saved))
        saved["counted_at"] = "2026-01-01T03:17:42Z"
        self.assertTrue(statistics.stale(saved))

    def test_a_failed_count_is_said(self):
        with mock.patch.object(statistics, "count", side_effect=RuntimeError("made-up failure")):
            statistics.recount()
            deadline = time.monotonic() + 10
            while statistics.counting() and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertIn("made-up failure", json.loads(statistics.counted_path().read_text())["error"])


if __name__ == "__main__":
    unittest.main()
