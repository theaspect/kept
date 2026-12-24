"""A folder on this PC compared with the archive (D116, Q128-Q131): which of its files are also in kept (the same
bytes), which pictures are similar to one in kept (re-saved, resized: Telegram recompresses what it is sent), and which
are not in kept. It is for removing what kept has (Q209). Nothing is copied into the archive; the page shows the folder as a tree and moves what the
user ticks to the Recycle Bin.

Every file is hashed (SHA-256); a JPEG is fingerprinted from the small thumbnail a camera or a phone puts in its EXIF
(decoding the whole picture with the standard library would take minutes), the same 64-bit difference hash as the
archive's own pictures (store/picture.py). Hashes are kept by path, size and time in a database of their own
(`folder_files` in rebuildable/compare/files.sqlite; the user: "it's not a thing i want to archive"): a second look
reads only what changed, and the scan's writes never wait for the archive's.
"""

import hashlib
import json
import logging
import os
import sqlite3
import struct
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kept.core.progress import Progress

log = logging.getLogger("kept.compare")

STATES = (
    "kept",
    "looks",
    "only",
)  # in kept (same bytes); similar to a picture in kept; not in kept. Copies inside the folder are no kind of their own
# (Q209: the page is for removing what kept has); a result kept before says "repeat", read as "only" (result())

TABLE = """CREATE TABLE IF NOT EXISTS folder_files (
        path        TEXT PRIMARY KEY,       -- absolute
        size        INTEGER NOT NULL,
        mtime_ns    INTEGER NOT NULL,
        sha256      TEXT NOT NULL,
        fingerprint INTEGER,                -- of its EXIF thumbnail (a JPEG's), minus 2^63; NULL: none
        aspect      REAL,                   -- width / height of the picture itself
        read_at     TEXT NOT NULL
    );"""

PICTURES = (".jpg", ".jpeg")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------- a JPEG's size and its EXIF thumbnail


