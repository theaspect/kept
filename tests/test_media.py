"""Media store: inline vs external rules, deduplication, verification. Uses a temporary output folder."""

import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive, media
from kept.core import config, settings  # noqa: E402


class MediaStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_output = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name) / "output"
        self.db = archive.connect()
        self.rules = settings.MediaSettings(inline_max_bytes=1000)
        self.src = Path(self.tmp.name) / "src"
        self.src.mkdir()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved_output
        self.tmp.cleanup()

    def file(self, name: str, size: int, fill: bytes = b"x") -> Path:
        path = self.src / name
        path.write_bytes((fill * size)[:size])
        return path

    def test_small_photo_goes_inline(self):
        stored = media.store(self.db, self.file("a.jpg", 500), self.rules)
        self.assertEqual(stored.storage, "inline")
        self.assertFalse(media.media_dir().exists())

    def test_small_video_goes_external_by_extension(self):
        stored = media.store(self.db, self.file("clip.mp4", 10), self.rules)
        self.assertEqual(stored.storage, "file")
        self.assertTrue(media.external_path(stored.sha256, ".mp4").exists())

    def test_video_mime_goes_external_whatever_the_extension(self):
        stored = media.store(self.db, self.file("clip.bin", 10), self.rules, mime="video/quicktime")
        self.assertEqual(stored.storage, "file")

    def test_big_file_goes_external(self):
        self.assertEqual(media.store(self.db, self.file("big.jpg", 1001), self.rules).storage, "file")

    def test_same_content_is_stored_once(self):
        first = media.store(self.db, self.file("one.mp4", 50, b"q"), self.rules)
        second = media.store(self.db, self.file("two.mp4", 50, b"q"), self.rules)
        self.assertEqual(first, second)
        self.assertEqual(self.db.execute("SELECT count(*) FROM media").fetchone()[0], 1)

    def test_verify_detects_tampering(self):
        inline = media.store(self.db, self.file("a.jpg", 100, b"a"), self.rules)
        external = media.store(self.db, self.file("b.mp4", 100, b"b"), self.rules)
        self.assertTrue(media.verify(self.db, inline.sha256))
        self.assertTrue(media.verify(self.db, external.sha256))
        media.external_path(external.sha256, ".mp4").write_bytes(b"changed")
        self.assertFalse(media.verify(self.db, external.sha256))
        self.assertFalse(media.verify(self.db, "0" * 64))

    def test_manual_move_out_and_in(self):
        stored = media.store(self.db, self.file("a.jpg", 100, b"m"), self.rules)
        self.assertTrue(media.move_out(self.db, stored.sha256, how="test"))
        self.assertTrue(media.external_path(stored.sha256, ".jpg").exists())
        self.assertTrue(media.verify(self.db, stored.sha256))
        self.assertTrue(media.move_in(self.db, stored.sha256, how="test"))
        self.assertFalse(media.external_path(stored.sha256, ".jpg").exists())
        self.assertTrue(media.verify(self.db, stored.sha256))
        self.assertEqual(media.manual_placement(self.db, stored.sha256), "inline")

    def test_rebalance_follows_settings_but_never_undoes_manual_moves(self):
        manual = media.store(self.db, self.file("keep.jpg", 100, b"k"), self.rules)
        auto = media.store(self.db, self.file("auto.jpg", 100, b"z"), self.rules)
        media.move_out(self.db, manual.sha256, how="test")  # by hand: stays a file
        stricter = settings.MediaSettings(inline_max_bytes=10)
        self.assertEqual(media.rebalance(self.db, stricter), (1, 0))   # auto goes out
        looser = settings.MediaSettings(inline_max_bytes=10_000)
        self.assertEqual(media.rebalance(self.db, looser), (0, 1))     # auto comes back, manual stays out
        storage = dict(self.db.execute("SELECT sha256, storage FROM media"))
        self.assertEqual(storage[manual.sha256], "file")
        self.assertEqual(storage[auto.sha256], "inline")

    def test_example_settings_match_the_defaults(self):
        example = tomllib.loads((config.ROOT / "settings.example.toml").read_text(encoding="utf-8"))["media"]
        defaults = settings.MediaSettings()
        self.assertEqual(example["inline_max_bytes"], defaults.inline_max_bytes)
        self.assertEqual(tuple(example["always_external_extensions"]), defaults.always_external_extensions)
        self.assertEqual(tuple(example["always_external_mime_prefixes"]), defaults.always_external_mime_prefixes)


if __name__ == "__main__":
    unittest.main()
