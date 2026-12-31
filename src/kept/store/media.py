"""Content-addressed media store (D013): small files inside SQLite, large or always-external ones on disk.

Every file is identified by its SHA-256. On disk: media/files/<aa>/<bb>/<sha256><ext> (or under the other disk's
folder, laid out the same: D256), written once and never modified; the same content forwarded many times is stored once. `verify` re-hashes a file, which `clean` relies on.
The user can move any item in or out by hand; that choice is logged in the overlay and `rebalance` (re-applying the
settings) never undoes it.
"""

import hashlib
import mimetypes
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from kept.core import config
from kept.core.settings import MediaSettings
from kept.store import probe

CHUNK = 1 << 20


@dataclass(frozen=True)
class Stored:
    sha256: str
    size: int
    storage: str  # "inline" or "file"


def media_dir() -> Path:
    return config.media_level_dir() / "files"


def hash_of_path(path: Path) -> str:
    """A file's SHA-256 ("" when it cannot be read)."""
    try:
        return _hash_file(path)[0]
    except OSError:
        return ""


def _hash_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def is_external(size: int, extension: str, mime: str, rules: MediaSettings) -> bool:
    """On disk if too big for SQLite, or if its type is always external (videos) whatever its size."""
    if size > rules.inline_max_bytes:
        return True
    if extension.lower() in rules.always_external_extensions:
        return True
    return any(mime.lower().startswith(prefix) for prefix in rules.always_external_mime_prefixes)


def external_path(sha256: str, extension: str) -> Path:
    """Where a file beside the database is on this PC."""
    return media_dir() / sha256[:2] / sha256[2:4] / f"{sha256}{extension.lower()}"


def files_under(place: str) -> Path:
    """The stored files' folder on the other disk: laid out as the data folder there (media/files, test/media/files for
    the test servers), never loose in the share, so the whole data folder can move there later as it is."""
    try:
        within = media_dir().relative_to(config.DATA_DIR)
    except ValueError:  # a data folder set apart (a test): as the default layout
        within = Path("media") / "files"
    return Path(place) / within


def place_relative(sha256: str, extension: str) -> str:
    """A file's path under the other disk's folder, with forward slashes (as the NAS names it over SSH)."""
    within = files_under("").as_posix().lstrip("/")
    return f"{within}/{sha256[:2]}/{sha256[2:4]}/{sha256}{extension.lower()}"


def file_path(sha256: str, extension: str, place: str = "") -> Path:
    """Where a file beside the database is: on this PC (`place` ''), or in the other disk's folder (D256), laid out as
    the data folder is (files_under)."""
    if not place:
        return external_path(sha256, extension)
    return files_under(place) / sha256[:2] / sha256[2:4] / f"{sha256}{extension.lower()}"


