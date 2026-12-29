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

from kept.core import units
from kept.store import originals
from kept.store.datafolder import is_kept_own, kept_folders  # in the core: the pictures' import walks too
from kept.store.picture import jpeg_size as picture_jpeg_size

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


jpeg_size = picture_jpeg_size  # moved to store/picture.py (D224)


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
    for statement in RESULTS:
        db.execute(statement)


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


def _sha256(path: Path, read: dict[str, int] | None = None, key: str = "") -> str:
    """The file's hash; `read` gets its bytes read so far under `key`, for the bar (a big file takes minutes)."""
    digest = hashlib.sha256()
    got = 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
            got += len(chunk)
            if read is not None:
                read[key] = got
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


def _read(path: str, read: dict[str, int] | None = None) -> tuple[str, int, int, str, int | None, float | None] | None:
    """One file read (in a reader thread): its size and time as the file says, its hash, its picture print."""
    try:
        stat = os.stat(path)
        sha = _sha256(Path(path), read, path)
    except OSError:
        return None
    finally:
        if read is not None:
            read.pop(path, None)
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


def scan(
    db: sqlite3.Connection, folder: Path, progress: "Progress | None" = None, kept: set[str] | None = None
) -> list[dict[str, Any]]:
    """Every file under `folder`: path, size, its hash and picture print (read again only when changed). With `kept`
    (`stored()`), the bar says as it goes how many are also in kept (the user: "i don't see ... found matches so far")."""
    from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

    ensure_table(db)
    folder = Path(folder).resolve()  # as kept's own folders are named, for the walk to know them
    listing = _listing(folder, kept_folders())
    if progress is not None:
        progress.total = len(listing)
    found: list[dict[str, Any]] = []
    matched = [0, 0]  # files also in kept so far, their bytes

    def done(
        path: str, size: int, mtime_ns: int, sha: str, value: int | None, aspect: float | None, fresh: bool = True
    ) -> None:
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
        if progress is None:
            return
        if kept is not None and sha in kept:
            matched[0] += 1
            matched[1] += size
            progress.doing(f"{matched[0]:,} files also in kept so far ({units.size(matched[1])})")
        progress.update(1, **({"bytes": size} if fresh else {}))  # the bytes read in this run: the bar's measure

    def collect(finished: set[Future]) -> None:
        for future in finished:
            row = future.result()  # an error other than the file's own goes up, with its traceback
            if row is None:
                if progress is not None:
                    progress.update(1)
                continue
            rows.add(row)
            done(*row)

    # The files read before and unchanged first: what is left to read, and its bytes, is then known. The bar goes by
    # those bytes and by the bytes read inside each file: by files, the last 20 of 1.16 million stood at "100%, about
    # 0:00 left" for ten minutes while a few big ones were read (the user: "looks like it hang", 2026-12-29).
    to_read: list[tuple[str, int]] = []
    for path, size, mtime_ns in listing:
        cached = db.execute(
            "SELECT size, mtime_ns, sha256, fingerprint, aspect FROM folder_files WHERE path = ?", (path,)
        ).fetchone()
        if cached and (cached[0], cached[1]) == (size, mtime_ns):
            done(path, size, mtime_ns, cached[2], cached[3], cached[4], fresh=False)
        else:
            to_read.append((path, size))
    if progress is not None:
        progress.total_bytes = sum(size for _, size in to_read)
    sizes = dict(to_read)
    reading: dict[str, int] = {}  # each file being read: its bytes read so far (written by the readers)

    def waited(pending: set[Future], everything: bool) -> set[Future]:
        """Wait for one read to end (or all of them), telling the bar every second how far the reads in hand are."""
        while True:
            finished, rest = wait(pending, timeout=1.0, return_when="ALL_COMPLETED" if everything else FIRST_COMPLETED)
            if finished:
                collect(finished)
            if not rest or (finished and not everything):
                return rest
            pending = rest
            now = dict(reading)  # a copy: the readers change it meanwhile
            if progress is not None and now:
                biggest = max(now, key=lambda p: sizes.get(p, 0))
                shown = f"{os.path.basename(biggest)}, {units.size(sizes.get(biggest, 0))}"
                progress.current_file(shown, sum(now.values()), sum(sizes.get(p, 0) for p in now))

    rows = _Rows(db)
    pending: set[Future] = set()
    pool = ThreadPoolExecutor(READERS, thread_name_prefix="compare-read")
    try:
        for path, _ in to_read:
            pending.add(pool.submit(_read, path, reading))
            if len(pending) >= READERS * 4:  # a few queued for each reader, never the whole folder at once
                pending = waited(pending, everything=False)
        waited(pending, everything=True)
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
        # a picture's original taken in before (D224): kept holds these bytes too, beside the messages' picture
        try:
            for sha, chat, message in db.execute(
                f"SELECT o.original, f.chat_id, f.message_id FROM picture_originals o JOIN message_files f "
                f"ON f.sha256 = o.sha256 AND f.status = 'stored' WHERE o.original IN ({','.join('?' * len(chunk))})",
                chunk,
            ):
                kept.setdefault(sha, []).append(_where(db, titles, chat, message))
        except sqlite3.OperationalError:  # an archive before schema 45
            pass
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
            looks.setdefault(b - base, []).append(
                {**_where(db, titles, chat, message), "distance": d, "sha256": _picture(db, chat, message)}
            )
    counts = {s: 0 for s in STATES}
    out: list[dict[str, Any]] = []
    for i, f in enumerate(files):
        state = "kept" if f["sha256"] in kept else "looks" if i in looks else "only"
        counts[state] += 1
        if state == "looks":  # bigger than kept's copy by pixels: it can be taken in as the original (D224)
            for look in looks[i]:
                sizes = originals.bigger(db, folder / f["rel"], look["sha256"]) if look.get("sha256") else None
                if sizes:
                    look["bigger"] = {"pixels": list(sizes[0]), "kept": list(sizes[1])}
        out.append(
            {
                "path": f["rel"],
                "size": f["size"],
                "modified": f["mtime_ns"] // 1_000_000_000,
                "state": state,
                "kept": kept.get(f["sha256"], [])[:5],
                "looks": sorted(looks.get(i, []), key=lambda x: x["distance"])[:5],
                "sha256": f["sha256"] if state == "kept" else None,  # kept's copy, the same bytes: its preview
            }
        )
    return {
        "folder": str(folder),
        "compared_at": _now(),
        "counts": counts,
        "files": out,
        "bytes": {s: sum(f["size"] for f in out if f["state"] == s) for s in STATES},
    }


