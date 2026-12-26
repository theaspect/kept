"""A picture's original (D224): a bigger copy of a kept picture, taken in on the user's word, attached to the picture,
counted as kept by the comparison, removable; its pixels and a camera's location read from its own bytes. Made-up
pictures only: a JPEG's markers with no picture data."""

import hashlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.extensions.compare import compare
from kept.store import archive, originals


def jpeg(width: int, height: int, gps: bool = False, extra: bytes = b"") -> bytes:
    """A made-up JPEG: SOI, an EXIF block (with a GPS latitude when asked), a frame header of that size, EOI."""
    exif = b""
    if gps is not None:
        # little-endian TIFF: IFD0 at 8 holds GPSInfo (0x8825) -> the GPS IFD at 26, which holds GPSLatitude (0x0002)
        ifd0 = struct.pack("<H", 1) + struct.pack("<HHII", 0x8825, 4, 1, 26) + struct.pack("<I", 0)
        gps_ifd = struct.pack("<H", 1 if gps else 0) + (struct.pack("<HHII", 0x0002, 5, 3, 0) if gps else b"")
        tiff = b"II*\x00" + struct.pack("<I", 8) + ifd0 + gps_ifd + struct.pack("<I", 0)
        body = b"Exif\x00\x00" + tiff
        exif = b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + exif + frame + extra + b"\xff\xd9"


class OriginalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name) / "output"
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")
        self.folder = Path(self.tmp.name) / "photos"
        self.folder.mkdir()
        self.kept = self.store(jpeg(800, 600, extra=b"kept's copy"), chat=7, message=1)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def store(self, data: bytes, chat: int, message: int) -> str:
        sha = hashlib.sha256(data).hexdigest()
        self.db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) VALUES "
            "(?, ?, 'image/jpeg', '.jpg', 'inline', ?, 'now')",
            (sha, len(data), data),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (?, ?, ?, 'photo', ?, 'image/jpeg', 1, 'stored', ?, 'now')",
            (chat, message, f"u{chat}-{message}", len(data), sha),
        )
        return sha

    def file(self, name: str, data: bytes) -> Path:
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_pixels_and_a_cameras_location_come_from_the_bytes(self):
        self.assertEqual(originals.pixels(jpeg(4032, 3024)), (4032, 3024))
        self.assertTrue(originals.has_location(jpeg(10, 10, gps=True)))
        self.assertFalse(originals.has_location(jpeg(10, 10, gps=False)))
        self.assertFalse(originals.has_location(b"\xff\xd8\xff\xd9"))

    def test_a_bigger_copy_is_taken_in_and_attached_to_the_picture(self):
        path = self.file("IMG_0001.jpg", jpeg(4032, 3024, gps=True, extra=b"the original"))
        with mock.patch("kept.core.settings.load") as load:
            load.return_value.media = mock.Mock()
            with mock.patch("kept.store.media.is_external", return_value=False):
                done = originals.take(self.db, path, self.kept, "compare page")
        self.assertEqual((done["width"], done["height"], done["location"]), (4032, 3024, True))
        self.assertTrue(path.exists())  # copied, never moved
        shown = originals.of(self.db, [self.kept])[self.kept]
        self.assertEqual(shown, {"url": f"/media/{done['original']}", "width": 4032, "height": 3024, "location": True})
        self.assertIn(done["original"], compare.stored(self.db))  # the comparison counts it as kept

    def test_a_copy_no_bigger_than_kepts_is_refused(self):
        path = self.file("small.jpg", jpeg(640, 480, extra=b"smaller"))
        with self.assertRaises(originals.Refused):
            originals.take(self.db, path, self.kept, "compare page")
        self.assertEqual(originals.of(self.db, [self.kept]), {})

    def test_removing_an_original_forgets_it_and_its_stored_bytes(self):
        path = self.file("IMG_0002.jpg", jpeg(2000, 1500, extra=b"another original"))
        with mock.patch("kept.core.settings.load") as load:
            load.return_value.media = mock.Mock()
            with mock.patch("kept.store.media.is_external", return_value=False):
                done = originals.take(self.db, path, self.kept, "compare page")
        self.assertTrue(originals.remove(self.db, self.kept))
        self.assertEqual(originals.of(self.db, [self.kept]), {})
        self.assertIsNone(self.db.execute("SELECT 1 FROM media WHERE sha256 = ?", (done["original"],)).fetchone())
        self.assertFalse(originals.remove(self.db, self.kept))  # nothing left to remove

    def test_the_compare_page_takes_a_ticked_bigger_copy_in_and_it_is_then_also_in_kept(self):
        import json

        path = self.file("IMG_0003.jpg", jpeg(3000, 2000, extra=b"a third original"))
        stat = path.stat()
        look = {"chat": "A made-up chat", "container": 1, "item": 1, "distance": 2, "sha256": self.kept,
                "bigger": {"pixels": [3000, 2000], "kept": [800, 600]}}  # fmt: skip
        self.db.commit()
        hashes = compare.files_db()
        try:
            hashes.execute(
                "INSERT INTO comparisons (folder, compared_at, counts, bytes) VALUES (?, 'now', '{}', '{}')",
                (compare._key(self.folder.resolve()),),
            )
            head = hashes.execute("SELECT id FROM comparisons").fetchone()[0]
            hashes.execute(
                "INSERT INTO compared_files (comparison, path, size, modified, state, kept, looks, sha256) "
                "VALUES (?, 'IMG_0003.jpg', ?, 0, 'looks', NULL, ?, NULL)",
                (head, stat.st_size, json.dumps([look])),
            )
            hashes.execute(
                "INSERT INTO folder_files (path, size, mtime_ns, sha256, read_at) VALUES (?, ?, ?, 'x', 'now')",
                (str(path.resolve()), stat.st_size, stat.st_mtime_ns),
            )
            hashes.commit()
        finally:
            hashes.close()
        with mock.patch("kept.core.settings.load") as load:
            load.return_value.media = mock.Mock()
            with mock.patch("kept.store.media.is_external", return_value=False):
                done = compare.take_originals(self.folder, ["IMG_0003.jpg", "missing.jpg"], "compare page")
        self.assertEqual([t["path"] for t in done["taken"]], ["IMG_0003.jpg"])
        self.assertIn("missing.jpg", done["refused"])
        row = compare.chosen_files(self.folder.resolve(), ["IMG_0003.jpg"])["files"][0]
        self.assertEqual((row["state"], row["sha256"]), ("kept", done["taken"][0]["original"]))
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