def place_of(db: sqlite3.Connection, sha256: str) -> str:
    """The folder holding a stored file: '' for this PC (or no such file)."""
    row = db.execute("SELECT place FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    return row[0] if row and row[0] else ""


def bytes_of(db: sqlite3.Connection, sha256: str) -> bytes | None:
    """A stored file's bytes, inside the database or beside it (here or on the other disk); None when it is not (or
    no longer) there."""
    row = db.execute("SELECT storage, data, extension, place FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None:
        return None
    if row[0] == "inline":
        return bytes(row[1])
    path = file_path(sha256, row[2], row[3])
    return path.read_bytes() if path.exists() else None


def path_on_disk(db: sqlite3.Connection, sha256: str, extension: str, storage: str, work: Path) -> Path | None:
    """A stored file as a file on disk, for a tool that reads files: one beside the database as it is (here or on the
    other disk), one inside it written to `work` (deleted with that folder); None when it is not there."""
    if storage == "file":
        path = file_path(sha256, extension, place_of(db, sha256))
        return path if path.exists() else None
    row = db.execute("SELECT data FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None or row[0] is None:
        return None
    path = work / f"{sha256}{extension}"
    path.write_bytes(bytes(row[0]))
    return path


def store(db: sqlite3.Connection, source: Path, rules: MediaSettings, mime: str = "") -> Stored:
    """Store the file at `source` (TDLib's download), unless the same content is already stored."""
    sha256, size = _hash_file(source)
    existing = db.execute("SELECT size, storage FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if existing:
        return Stored(sha256, existing["size"], existing["storage"])

    extension = source.suffix.lower()
    mime = mime or mimetypes.guess_type(source.name)[0] or ""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if not is_external(size, extension, mime, rules):
        db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) "
            "VALUES (?, ?, ?, ?, 'inline', ?, ?)",
            (sha256, size, mime, extension, source.read_bytes(), now),
        )
        probe_stored(db, sha256)
        return Stored(sha256, size, "inline")

    place = _landing(rules)
    target = file_path(sha256, extension, place)
    if not target.exists():
        _write_external(target, source=source)
    db.execute(
        "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at, place) "
        "VALUES (?, ?, ?, ?, 'file', NULL, ?, ?)",
        (sha256, size, mime, extension, now, place),
    )
    probe_stored(db, sha256)
    return Stored(sha256, size, "file")


def _landing(rules: MediaSettings) -> str:
    """Where a new file beside the database is written (Q306): here, unless downloads go straight to the other disk and
    it answers now."""
    from kept.store import otherdisk

    if rules.elsewhere and rules.elsewhere_downloads == "there" and otherdisk.reachable(rules.elsewhere):
        return rules.elsewhere
    return ""


MAX_INLINE_BYTES = 1_000_000_000  # SQLite's default SQLITE_MAX_LENGTH for one value


def _write_external(path: Path, data: bytes | None = None, source: Path | None = None) -> None:
    """Write via a temporary name in the same folder, then rename: never a half-written file under a hash name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
    os.close(fd)
    try:
        if source is not None:
            shutil.copyfile(source, temp)
        else:
            Path(temp).write_bytes(data or b"")
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def manual_placement(db: sqlite3.Connection, sha256: str) -> str | None:
    row = db.execute(
        "SELECT placement FROM overlay_media_placement WHERE sha256 = ? ORDER BY id DESC LIMIT 1", (sha256,)
    ).fetchone()
    return row["placement"] if row else None


def _record_manual(db: sqlite3.Connection, sha256: str, placement: str, how: str) -> None:
    db.execute(
        "INSERT INTO overlay_media_placement (sha256, placement, decided_at, how) VALUES (?, ?, ?, ?)",
        (sha256, placement, datetime.now(UTC).isoformat(timespec="seconds"), how),
    )


def move_out(db: sqlite3.Connection, sha256: str, how: str | None = None) -> bool:
    """Move an inline item to a file. With `how`, record it as a manual decision. True if it moved."""
    row = db.execute("SELECT extension, storage, data FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None:
        raise KeyError(sha256)
    with db:
        if how:
            _record_manual(db, sha256, "file", how)
        if row["storage"] == "file":
            return False
        if hashlib.sha256(row["data"]).hexdigest() != sha256:
            raise ValueError(f"{sha256}: stored data does not match its hash; not moved")
        _write_external(external_path(sha256, row["extension"]), data=row["data"])
        db.execute("UPDATE media SET storage = 'file', data = NULL WHERE sha256 = ?", (sha256,))
    return True


def move_in(db: sqlite3.Connection, sha256: str, how: str | None = None) -> bool:
    """Move a file into SQLite. With `how`, record it as a manual decision. True if it moved."""
    row = db.execute("SELECT size, extension, storage, place FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None:
        raise KeyError(sha256)
    if row["storage"] == "file" and row["size"] > MAX_INLINE_BYTES:
        raise ValueError(f"{sha256}: {row['size']} bytes is over SQLite's 1 GB limit for one value")
    path = file_path(sha256, row["extension"], row["place"])
    with db:
        if how:
            _record_manual(db, sha256, "inline", how)
        if row["storage"] == "inline":
            return False
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise ValueError(f"{sha256}: file on disk does not match its hash; not moved")
        db.execute("UPDATE media SET storage = 'inline', data = ?, place = '' WHERE sha256 = ?", (data, sha256))
    path.unlink()  # only after the database holds it
    return True


def rebalance(db: sqlite3.Connection, rules: MediaSettings) -> tuple[int, int]:
    """Apply the current settings to every item without a manual placement. Returns (moved out, moved in)."""
    out = moved_in = 0
    rows = db.execute("SELECT sha256, size, mime, extension, storage FROM media").fetchall()
    for row in rows:
        if manual_placement(db, row["sha256"]):
            continue
        wanted = "file" if is_external(row["size"], row["extension"], row["mime"], rules) else "inline"
        if wanted == row["storage"]:
            continue
        if wanted == "file":
            out += move_out(db, row["sha256"])
        else:
            moved_in += move_in(db, row["sha256"])
    return out, moved_in


def stats(db: sqlite3.Connection) -> list[tuple[str, int, int]]:
    """(storage, count, total bytes) per storage kind."""
    return [
        (r[0], r[1], r[2] or 0)
        for r in db.execute("SELECT storage, count(*), sum(size) FROM media GROUP BY storage ORDER BY storage")
    ]


def select(
    db: sqlite3.Connection,
    extensions: list[str] | None = None,
    min_size: int | None = None,
    max_size: int | None = None,
) -> list[str]:
    """sha256 of the items matching every given filter."""
    query, params = "SELECT sha256 FROM media WHERE 1 = 1", []
    if extensions:
        query += f" AND extension IN ({','.join('?' * len(extensions))})"
        params += [e.lower() if e.startswith(".") else "." + e.lower() for e in extensions]
    if min_size is not None:
        query += " AND size >= ?"
        params.append(min_size)
    if max_size is not None:
        query += " AND size <= ?"
        params.append(max_size)
    return [r[0] for r in db.execute(query, params)]


def probe_stored(db: sqlite3.Connection, sha256: str) -> probe.Info | None:
    """Read the stored file's header and remember its facts in media_info. None if it is gone."""
    row = db.execute("SELECT size, extension, storage, data, place FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None:
        return None
    if row["storage"] == "inline":
        import io

        info = probe.probe_file(io.BytesIO(row["data"]), row["size"])
    else:
        path = file_path(sha256, row["extension"], row["place"])
        if not path.exists():
            return None
        with path.open("rb") as f:
            info = probe.probe_file(f, row["size"])
    db.execute(
        "INSERT OR REPLACE INTO media_info (sha256, format, codec, width, height, seconds, probed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            sha256,
            info.format,
            info.codec,
            info.width,
            info.height,
            info.seconds,
            datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )
    return info


def probe_missing(db: sqlite3.Connection) -> int:
    """Probe every stored item without facts (derived.sqlite new or deleted: it is rebuildable). Returns how many."""
    missing = [r[0] for r in db.execute("SELECT sha256 FROM media WHERE sha256 NOT IN (SELECT sha256 FROM media_info)")]
    for sha256 in missing:
        probe_stored(db, sha256)
    db.commit()
    return len(missing)


def verify(db: sqlite3.Connection, sha256: str) -> bool:
    """True if the stored content still hashes to `sha256` with the recorded size."""
    row = db.execute("SELECT size, extension, storage, data, place FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None:
        return False
    if row["storage"] == "inline":
        data = row["data"]
        return len(data) == row["size"] and hashlib.sha256(data).hexdigest() == sha256
    path = file_path(sha256, row["extension"], row["place"])
    if not path.exists():
        return False
    return _hash_file(path) == (sha256, row["size"])