def _picture(db: sqlite3.Connection, chat: int, message: int) -> str | None:
    """The SHA-256 of the picture kept holds for a message: the preview of a file that looks like it."""
    row = db.execute(
        "SELECT f.sha256 FROM message_files f JOIN media m USING (sha256) WHERE f.chat_id = ? AND f.message_id = ? "
        "AND f.status = 'stored' AND m.mime LIKE 'image/%' LIMIT 1",
        (chat, message),
    ).fetchone()
    return row[0] if row else None


def _where(db: sqlite3.Connection, titles: dict[int, str], chat: int, message: int) -> dict[str, Any]:
    from kept.store import ids

    box = ids.container_of(db, chat)
    item = ids.known(db, box, [message]).get(message) if box is not None else None
    return {"chat": titles.get(chat) or str(chat), "container": box, "item": item}


# ---------------------------------------------------------------- the result, kept for the page

# Each folder's last comparison, in the hashes' database: one row a file, so the page asks for what it shows. Kept as
# one JSON file it was 233 MB for the home folder (1.1 million files, nearly all not in kept), a minute to load
# (2026-12-24: "it took like a minute to load").
RESULTS = (
    """CREATE TABLE IF NOT EXISTS comparisons (
        id          INTEGER PRIMARY KEY,
        folder      TEXT NOT NULL UNIQUE,   -- absolute, resolved
        compared_at TEXT NOT NULL,
        counts      TEXT NOT NULL,          -- JSON: files per state
        bytes       TEXT NOT NULL           -- JSON: bytes per state
    );""",
    """CREATE TABLE IF NOT EXISTS compared_files (
        comparison  INTEGER NOT NULL,
        path        TEXT NOT NULL,          -- inside the folder, with /
        size        INTEGER NOT NULL,
        modified    INTEGER NOT NULL,       -- Unix seconds
        state       TEXT NOT NULL,          -- kept, looks, only
        kept        TEXT,                   -- JSON: the messages keeping the same bytes (5 at most); NULL: none
        looks       TEXT,                   -- JSON: the kept pictures it looks like (5 at most); NULL: none
        sha256      TEXT,                   -- a file also in kept: its hash, kept's copy shown as its preview
        PRIMARY KEY (comparison, path)
    ) WITHOUT ROWID;""",
    "CREATE INDEX IF NOT EXISTS compared_by_size ON compared_files (comparison, state, size);",
)
ONLY_LISTED = 5000  # files not in kept sent to the page at most: the biggest of the size asked for


def _key(folder: Path) -> str:
    return str(Path(folder).resolve())