def jpeg_size(head: bytes) -> tuple[int, int] | None:
    """(width, height) from a JPEG's frame header, without decoding it."""
    pos = 2
    while pos + 9 < len(head) and head[pos] == 0xFF:
        marker, length = head[pos + 1], struct.unpack(">H", head[pos + 2 : pos + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", head[pos + 5 : pos + 9])
            return width, height
        pos += 2 + length
    return None


def exif_thumbnail(head: bytes) -> bytes | None:
    """The small JPEG a camera or a phone keeps in the EXIF block (IFD1), or None."""
    if not head.startswith(b"\xff\xd8"):
        return None
    pos = 2
    while pos + 4 < len(head) and head[pos] == 0xFF:
        marker, length = head[pos + 1], struct.unpack(">H", head[pos + 2 : pos + 4])[0]
        if marker == 0xE1 and head[pos + 4 : pos + 10] == b"Exif\x00\x00":
            tiff = head[pos + 10 : pos + 2 + length]
            return _ifd1_thumbnail(tiff)
        if marker == 0xDA:  # the picture's data begins: no EXIF before it
            return None
        pos += 2 + length
    return None


def _ifd1_thumbnail(tiff: bytes) -> bytes | None:
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return None
    end = "<" if tiff[:2] == b"II" else ">"

    def u16(at: int) -> int:
        return struct.unpack(end + "H", tiff[at : at + 2])[0]

    def u32(at: int) -> int:
        return struct.unpack(end + "I", tiff[at : at + 4])[0]

    try:
        ifd0 = u32(4)
        ifd1 = u32(ifd0 + 2 + 12 * u16(ifd0))
        if not ifd1:
            return None
        offset = length = 0
        for i in range(u16(ifd1)):
            entry = ifd1 + 2 + 12 * i
            tag = u16(entry)
            if tag == 0x0201:
                offset = u32(entry + 8)
            elif tag == 0x0202:
                length = u32(entry + 8)
        thumb = tiff[offset : offset + length] if offset and length else b""
        return thumb if thumb.startswith(b"\xff\xd8") else None
    except struct.error:
        return None


def picture_print(path: Path) -> tuple[int, float] | None:
    """(fingerprint, aspect) of a JPEG from its EXIF thumbnail; None without one (or one kept cannot decode)."""
    from kept.store import picture

    try:
        with open(path, "rb") as f:
            head = f.read(256 * 1024)  # the EXIF block is at the start, 64 KB at most
    except OSError:
        return None
    thumb, size = exif_thumbnail(head), jpeg_size(head)
    if not thumb:
        return None
    try:
        width, height, rows = picture.luma(thumb)
        value = picture.fingerprint(rows)
    except (ValueError, IndexError, KeyError, ZeroDivisionError):
        return None
    w, h = size or (width, height)
    return value, (w / h if h else 1.0)


# ---------------------------------------------------------------- the scan


def ensure_table(db: sqlite3.Connection) -> None:
    db.execute(TABLE)


def files_path() -> Path:
    """The folder hashes' own database: rebuildable (a lost one means reading the files again), never archived."""
    from kept.core import config

    return config.rebuild_dir() / "compare" / "files.sqlite"


def files_db() -> sqlite3.Connection:
    """The folder hashes' database, made on first use. Only the comparison writes it; a lost write is read again."""
    path = files_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = NORMAL")
    ensure_table(db)
    return db


def _key(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


def kept_folders() -> list[str]:
    """kept's own folders, never compared, listed or removed: its data folder (the archive's media are kept's own
    copies, so every one matched kept: comparing the home folder offered 145 GB of the archive itself for the Recycle
    Bin, 2026-12-24), wherever it is configured, its folder in the profile (the default), and the folder it is moving
    to when kept starts next."""
    from kept.core import config

    folders = [Path(config.DATA_DIR), config.home(), *(Path(f) for f in [config.pending_move()] if f)]
    return sorted({_key(f.resolve()) for f in folders})  # long names, not 8.3


def is_kept_own(path: Path | str, own: list[str] | None = None) -> bool:
    key = _key(path)
    return any(key == f or key.startswith(f.rstrip(os.sep) + os.sep) for f in own or kept_folders())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# The scan's pace (measured 2026-12-24 on a home folder, 1.15 million files): about 50 files a second whatever their
# size, so the time went on each file, not on its bytes: a commit per file (a disk sync each, waiting its turn beside
# the mend's writes), a stat and a resolve per file, and one file read at a time while Windows' virus check looked at
# each open. Now: the size and time from the folder's own listing, files read by several threads at once, their rows
# written in batches.
READERS = min(8, os.cpu_count() or 4)
BATCH = 500  # rows written in one transaction
BATCH_SECONDS = 2.0  # or this often, whichever comes first


def _listing(folder: Path, own: list[str]) -> list[tuple[str, int, int]]:
    """(path, size, mtime_ns) of every file under `folder`, from the directory listing alone (Windows gives the size
    and time with each name), sorted. kept's own folders, links and junctions are never walked."""
    found: list[tuple[str, int, int]] = []
    stack = [str(folder)]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        if entry.is_dir():
                            if not is_kept_own(entry.path, own):
                                stack.append(entry.path)
                        elif entry.is_file():
                            stat = entry.stat()
                            found.append((entry.path, stat.st_size, stat.st_mtime_ns))
                    except OSError:
                        continue
        except OSError:
            continue  # a folder this account may not open
    found.sort()
    return found


def _read(path: str) -> tuple[str, int, int, str, int | None, float | None] | None:
    """One file read (in a reader thread): its size and time as the file says, its hash, its picture print."""
    try:
        stat = os.stat(path)
        sha = _sha256(Path(path))
    except OSError:
        return None
    printed = picture_print(Path(path)) if os.path.splitext(path)[1].lower() in PICTURES else None
    value, aspect = (printed[0] - (1 << 63), printed[1]) if printed else (None, None)
    return path, stat.st_size, stat.st_mtime_ns, sha, value, aspect


class _Rows:
    """The read files' rows, written a batch at a time: the write lock held only while writing."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db, self.rows, self.since = db, [], time.monotonic()

    def add(self, row: tuple[Any, ...]) -> None:
        self.rows.append((*row, _now()))
        if len(self.rows) >= BATCH or time.monotonic() - self.since >= BATCH_SECONDS:
            self.flush()

    def flush(self) -> None:
        if self.rows:
            self.db.executemany(
                "INSERT OR REPLACE INTO folder_files (path, size, mtime_ns, sha256, fingerprint, aspect, read_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                self.rows,
            )
            self.db.commit()
        self.rows, self.since = [], time.monotonic()


def scan(db: sqlite3.Connection, folder: Path, progress: "Progress | None" = None) -> list[dict[str, Any]]:
    """Every file under `folder`: path, size, its hash and picture print (read again only when changed)."""
    from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

    ensure_table(db)
    folder = Path(folder).resolve()  # as kept's own folders are named, for the walk to know them
    listing = _listing(folder, kept_folders())
    if progress is not None:
        progress.total = len(listing)
    found: list[dict[str, Any]] = []

    def done(path: str, size: int, mtime_ns: int, sha: str, value: int | None, aspect: float | None) -> None:
        found.append(
            {
                "path": path,
                "rel": os.path.relpath(path, folder).replace("\\", "/"),
                "size": size,
                "mtime_ns": mtime_ns,
                "sha256": sha,
                "print": (value + (1 << 63), aspect) if value is not None else None,
            }
        )
        if progress is not None:
            progress.update(1, bytes=size)

    def collect(finished: set[Future]) -> None:
        for future in finished:
            row = future.result()  # an error other than the file's own goes up, with its traceback
            if row is None:
                if progress is not None:
                    progress.update(1)
                continue
            rows.add(row)
            done(*row)

    rows = _Rows(db)
    pending: set[Future] = set()
    pool = ThreadPoolExecutor(READERS, thread_name_prefix="compare-read")
    try:
        for path, size, mtime_ns in listing:
            cached = db.execute(
                "SELECT size, mtime_ns, sha256, fingerprint, aspect FROM folder_files WHERE path = ?", (path,)
            ).fetchone()
            if cached and (cached[0], cached[1]) == (size, mtime_ns):
                done(path, size, mtime_ns, cached[2], cached[3], cached[4])
                continue
            pending.add(pool.submit(_read, path))
            if len(pending) >= READERS * 4:  # a few queued for each reader, never the whole folder at once
                finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                collect(finished)
        collect(wait(pending).done)
        pending = set()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        rows.flush()  # what was read stays read, even when the run stops
    found.sort(key=lambda f: f["path"])
    return found


# ---------------------------------------------------------------- against the archive and itself


def compare(
    db: sqlite3.Connection, folder: Path, files: list[dict[str, Any]], within: int, aspect_tolerance: float
) -> dict[str, Any]:
    """Each file's state and why: the messages keeping the same bytes, the kept pictures it looks like (with how many
    bits apart), the other files here with the same bytes."""
    from kept.store import picture

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    shas = {f["sha256"] for f in files}
    kept: dict[str, list[dict[str, Any]]] = {}
    marks = list(shas)
    for start in range(0, len(marks), 400):
        chunk = marks[start : start + 400]
        for sha, chat, message in db.execute(
            f"SELECT f.sha256, f.chat_id, f.message_id FROM message_files f JOIN media m USING (sha256) "
            f"WHERE f.status = 'stored' AND f.sha256 IN ({','.join('?' * len(chunk))})",
            chunk,
        ):
            kept.setdefault(sha, []).append(_where(db, titles, chat, message))
    # pictures that look the same: the folder's prints against the archive's, by the same pigeonhole as copies
    archive_prints = [
        (c, m, f + (1 << 63), a)
        for c, m, f, a in db.execute(
            "SELECT chat_id, message_id, fingerprint, aspect FROM picture_fingerprints WHERE fingerprint IS NOT NULL"
        )
    ]
    printed = [i for i, f in enumerate(files) if f["print"]]
    found = {n: (p[2], p[3] or 1.0) for n, p in enumerate(archive_prints)}
    base = len(archive_prints)
    found.update({base + i: files[i]["print"] for i in printed})
    looks: dict[int, list[dict[str, Any]]] = {}
    for a, b, d in picture.close_pairs(found, within, aspect_tolerance):
        if a < base <= b:  # one of the archive's, one of the folder's
            chat, message = archive_prints[a][:2]
            looks.setdefault(b - base, []).append({**_where(db, titles, chat, message), "distance": d})
    counts = {s: 0 for s in STATES}
    out: list[dict[str, Any]] = []
    for i, f in enumerate(files):
        state = "kept" if f["sha256"] in kept else "looks" if i in looks else "only"
        counts[state] += 1
        out.append(
            {
                "path": f["rel"],
                "size": f["size"],
                "modified": f["mtime_ns"] // 1_000_000_000,
                "state": state,
                "kept": kept.get(f["sha256"], [])[:5],
                "looks": sorted(looks.get(i, []), key=lambda x: x["distance"])[:5],
            }
        )
    return {
        "folder": str(folder),
        "compared_at": _now(),
        "counts": counts,
        "files": out,
        "bytes": {s: sum(f["size"] for f in out if f["state"] == s) for s in STATES},
    }


def _where(db: sqlite3.Connection, titles: dict[int, str], chat: int, message: int) -> dict[str, Any]:
    from kept.store import ids

    box = ids.container_of(db, chat)
    item = ids.known(db, box, [message]).get(message) if box is not None else None
    return {"chat": titles.get(chat) or str(chat), "container": box, "item": item}


# ---------------------------------------------------------------- the result, kept for the page


def result_path(folder: Path) -> Path:
    from kept.core import config

    key = hashlib.sha1(str(Path(folder).resolve()).lower().encode("utf-8")).hexdigest()[:16]
    return config.rebuild_dir() / "compare" / f"{key}.json"


def result(folder: Path) -> dict[str, Any] | None:
    """The folder's last comparison; one kept before Q209 reads its copies inside the folder ("repeat") as not in kept."""
    try:
        found = json.loads(result_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for f in found.get("files") or []:
        if f.get("state") == "repeat":
            f["state"] = "only"
    for figures in (found.get("counts") or {}, found.get("bytes") or {}):
        if "repeat" in figures:
            figures["only"] = figures.get("only", 0) + figures.pop("repeat")
    return _without_kept_own(found)


def _without_kept_own(found: dict[str, Any]) -> dict[str, Any]:
    """A comparison made before kept's own folders were left out: theirs dropped, the figures counted again."""
    own = kept_folders()
    base = Path(found.get("folder") or "").resolve()
    files = found.get("files") or []
    kept = [f for f in files if not is_kept_own(base / f["path"], own)]
    if len(kept) == len(files):
        return found
    found["files"] = kept
    found["counts"] = {s: sum(1 for f in kept if f["state"] == s) for s in STATES}
    found["bytes"] = {s: sum(f["size"] for f in kept if f["state"] == s) for s in STATES}
    return found


def run(folder: Path, say: Callable[[str], None] = print) -> dict[str, Any]:
    """`kept compare folder PATH`: the scan (with a live bar), the comparison, the result kept for the page."""
    from kept.core import settings
    from kept.core.progress import Progress
    from kept.store import archive

    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    if is_kept_own(folder):
        raise ValueError(f"{folder} is kept's own folder: its files are kept's copies, never compared")
    rules = settings.load().duplicates
    hashes = files_db()
    progress = Progress(f"{folder.name}", unit="files", phase="comparing a folder")
    try:
        files = scan(hashes, folder, progress)
        db = archive.connect()
        try:
            found = compare(db, folder, files, rules.picture_similar_distance, rules.picture_aspect_tolerance)
        finally:
            db.close()
    finally:
        progress.finish()
        hashes.close()
    target = result_path(folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    say(f"{folder}: {', '.join(f'{n:,} {s}' for s, n in found['counts'].items())}")
    return found


# ---------------------------------------------------------------- to the Recycle Bin


def removable(found: dict[str, Any], chosen: list[str]) -> tuple[list[str], dict[str, str]]:
    """Which of the chosen files may go, and why the others may not: a file kept keeps, or one similar to a picture
    in kept; never a file not in kept (Q209: the page is for removing what kept has)."""
    by_path = {f["path"]: f for f in found["files"]}
    own = kept_folders()
    base = Path(found.get("folder") or "").resolve()
    ok: list[str] = []
    refused: dict[str, str] = {}
    for path in chosen:
        f = by_path.get(path)
        if is_kept_own(base / path, own):
            refused[path] = "kept's own file: never removed"
        elif f is None:
            refused[path] = "not in the last comparison: compare again"
        elif f["state"] == "only":
            refused[path] = "not in kept: not removed (kept has no copy of it)"
        else:
            ok.append(path)
    return ok, refused


def recycle(folder: Path, found: dict[str, Any], chosen: list[str]) -> dict[str, Any]:
    """Move the chosen files to the Recycle Bin (never deleting outright), each checked first: inside the folder,
    unchanged since the comparison (size and time), allowed (`removable`)."""
    folder = Path(folder).resolve()
    ok, refused = removable(found, chosen)
    db = files_db()
    moved: list[str] = []
    try:
        for rel in ok:
            path = (folder / rel).resolve()
            if folder not in path.parents:
                refused[rel] = "outside the folder"
                continue
            row = db.execute("SELECT size, mtime_ns, sha256 FROM folder_files WHERE path = ?", (str(path),)).fetchone()
            try:
                stat = path.stat()
            except OSError:
                refused[rel] = "no longer there"
                continue
            if not row or (row[0], row[1]) != (stat.st_size, stat.st_mtime_ns):
                refused[rel] = "changed since the comparison: compare again"
                continue
            if _to_recycle_bin(path):
                db.execute("DELETE FROM folder_files WHERE path = ?", (str(path),))
                moved.append(rel)
                # each one by its whole path: what went where, should it be needed back (none was written before)
                log.info("compare: moved to the Recycle Bin: %s (%s bytes, sha256 %s)", path, stat.st_size, row[2])
            else:
                refused[rel] = "Windows did not move it"
        db.commit()
    finally:
        db.close()
    found["files"] = [f for f in found["files"] if f["path"] not in set(moved)]
    result_path(folder).write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    return {"moved": moved, "refused": refused}


# SHFileOperationW's flags: to the Recycle Bin (undo), no progress window, and Windows' own warning when a file is
# too big for the Recycle Bin. With "no confirmation" Windows deleted such a file outright and still reported success:
# 80 files, 3.3 GB, were lost from a Downloads folder that way (2026-12-24; kept held them all). Never add
# FOF_NOCONFIRMATION (0x10) here: it silences that warning.
FO_DELETE, FOF_SILENT, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 3, 0x4, 0x40, 0x400, 0x4000
RECYCLE_FLAGS = FOF_ALLOWUNDO | FOF_WANTNUKEWARNING | FOF_SILENT | FOF_NOERRORUI


def _to_recycle_bin(path: Path) -> bool:
    """Windows' own move to the Recycle Bin (SHFileOperationW with undo), without dialogs."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    operation = SHFILEOPSTRUCTW(
        None,
        FO_DELETE,
        str(path) + "\0",
        None,
        RECYCLE_FLAGS,
        False,
        None,
        None,
    )
    return (
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation)) == 0
        and not operation.fAnyOperationsAborted
        and not path.exists()
    )
