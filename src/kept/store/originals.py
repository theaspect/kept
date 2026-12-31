"""A picture's original (Q212, Q235, D224): a bigger copy of a picture kept holds, taken in from a folder on this PC
once the user approves it. Telegram recompresses what it is sent; the original beside it keeps the photo as taken.

- Attached to the picture (kept's copy, by its SHA-256), so every message showing that picture gets it.
- Its bytes go into kept's store as they are (media.store copies; the folder's file stays where it was). A camera's
  location stays in it (kept is local) and is marked.
- Taken only when it has more pixels than kept's copy, and only on the user's word (the Compare page).
- Removed on the user's word too: its record goes, and its stored file to the Recycle Bin.
"""

import sqlite3
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# The table, in archive.sqlite (MAIN_SCHEMA); schema 45 brought it to older archives (transitional/archive_0045)
TABLE = """
CREATE TABLE picture_originals (            -- a kept picture's bigger original, taken on the user's word (D224)
        sha256      TEXT PRIMARY KEY,       -- kept's copy (Telegram's): every message holding it shows the original
        original    TEXT NOT NULL,          -- the original's SHA-256 in media
        width       INTEGER NOT NULL,
        height      INTEGER NOT NULL,
        location    INTEGER NOT NULL DEFAULT 0,  -- 1: its EXIF holds a GPS position
        taken_at    TEXT NOT NULL,          -- UTC, when the user approved it
        how         TEXT NOT NULL           -- "compare page", "command line"
    );"""


class Refused(ValueError):
    """Not taken: why, in words."""


def pixels(head: bytes) -> tuple[int, int] | None:
    """(width, height) of a JPEG from its first bytes, without decoding it."""
    from kept.store import picture

    return picture.jpeg_size(head)


def has_location(head: bytes) -> bool:
    """Whether a JPEG's EXIF names a GPS position (GPSInfo with a latitude), from its first bytes."""
    at = 2
    while at + 4 <= len(head) and head[at] == 0xFF:
        marker, length = head[at + 1], struct.unpack(">H", head[at + 2 : at + 4])[0]
        if marker == 0xE1 and head[at + 4 : at + 10] == b"Exif\0\0":
            return _gps_in(head[at + 10 : at + 2 + length])
        if marker in (0xDA, 0xD9):  # the picture's data: no EXIF after it
            return False
        at += 2 + length
    return False


def _gps_in(tiff: bytes) -> bool:
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return False
    order = "<" if tiff[:2] == b"II" else ">"

    def entries(offset: int) -> dict[int, int]:
        if offset + 2 > len(tiff):
            return {}
        count = struct.unpack(order + "H", tiff[offset : offset + 2])[0]
        found = {}
        for i in range(count):
            start = offset + 2 + 12 * i
            if start + 12 > len(tiff):
                break
            tag, _, _, value = struct.unpack(order + "HHII", tiff[start : start + 12])
            found[tag] = value
        return found

    gps = entries(struct.unpack(order + "I", tiff[4:8])[0]).get(0x8825)  # IFD0's GPSInfo
    return bool(gps) and 0x0002 in entries(gps)  # its GPSLatitude


def kept_pixels(db: sqlite3.Connection, sha256: str) -> tuple[int, int] | None:
    """Kept's copy's (width, height): as probed, else from its own bytes."""
    try:
        row = db.execute("SELECT width, height FROM derived.media_info WHERE sha256 = ?", (sha256,)).fetchone()
    except sqlite3.Error:
        row = None
    if row and row[0] and row[1]:
        return int(row[0]), int(row[1])
    from kept.store import media

    data = media.bytes_of(db, sha256)
    return pixels(data[:65536]) if data else None


def bigger(db: sqlite3.Connection, path: Path, picture: str) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """(the file's pixels, kept's copy's) when the file at `path` has more pixels than kept's picture, else None."""
    try:
        with path.open("rb") as f:
            head = f.read(65536)
    except OSError:
        return None
    mine, theirs = pixels(head), kept_pixels(db, picture)
    if not mine or not theirs or mine[0] * mine[1] <= theirs[0] * theirs[1]:
        return None
    return mine, theirs