def save(db: sqlite3.Connection, found: dict[str, Any]) -> None:
    """A comparison kept, in place of the folder's last."""
    folder = found["folder"]
    db.execute("DELETE FROM compared_files WHERE comparison = (SELECT id FROM comparisons WHERE folder = ?)", (folder,))
    db.execute(
        "INSERT INTO comparisons (folder, compared_at, counts, bytes) VALUES (?, ?, ?, ?) ON CONFLICT (folder) DO "
        "UPDATE SET compared_at = excluded.compared_at, counts = excluded.counts, bytes = excluded.bytes",
        (folder, found["compared_at"], json.dumps(found["counts"]), json.dumps(found["bytes"])),
    )
    (comparison,) = db.execute("SELECT id FROM comparisons WHERE folder = ?", (folder,)).fetchone()
    db.executemany(
        "INSERT INTO compared_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            (
                comparison,
                f["path"],
                f["size"],
                f["modified"],
                f["state"],
                json.dumps(f["kept"], ensure_ascii=False) if f.get("kept") else None,
                json.dumps(f["looks"], ensure_ascii=False) if f.get("looks") else None,
                f.get("sha256"),
            )  # fmt: skip
            for f in found["files"]
        ),
    )
    db.commit()


def _file(row: sqlite3.Row | tuple[Any, ...]) -> dict[str, Any]:
    path, size, modified, state, kept, looks, sha = row
    return {"path": path, "size": size, "modified": modified, "state": state, "sha256": sha,
            "kept": json.loads(kept) if kept else [], "looks": json.loads(looks) if looks else []}  # fmt: skip


COLUMNS = "path, size, modified, state, kept, looks, sha256"


def result(folder: Path, only_from: int | None = 0, only_limit: int | None = None) -> dict[str, Any] | None:
    """The folder's last comparison, None before any: every file also in kept or like a picture in kept; of those not
    in kept, the ones of `only_from` bytes or more (None: none), the biggest first, `only_limit` at most. What is left
    out of them is counted: `only_smaller` (under `only_from`) and `only_unlisted` (past the limit)."""
    db = files_db()
    try:
        head = db.execute(
            "SELECT id, folder, compared_at, counts, bytes FROM comparisons WHERE folder = ?", (_key(folder),)
        ).fetchone()
        if not head:
            return None
        comparison, key, at, counts, sizes = head
        files = [
            _file(r)
            for r in db.execute(
                f"SELECT {COLUMNS} FROM compared_files WHERE comparison = ? AND state != 'only'", (comparison,)
            )
        ]
        found = {"folder": key, "compared_at": at, "counts": json.loads(counts), "bytes": json.loads(sizes)}
        if only_from is not None:
            listed = [
                _file(r)
                for r in db.execute(
                    f"SELECT {COLUMNS} FROM compared_files WHERE comparison = ? AND state = 'only' AND size >= ? "
                    "ORDER BY size DESC LIMIT ?",
                    (comparison, only_from, -1 if only_limit is None else only_limit),
                )
            ]
            n, b = db.execute(
                "SELECT count(*), coalesce(sum(size), 0) FROM compared_files WHERE comparison = ? AND state = 'only' "
                "AND size < ?",
                (comparison, only_from),
            ).fetchone()
            files += listed
            found["only_smaller"] = {"count": n, "bytes": b}
            found["only_unlisted"] = found["counts"].get("only", 0) - n - len(listed)
        found["files"] = files
        return found
    finally:
        db.close()


def chosen_files(folder: Path, chosen: list[str]) -> dict[str, Any]:
    """The chosen files' rows of the folder's last comparison (those it holds), as `result` gives them."""
    db = files_db()
    try:
        head = db.execute("SELECT id FROM comparisons WHERE folder = ?", (_key(folder),)).fetchone()
        files: list[dict[str, Any]] = []
        for start in range(0, len(chosen) if head else 0, 400):
            part = chosen[start : start + 400]
            files += [
                _file(r)
                for r in db.execute(
                    f"SELECT {COLUMNS} FROM compared_files WHERE comparison = ? AND path IN "
                    f"({','.join('?' * len(part))})",
                    (head[0], *part),
                )
            ]
        return {"folder": _key(folder), "files": files}
    finally:
        db.close()


def _forget(db: sqlite3.Connection, folder: Path, gone: list[str]) -> None:
    """Files moved to the Recycle Bin, out of the folder's comparison, its figures counted again."""
    head = db.execute("SELECT id FROM comparisons WHERE folder = ?", (_key(folder),)).fetchone()
    if not head or not gone:
        return
    db.executemany("DELETE FROM compared_files WHERE comparison = ? AND path = ?", ((head[0], g) for g in gone))
    counts = {s: 0 for s in STATES}
    sizes = {s: 0 for s in STATES}
    for state, n, b in db.execute(
        "SELECT state, count(*), coalesce(sum(size), 0) FROM compared_files WHERE comparison = ? GROUP BY state",
        (head[0],),
    ):
        counts[state], sizes[state] = n, b
    db.execute(
        "UPDATE comparisons SET counts = ?, bytes = ? WHERE id = ?", (json.dumps(counts), json.dumps(sizes), head[0])
    )


