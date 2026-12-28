"""Importing a folder of pictures into the archive (D231, 40-PICTURES): each distinct file copied into the media store
once, one item per distinct content in the chat *Pictures*, with everything the folder said about it (its path, its
times, its EXIF) kept in its raw record, because the folder will not be there to ask again.

- The same folder again adds only what is new: a file already imported from the same path, with the same size and
  time, is not even read.
- The same bytes in another folder (or under another name) are the same picture: its record gets the second path, as
  a new version ("found in another folder too").
- A file whose bytes changed since (same path) is a new picture; the old one stays.
- kept never removes the folder's files: the Compare page does, on the user's word, once each is in kept.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core.progress import Progress
from kept.sources.pictures import exif, folder, records
from kept.store import archive, facts, ids, versions

BATCH = 100  # pictures per commit: a sync writing at the same time waits for one batch at most
SOURCE = "folder import"
ACCOUNT = "folders"  # its one source: every imported folder's files in one chat
TITLE = "Files from folders"
LISTED = 200  # files left out a look sends the page at most, the biggest first: the rest is counted


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def source_chat(db: sqlite3.Connection) -> int:
    """The chat *Pictures* (made when first needed; the caller commits)."""
    source_no = ids.account_source(db, "pictures", ACCOUNT)
    chat = records.chat_id(source_no)
    db.execute(
        "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'pictures', ?, '[]', ?, ?) "
        "ON CONFLICT (chat_id) DO NOTHING",
        (chat, TITLE, json.dumps({"@source": "pictures"}), _now()),
    )
    ids.container(db, chat, source_no)
    return chat


def known_paths(db: sqlite3.Connection, chat: int) -> dict[str, tuple[int, int]]:
    """Every path imported so far ("Photos/Trips/IMG_1.jpg", in lower case) -> (size, modified) it had."""
    found: dict[str, tuple[int, int]] = {}
    for (raw,) in db.execute("SELECT raw FROM latest_versions WHERE chat_id = ?", (chat,)):
        for p in json.loads(raw).get("paths") or []:
            found[p["path"].lower()] = (int(p.get("size") or 0), int(p.get("modified") or 0))
    return found


def look(
    db: sqlite3.Connection, root: Path, patterns: tuple[str, ...] = folder.PATTERNS, listed: int | None = LISTED
) -> dict[str, Any]:
    """A look into a folder, nothing written: its pictures, videos and documents with their sizes, how many were
    imported from there before (the same path, size and time), the folders they would be tagged with, and every file
    the patterns leave out (`listed`: at most that many, the biggest first; None: all)."""
    listing = folder.walk(root, patterns)
    chat = None
    row = db.execute("SELECT source_no FROM sources WHERE kind = 'pictures' AND account = ?", (ACCOUNT,)).fetchone()
    if row:
        chat = records.chat_id(row[0])
    known = known_paths(db, chat) if chat is not None else {}
    counts = {"photo": 0, "video": 0, "document": 0}
    folders: dict[str, int] = {}
    imported = 0
    for found in listing.files:
        counts[found.kind] += 1
        if known.get(f"{root.name}/{found.relative}".lower()) == (found.size, found.modified):
            imported += 1
        under = found.relative.rsplit("/", 1)[0] if "/" in found.relative else ""
        if under:
            folders[under] = folders.get(under, 0) + 1
    return {
        "folder": str(root),
        "pictures": counts["photo"],
        "videos": counts["video"],
        "documents": counts["document"],
        "bytes": listing.bytes,
        "imported_before": imported,
        "new": len(listing.files) - imported,
        "folders": [
            {"tag": f"folder:{name}", "files": n} for name, n in sorted(folders.items(), key=lambda i: i[0].lower())
        ],
        "skipped": dict(sorted(listing.skipped.items(), key=lambda i: -i[1])),
        "left_out": [
            {"path": path, "bytes": size}
            for path, size in sorted(listing.left_out, key=lambda f: -f[1])[: None if listed is None else listed]
        ],
        "left_out_count": len(listing.left_out),
        "patterns": list(patterns),
    }


class Importer:
    def __init__(
        self,
        db: sqlite3.Connection,
        root: Path,
        say: Callable[[str], None] = print,
        progress: Progress | None = None,
        patterns: tuple[str, ...] = folder.PATTERNS,
    ) -> None:
        self.db, self.root, self.say, self.progress, self.patterns = db, root, say, progress, patterns
        self.at = _now()
        self.counts: dict[str, int] = {}
        self.pending = 0

    def _count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def _tick(self) -> None:
        self.pending += 1
        if self.progress is not None:
            self.progress.update(1)
        if self.pending >= BATCH:
            self.db.commit()
            self.pending = 0

    def _path_entry(self, found: folder.Found) -> dict[str, Any]:
        under = found.relative.rsplit("/", 1)[0] if "/" in found.relative else ""
        return {
            "path": f"{self.root.name}/{found.relative}",
            "folder": under,
            "name": found.relative.rsplit("/", 1)[-1],
            "created": found.created,
            "modified": found.modified,
            "size": found.size,
            "import": self.at,
        }

    def _free_id(self, chat: int, at: int, sha256: str) -> int:
        number = records.message_id(at, sha256)
        while self.db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat, number)).fetchone():
            number += 1  # another picture of the same millisecond and bits: the next free one
        return number

    def record(self, raw: dict[str, Any], first: bool) -> None:
        """Keep a version of the picture (its first, or one with another path). The caller commits."""
        chat, mid, db = raw["chat_id"], raw["id"], self.db
        if first:
            db.execute(
                "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, first_seen_at) "
                "VALUES (?, ?, ?, '', 1, ?)",
                (chat, mid, raw["date"], self.at),
            )
            ids.item(db, chat, mid)
        latest = db.execute(
            "SELECT max(version_no) FROM message_versions WHERE chat_id = ? AND message_id = ?", (chat, mid)
        ).fetchone()[0]
        version_no = (latest or 0) + 1
        content = json.dumps(raw, ensure_ascii=False, sort_keys=True)
        db.execute(
            "INSERT INTO message_versions (chat_id, message_id, version_no, captured_at, edit_date, "
            "content_type, content_hash, text, source, raw) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
            (
                chat,
                mid,
                version_no,
                self.at,
                f"pictures.{raw['kind']}",
                hashlib.sha256(content.encode()).hexdigest(),
                records.index_text(raw)[0],
                SOURCE,
                json.dumps(raw, ensure_ascii=False),
            ),
        )
        versions.index(db, chat, mid, raw)
        facts.store(db, raw, version_no)

    def _one(self, chat: int, found: folder.Found, rules: Any) -> None:
        from kept.store import media

        entry = self._path_entry(found)
        stored = media.store(self.db, found.path, rules)
        key = records.key_of(stored.sha256)
        row = self.db.execute(
            "SELECT message_id FROM message_files WHERE chat_id = ? AND unique_id = ?", (chat, key)
        ).fetchone()
        if row:  # the same bytes, imported before: one picture, one more path
            raw = json.loads(
                self.db.execute(
                    "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, row[0])
                ).fetchone()[0]
            )
            if any(p["path"].lower() == entry["path"].lower() for p in raw.get("paths") or []):
                self._count("imported before")
                return
            raw["paths"] = [*raw["paths"], entry]
            raw["added"] = min(int(raw.get("added") or entry["created"]), entry["created"])
            self.record(raw, first=False)
            self._count("found in another folder too")
            return
        elsewhere = self.db.execute(  # in another chat already: a photo also sent in Telegram
            "SELECT 1 FROM message_files WHERE sha256 = ? AND chat_id != ? LIMIT 1", (stored.sha256, chat)
        ).fetchone()
        said = exif.of_file(found.path)
        taken = folder.taken(entry["path"], said)  # the imported folder's own name can date it too
        date = int(taken["at"]) if taken else found.created
        raw = {
            "@source": "pictures",
            "kind": found.kind,
            "chat_id": chat,
            "id": self._free_id(chat, date, stored.sha256),
            "date": date,
            "sha256": stored.sha256,
            "files": [
                {"key": key, "type": found.kind}
                | (
                    {"width": said["width"], "height": said["height"]}
                    if said.get("width") and said.get("height")
                    else {}
                )
            ],
            "paths": [entry],
            "added": found.created,
            "taken": taken,
            "said": said,
        }
        self.record(raw, first=True)
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, error, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, 'stored', ?, NULL, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO NOTHING",
            (
                chat,
                raw["id"],
                key,
                f"pictures.{found.kind}",
                found.size,
                self.db.execute("SELECT mime FROM media WHERE sha256 = ?", (stored.sha256,)).fetchone()[0],
                stored.sha256,
                self.at,
            ),
        )
        self._count({"video": "videos new", "document": "documents new"}.get(found.kind, "pictures new"))
        self._count("bytes stored", found.size)
        if elsewhere:
            self._count("also in a chat")
        if not taken:
            self._count("without a date taken")

    def _safely(self, chat: int, found: folder.Found, rules: Any) -> None:
        """One file, all or nothing: what failed halfway leaves no row behind (a savepoint), is said, and the rest goes
        on. A failure of the archive itself stops the import: what was committed stays, and the same import again
        goes on from there."""
        if not self.db.in_transaction:
            self.db.execute("BEGIN IMMEDIATE")  # as the archive's own writes begin: never a deferred transaction
        self.db.execute("SAVEPOINT picture")
        try:
            self._one(chat, found, rules)
        except sqlite3.Error:
            self.db.execute("ROLLBACK TO picture")
            raise
        except Exception as e:  # gone or locked meanwhile, unreadable: said, and the rest goes on
            self.db.execute("ROLLBACK TO picture")
            self._count("not readable")
            why = (e.strerror or str(e)) if isinstance(e, OSError) else f"{type(e).__name__}: {e}"
            self.say(f"not imported: {found.relative}: {why}")
        finally:
            self.db.execute("RELEASE picture")

    def run(self, listing: folder.Listing | None = None) -> dict[str, int]:
        """The whole folder, in batches; recorded in `imports` at the end. Returns what it did."""
        from kept.core import settings

        listing = listing or folder.walk(self.root, self.patterns)
        rules = settings.load().media
        chat = source_chat(self.db)
        self.db.commit()
        known = known_paths(self.db, chat)
        for found in listing.files:
            if known.get(f"{self.root.name}/{found.relative}".lower()) == (found.size, found.modified):
                self._count("imported before")  # the same path, size and time: not read again
            else:
                self._safely(chat, found, rules)
            self._tick()
        for path, _ in listing.left_out:  # the user: "report files that wasn't matched", to add their kinds
            self.say(f"left out: {path}")
        if listing.left_out:
            self._count("left out (no pattern takes them)", len(listing.left_out))
        self.db.execute(
            "INSERT INTO imports (source_no, file, generated_at, imported_at, counts) VALUES ("
            "(SELECT source_no FROM sources WHERE kind = 'pictures' AND account = ?), ?, ?, ?, ?)",
            (ACCOUNT, self.root.name, self.at, _now(), json.dumps(self.counts, ensure_ascii=False)),
        )
        self.db.commit()
        return self.counts


def run(
    root: Path, patterns: tuple[str, ...] = folder.PATTERNS, say: Callable[[str], None] | None = None
) -> dict[str, int]:
    """`kept pictures import FOLDER`: a folder into the archive, with a live bar like a sync's."""
    from kept.core import units

    say = say or print
    listing = folder.walk(root, patterns)
    say(f"{root.name}: {units.count(len(listing.files), 'file')}, {units.size(listing.bytes)}")
    progress = Progress(f"{TITLE} · {root.name}", total=len(listing.files), unit="files", phase="importing files")
    db = archive.connect()
    db.execute("PRAGMA busy_timeout = 30000")  # a sync may be writing
    try:
        counts = Importer(db, root, say, progress).run(listing)
    finally:
        progress.finish()
        db.close()
    return counts
