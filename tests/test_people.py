"""People (D144): faces found, grouped, and the user's word on them. Made-up pictures, fingerprints and chats only."""

import hashlib
import io
import json
import math
import struct
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from array import array
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.extensions.people import faces, people
from kept.store import archive

SHA_A, SHA_B, SHA_C = "a" * 64, "b" * 64, "c" * 64


def vector(*leading: float) -> bytes:
    """A made-up fingerprint: these first numbers, the rest zero, scaled to length one."""
    values = list(leading) + [0.0] * (128 - len(leading))
    length = math.sqrt(sum(v * v for v in values))
    return array("f", (v / length for v in values)).tobytes()


def face(x: float, fingerprint: bytes) -> faces.Face:
    return faces.Face((x, 0.2, 0.1, 0.1), (x,) * 10, 0.95, fingerprint)


class GeometryTest(unittest.TestCase):
    def test_the_similarity_carries_a_turned_scaled_face_onto_the_reference(self):
        angle, scale, shift = 0.3, 2.5, (40.0, 70.0)
        cos, sin = math.cos(angle), math.sin(angle)
        source = [
            (scale * (cos * x - sin * y) + shift[0], scale * (sin * x + cos * y) + shift[1]) for x, y in faces.REFERENCE
        ]
        p, q, tx, ty = faces.similarity(source)
        for (sx, sy), (rx, ry) in zip(source, faces.REFERENCE, strict=True):
            self.assertAlmostEqual(p * sx - q * sy + tx, rx, places=6)
            self.assertAlmostEqual(q * sx + p * sy + ty, ry, places=6)
        a, b, c, d, e, f = faces.inverse(p, q, tx, ty)  # and back
        rx, ry = faces.REFERENCE[2]
        self.assertAlmostEqual(a * rx + b * ry + c, source[2][0], places=6)
        self.assertAlmostEqual(d * rx + e * ry + f, source[2][1], places=6)

    def test_points_that_coincide_are_refused(self):
        with self.assertRaises(ValueError):
            faces.similarity([(5.0, 5.0)] * 5)


