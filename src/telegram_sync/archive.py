"""The archive database, output/archive.sqlite: schema versions and connections (D005, D009).

Schema changes are appended to MIGRATIONS and applied in order; PRAGMA user_version records how many ran. Never edit
a migration that has shipped: add a new one.
"""

import sqlite3

from . import config

MIGRATIONS: list[str] = [
    # 1: the chat list, a cache of Telegram's current state (overwritten by `chats --refresh`; not the raw layer)
    """
    CREATE TABLE chats (
        chat_id     INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,          -- saved, private, group, supergroup, channel, secret
        title       TEXT NOT NULL,
        lists       TEXT NOT NULL,          -- JSON array: "main", "archive", folder names
        raw         TEXT NOT NULL,          -- TDLib's chat object (JSON)
        fetched_at  TEXT NOT NULL           -- UTC, ISO 8601
    );
    CREATE TABLE meta (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
]


def path():
    return config.OUTPUT_DIR / "archive.sqlite"


def connect() -> sqlite3.Connection:
    """Open (creating if needed) and migrate the archive."""
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path())
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA foreign_keys = ON")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        with db:
            db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
    return db


def exists() -> bool:
    return path().exists()
