"""Technical facts about a stored media file, read from its header only (standard library): format, codec,
dimensions, duration. MP4/MOV (ISO boxes), JPEG, PNG, GIF, WebP; anything else gets its format at best.
"""

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from typing import BinaryIO

VIDEO_CODECS = {
    "avc1": "H.264",
    "avc3": "H.264",
    "hvc1": "HEVC",
    "hev1": "HEVC",
    "vp09": "VP9",
    "av01": "AV1",
    "mp4v": "MPEG-4",
    "s263": "H.263",
}
CONTAINERS = {"moov", "trak", "mdia", "minf", "stbl"}


@dataclass(frozen=True)
class Info:
    format: str = ""
    codec: str = ""
    width: int = 0
    height: int = 0
    seconds: float = 0.0


def _boxes(f: BinaryIO, start: int, end: int) -> Iterator[tuple[str, int, int]]:
    """(type, payload start, box end) for the ISO boxes in [start, end)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(16)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head[:8])
        offset = 8
        if size == 1:
            if len(head) < 16:
                return
            size, offset = struct.unpack(">Q", head[8:16])[0], 16
        elif size == 0:
            size = end - pos
        if size < offset:
            return
        yield kind.decode("latin1"), pos + offset, pos + size
        pos += size


def _mp4(f: BinaryIO, length: int) -> Info:
    found: dict = {"format": "MP4"}

    def walk(start: int, end: int, in_video_track: list[bool]) -> None:
        for kind, s, e in _boxes(f, start, end):
            if kind == "mvhd":
                f.seek(s)
                data = f.read(32)
                if data[:1] == b"\x00":
                    timescale, duration = struct.unpack(">II", data[12:20])
                else:
                    timescale, duration = struct.unpack(">I", data[20:24])[0], struct.unpack(">Q", data[24:32])[0]
                if timescale:
                    found["seconds"] = duration / timescale
            elif kind == "tkhd" and "width" not in found:
                f.seek(e - 8)
                w, h = struct.unpack(">II", f.read(8))
                if w and h:
                    found["width"], found["height"] = w >> 16, h >> 16
            elif kind == "stsd" and "codec" not in found:
                f.seek(s + 8)  # version/flags, entry count
                entry = f.read(8)
                if len(entry) == 8:
                    fourcc = entry[4:8].decode("latin1")
                    if fourcc in VIDEO_CODECS:
                        found["codec"] = VIDEO_CODECS[fourcc]
            elif kind in CONTAINERS:
                walk(s, e, in_video_track)

    for kind, s, e in _boxes(f, 0, length):
        if kind == "ftyp":
            f.seek(s)
            brand = f.read(4)
            if brand == b"qt  ":
                found["format"] = "MOV"
        if kind == "moov":
            walk(s, e, [False])
    return Info(**found)


def _jpeg(f: BinaryIO) -> Info:
    f.seek(2)
    while True:
        marker = f.read(2)
        if len(marker) < 2 or marker[0] != 0xFF:
            return Info("JPEG")
        if marker[1] in (0xD8, 0x01) or 0xD0 <= marker[1] <= 0xD7:
            continue
        size = struct.unpack(">H", f.read(2))[0]
        if marker[1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">xHH", f.read(5))
            return Info("JPEG", width=w, height=h)
        f.seek(size - 2, 1)


def probe_file(f: BinaryIO, length: int) -> Info:
    """Facts about the file open in `f` (binary, seekable), `length` bytes long."""
    try:
        f.seek(0)
        head = f.read(32)
        if head[4:8] == b"ftyp":
            return _mp4(f, length)
        if head[:3] == b"\xff\xd8\xff":
            return _jpeg(f)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return Info("PNG", width=w, height=h)
        if head[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", head[6:10])
            return Info("GIF", width=w, height=h)
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            chunk = head[12:16]
            if chunk == b"VP8X":
                w = 1 + int.from_bytes(head[24:27], "little")
                f.seek(27)
                h = 1 + int.from_bytes(f.read(3), "little")
                return Info("WebP", width=w, height=h)
            if chunk == b"VP8 ":
                f.seek(26)
                w, h = struct.unpack("<HH", f.read(4))
                return Info("WebP", width=w & 0x3FFF, height=h & 0x3FFF)
            if chunk == b"VP8L":
                f.seek(21)
                bits = int.from_bytes(f.read(4), "little")
                return Info("WebP", width=(bits & 0x3FFF) + 1, height=((bits >> 14) & 0x3FFF) + 1)
            return Info("WebP")
        if head[:4] == b"\x1aE\xdf\xa3":
            return Info("WebM")
        if head[:4] == b"OggS":
            return Info("Ogg")
    except (struct.error, OSError, ValueError):
        pass
    return Info()


def caption(info: Info | None, size: int) -> str:
    """'H.264 · 720×1280 · 2:10 · 11.8 MB' (only the parts that are known)."""
    parts = []
    if info and (info.codec or info.format):
        parts.append(info.codec or info.format)
    if info and info.width and info.height:
        parts.append(f"{info.width}×{info.height}")
    if info and info.seconds >= 1:
        minutes, seconds = divmod(round(info.seconds), 60)
        parts.append(f"{minutes}:{seconds:02d}")
    if size:
        parts.append(f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{max(size / 1e3, 1):.0f} KB")
    return " · ".join(parts)
