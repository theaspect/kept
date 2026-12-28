"""Pictures moved into kept from folders (D231, 40-PICTURES): what a file says about itself, the dates it was taken
and added, the folder as a tag that `folder:` finds, one picture per distinct content, and an import that can run
again. Made-up files in temporary folders."""

import json
import sqlite3
import struct
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, registry
from kept.sources.pictures import exif, folder, importer, module, records
from kept.store import archive, items, smart, tags


def _ifd(entries: list[tuple[int, int, int, bytes]], start: int) -> tuple[bytes, bytes]:
    """A little-endian IFD at `start`: (its entries, the data they point to after it)."""
    head = struct.pack("<H", len(entries))
    data = b""
    data_at = start + 2 + 12 * len(entries) + 4
    for tag, kind, count, value in entries:
        if len(value) <= 4:
            head += struct.pack("<HHI", tag, kind, count) + value.ljust(4, b"\0")
        else:
            head += struct.pack("<HHII", tag, kind, count, data_at + len(data))
            data += value
    return head + b"\0\0\0\0", data


def _ascii(text: str) -> tuple[int, bytes]:
    raw = text.encode() + b"\0"
    return len(raw), raw


def _rationals(*numbers: float) -> bytes:
    return b"".join(struct.pack("<II", int(n * 100), 100) for n in numbers)


def made_up_jpeg(taken: str = "2019:07:12 14:03:05", offset: str = "", gps: bool = True, salt: bytes = b"") -> bytes:
    """A JPEG with an EXIF block (a camera, the date taken, a place) and a frame header saying 400×300."""
    exif_at, gps_at = 200, 400
    make, model = _ascii("Made-up"), _ascii("Camera 1")
    ifd0, data0 = _ifd(
        [
            (0x010F, 2, make[0], make[1]),
            (0x0110, 2, model[0], model[1]),
            (0x8769, 4, 1, struct.pack("<I", exif_at)),
            *([(0x8825, 4, 1, struct.pack("<I", gps_at))] if gps else []),
        ],
        8,
    )
    when = _ascii(taken)
    exif_entries = [(0x9003, 2, when[0], when[1])]
    if offset:
        zone = _ascii(offset)
        exif_entries.append((0x9011, 2, zone[0], zone[1]))
    exif_ifd, exif_data = _ifd(exif_entries, exif_at)
    gps_ifd, gps_data = _ifd(
        [
            (0x0001, 2, 2, b"N\0"),
            (0x0002, 5, 3, _rationals(55, 45, 0)),
            (0x0003, 2, 2, b"E\0"),
            (0x0004, 5, 3, _rationals(37, 37, 0)),
        ],
        gps_at,
    )
    tiff = bytearray(b"II*\0" + struct.pack("<I", 8) + ifd0 + data0)
    tiff += b"\0" * (exif_at - len(tiff)) + exif_ifd + exif_data
    tiff += b"\0" * (gps_at - len(tiff)) + gps_ifd + gps_data
    app1 = b"Exif\0\0" + bytes(tiff)
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 300, 400, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + frame + salt + b"\xff\xd9"


def made_up_mp4(created: int) -> bytes:
    """An MP4 whose movie header says when it was made (seconds from 1904)."""
    mvhd = b"\0\0\0\0" + struct.pack(">II", created - exif.MP4_EPOCH, 0) + b"\0" * 88
    moov = struct.pack(">I", 8 + 8 + len(mvhd)) + b"moov" + struct.pack(">I", 8 + len(mvhd)) + b"mvhd" + mvhd
    return struct.pack(">I", 16) + b"ftypisom" + b"\0\0\0\0" + moov


PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 640, 480) + b"made-up picture"