def stored(db: sqlite3.Connection) -> set[str]:
    """The SHA-256 of every file kept holds: a file with one of them is also in kept (a picture's original too)."""
    return {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT f.sha256 FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored'"
        )
    } | originals.originals(db)


def take_originals(folder: Path, chosen: list[str], how: str) -> dict[str, Any]:
    """Take each chosen file in as the original of the kept picture it looks like (D224), on the user's word: only a
    file the comparison found similar and bigger, unchanged since. The file stays where it is, and is then also in
    kept (the page can move it to the Recycle Bin). Returns what was taken and why the rest was not."""
    from kept.store import archive

    folder = Path(folder).resolve()
    rows = {f["path"]: f for f in chosen_files(folder, chosen)["files"]}
    taken: list[dict[str, Any]] = []
    refused: dict[str, str] = {}
    hashes, db = files_db(), archive.connect()
    try:
        head = hashes.execute("SELECT id FROM comparisons WHERE folder = ?", (_key(folder),)).fetchone()
        for rel in chosen:
            row = rows.get(rel)
            look = next((x for x in (row or {}).get("looks", []) if x.get("bigger")), None)
            path = (folder / rel).resolve()
            if row is None or row["state"] != "looks" or look is None:
                refused[rel] = "not a bigger copy of a picture in kept: compare again"
                continue
            if folder not in path.parents:
                refused[rel] = "outside the folder"
                continue
            known = hashes.execute("SELECT size, mtime_ns FROM folder_files WHERE path = ?", (str(path),)).fetchone()
            try:
                stat = path.stat()
            except OSError:
                refused[rel] = "no longer there"
                continue
            if not known or (known[0], known[1]) != (stat.st_size, stat.st_mtime_ns):
                refused[rel] = "changed since the comparison: compare again"
                continue
            try:
                done = originals.take(db, path, look["sha256"], how)
            except originals.Refused as e:
                refused[rel] = str(e)
                continue
            db.commit()
            log.info(
                "compare: %s taken in as the original of %s (%sx%s)",
                path,
                look["sha256"],
                done["width"],
                done["height"],
            )
            where = {k: v for k, v in look.items() if k in ("chat", "container", "item")}
            hashes.execute(
                "UPDATE compared_files SET state = 'kept', kept = ?, looks = NULL, sha256 = ? WHERE comparison = ? "
                "AND path = ?",
                (json.dumps([where], ensure_ascii=False), done["original"], head[0], rel),
            )
            taken.append({"path": rel, **done})
        _recount(hashes, folder)  # the figures counted again: a taken file is also in kept now
        hashes.commit()
    finally:
        db.close()
        hashes.close()
    return {"taken": taken, "refused": refused}


def _recount(db: sqlite3.Connection, folder: Path) -> None:
    """The folder's figures counted again from its files' states."""
    head = db.execute("SELECT id FROM comparisons WHERE folder = ?", (_key(folder),)).fetchone()
    if not head:
        return
    counts = {s: 0 for s in STATES}
    sizes = {s: 0 for s in STATES}
    for state, n, b in db.execute(
        "SELECT state, count(*), coalesce(sum(size), 0) FROM compared_files WHERE comparison = ? GROUP BY state",
        (head[0],),
    ):
        counts[state], sizes[state] = n, b
    db.execute(
        "UPDATE comparisons SET counts = ?, bytes = ? WHERE id = ?", (json.dumps(counts), json.dumps(sizes), head[0])
    )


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
        db = archive.connect()
        try:
            files = scan(hashes, folder, progress, stored(db))
            found = compare(db, folder, files, rules.picture_similar_distance, rules.picture_aspect_tolerance)
        finally:
            db.close()
        save(hashes, found)
    finally:
        progress.finish()
        hashes.close()
    say(f"{folder}: {', '.join(f'{n:,} {s}' for s, n in found['counts'].items())}")
    return found


# ---------------------------------------------------------------- to the Recycle Bin


def removable(found: dict[str, Any], chosen: list[str]) -> tuple[list[str], dict[str, str]]:
    """Which of the chosen files may go, and why the others may not: a file kept keeps, or one similar to a picture
    in kept; never a file not in kept (Q209: the page is for removing what kept has), nor one of kept's own."""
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


def recycle(folder: Path, chosen: list[str]) -> dict[str, Any]:
    """Move the chosen files to the Recycle Bin (never deleting outright), each checked first: inside the folder,
    unchanged since the comparison (size and time), allowed (`removable`)."""
    folder = Path(folder).resolve()
    ok, refused = removable(chosen_files(folder, chosen), chosen)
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
        _forget(db, folder, moved)
        db.commit()
    finally:
        db.close()
    return {"moved": moved, "refused": refused}


from kept.core.recycle import to_recycle_bin as _to_recycle_bin  # noqa: E402  (moved to the core, D224)
