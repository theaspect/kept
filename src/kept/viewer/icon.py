"""kept's icon, drawn here (no image file), with what it says at a glance (D172; the user: "в заголовке хорошо быть
иконку сделать динамическую", "чтобы видно было залочено или нет", "запущено что-то или нет", "в трее тоже",
"залочено запущено и уровень"): the same pixels in the tray (tray.py) and in the browser's tab (/favicon.png).

- A disc with a white page on it (an archive). Its colour is the background work's level, filled like a gauge:
  Full power all teal, Low power its lower half teal and the upper grey, Off all grey.
- A green dot at the upper right while a job runs.
- A padlock over the lower right while the secret store is locked (D142).
"""

import struct
import zlib
from dataclasses import dataclass

TEAL, GREY = (0x8A, 0x7A, 0x1F), (0x9E, 0x9E, 0x9E)  # B, G, R
WHITE, DARK, AMBER = (0xFF, 0xFF, 0xFF), (0x1F, 0x1F, 0x1F), (0x0B, 0x9E, 0xF5)
GREEN = (0x5E, 0xC5, 0x22)
LEVELS = ("off", "low", "full")


@dataclass(frozen=True)
class State:
    """What the icon shows: the level ("off", "low", "full"; "" unknown: as Full), a job running, the store locked."""

    level: str = "full"
    running: bool = False
    locked: bool = False

    def words(self) -> str:
        """The same in words, for the tray's tooltip and the page's icon title."""
        level = {"off": "background work off", "low": "Low power"}.get(self.level, "Full power")
        return " · ".join(
            [
                "kept",
                level,
                "a job running" if self.running else "nothing running",
                *(["the secret store locked"] if self.locked else []),
            ]
        )


def _padlock(x: float, y: float) -> tuple | None:
    """The padlock's colour at (x, y), both 0..1 over the icon (its lower right), or None outside it: an amber body
    with a dark edge and keyhole, a dark shackle over it."""
    if 0.46 <= x <= 0.98 and 0.56 <= y <= 0.99:
        edge = x < 0.52 or x > 0.92 or y < 0.62 or y > 0.93
        keyhole = 0.68 <= x <= 0.76 and 0.68 <= y <= 0.85
        return DARK if edge or keyhole else AMBER
    distance = ((x - 0.72) ** 2 + (y - 0.56) ** 2) ** 0.5
    if y < 0.56 and 0.12 <= distance <= 0.21:
        return DARK
    return None


def _dot(x: float, y: float) -> tuple | None:
    """The running dot at the upper right: green with a white ring, or None outside it."""
    distance = ((x - 0.80) ** 2 + (y - 0.20) ** 2) ** 0.5
    if distance <= 0.15:
        return GREEN
    if distance <= 0.21:
        return WHITE
    return None


def _disc(size: int, x: int, y: int, level: str) -> tuple | None:
    """The disc and its page at pixel (x, y), or None outside the disc."""
    middle, radius = (size - 1) / 2, size / 2 - 0.5
    if (x - middle) ** 2 + (y - middle) ** 2 > radius**2:
        return None
    filled = level != "off" and (level != "low" or y >= size / 2)
    colour = TEAL if filled else GREY
    page = size * 0.30 <= x <= size * 0.70 and size * 0.22 <= y <= size * 0.78
    line = page and size * 0.36 <= x <= size * 0.64 and int(y - size * 0.32) % 5 == 0 and y < size * 0.72
    return colour if line or not page else WHITE


def pixels(size: int = 32, state: State = State()) -> bytes:
    """The icon, BGRA top to bottom, the corners clear."""
    out = bytearray()
    for y in range(size):
        for x in range(size):
            at = ((x + 0.5) / size, (y + 0.5) / size)
            colour = (
                (_padlock(*at) if state.locked else None)
                or (_dot(*at) if state.running else None)
                or _disc(size, x, y, state.level)
            )
            out += bytes((*colour, 0xFF)) if colour else bytes(4)
    return bytes(out)


def png(size: int = 32, state: State = State()) -> bytes:
    """The icon as a PNG (for the browser): the same pixels, RGBA rows."""
    bgra = pixels(size, state)
    rows = b"".join(
        b"\x00"
        + b"".join(
            bytes((bgra[i + 2], bgra[i + 1], bgra[i], bgra[i + 3]))
            for i in range(row * size * 4, (row + 1) * size * 4, 4)
        )
        for row in range(size)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def ico(size: int = 32, state: State = State()) -> bytes:
    """The icon as an .ico holding the PNG (what a browser asks /favicon.ico for)."""
    image = png(size, state)
    return struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image), 22) + image


def parse(query: dict[str, str]) -> State:
    """A State from /favicon.png's query (?level=low&running=1&locked=1)."""
    level = query.get("level", "full")
    return State(level if level in LEVELS else "full", query.get("running") == "1", query.get("locked") == "1")