class WhatAFileSaysTest(unittest.TestCase):
    def test_a_jpeg_says_when_where_and_with_what_it_was_taken(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jpg"
            path.write_bytes(made_up_jpeg(offset="+02:00"))
            said = exif.of_file(path)
        self.assertEqual((said["make"], said["model"]), ("Made-up", "Camera 1"))
        self.assertEqual((said["taken"], said["offset"]), ("2019:07:12 14:03:05", "+02:00"))
        self.assertEqual(said["gps"], [55.75, 37.616667])
        self.assertEqual((said["width"], said["height"]), (400, 300))

    def test_a_png_says_its_size_and_a_video_when_it_was_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            png, mp4 = Path(tmp) / "a.png", Path(tmp) / "a.mp4"
            png.write_bytes(PNG)
            mp4.write_bytes(made_up_mp4(1562932985))
            self.assertEqual(exif.of_file(png), {"width": 640, "height": 480})
            self.assertEqual(exif.of_file(mp4), {"created": 1562932985})

    def test_broken_or_foreign_bytes_say_nothing(self):
        self.assertEqual(exif.read_tiff(b"II*\0\xff\xff\xff\xff"), {})
        self.assertIsNone(exif.jpeg_exif(b"not a jpeg"))
        with tempfile.TemporaryDirectory() as tmp:
            cut = Path(tmp) / "cut.mp4"  # a box announcing a 64-bit size, and the file ends
            cut.write_bytes(struct.pack(">I", 16) + b"ftypisom" + b"\0\0\0\0" + struct.pack(">I", 1) + b"moov\0\0")
            self.assertEqual(exif.of_file(cut), {})
            far = Path(tmp) / "far.mp4"  # a header dated 2040: no video was made then
            far.write_bytes(made_up_mp4(2212122480))
            self.assertEqual(exif.of_file(far), {})
            unset = Path(tmp) / "unset.mp4"  # a camera whose clock was never set: 1904
            unset.write_bytes(made_up_mp4(exif.MP4_EPOCH + 1))
            self.assertEqual(exif.of_file(unset), {})


class TakenAndAddedTest(unittest.TestCase):
    def test_the_camera_comes_first_then_the_name_then_a_folder(self):
        camera = folder.taken("Photos/2018/IMG_20231012_143005.jpg", {"taken": "2019:07:12 14:03:05"})
        self.assertEqual((camera["from"], camera["wall"]), ("camera", "2019-07-12 14:03:05"))
        named = folder.taken("Photos/2018/IMG_20231012_143005.jpg", {})
        self.assertEqual((named["from"], named["precision"], named["wall"]), ("name", "second", "2023-10-12 14:30:05"))
        month = folder.taken("Photos/2019-07 Turkey/IMG_0412.jpg", {})
        self.assertEqual((month["from"], month["precision"], month["wall"]), ("folder", "month", "2019-07-01 00:00:00"))
        year = folder.taken("Photos/Trips/2019/Italy/IMG_0412.jpg", {})
        self.assertEqual((year["precision"], year["wall"][:4]), ("year", "2019"))
        self.assertIsNone(folder.taken("Photos/Cats/IMG_0412.jpg", {}))

    def test_a_wall_clock_time_is_shown_as_written_and_a_zone_makes_it_exact(self):
        local = folder.taken("a/b.jpg", {"taken": "2019:07:12 14:03:05"})
        self.assertEqual(datetime.fromtimestamp(local["at"]).isoformat(" "), "2019-07-12 14:03:05")
        exact = folder.taken("a/b.jpg", {"taken": "2019:07:12 14:03:05", "offset": "+02:00"})
        self.assertEqual(exact["at"], 1562932985)  # 12:03:05 UTC
        self.assertEqual(exact["offset"], "+02:00")

    def test_a_number_that_is_no_date_is_not_one(self):
        self.assertIsNone(folder.from_name("IMG_20231399_0412.jpg"))  # month 13
        self.assertIsNone(folder.from_name("scan 1234.jpg"))

    def test_the_words_a_picture_is_found_by(self):
        self.assertEqual(
            folder.folder_words(["DCIM", "100ANDRO", "Trips", "New folder (2)", "Italy"]), ["Trips", "Italy"]
        )
        self.assertEqual(folder.name_words("passport_scan 2.jpg"), "passport scan")
        for made_up in ("IMG_0412.jpg", "IMG-20230101-WA0001.jpg", "PXL_20231012_143005123.jpg", "DSC01234 (2).JPG"):
            self.assertEqual(folder.name_words(made_up), "", made_up)


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name) / "data"
        self.db = archive.connect()
        self.db.row_factory = sqlite3.Row
        self.root = Path(self.tmp.name) / "Photos"
        italy = self.root / "Trips" / "2019" / "Italy"
        italy.mkdir(parents=True)
        (italy / "IMG_0412.jpg").write_bytes(made_up_jpeg())
        (self.root / "Trips" / "copy of it.jpg").write_bytes(made_up_jpeg())  # the same bytes: the same picture
        (self.root / "Cats").mkdir()
        (self.root / "Cats" / "passport_scan.png").write_bytes(PNG)
        (self.root / "Cats" / "clip.mp4").write_bytes(made_up_mp4(1562932985))
        (self.root / "Cats" / "menu.pdf").write_bytes(b"%PDF-1.4 a made-up menu")
        (self.root / "notes.txt").write_text("made-up notes")

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def run_import(self) -> dict:
        return importer.Importer(self.db, self.root, say=lambda *_: None).run()

    def chat(self) -> int:
        return records.chat_id(self.db.execute("SELECT source_no FROM sources WHERE kind = 'pictures'").fetchone()[0])

    def latest(self) -> list[dict]:
        rows = self.db.execute("SELECT raw FROM latest_versions WHERE chat_id = ? ORDER BY message_id", (self.chat(),))
        return [json.loads(r[0]) for r in rows]

    def found(self, query: str) -> set[int]:
        q = smart.parse(query)
        self.assertEqual(q.problems, [])
        sql, args = smart.conditions(q)
        return {r[0] for r in self.db.execute(f"SELECT m.message_id FROM messages m WHERE 1 = 1{sql}", args)}

    def test_each_distinct_file_comes_in_once_with_everything_its_folder_said(self):
        counts = self.run_import()
        self.assertEqual((counts["pictures new"], counts["videos new"], counts["documents new"]), (2, 1, 1))
        self.assertEqual(counts["found in another folder too"], 1)
        self.assertEqual(counts["left out (no pattern takes them)"], 1)
        self.assertEqual(counts["without a date taken"], 2)  # the scan and the menu: no camera, name or folder date
        title = self.db.execute("SELECT kind, title FROM chats WHERE chat_id = ?", (self.chat(),)).fetchone()
        self.assertEqual(tuple(title), ("pictures", "Files from folders"))
        self.assertEqual(items.source_of_chat(self.chat()), "pictures")
        by_name = {r["paths"][0]["name"]: r for r in self.latest()}
        photo = by_name["copy of it.jpg"] if "copy of it.jpg" in by_name else by_name["IMG_0412.jpg"]
        self.assertEqual(
            sorted(p["path"] for p in photo["paths"]),
            ["Photos/Trips/2019/Italy/IMG_0412.jpg", "Photos/Trips/copy of it.jpg"],
        )
        self.assertEqual((photo["taken"]["from"], photo["said"]["model"]), ("camera", "Camera 1"))
        self.assertEqual(items.item(photo).tags, ("folder:Trips/2019/Italy", "folder:Trips"))  # as found
        scan = by_name["passport_scan.png"]
        self.assertIsNone(scan["taken"])
        self.assertEqual(scan["date"], scan["added"])  # no date taken: it stands on the day it was added
        self.assertEqual(by_name["clip.mp4"]["taken"]["from"], "video")
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_files").fetchone()[0], 4)
        menu = by_name["menu.pdf"]
        self.assertEqual(items.item(menu).kind, "document")
        shown = items.body(menu, lambda key: f"/media/{key}")["file"]
        self.assertEqual((shown["type"], shown["name"]), ("document", "menu.pdf"))
        self.assertTrue(all(0 < r["id"] < 2**53 for r in self.latest()))  # a browser's numbers hold them

    def test_the_card_says_where_it_was_and_when_it_was_taken_and_added(self):
        self.run_import()
        scan = next(r for r in self.latest() if r["paths"][0]["name"] == "passport_scan.png")
        body = items.body(scan, lambda key: f"/media/{key}")
        self.assertEqual(body["file"]["url"], f"/media/pictures:{scan['sha256']}")
        self.assertEqual((body["file"]["width"], body["file"]["height"]), (640, 480))
        lines = body["text"]["text"].split("\n")
        self.assertEqual(lines[0], "📁 Photos/Cats/passport_scan.png")
        self.assertEqual(lines[1], "No date taken: shown on the day it was added")
        self.assertTrue(lines[2].startswith("Added on ") and lines[2].endswith("(the file's creation date)"))
        self.assertEqual(items.search_text(scan)[0], "Cats passport scan")
        self.assertEqual(items.file_role("pictures.photo"), "picture")
        self.assertEqual(items.file_role("x.photo"), "photo")  # each module says its own

    def test_folder_finds_the_folder_and_everything_under_it(self):
        self.run_import()
        by_name = {r["paths"][0]["name"]: r["id"] for r in self.latest()}
        cats = {by_name["passport_scan.png"], by_name["clip.mp4"], by_name["menu.pdf"]}
        photo = (set(by_name.values()) - cats).pop()
        self.assertEqual(self.found("folder:Trips"), {photo})
        self.assertEqual(self.found('folder:"trips/2019/"'), {photo})  # any case, slashes either side
        self.assertEqual(self.found("folder:Cats"), cats)
        self.assertEqual(self.found("folder:Trips/2019/Ita"), set())  # a folder, not the start of a name
        self.assertEqual(self.found("-folder:Trips source:pictures"), cats)
        counts = {t["key"]: t["count"] for t in tags.counts(self.db, self.chat(), []) if t["section"] == "Folders"}
        self.assertEqual(
            counts, {"folder:Cats": 3, "folder:Trips": 1, "folder:Trips/2019": 1, "folder:Trips/2019/Italy": 1}
        )
        self.assertEqual(tags.label_of("folder:Trips/2019"), "📁 Trips/2019")
        self.assertIn("folder:Cats", tags.of_messages(self.db, self.chat())[by_name["clip.mp4"]])

    def test_the_same_folder_again_reads_nothing_and_adds_nothing(self):
        self.run_import()
        before = self.db.execute("SELECT count(*) FROM message_versions").fetchone()[0]
        with mock.patch("kept.store.media.store", side_effect=AssertionError("read again")):
            counts = self.run_import()
        self.assertEqual(counts["imported before"], 5)
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_versions").fetchone()[0], before)
        self.assertEqual(self.db.execute("SELECT count(*) FROM imports").fetchone()[0], 2)

    def test_a_look_into_a_folder_writes_nothing(self):
        found = importer.look(self.db, self.root)
        self.assertEqual(
            (found["pictures"], found["videos"], found["documents"], found["new"], found["imported_before"]),
            (3, 1, 1, 5, 0),
        )
        self.assertEqual((found["left_out"], found["left_out_count"]), ([{"path": "notes.txt", "bytes": 13}], 1))
        self.assertEqual(found["skipped"], {".txt": 1})
        self.assertEqual(
            [f["tag"] for f in found["folders"]], ["folder:Cats", "folder:Trips", "folder:Trips/2019/Italy"]
        )
        self.assertIsNone(self.db.execute("SELECT 1 FROM sources WHERE kind = 'pictures'").fetchone())
        self.run_import()
        self.assertEqual(importer.look(self.db, self.root)["imported_before"], 5)

    def test_the_patterns_say_which_files_an_import_takes(self):
        every = importer.look(self.db, self.root, ("*.*",))
        self.assertEqual((every["documents"], every["left_out_count"]), (2, 0))  # the notes too, as a document
        only = importer.look(self.db, self.root, ("*.JPG",))  # in any case
        self.assertEqual((only["pictures"], only["videos"], only["documents"], only["left_out_count"]), (2, 0, 0, 4))
        self.assertEqual(only["skipped"], {".png": 1, ".mp4": 1, ".pdf": 1, ".txt": 1})
        listed = importer.look(self.db, self.root, ("*.jpg",), listed=1)
        self.assertEqual((len(listed["left_out"]), listed["left_out_count"]), (1, 4))  # the biggest, the rest counted
        self.assertEqual(module.parse_settings({"extensions": "*.jpg, *.pdf"}).extensions, ("*.jpg", "*.pdf"))
        self.assertEqual(module.parse_settings({"extensions": []}).extensions, folder.PATTERNS)
        self.assertIn("*.pdf", folder.PATTERNS)
        self.assertIn("*.gif", folder.PATTERNS)

    def test_a_page_shows_a_folder_without_the_users_name(self):
        under_home = Path.home() / "Pictures"
        self.assertEqual(module.shown(under_home), str(Path("~") / "Pictures"))

    def state(self) -> tuple:
        """What the archive holds of the import: each picture's paths, and how many rows of each kind."""
        paths = sorted(tuple(sorted(p["path"] for p in r["paths"])) for r in self.latest())
        rows = tuple(
            self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("messages", "message_versions", "message_files", "message_facts", "registry_items")
        )
        return paths, rows

    def test_a_damaged_file_is_kept_and_a_failing_one_leaves_nothing(self):
        (self.root / "Cats" / "cut.mp4").write_bytes(struct.pack(">I", 16) + b"ftypisom\0\0\0\0" + b"\0\0\0\x01moov")
        real = exif.of_file

        def failing(path):
            if path.name == "passport_scan.png":
                raise RuntimeError("made-up failure halfway")
            return real(path)

        said = []
        with mock.patch.object(exif, "of_file", side_effect=failing):
            counts = importer.Importer(self.db, self.root, say=said.append).run()
        self.assertEqual(counts["not readable"], 1)
        self.assertIn("not imported: Cats/passport_scan.png: RuntimeError: made-up failure halfway", said)
        names = {r["paths"][0]["name"]: r for r in self.latest()}
        self.assertNotIn("passport_scan.png", names)  # no half-written picture: not its message, not its file
        self.assertIsNone(names["cut.mp4"]["taken"])  # a damaged video is kept, with no date it cannot read
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], len(names))
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_files").fetchone()[0], len(names))
        again = self.run_import()  # the failure gone: the same import takes the file it missed, and only that
        self.assertEqual((again["pictures new"], again["imported before"]), (1, 5))

    def test_an_interrupted_import_goes_on_where_it_stopped(self):
        whole = tempfile.TemporaryDirectory()
        self.addCleanup(whole.cleanup)
        with (
            mock.patch.object(config, "DATA_DIR", Path(whole.name)),
            mock.patch.object(config, "OUTPUT_DIR", Path(whole.name)),
        ):
            other = archive.connect()
            importer.Importer(other, self.root, say=lambda *_: None).run()  # the same folder, never interrupted
            saved, self.db = self.db, other
            uninterrupted = self.state()
            self.db = saved
            other.close()
        real, done = importer.Importer._one, []

        def stopping(self_, *args):
            if len(done) == 3:
                raise KeyboardInterrupt  # Stop on the Jobs page, or the PC switched off
            done.append(1)
            return real(self_, *args)

        with mock.patch.object(importer, "BATCH", 2), mock.patch.object(importer.Importer, "_one", stopping):
            with self.assertRaises(KeyboardInterrupt):
                self.run_import()
        self.db.rollback()  # what closing the connection does to the batch not committed yet
        self.assertEqual(len(self.latest()), 2)  # the first batch stayed
        counts = self.run_import()
        self.assertEqual(counts["imported before"], 2)  # not read again
        self.assertEqual(self.state(), uninterrupted)  # as if it had never stopped: nothing twice, nothing lost

    def test_keeps_own_data_folder_is_never_imported(self):
        inside = self.root / "kept-data"
        (inside / "media").mkdir(parents=True)
        (inside / "media" / "stored.jpg").write_bytes(made_up_jpeg(salt=b"kept's own"))
        config.DATA_DIR = inside  # kept's data folder, under the folder imported
        self.assertNotIn("kept-data/media/stored.jpg", [f.relative for f in folder.walk(self.root).files])
        with self.assertRaises(registry.Refused):
            module._folder(str(inside))

    def test_the_import_reads_and_indexes_its_pictures_afterwards(self):
        from kept.core import dataflow

        self.db.commit()
        with mock.patch.object(dataflow, "steps", return_value=[]) as asked, mock.patch("builtins.print"):
            module.import_command([str(self.root)])  # no step can run here: said, and nothing run
        self.assertEqual(
            {call.args[1]: call.args[2] for call in asked.call_args_list}, {self.chat(): "Files from folders"}
        )
        with mock.patch.object(dataflow, "steps") as asked, mock.patch("builtins.print"):
            module.import_command([str(self.root), "--no-steps"])
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