class DecodeTest(unittest.TestCase):
    def outputs(self, hits: dict[tuple[int, int], tuple[float, float]], width=64, height=64):
        """The detector's twelve outputs for a padded width x height input: zero everywhere but `hits`, (stride, cell)
        -> (class score, object score)."""
        found = {}
        for stride in faces.STRIDES:
            cells = (width // stride) * (height // stride)
            cls, obj = array("f", [0.0] * cells), array("f", [0.0] * cells)
            for (s, cell), (c, o) in hits.items():
                if s == stride:
                    cls[cell], obj[cell] = c, o
            found |= {
                f"cls_{stride}": ((1, cells, 1), cls),
                f"obj_{stride}": ((1, cells, 1), obj),
                f"bbox_{stride}": ((1, cells, 4), array("f", [0.0] * cells * 4)),
                f"kps_{stride}": ((1, cells, 10), array("f", [0.0] * cells * 10)),
            }
        return found

    def test_a_sure_cell_is_a_face_where_its_cell_is(self):
        found = faces.decode(self.outputs({(8, 9): (1.0, 0.95)}), 64, 64)  # row 1, column 1 at stride 8
        self.assertEqual(len(found), 1)
        score, x, y, w, h, points = found[0]
        self.assertAlmostEqual(score, math.sqrt(0.95), places=5)
        self.assertEqual((x, y, w, h), (4.0, 4.0, 8.0, 8.0))  # exp(0) * stride, centred on (8, 8)
        self.assertEqual(points[:2], [8.0, 8.0])

    def test_unsure_cells_are_not_faces_and_overlaps_are_one(self):
        self.assertEqual(faces.decode(self.outputs({(8, 9): (0.9, 0.5)}), 64, 64), [])  # sqrt(0.45) < 0.9
        boxes = [(0.99, 0, 0, 10, 10, []), (0.95, 1, 1, 10, 10, []), (0.93, 30, 30, 10, 10, [])]
        self.assertEqual([b[0] for b in faces.suppress(boxes)], [0.99, 0.93])


class GroupsTest(unittest.TestCase):
    def test_alike_faces_join_a_group_and_others_start_one(self):
        groups = people.Groups(0.45)
        first = groups.place(array("f", vector(1, 0.1)))
        self.assertEqual(groups.place(array("f", vector(1, 0.2))), first)
        other = groups.place(array("f", vector(0.1, 1)))
        self.assertNotEqual(other, first)
        self.assertEqual(len(groups.sums), 2)


class PeopleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def setUp(self):
        self.db = archive.connect()
        people.ensure(self.db)
        for table in ("faces", "faces_read", "faces_meta", "overlay_people", "overlay_face_people"):
            self.db.execute(f"DELETE FROM {table}")
        self.groups = people.Groups(0.45)
        # two pictures of one person (a), one of another (b), and one with both
        self.keep(SHA_A, [face(0.1, vector(1, 0.1))])
        self.keep(SHA_B, [face(0.5, vector(1, 0.15)), face(0.1, vector(0.1, 1))])  # kept left to right
        self.keep(SHA_C, [face(0.3, vector(0.12, 1))])

    def tearDown(self):
        self.db.close()

    def keep(self, sha, found):
        people.keep_faces(self.db, self.groups, sha, "1", 800, 600, found)

    def by_pictures(self):
        return sorted(sorted(sha[0] for _, sha, *_ in p.faces) for p in people.everyone(self.db).values())

    def test_the_page_reads_nobody_before_faces_were_ever_looked_for(self):  # a read-only reader cannot make tables
        from kept.extensions.people import module

        for table in ("faces", "faces_read", "faces_meta"):
            self.db.execute(f"DROP TABLE people.{table}")
        self.db.commit()
        reader = archive.connect_readonly()
        try:
            found = people.overview(reader, module._settings())
            self.assertEqual((found["people"], found["pictures_read"]), ([], 0))
        finally:
            reader.close()
            people.ensure(self.db)  # for the other tests

    def test_faces_are_kept_left_to_right_and_grouped(self):
        self.assertEqual(
            [r[0] for r in self.db.execute("SELECT n FROM faces WHERE sha256 = ? ORDER BY x", (SHA_B,))], [0, 1]
        )
        self.assertEqual(self.by_pictures(), [["a", "b"], ["b", "c"]])
        self.assertTrue(all(k.startswith("g") for k in people.everyone(self.db)))  # no one named yet

    def test_a_name_outlives_the_groups(self):
        group = next(k for k, p in people.everyone(self.db).items() if any(f[1] == SHA_A for f in p.faces))
        key = people.name(self.db, group, "Someone")
        self.assertTrue(key.startswith("p"))
        self.assertEqual(people.everyone(self.db)[key].name, "Someone")
        people.regroup(self.db, 0.99999)  # every face alone now: the placed faces keep their person
        person = people.everyone(self.db)[key]
        self.assertEqual(sorted(f[1][0] for f in person.faces), ["a", "b"])

    def test_merge_then_take_a_face_out(self):
        keys = list(people.everyone(self.db))
        into = people.merge(self.db, keys, keys[0])
        self.assertEqual(self.by_pictures(), [["a", "b", "b", "c"]])
        people.move(self.db, SHA_C, 0, None)  # not this person
        self.assertEqual(self.by_pictures(), [["a", "b", "b"], ["c"]])
        alone = next(k for k, p in people.everyone(self.db).items() if p.faces[0][1] == SHA_C)
        self.assertTrue(alone.startswith("f"))
        people.move(self.db, SHA_C, 0, into)  # back with them
        self.assertEqual(self.by_pictures(), [["a", "b", "b", "c"]])

    def test_the_named_come_before_the_unnamed(self):  # the user: "named should be sorted over unnamed"
        from kept.extensions.people import module

        last = people.overview(self.db, module._settings())["people"][-1]["key"]
        people.name(self.db, last, "Someone")
        listed = people.overview(self.db, module._settings())["people"]
        self.assertEqual([p["name"] for p in listed], ["Someone", ""])

    def test_a_merge_keeps_a_name_and_hide_is_remembered(self):
        keys = list(people.everyone(self.db))
        named = people.name(self.db, keys[1], "Someone")
        into = people.merge(self.db, [keys[0], named], keys[0])
        self.assertEqual(people.everyone(self.db)[into].name, "Someone")  # the only name among them
        people.hide(self.db, into, True)
        self.assertTrue(people.everyone(self.db)[into].hidden)

    def test_a_threshold_change_groups_again(self):
        self.db.execute("INSERT OR REPLACE INTO faces_meta VALUES ('same_person', '0.45')")
        step = people.FacesStep(type("E", (), {"version": "1"})(), 0.99999)
        step.pending(self.db)
        self.assertEqual(self.by_pictures(), [["a"], ["b"], ["b"], ["c"]])

    def test_the_crop_is_a_square_inside_the_picture(self):
        found = people.crop({SHA_A: (800, 600)}, SHA_A, 0.9, 0.0, 0.1, 0.1)
        self.assertAlmostEqual(found["w"] * 800, found["h"] * 600, places=0)  # square in pixels
        self.assertLessEqual(found["x"] + found["w"], 1.0001)
        self.assertGreaterEqual(found["y"], 0)


class ZipMemberTest(unittest.TestCase):
    def test_a_file_inside_a_checked_zip_is_taken_out_and_checked(self):
        from kept.steps import models

        inside = b"made-up runtime" * 100
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("pack/lib/thing.dll", inside)
        with tempfile.TemporaryDirectory() as tmp:
            saved = config.DATA_DIR
            config.DATA_DIR = Path(tmp)
            try:
                f = models.File(
                    "runtime/thing.dll",
                    "https://example.com/pack.zip",
                    len(inside),
                    hashlib.sha256(inside).hexdigest(),
                    member="pack/lib/thing.dll",
                )
                zipped = models._part(f)
                zipped.parent.mkdir(parents=True)
                zipped.write_bytes(buffer.getvalue())
                models._take_out(f, zipped)
                self.assertEqual(f.path().read_bytes(), inside)
                self.assertFalse(zipped.exists())
                wrong = models.File(
                    "runtime/other.dll",
                    "https://example.com/pack.zip",
                    len(inside),
                    "0" * 64,
                    member="pack/lib/thing.dll",
                )
                models._part(wrong).write_bytes(buffer.getvalue())
                with self.assertRaises(models.ModelError):
                    models._take_out(wrong, models._part(wrong))
                self.assertFalse(wrong.path().exists())
            finally:
                config.DATA_DIR = saved


def bmp(width: int, height: int, pixel) -> bytes:
    """A 24-bit BMP whose pixel (x, y) is pixel(x, y) = (b, g, r)."""
    stride = (width * 3 + 3) & ~3
    rows = b""
    for y in range(height - 1, -1, -1):
        row = b"".join(bytes(pixel(x, y)) for x in range(width))
        rows += row + bytes(stride - len(row))
    header = b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54)
    return header + struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(rows), 2835, 2835, 0, 0) + rows


