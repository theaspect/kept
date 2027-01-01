"""The archive read for one request or one command (lean core item 17b, D162): a read-only connection with the
databases beside it, and what every reader asks of it (a chat's container id and title, a person's name). The
viewer's Archive draws on it; `kept status` and `kept errors list` read through it.

Its connections are kept open between readers (D166, the user: "is it possible to cache messages? we could have
settings for it"): a request takes one from the pool and gives it back, so SQLite's page cache and the memory map of
the file stay warm instead of starting cold with every page. A pooled connection still sees every write: SQLite
checks at each read whether the file changed. How much memory: Settings, Viewer, "Memory for reading the archive"
(`viewer.read_memory_mb`): each database file (the archive, the media, the derived results with the search index by
meaning) mapped up to that much. Mapped pages are Windows' own file cache, shared by the connections and given up
under memory pressure; each connection's own page cache stays small (CACHE_KIB): that memory nothing reclaims."""

import sqlite3
import threading
from pathlib import Path

from kept.store import archive, ids, items, tags

IDLE = 8  # connections kept open at most per archive: the viewer's requests at once, about
CACHE_KIB = 16 << 10  # each kept connection's own page cache
SCHEMAS = ("main", "media_db", "derived")  # the archive and the databases beside it (archive._attach), and below
POOLED: bool = False  # serve turns it on (viewer.serve); a command reads once, and tests' archives must be let go of
_pool: dict[str, list[sqlite3.Connection]] = {}
_pool_lock = threading.Lock()


def _open(path: Path) -> sqlite3.Connection:
    """A read connection to the archive at `path`: one given back earlier, or a new one."""
    key = str(path)
    with _pool_lock:
        idle = _pool.get(key)
        if POOLED and idle:
            return idle.pop()
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, check_same_thread=False)
    db.row_factory = sqlite3.Row
    archive._attach(db, readonly=True)  # media.sqlite and derived.sqlite beside it (D066)
    tags.install(db)
    memory = _memory_mb() if POOLED else 0  # mapping the file costs at each connection: worth it on kept ones only
    if memory > 0:  # the search index by meaning read through the map: 1.8 s -> 0.5 s on 300,000 vectors
        for schema in (*SCHEMAS, *(alias for alias, file in archive.own_files() if file.exists())):
            db.execute(f"PRAGMA {schema}.mmap_size = {memory << 20}")
            db.execute(f"PRAGMA {schema}.cache_size = -{CACHE_KIB}")
    return db


def _give_back(path: Path, db: sqlite3.Connection) -> None:
    if not POOLED:
        db.close()
        return
    if db.in_transaction:
        db.rollback()
    with _pool_lock:
        idle = _pool.setdefault(str(path), [])
        if len(idle) < IDLE:
            idle.append(db)
            return
    db.close()


def close_all() -> None:
    """Every pooled connection closed (serve ending; a test's archive going away)."""
    with _pool_lock:
        found = [db for idle in _pool.values() for db in idle]
        _pool.clear()
    for db in found:
        db.close()


def _memory_mb() -> int:
    from kept.core import settings

    try:
        return max(0, int(settings.load().viewer.read_memory_mb))
    except Exception:  # settings unreadable: SQLite's own small cache, as before
        return 0


class Reader:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.db = _open(self.path)
        self._titles: dict[int, str] | None = None
        self._usernames: dict[int, str] | None = None
        self._boxes: dict[int, int] | None = None
        self._items: dict[tuple[int, int], int | None] = {}  # (chat, message) -> item id, as asked or preloaded

    def box(self, chat_id: int | None) -> int | None:
        """The chat's container id (D111)."""
        if self._boxes is None:
            self._boxes = ids.containers(self.db)
        return self._boxes.get(chat_id) if chat_id is not None else None

    def item_id(self, chat_id: int, message_id: int) -> int | None:
        """The message's item id (D111): its page is /message/<it>."""
        if (chat_id, message_id) not in self._items:
            self.preload_items(chat_id, [message_id])
        return self._items[(chat_id, message_id)]

    def preload_items(self, chat_id: int, message_ids: list[int]) -> None:
        """The item ids of a page's messages in one query: each card asked for its own, twice (200 queries for a page
        of 100, 85-BUG-PATTERNS 10)."""
        wanted = [m for m in message_ids if (chat_id, m) not in self._items]
        if not wanted:
            return
        box = self.box(chat_id)
        found = ids.known(self.db, box, wanted) if box is not None else {}
        self._items.update(((chat_id, m), found.get(m)) for m in wanted)

    def close(self) -> None:
        """Given back to the pool, open for the next reader."""
        _give_back(self.path, self.db)

    def chat_title(self, chat_id: int | None) -> str | None:
        if self._titles is None:
            self._titles = {r["chat_id"]: r["title"] for r in self.db.execute("SELECT chat_id, title FROM chats")}
        return self._titles.get(chat_id) if chat_id is not None else None

    def username(self, chat_id: int) -> str:
        """A public channel's or group's username (D200), '' for any other chat: read once, as the titles."""
        if self._usernames is None:
            self._usernames = dict(self.db.execute("SELECT chat_id, username FROM chat_usernames").fetchall())
        return self._usernames.get(chat_id, "")

    def user_name(self, user_id: int | None) -> str | None:
        row = self.db.execute(
            "SELECT first_name, last_name, username FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return items.person_name(row["first_name"], row["last_name"], row["username"]) if row else None
