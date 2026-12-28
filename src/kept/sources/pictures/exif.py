"""What a picture or a video says about itself (D231): a JPEG's EXIF (when it was taken, the camera, its size, where)
and a video's creation time, read from the file's own bytes with the standard library. The file itself is stored as
it is, so its whole EXIF stays in kept; these are the parts the import uses and shows.
"""

import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HEAD = 256 * 1024  # a JPEG's EXIF block is near its start (64 KB at most, after a few other blocks)

# the tags read, by IFD: IFD0, the Exif IFD (0x8769), the GPS IFD (0x8825)
IFD0 = {0x010F: "make", 0x0110: "model", 0x0112: "orientation", 0x0132: "changed"}
EXIF = {
    0x9003: "taken",
    0x9004: "digitized",
    0x9011: "offset",
    0x9291: "subseconds",
    0xA002: "width",
    0xA003: "height",
}
GPS = {0x0001: "lat_ref", 0x0002: "lat", 0x0003: "lon_ref", 0x0004: "lon"}
SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}  # TIFF types: BYTE ASCII SHORT LONG RATIONAL UNDEFINED...


def jpeg_exif(head: bytes) -> bytes | None:
    """The EXIF block (a TIFF) of a JPEG from its first bytes, or None."""
    if not head.startswith(b"\xff\xd8"):
        return None
    at = 2
    while at + 4 <= len(head) and head[at] == 0xFF:
        marker, length = head[at + 1], struct.unpack(">H", head[at + 2 : at + 4])[0]
        if marker == 0xE1 and head[at + 4 : at + 10] == b"Exif\0\0":
            return head[at + 10 : at + 2 + length]
        if marker in (0xDA, 0xD9):  # the picture's data: no EXIF after it
            return None
        at += 2 + length
    return None


class _Tiff:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.order = "<" if data[:2] == b"II" else ">"

    def unpack(self, fmt: str, at: int) -> tuple:
        return struct.unpack_from(self.order + fmt, self.data, at)

    def value(self, kind: int, count: int, field: int) -> Any:
        """An entry's value: text, a number, or a list of numbers (rationals as floats)."""
        size = SIZES.get(kind, 0) * count
        if not size:
            return None
        at = field if size <= 4 else self.unpack("I", field)[0]
        if at + size > len(self.data):
            return None
        raw = self.data[at : at + size]
        if kind == 2:
            return raw.split(b"\0", 1)[0].decode("ascii", "replace").strip()
        if kind in (1, 7):
            return raw
        fmt = {3: "H", 4: "I", 9: "i", 5: "II", 10: "ii"}[kind]
        numbers = list(struct.unpack(self.order + fmt * count, raw))
        if kind in (5, 10):
            numbers = [a / b if b else 0.0 for a, b in zip(numbers[::2], numbers[1::2], strict=True)]
        return numbers[0] if count == 1 else numbers

    def ifd(self, offset: int, wanted: dict[int, str]) -> tuple[dict[str, Any], dict[int, int]]:
        """(the wanted entries by name, every pointer entry: tag -> its value) of the IFD at `offset`."""
        found: dict[str, Any] = {}
        pointers: dict[int, int] = {}
        if offset + 2 > len(self.data):
            return found, pointers
        for i in range(self.unpack("H", offset)[0]):
            entry = offset + 2 + 12 * i
            if entry + 12 > len(self.data):
                break
            tag, kind, count = self.unpack("HHI", entry)
            if tag in (0x8769, 0x8825):
                pointers[tag] = self.unpack("I", entry + 8)[0]
            elif tag in wanted:
                value = self.value(kind, count, entry + 8)
                if value not in (None, "", b""):
                    found[wanted[tag]] = value
        return found, pointers