@unittest.skipUnless(faces.Decoder.DLL_PATH.exists(), "win_ocr.dll is not built")
class NativeTest(unittest.TestCase):
    def setUp(self):
        try:
            self.decoder = faces.Decoder()
        except faces.Unavailable as e:
            self.skipTest(str(e))

    def test_pixels_planes_and_the_aligned_square(self):
        width, height, bgr = self.decoder.pixels(bmp(5, 3, lambda x, y: (x * 10, y * 20, 200)), 1280)
        self.assertEqual((width, height), (5, 3))
        self.assertEqual(bgr[(2 * 5 + 4) * 3 : (2 * 5 + 4) * 3 + 3], bytes((40, 40, 200)))  # x 4, y 2
        planes = self.decoder.planes(bgr, 5, 3, 8, 4)
        self.assertEqual(len(planes), 3 * 32)
        self.assertEqual((planes[2 * 8 + 4], planes[32 + 2 * 8 + 4], planes[64 + 2 * 8 + 4]), (40.0, 40.0, 200.0))
        self.assertEqual(planes[7], 0.0)  # the padding
        # the identity carries the square onto the picture: its pixel (1, 1) is the picture's, R first
        identity = [(x, y) for x, y in faces.REFERENCE]
        square = self.decoder.aligned(bgr, 5, 3, [v for point in identity for v in point])
        plane = faces.SIDE * faces.SIDE
        at = 1 * faces.SIDE + 1
        self.assertEqual((square[at], square[plane + at], square[2 * plane + at]), (200.0, 20.0, 10.0))
        self.assertEqual(square[50 * faces.SIDE + 50], 0.0)  # outside the picture: black

    def test_a_file_that_is_no_picture_is_refused(self):
        with self.assertRaises(ValueError):
            self.decoder.pixels(b"not a picture at all", 1280)


class RoutesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kept.viewer import viewer

        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)
        db = archive.connect()
        people.ensure(db)
        groups = people.Groups(0.45)
        people.keep_faces(db, groups, SHA_A, "1", 800, 600, [face(0.1, vector(1, 0.1))])
        people.keep_faces(db, groups, SHA_B, "1", 800, 600, [face(0.1, vector(1, 0.12))])
        db.execute("PRAGMA foreign_keys = OFF")  # the picture in a message: its page names the day it was sent
        db.execute("INSERT INTO chats VALUES (7, 'saved', 'Saved Messages', '[]', '{}', 'now')")
        db.execute(
            "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, first_seen_at) "
            "VALUES (7, 1, 1767225600, 'user:1111', 1, 'now')"
        )
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (7, 1, 'u1', 'photo', 1, 'image/jpeg', 0, 'stored', ?, 'now')",
            (SHA_A,),
        )
        db.commit()
        db.close()
        cls.token = viewer.WRITE_TOKEN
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
        with urllib.request.urlopen(self.base + path) as response:
            return json.loads(response.read())

    def post(self, path, body):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "X-Token": self.token},
        )
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read())

    def test_the_page_lists_a_person_and_a_name_sticks(self):
        found = self.get("/api/people")
        self.assertEqual([(p["pictures"], p["name"]) for p in found["people"]], [(2, "")])
        self.assertFalse(found["enabled"])  # off until the user turns it on
        key = self.post("/api/people/name", {"key": found["people"][0]["key"], "name": "Someone"})["key"]
        one = self.get(f"/api/people/person?key={key}")
        self.assertEqual((one["name"], one["pictures"], len(one["faces"])), ("Someone", 2, 2))
        sent = datetime.fromtimestamp(1767225600).strftime("%Y-%m-%d")  # a message's Unix time: it failed (TypeError)
        self.assertEqual(sorted(f["date"] for f in one["faces"]), ["", sent])  # the other picture is in no message
        with urllib.request.urlopen(self.base + "/people") as response:
            self.assertIn("<kept-people>", response.read().decode())

    def test_then_one_persons_faces_and_a_face_moved_out_by_command(self):  # after the page's test: it moves a face
        import contextlib
        import io

        from kept.cli import tree

        def kept(*words):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return tree.dispatch(list(words)), out.getvalue()

        key = self.get("/api/people")["people"][0]["key"]
        code, out = kept("people", "faces", key, "--limit", "5")
        self.assertEqual(code, 0)
        self.assertIn(f"{SHA_A}  0", out)  # the picture and its face's number
        self.assertEqual(kept("people", "move", SHA_A, "0", "--out")[0], 0)  # Not them
        self.assertEqual([x["pictures"] for x in self.get("/api/people")["people"]], [1])  # named: still listed
        self.assertEqual(kept("people", "move", SHA_A, "0")[0], 1)  # --to KEY or --out
        self.assertEqual(kept("people", "faces")[0], 1)


if __name__ == "__main__":
    unittest.main()
