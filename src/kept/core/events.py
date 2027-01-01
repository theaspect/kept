"""The event bus between kept's processes (Q315, Q316, D262). A job, a command or serve's own page posts what changed
(`kept/chat/changed` {chat, what}, `kept/run/ended` {run, job, exit_code}) once its change is committed; serve reads
what is new, four times a second, and hands it to its handlers (plugpoints' Events: the modules' `event.handler`
services and those subscribed while running, the pages' streams among them, /api/events).

The events are rows of scratch/events.sqlite, a file of their own: the archive's write lock is held for long by a
sync, and an event must never wait for it. Every process writes with one short commit; serve alone reads and trims.
The file is local (SQLite's WAL needs it): serve and its jobs run on the same PC. An event is a fact, not the state:
whoever hears one reads the state again, and one missed (kept was stopped) is only a later refresh."""

import json
import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import plugpoints
from kept.core import config, registry, waiting

log = logging.getLogger(__name__)

FILE = "events.sqlite"
LOOK_SECONDS = 0.25  # serve's look for new events
KEEP = timedelta(hours=1)  # a page away longer than this reads everything again (a gap)
TRIM_SECONDS = 600
BATCH = 1000  # events read at once; more: read again at once

EVENTS = plugpoints.Events(registry.REGISTRY)  # serve's handlers
ID, AT = "event.id", "event.at"  # each event's number and time, among the properties serve hands on


def path() -> Path:
    return config.scratch_dir() / FILE


def _open(tries: int = 5) -> sqlite3.Connection:
    """The file, made when missing. Several processes open it at once (serve's reader, a job, a page's stream):
    one setting it up may find it locked for a moment, and tries again, a bounded number of times. A connection
    that failed is closed at once: left to the garbage collector, it held the file (85-BUG-PATTERNS 2)."""
    config.scratch_dir().mkdir(parents=True, exist_ok=True)
    for attempt in range(tries):
        db = sqlite3.connect(path(), timeout=2, isolation_level=None, check_same_thread=False)
        try:
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                db.execute("PRAGMA journal_mode = WAL")
            db.execute("PRAGMA synchronous = NORMAL")  # an event lost to a power cut is only a later refresh
            db.execute(  # AUTOINCREMENT: a number is never given twice, even after the trim emptied the table
                "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, "
                "properties TEXT NOT NULL, at TEXT NOT NULL)"
            )
            return db
        except sqlite3.OperationalError:
            db.close()
            if attempt == tries - 1:
                raise
            time.sleep(waiting.jittered(0.05))
    raise AssertionError("unreachable")  # the loop returns or raises


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def post(topic: str, **properties: Any) -> int | None:
    """Tell serve (and through it every open page) what changed: after the change is committed, never inside its
    transaction. The event's number, or None when it could not be written (logged; the poster goes on). The file is
    opened for each event (a few milliseconds; events are rare): a connection kept open would hold the data folder."""
    plugpoints.Event(topic, properties)  # a malformed topic is a mistake in the code: said at once
    said = json.dumps(properties, sort_keys=True)
    try:
        db = _open()
    except sqlite3.Error as e:
        log.warning("events: %s not told: %s", topic, e)
        return None
    try:
        return db.execute(
            "INSERT INTO events (topic, properties, at) VALUES (?, ?, ?)", (topic, said, _now())
        ).lastrowid
    except sqlite3.Error as e:
        log.warning("events: %s not told: %s", topic, e)
        return None
    finally:
        db.close()


def _event(row: sqlite3.Row | tuple) -> plugpoints.Event:
    number, topic, properties, at = row
    return plugpoints.Event(topic, {**json.loads(properties), ID: number, AT: at})


def since(after: int, limit: int = BATCH) -> list[plugpoints.Event]:
    """The events after that number, oldest first (a page catching up)."""
    if not path().exists():
        return []
    db = _open()
    try:
        rows = db.execute(
            "SELECT id, topic, properties, at FROM events WHERE id > ? ORDER BY id LIMIT ?", (after, limit)
        ).fetchall()
    finally:
        db.close()
    return [_event(r) for r in rows]


def bounds() -> tuple[int, int]:
    """(the oldest number kept, the last number given); (0, 0) before the first event. A page whose last is older
    than the oldest kept missed some: it reads everything again."""
    if not path().exists():
        return 0, 0
    db = _open()
    try:
        oldest = db.execute("SELECT min(id) FROM events").fetchone()[0] or 0
        given = db.execute("SELECT seq FROM sqlite_sequence WHERE name = 'events'").fetchone()
    finally:
        db.close()
    return oldest, given[0] if given else 0


class Reader(threading.Thread):
    """In serve: looks for new events four times a second (SQLite's data_version says whether anyone wrote, without
    reading the table) and hands them to EVENTS; trims those older than KEEP."""

    def __init__(self) -> None:
        super().__init__(name="events", daemon=True)
        self.stopping = threading.Event()
        self.last = bounds()[1]  # from now: what came before serve started is not told again
        self._version: int | None = None
        self._trimmed = 0.0

    def stop(self) -> None:
        self.stopping.set()
        self.join(timeout=5)

    def run(self) -> None:
        db = None
        while not self.stopping.is_set():
            try:
                if db is None:
                    db = _open()
                self.look(db)
            except sqlite3.Error as e:
                log.warning("events: reading them failed, looking again: %s", e)
                if db is not None:
                    db.close()
                db, self._version = None, None
            self.stopping.wait(waiting.jittered(LOOK_SECONDS, 0.2))
        if db is not None:
            db.close()

    def look(self, db: sqlite3.Connection) -> int:
        """Hand on what is new; how many."""
        if time.monotonic() - self._trimmed > TRIM_SECONDS:
            self._trimmed = time.monotonic()
            cutoff = (datetime.now(UTC) - KEEP).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            db.execute("DELETE FROM events WHERE at < ?", (cutoff,))
        version = db.execute("PRAGMA data_version").fetchone()[0]
        if version == self._version:
            return 0
        rows = db.execute(
            "SELECT id, topic, properties, at FROM events WHERE id > ? ORDER BY id LIMIT ?", (self.last, BATCH)
        ).fetchall()
        self._version = version if len(rows) < BATCH else None  # a full batch: more may wait, look again
        for row in rows:
            self.last = row[0]
            try:
                event = _event(row)
            except (ValueError, TypeError) as e:  # a row no kept wrote: passed over, said once
                log.warning("events: event %s cannot be read, passed over: %s", row[0], e)
                continue
            EVENTS.send(event)
        return len(rows)