def read_tiff(data: bytes) -> dict[str, Any]:
    """The wanted tags of an EXIF block: make, model, orientation, taken, offset, width, height, gps (lat, lon)."""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        return {}
    tiff = _Tiff(data)
    try:
        found, pointers = tiff.ifd(tiff.unpack("I", 4)[0], IFD0)
        if 0x8769 in pointers:
            found.update(tiff.ifd(pointers[0x8769], EXIF)[0])
        if 0x8825 in pointers:
            gps = tiff.ifd(pointers[0x8825], GPS)[0]
            lat, lon = _degrees(gps.get("lat"), gps.get("lat_ref")), _degrees(gps.get("lon"), gps.get("lon_ref"))
            if lat is not None and lon is not None:
                found["gps"] = [round(lat, 6), round(lon, 6)]
    except (struct.error, KeyError, ValueError):
        return {}
    return {k: v for k, v in found.items() if not isinstance(v, bytes | list) or k == "gps"}


def _degrees(value: Any, ref: Any) -> float | None:
    if not isinstance(value, list) or len(value) != 3:
        return None
    degrees = value[0] + value[1] / 60 + value[2] / 3600
    return -degrees if str(ref or "").upper() in ("S", "W") else degrees


def of_file(path: Path) -> dict[str, Any]:
    """What a file says about itself: a JPEG's EXIF tags, a PNG's or a JPEG's size, a video's creation time
    (`created`, Unix time, UTC). {} when it says nothing kept reads."""
    try:
        with path.open("rb") as f:
            head = f.read(HEAD)
    except OSError:
        return {}
    try:
        return _said(path, head)
    except (struct.error, ValueError, IndexError, OverflowError):  # damaged or odd bytes: the file says nothing
        return {}


def _said(path: Path, head: bytes) -> dict[str, Any]:
    found: dict[str, Any] = {}
    if head.startswith(b"\xff\xd8"):
        from kept.store import picture

        block = jpeg_exif(head)
        found = read_tiff(block) if block else {}
        size = picture.jpeg_size(head)
        if size and not (found.get("width") and found.get("height")):
            found["width"], found["height"] = size
    elif head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
        found["width"], found["height"] = struct.unpack(">II", head[16:24])
    elif head[4:8] == b"ftyp":
        created = video_created(path)
        if created:
            found["created"] = created
    return found


MP4_EPOCH = int(datetime(1904, 1, 1, tzinfo=UTC).timestamp())  # MP4 and QuickTime count seconds from 1904
PLAUSIBLE = int(datetime(1990, 1, 1, tzinfo=UTC).timestamp())  # the earliest date taken believed (as folder.py's)


def video_created(path: Path) -> int | None:
    """An MP4's or a MOV's creation time (Unix time, UTC) from its movie header (moov/mvhd); None when it has none
    (0 there means unknown)."""
    try:
        with path.open("rb") as f:
            moov = _box(f, b"moov", path.stat().st_size)
            if moov is None:
                return None
            mvhd = _box(f, b"mvhd", moov)
            if mvhd is None:
                return None
            head = f.read(12)
    except (OSError, struct.error, ValueError, OverflowError):  # unreadable, or cut: its boxes do not add up
        return None
    if len(head) < 12:
        return None
    seconds = struct.unpack(">Q", head[4:12])[0] if head[0] == 1 else struct.unpack(">I", head[4:8])[0]
    created = seconds + MP4_EPOCH if seconds else 0
    # a time no video can have (a camera's clock never set, a damaged header) says nothing
    return created if PLAUSIBLE <= created <= datetime.now(UTC).timestamp() + 366 * 86400 else None


def _box(f: Any, wanted: bytes, end: int) -> int | None:
    """Find the box `wanted` among the boxes from the file's position to `end`; leave the file at its content and
    return where the box ends, or None."""
    while f.tell() + 8 <= end:
        start = f.tell()
        header = f.read(8)
        if len(header) < 8:
            return None
        size, kind = struct.unpack(">I", header[:4])[0], header[4:8]
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
        elif size == 0:
            size = end - start
        if size < 8:
            return None
        if kind == wanted:
            return start + size
        f.seek(start + size)
    return None
