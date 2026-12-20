"""Header probing on hand-built files: MP4 (codec, size, duration), JPEG, PNG; and the caption text."""

import io
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import probe


def box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def mp4(codec: bytes = b"avc1", width: int = 720, height: int = 1280, seconds: float = 129.6) -> bytes:
    mvhd = box(
        b"mvhd", b"\x00\x00\x00\x00" + b"\x00" * 8 + struct.pack(">II", 1000, int(seconds * 1000)) + b"\x00" * 80
    )
    tkhd = box(b"tkhd", b"\x00" * 76 + struct.pack(">II", width << 16, height << 16))
    stsd = box(b"stsd", b"\x00\x00\x00\x00" + struct.pack(">I", 1) + struct.pack(">I", 86) + codec + b"\x00" * 78)
    trak = box(b"trak", tkhd + box(b"mdia", box(b"minf", box(b"stbl", stsd))))
    return box(b"ftyp", b"isom" + b"\x00" * 4) + box(b"mdat", b"\x00" * 100) + box(b"moov", mvhd + trak)


def run(data: bytes) -> probe.Info:
    return probe.probe_file(io.BytesIO(data), len(data))


class ProbeTest(unittest.TestCase):
    def test_mp4_with_moov_at_the_end(self):
        self.assertEqual(run(mp4()), probe.Info("MP4", "H.264", 720, 1280, 129.6))

    def test_hevc(self):
        self.assertEqual(run(mp4(b"hvc1", 1920, 1080, 5)).codec, "HEVC")

    def test_jpeg(self):
        data = (
            b"\xff\xd8"
            + b"\xff\xe0"
            + struct.pack(">H", 16)
            + b"JFIF\x00"
            + b"\x00" * 9
            + b"\xff\xc0"
            + struct.pack(">HBHHB", 17, 8, 1200, 675, 3)
            + b"\x00" * 9
        )
        self.assertEqual(run(data), probe.Info("JPEG", width=675, height=1200))

    def test_png(self):
        data = (
            b"\x89PNG\r\n\x1a\n"
            + struct.pack(">I", 13)
            + b"IHDR"
            + struct.pack(">II", 640, 480)
            + b"\x08\x06\x00\x00\x00"
        )
        self.assertEqual(run(data), probe.Info("PNG", width=640, height=480))

    def test_unknown_and_truncated_files_do_not_raise(self):
        self.assertEqual(run(b"hello"), probe.Info())
        self.assertEqual(run(mp4()[:20]).format, "MP4")

    def test_caption(self):
        self.assertEqual(
            probe.caption(probe.Info("MP4", "H.264", 720, 1280, 129.6), 11_830_000), "H.264 · 720×1280 · 2:10 · 11.8 MB"
        )
        self.assertEqual(probe.caption(probe.Info("JPEG", width=675, height=1200), 78_000), "JPEG · 675×1200 · 78 KB")
        self.assertEqual(probe.caption(None, 500), "1 KB")


if __name__ == "__main__":
    unittest.main()
