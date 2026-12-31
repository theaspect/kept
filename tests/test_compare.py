"""A folder compared with the archive (D116): the EXIF thumbnail read without decoding, each file's state (kept,
looks, only), what may go to the Recycle Bin, and the extension's own job, page and browser file. Made-up
files and messages."""

import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.extensions.compare import compare
from kept.runs import jobs
from kept.store import archive


def jpeg_with_thumbnail(thumb: bytes, width=4000, height=3000) -> bytes:
    """A JPEG's head: SOI, an EXIF block whose IFD1 points at `thumb`, then a frame header (no picture data)."""
    ifd0 = struct.pack("<H", 0) + struct.pack("<I", 26)  # no entries; IFD1 at 26
    ifd1_entries = [(0x0201, 4, 1, 26 + 2 + 2 * 12 + 4), (0x0202, 4, 1, len(thumb))]
    ifd1 = struct.pack("<H", 2) + b"".join(struct.pack("<HHII", *e) for e in ifd1_entries) + struct.pack("<I", 0)
    tiff = b"II*\x00" + struct.pack("<I", 20) + b"\x00" * 12 + ifd0 + ifd1 + thumb
    assert tiff.index(thumb) == 26 + 2 + 2 * 12 + 4 and tiff.index(ifd1) == 26
    app1 = b"Exif\x00\x00" + tiff
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + sof


