"""A folder compared with the archive (D116): the EXIF thumbnail read without decoding, each file's state (kept,
looks, repeat, only), what may go to the Recycle Bin, and the extension's own job, page and browser file. Made-up
files and messages."""

import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, registry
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
        self.folder = Path(self.tmp.name) / "photos"
        (self.folder / "trip").mkdir(parents=True)

    def tearDown(self):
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

    def test_the_page_follows_its_run(self):  # "i don't see if it failed stuck or don't even started"
        import json
        import os

        from kept.extensions.compare import module

        folder = str(self.folder)
        self.assertEqual(module.run_state(self.db, {"folder": folder}), {})  # never compared by a run
        self.db.execute(
            "INSERT INTO job_queue (job, params, how, queued_at) VALUES ('folder-compare', ?, 'web page', 'now')",
            (json.dumps({"path": folder}),),
        )
        self.assertEqual(module.run_state(self.db, {"folder": folder})["state"], "queued")
        self.db.execute("DELETE FROM job_queue")
        argv = json.dumps(["kept", "compare", "folder", folder])
        self.db.execute(
            "INSERT INTO job_runs (id, job, argv, how, pid, started_at, log) VALUES (71, 'folder-compare', ?, "
            "'web page', ?, '2026-01-01T00:00:00+00:00', 'logs/jobs/71.log')",
            (argv, os.getpid()),  # this test's own process: alive
        )
        found = module.run_state(self.db, {"folder": folder})
        self.assertEqual((found["state"], found["run"], found["log"]), ("running", 71, "/jobs/71/log"))
        self.db.execute("UPDATE job_runs SET finished_at = 'later', exit_code = 1 WHERE id = 71")
        found = module.run_state(self.db, {"folder": folder})
        self.assertEqual((found["state"], found["exit"]), ("failed", 1))  # said, with its log a click away

    def test_each_file_is_kept_looks_repeat_or_only(self):
        files = {"trip/a.jpg": b"aaa", "trip/b.jpg": b"bbb", "c.txt": b"ccc", "copy/c.txt": b"ccc", "d.txt": b"ddd"}
        for rel, data in files.items():
            (self.folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / rel).write_bytes(data)
        scanned = compare.scan(self.db, self.folder)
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
            {"trip/a.jpg": "kept", "trip/b.jpg": "looks", "c.txt": "repeat", "copy/c.txt": "repeat", "d.txt": "only"},
        )
        self.assertEqual(found["counts"], {"kept": 1, "looks": 1, "repeat": 2, "only": 1})
        self.assertEqual(next(f for f in found["files"] if f["state"] == "looks")["looks"][0]["distance"], 2)
        d = self.folder / "d.txt"  # its date, for the page's "Newest first" (and its size, for "Biggest first")
        self.assertEqual(next(f for f in found["files"] if f["path"] == "d.txt")["modified"], int(d.stat().st_mtime))
        again = compare.scan(self.db, self.folder)  # unchanged: read from the table
        self.assertEqual({f["rel"]: f["sha256"] for f in again}, sha)

    def test_never_a_file_found_nowhere_else_and_one_copy_of_a_repeat_stays(self):
        found = {
            "files": [
                {"path": "a", "state": "kept", "same_as": []},
                {"path": "b", "state": "only", "same_as": []},
                {"path": "c1", "state": "repeat", "same_as": ["c2"]},
                {"path": "c2", "state": "repeat", "same_as": ["c1"]},
            ]
        }
        ok, refused = compare.removable(found, ["a", "b", "c1", "c2", "gone"])
        self.assertEqual(ok, ["a", "c2"])  # c1 refused, so c2 may go
        self.assertEqual(set(refused), {"b", "c1", "gone"})
        self.assertEqual(compare.removable(found, ["c2"])[0], ["c2"])

    def test_the_result_and_the_recycle_bin_from_the_command_line(self):  # what the page does, the CLI does
        import contextlib
        import io
        import json
        from unittest import mock

        from kept.cli import tree
        from kept.extensions.compare import module

        found = {
            "folder": str(self.folder),
            "compared_at": "2026-12-20 12:00",
            "counts": {"kept": 1, "only": 1},
            "files": [
                {"path": "trip/a.jpg", "state": "kept", "same_as": []},
                {"path": "d.txt", "state": "only", "same_as": []},
            ],
        }
        compare.result_path(self.folder).parent.mkdir(parents=True, exist_ok=True)
        compare.result_path(self.folder).write_text(json.dumps(found), encoding="utf-8")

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
        self.assertEqual(bin_.call_args.args[2], ["trip/a.jpg"])  # what the page would tick: checked there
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
        self.assertIn("/compare", registry.pages())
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
