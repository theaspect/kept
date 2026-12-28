"""A folder of pictures as the import reads it (D231): its pictures and videos, every level down, each with its path,
times and what it says about itself; the dates a picture was taken and added; the words its folders and name give.

Two dates, never mixed (40-PICTURES):
- taken, where it can be known, most reliable first: the camera's EXIF, a video's creation time, a date in the
  file's name, a date in a folder's name (a month or a year); with how precise it is and where it came from;
- added: the file's creation date (the user: "let'sassume creation date as adding date"), when it came into the
  collection, never when it was taken.
"""

import fnmatch
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PICTURES = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff")
VIDEOS = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".3gp", ".webm", ".wmv", ".mts")
# the files an import takes when Settings say nothing else (pictures.extensions): pictures, GIFs, videos and PDFs (the
# user: "not only pictures, there could be videos or gifs. also pdf files"); "*.*" takes every file
PATTERNS = tuple(f"*{e}" for e in (*PICTURES, *VIDEOS, ".pdf"))


def kind_of(extension: str) -> str:
    """photo, video, or document (a PDF, or any other file a pattern took)."""
    return "photo" if extension in PICTURES else "video" if extension in VIDEOS else "document"


def taken_by(name: str, patterns: tuple[str, ...]) -> bool:
    """Whether a file's name matches one of the patterns (*.jpg; *.* every file with an extension; * every file), in
    any case."""
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p.strip().lower()) for p in patterns if p.strip())


@dataclass
class Found:
    """One file under the folder: where (relative to the folder, forward slashes), its size and times (Unix)."""

    path: Path
    relative: str
    size: int
    created: int
    modified: int
    kind: str  # photo, video, document


@dataclass
class Listing:
    files: list[Found] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)  # extension ("" none) -> files left out
    left_out: list[tuple[str, int]] = field(default_factory=list)  # each file left out: (relative path, size)
    bytes: int = 0


def walk(root: Path, patterns: tuple[str, ...] = PATTERNS) -> Listing:
    """Every file under `root` the patterns take, every level down, in path order; the others listed, and counted by
    extension (the user: "report files that wasn't matched"). kept's own folders are never read (85-BUG-PATTERNS
    #14), nor links to elsewhere."""
    from kept.store import datafolder

    own = datafolder.kept_folders()
    listing = Listing()
    stack = [str(root)]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:  # gone, or not readable
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or entry.is_junction():
                    continue
                if entry.is_dir():
                    if not datafolder.is_kept_own(entry.path, own):
                        stack.append(entry.path)
                    continue
                if not entry.is_file():
                    continue
                extension = os.path.splitext(entry.name)[1].lower()
                stat = entry.stat()
                relative = Path(entry.path).relative_to(root).as_posix()
                if not taken_by(entry.name, patterns):
                    listing.skipped[extension] = listing.skipped.get(extension, 0) + 1
                    listing.left_out.append((relative, stat.st_size))
                    continue
                created = stat.st_birthtime  # the file's creation time (Windows')
                listing.files.append(
                    Found(
                        Path(entry.path), relative, stat.st_size, int(created), int(stat.st_mtime), kind_of(extension)
                    )
                )
                listing.bytes += stat.st_size
            except OSError:
                continue
    listing.files.sort(key=lambda f: f.relative.lower())
    listing.left_out.sort(key=lambda f: f[0].lower())
    return listing


# ---------------------------------------------------------------- the taken date

_SECOND = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ T_.-]?(\d{2})[-_.:h]?(\d{2})[-_.:m]?(\d{2})(?!\d)"
)
_DAY = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")
_MONTH = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_. ](\d{2})(?![\d])")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def _valid(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime | None:
    if not 1990 <= year <= datetime.now().year + 1:
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def from_name(name: str) -> tuple[datetime, str] | None:
    """(the date in a file's name, its precision: second or day): IMG_20231012_143005.jpg, Screenshot_2023-10-12-14-30-05,
    IMG-20230101-WA0001.jpg; None when it has none."""
    stem = os.path.splitext(name)[0]
    for match in _SECOND.finditer(stem):
        found = _valid(*(int(g) for g in match.groups()))
        if found:
            return found, "second"
    for match in _DAY.finditer(stem):
        found = _valid(*(int(g) for g in match.groups()))
        if found:
            return found, "day"
    return None