def take(db: sqlite3.Connection, path: Path, picture: str, how: str) -> dict[str, Any]:
    """Take the file at `path` in as the original of kept's picture `picture` (its SHA-256): stored as it is, the file
    left where it was. Refused when kept has no such picture or the file is not bigger. The caller commits."""
    from kept.core import settings
    from kept.store import media

    if not db.execute("SELECT 1 FROM media WHERE sha256 = ?", (picture,)).fetchone():
        raise Refused("kept holds no such picture")
    sizes = bigger(db, path, picture)
    if sizes is None:
        raise Refused(f"{path.name} has no more pixels than kept's copy")
    (width, height), _ = sizes
    with path.open("rb") as f:
        location = has_location(f.read(65536))
    stored = media.store(db, path, settings.load().media, "image/jpeg")
    db.execute(
        "INSERT OR REPLACE INTO picture_originals (sha256, original, width, height, location, taken_at, how) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (picture, stored.sha256, width, height, int(location), datetime.now(UTC).isoformat(timespec="seconds"), how),
    )
    return {"picture": picture, "original": stored.sha256, "width": width, "height": height, "location": location}


def remove(db: sqlite3.Connection, picture: str) -> bool:
    """Forget a picture's original: its record goes, and its stored file to the Recycle Bin unless something else in kept
    holds the same bytes (a message's own file, another original). The caller commits."""
    from kept.store import media

    row = db.execute("SELECT original FROM picture_originals WHERE sha256 = ?", (picture,)).fetchone()
    if row is None:
        return False
    original = row[0]
    db.execute("DELETE FROM picture_originals WHERE sha256 = ?", (picture,))
    held = (
        db.execute("SELECT 1 FROM message_files WHERE sha256 = ? LIMIT 1", (original,)).fetchone()
        or db.execute("SELECT 1 FROM picture_originals WHERE original = ? LIMIT 1", (original,)).fetchone()
    )
    if held:
        return True
    stored = db.execute("SELECT extension, storage FROM media WHERE sha256 = ?", (original,)).fetchone()
    if stored is not None:
        if stored[1] == "file":
            from kept.core import recycle

            path = media.file_path(original, stored[0], media.place_of(db, original))
            if path.exists() and not recycle.to_recycle_bin(path):
                raise Refused(f"the original's file could not go to the Recycle Bin: {path.name}")
        db.execute("DELETE FROM media WHERE sha256 = ?", (original,))
    return True


def of(db: sqlite3.Connection, pictures: list[str]) -> dict[str, dict[str, Any]]:
    """Each picture's original, by kept's copy's SHA-256: its address, pixels and whether it holds a location."""
    if not pictures:
        return {}
    marks = ",".join("?" * len(pictures))
    try:
        rows = db.execute(
            f"SELECT sha256, original, width, height, location FROM picture_originals WHERE sha256 IN ({marks})",
            pictures,
        ).fetchall()
    except sqlite3.OperationalError:  # an archive opened before its upgrade (a read-only look)
        return {}
    return {
        sha: {"url": f"/media/{original}", "width": w, "height": h, "location": bool(loc)}
        for sha, original, w, h, loc in rows
    }


def all_of(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Every picture's original, as `of` gives them: the few the user approved, for a page of cards at once."""
    try:
        rows = db.execute("SELECT sha256, original, width, height, location FROM picture_originals").fetchall()
    except sqlite3.OperationalError:  # an archive opened before its upgrade (a read-only look)
        return {}
    return {
        sha: {"url": f"/media/{original}", "width": w, "height": h, "location": bool(loc)}
        for sha, original, w, h, loc in rows
    }


def originals(db: sqlite3.Connection) -> set[str]:
    """Every original's SHA-256: kept holds these bytes too (the comparison's "also in kept")."""
    try:
        return {sha for (sha,) in db.execute("SELECT original FROM picture_originals")}
    except sqlite3.OperationalError:
        return set()