class ReadTest(unittest.TestCase):
    def test_the_exif_thumbnail_and_the_size_without_decoding(self):
        thumb = b"\xff\xd8 a made-up small picture \xff\xd9"
        head = jpeg_with_thumbnail(thumb)
        self.assertEqual(compare.exif_thumbnail(head), thumb)
        self.assertEqual(compare.jpeg_size(head), (4000, 3000))
        self.assertIsNone(compare.exif_thumbnail(b"\xff\xd8\xff\xda\x00\x02"))  # no EXIF before the data
        self.assertIsNone(compare.exif_thumbnail(b"not a picture"))


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name) / "output"
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")
        self.hashes = compare.files_db()  # the folder hashes' own database, never the archive's
        self.folder = Path(self.tmp.name) / "photos"
        (self.folder / "trip").mkdir(parents=True)

    def tearDown(self):
        self.hashes.close()
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def keep(self, sha: str, chat=7, message=1):
        self.db.execute(
            "INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, created_at) VALUES "
            "(?, 3, 'image/jpeg', '.jpg', 'file', 'now')",
            (sha,),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (?, ?, ?, 'photo', 3, 'image/jpeg', 1, 'stored', ?, "
            "'now')",
            (chat, message, f"U{message}", sha),
        )

    def test_folders_are_named_without_the_users_name(self):  # "use substitution patterns"
        import os
        from unittest import mock

        from kept.extensions.compare import module

        self.assertEqual(module.expanded("~"), Path.home())
        with mock.patch.dict(os.environ, {"KEPT_TEST_FOLDER": str(self.folder)}):
            self.assertEqual(
                module.expanded("%KEPT_TEST_FOLDER%" if os.name == "nt" else "$KEPT_TEST_FOLDER"), self.folder
            )
        found = module.places(self.db, {})["places"]
        self.assertEqual(found[0]["folder"], "~")  # the whole home folder, always offered, first
        for place in found:
            self.assertNotIn(Path.home().name, place["folder"])  # never the user's own folder name
            self.assertTrue(module.expanded(place["folder"]).is_dir())

    def test_the_page_follows_its_run(self):  # "i don't see if it failed stuck or don't even started"
        import json
        import os
        from datetime import UTC, datetime

        from kept.extensions.compare import module

        folder = str(self.folder)
        self.assertEqual(module.run_state(self.db, {"folder": folder}), {})  # never compared by a run
        self.db.execute(
            "INSERT INTO job_queue (place, job, params, how, queued_at) VALUES (1, 'folder-compare', ?, 'web page', 'now')",
            (json.dumps({"path": folder}),),
        )
        self.assertEqual(module.run_state(self.db, {"folder": folder})["state"], "queued")
        self.db.execute("DELETE FROM job_queue")
        argv = json.dumps(["kept", "compare", "folder", folder])
        self.db.execute(
            "INSERT INTO job_runs (id, job, argv, how, pid, started_at, log) VALUES (71, 'folder-compare', ?, "
            "'web page', ?, ?, 'logs/jobs/71.log')",
            (argv, os.getpid(), datetime.now(UTC).isoformat(timespec="seconds")),  # this test's own process: alive
        )
        found = module.run_state(self.db, {"folder": folder})
        self.assertEqual((found["state"], found["run"], found["log"]), ("running", 71, "/jobs/71/log"))
        self.db.execute("UPDATE job_runs SET finished_at = 'later', exit_code = 1 WHERE id = 71")
        found = module.run_state(self.db, {"folder": folder})
        self.assertEqual((found["state"], found["exit"]), ("failed", 1))  # said, with its log a click away

    def test_each_file_is_kept_looks_or_only(self):  # copies inside the folder: no kind of their own (Q209)
        files = {"trip/a.jpg": b"aaa", "trip/b.jpg": b"bbb", "c.txt": b"ccc", "copy/c.txt": b"ccc", "d.txt": b"ddd"}
        for rel, data in files.items():
            (self.folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / rel).write_bytes(data)
        scanned = compare.scan(self.hashes, self.folder)
        sha = {f["rel"]: f["sha256"] for f in scanned}
        self.keep(sha["trip/a.jpg"])  # the same bytes in a message
        print_b = 0x0F0F_0F0F_0F0F_0F0F
        self.db.execute("INSERT INTO picture_fingerprints VALUES (8, 5, 1, ?, 1.33)", (print_b - (1 << 63),))
        next(f for f in scanned if f["rel"] == "trip/b.jpg")["print"] = (print_b ^ 0b101, 1.33)  # re-saved: 2 bits
        self.db.commit()
        found = compare.compare(self.db, self.folder, scanned, 6, 0.05)
        state = {f["path"]: f["state"] for f in found["files"]}
        self.assertEqual(
            state,
            {"trip/a.jpg": "kept", "trip/b.jpg": "looks", "c.txt": "only", "copy/c.txt": "only", "d.txt": "only"},
        )
        self.assertEqual(found["counts"], {"kept": 1, "looks": 1, "only": 3})
        self.assertEqual(next(f for f in found["files"] if f["state"] == "looks")["looks"][0]["distance"], 2)
        d = self.folder / "d.txt"  # its date, for the page's "Newest first" (and its size, for "Biggest first")
        self.assertEqual(next(f for f in found["files"] if f["path"] == "d.txt")["modified"], int(d.stat().st_mtime))
        again = compare.scan(self.hashes, self.folder)  # unchanged: read from the table
        self.assertEqual({f["rel"]: f["sha256"] for f in again}, sha)

    def test_the_bar_goes_by_the_bytes_left_to_read_even_inside_a_big_file(self):  # "looks like it hang", 2026-12-29
        from kept.core.progress import Progress

        (self.folder / "small.txt").write_bytes(b"s" * 10)
        (self.folder / "big.bin").write_bytes(b"b" * 1000)
        compare.scan(self.hashes, self.folder)  # read once: both in the table
        (self.folder / "new.bin").write_bytes(b"n" * 500)  # the one file left to read
        seen = []
        real = compare._sha256

        def slow(path, read=None, key=""):  # a big file: half of it read, then a while before the rest
            read[key] = 250
            time.sleep(1.5)
            return real(path)

        progress = Progress("photos", unit="files")
        with (
            mock.patch.object(compare, "_sha256", side_effect=slow),
            mock.patch.object(progress, "current_file", side_effect=lambda what, got, of: seen.append((what, got, of))),
        ):
            compare.scan(self.hashes, self.folder, progress)
        self.assertEqual(progress.total_bytes, 500)  # only what is left to read: the others were read before
        self.assertEqual(progress.counters["bytes"], 500)
        self.assertIn(("new.bin, 500 B", 250, 500), seen)  # told while the file was being read

    def test_the_recycle_bin_is_asked_so_windows_warns_before_deleting_outright(self):  # 3.3 GB lost, 2026-12-24
        from kept.core import recycle  # the Recycle Bin, moved to the core (D224)

        self.assertTrue(recycle.RECYCLE_FLAGS & recycle.FOF_ALLOWUNDO)
        self.assertTrue(recycle.RECYCLE_FLAGS & recycle.FOF_WANTNUKEWARNING)  # too big to recycle: Windows asks
        self.assertFalse(recycle.RECYCLE_FLAGS & 0x10)  # FOF_NOCONFIRMATION silenced that and deleted outright

    def test_kepts_own_folder_is_never_compared_listed_or_removed(self):  # the archive offered itself, 2026-12-24
        from unittest import mock

        data = self.folder / "AppData" / "kept"
        (data / "backup" / "media").mkdir(parents=True)
        (data / "backup" / "media" / "a.jpg").write_bytes(b"aaa")  # the archive's own copy
        (self.folder / "a.jpg").write_bytes(b"aaa")  # the user's
        with mock.patch.object(config, "DATA_DIR", data):
            scanned = compare.scan(self.hashes, self.folder)
            self.assertEqual([f["rel"] for f in scanned], ["a.jpg"])  # kept's data folder never walked
            with self.assertRaises(ValueError):
                compare.run(data / "backup")  # nor compared by itself
            older = {"folder": str(self.folder), "files": [{"path": "a.jpg", "size": 3, "state": "kept"},
                     {"path": "AppData/kept/backup/media/a.jpg", "size": 3, "state": "kept"}]}  # fmt: skip
            ok, refused = compare.removable(older, ["a.jpg", "AppData/kept/backup/media/a.jpg"])
            self.assertEqual(ok, ["a.jpg"])
            self.assertIn("kept's own", refused["AppData/kept/backup/media/a.jpg"])

    def test_never_a_file_not_in_kept(self):
        found = {
            "files": [{"path": "a", "state": "kept"}, {"path": "b", "state": "only"}, {"path": "c", "state": "looks"}]
        }
        ok, refused = compare.removable(found, ["a", "b", "c", "gone"])
        self.assertEqual(ok, ["a", "c"])
        self.assertEqual(set(refused), {"b", "gone"})

    def save(self, files):
        found = {"folder": str(self.folder.resolve()), "compared_at": "2026-12-20T12:00:00+00:00",
                 "counts": {st: sum(1 for f in files if f["state"] == st) for st in compare.STATES},
                 "bytes": {st: sum(f["size"] for f in files if f["state"] == st) for st in compare.STATES},
                 "files": [{"modified": 1, "kept": [], "looks": [], "sha256": None, **f} for f in files]}  # fmt: skip
        compare.save(self.hashes, found)

    def test_the_page_gets_what_it_shows(self):  # 233 MB for a home folder, a minute to load (2026-12-24)
        self.save([{"path": "a.mp4", "size": 500, "state": "kept", "sha256": "a" * 64},
                   {"path": "b.jpg", "size": 5, "state": "looks"},
                   *({"path": f"n{i}.bin", "size": 10 * i, "state": "only"} for i in range(1, 11))])  # fmt: skip
        found = compare.result(self.folder, None)  # "not in kept" unticked: none of them sent
        self.assertEqual(sorted(f["path"] for f in found["files"]), ["a.mp4", "b.jpg"])
        self.assertEqual((found["counts"]["only"], found["bytes"]["only"]), (10, 550))  # still counted
        self.assertEqual(found["files"][0]["sha256"], "a" * 64)  # kept's copy: the preview
        found = compare.result(self.folder, 50, 3)  # from 50 bytes, 3 at most: the biggest
        only = [f["path"] for f in found["files"] if f["state"] == "only"]
        self.assertEqual(only, ["n10.bin", "n9.bin", "n8.bin"])
        self.assertEqual(found["only_smaller"], {"count": 4, "bytes": 100})  # 10 to 40 bytes
        self.assertEqual(found["only_unlisted"], 3)  # 50 to 70 bytes: past the limit
        self.assertEqual(len(compare.result(self.folder)["files"]), 12)  # the command line: all
        self.assertIsNone(compare.result(self.folder / "trip"))  # never compared

    def test_the_result_and_the_recycle_bin_from_the_command_line(self):  # what the page does, the CLI does
        import contextlib
        import io
        from unittest import mock

        from kept.cli import tree
        from kept.extensions.compare import module

        self.save([{"path": "trip/a.jpg", "size": 3, "state": "kept"}, {"path": "d.txt", "size": 3, "state": "only"}])

        def kept(*words):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return tree.dispatch(list(words)), out.getvalue()

        code, out = kept("compare", "result", str(self.folder), "--state", "kept")
        self.assertEqual(code, 0)
        self.assertIn("kept   trip/a.jpg", out)
        self.assertNotIn("d.txt", out)
        with mock.patch.object(
            module.compare, "recycle", return_value={"moved": ["trip/a.jpg"], "refused": {}}
        ) as bin_:
            self.assertEqual(kept("compare", "recycle", str(self.folder), "--state", "kept", "--yes")[0], 0)
        self.assertEqual(bin_.call_args.args[1], ["trip/a.jpg"])  # what the page would tick: checked there
        self.assertEqual(kept("compare", "recycle", str(self.folder))[0], 2)  # which files?
        self.assertEqual(kept("compare", "result", str(self.folder / "trip"))[0], 1)  # not compared


class ExtensionTest(unittest.TestCase):
    """The core serves the extension's job, page and browser file without knowing it by name."""

    @classmethod
    def setUpClass(cls):
        from kept.viewer import viewer

        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = Path(cls.tmp.name) / "output"
        config.DATA_DIR = Path(cls.tmp.name)
        archive.connect().close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def test_its_job_page_link_and_files(self):
        self.assertIn("folder-compare", jobs.JOBS)
        from kept.viewer import viewer

        self.assertIn("/compare", viewer.module_pages())
        status, body = self.get("/compare")
        self.assertEqual(status, 200)
        self.assertIn("<kept-compare></kept-compare>", body)
        self.assertIn('src="/static/modules/compare/compare.js"', body)
        self.assertIn("&quot;href&quot;: &quot;/compare&quot;", self.get("/")[1])  # its menu link on every page
        status, source = self.get("/static/modules/compare/compare.js")
        self.assertEqual(status, 200)
        self.assertIn("kept-compare", source)
        for path in (
            "/static/modules/compare/../module.py",
            "/static/modules/compare/%2e%2e/compare.py",
            "/static/modules/nothing/compare.js",
            "/static/modules/compare/none.js",
        ):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get("/api/compare/result")[1].strip(), "{}")


if __name__ == "__main__":
    unittest.main()