def from_folders(folders: list[str]) -> tuple[datetime, str] | None:
    """(the date in a folder's name, the deepest first, its precision: day, month or year): "2019-07 Turkey" gives
    July 2019, "2019" the year."""
    for name in reversed(folders):
        for pattern, precision in ((_DAY, "day"), (_MONTH, "month"), (_YEAR, "year")):
            for match in pattern.finditer(name):
                year, month, day = ([int(g) for g in match.groups()] + [1, 1])[:3]  # a month's first day, a year's
                found = _valid(year, month, day)
                if found:
                    return found, precision
    return None


def _wall(text: str) -> datetime | None:
    """EXIF's "2019:07:12 14:03:05" as a wall-clock time (no zone)."""
    try:
        found = datetime.strptime(text.strip()[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    return found if 1900 < found.year <= datetime.now().year + 1 else None


def _zone(offset: str) -> timezone | None:
    match = re.fullmatch(r"([+-])(\d{2}):(\d{2})", (offset or "").strip())
    if not match:
        return None
    minutes = int(match[2]) * 60 + int(match[3])
    return timezone(timedelta(minutes=-minutes if match[1] == "-" else minutes))


def taken(relative: str, said: dict[str, Any]) -> dict[str, Any] | None:
    """When the picture was taken, most reliable first: {at (Unix time), wall ("2019-07-12 14:03:05", as the camera
    or the name says it), precision (second, day, month, year), from (camera, video, name, folder), offset (EXIF's,
    when it has one)}; None when nothing says.

    A wall-clock time with no zone (EXIF's, mostly) is placed in this PC's zone, so the page shows it as written."""
    parts = relative.split("/")
    if said.get("taken") and (wall := _wall(str(said["taken"]))):
        zone = _zone(str(said.get("offset") or ""))
        at = wall.replace(tzinfo=zone).timestamp() if zone else wall.timestamp()
        found = {"at": int(at), "wall": wall.isoformat(" "), "precision": "second", "from": "camera"}
        return found | ({"offset": said["offset"]} if zone else {})
    if said.get("created"):  # a video's own time is UTC: shown in this PC's zone
        at = int(said["created"])
        return {"at": at, "wall": datetime.fromtimestamp(at).isoformat(" "), "precision": "second", "from": "video"}
    for found, source in ((from_name(parts[-1]), "name"), (from_folders(parts[:-1]), "folder")):
        if found:
            moment, precision = found
            return {
                "at": int(moment.timestamp()),
                "wall": moment.isoformat(" "),
                "precision": precision,
                "from": source,
            }
    return None


# ---------------------------------------------------------------- words for the search

# folder names that say nothing about the pictures in them: a camera's, a phone's, a new folder's
GENERIC_FOLDER = re.compile(
    r"(dcim|camera|\d{3}[a-z]{4,5}|\d{3}_\w{4}|new folder( \(\d+\))?|новая папка( \(\d+\))?|untitled folder)",
    re.IGNORECASE,
)
# file names a camera, a phone or an app made up: IMG_0412, DSC01234, PXL_20231012_143005123, IMG-20230101-WA0001
GENERATED_NAME = re.compile(
    r"(img|dsc|dscn|dscf|dcim|pxl|vid|mvimg|mov|pict?|p|dji|gopr|gp|wp|photo|image|video|screenshot|"
    r"снимок экрана|скриншот)?[\W_]*[\d\W_]*(wa\d+)?[\W_]*(\(\d+\))?",
    re.IGNORECASE,
)


def folder_words(folders: list[str]) -> list[str]:
    """The folders' names worth searching for: every one but a camera's or a new folder's."""
    return [name for name in folders if name and not GENERIC_FOLDER.fullmatch(name.strip())]


def name_words(name: str) -> str:
    """A file's name as searchable words ("passport scan" from passport_scan.jpg); "" for a name a camera made up."""
    stem = os.path.splitext(name)[0]
    if GENERATED_NAME.fullmatch(stem):
        return ""
    return " ".join(w for w in re.split(r"[\W_]+", stem) if w and not w.isdigit())
