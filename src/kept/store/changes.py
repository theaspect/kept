"""Each chat's change counters (D171): whether a chat's derived results (copies, tag counts, similar pictures) are
still good is asked on every page, and counting the chat's rows to tell (its events, fingerprints and files by
status) cost as the chat is big: 823 of a page's 887 thousand SQLite steps in a chat of 20,000 messages
(tests/test_speed.py), some 60 ms a page in the biggest real chat. Triggers count the changes as they are written
instead, so asking is one row read.

- `chat_changes` (the archive): `firm`, a new version, a message's event (a deletion), a tag the user set or
  removed; `noise`, a file stored, failed or gone, a link captured: they change every second while a sync runs.
- `derived.fingerprint_changes`: a picture's fingerprint taken, changed or dropped (derived.sqlite has its own: a
  trigger writes in its own database only).

A counter's row starts at the time it is made, in milliseconds, then counts up: derived.sqlite deleted and made again
cannot give a chat a number it had before, so a result kept on disk with an older stamp (viewer-cache.sqlite) is
never taken for current.
"""

import sqlite3

_START = "CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)"  # now, in ms since 1970


def _bump(table: str, column: str, chat: str) -> str:
    return (
        f"INSERT INTO {table} (chat_id, {column}) VALUES ({chat}, {_START}) "
        f"ON CONFLICT (chat_id) DO UPDATE SET {column} = coalesce({column} + 1, {_START});"
    )


_TAGGED_CHAT = (
    "(SELECT CAST(c.external_id AS INTEGER) FROM registry_items i JOIN registry_containers c "
    "USING (container_id) WHERE i.item_id = NEW.item_id)"
)

MAIN = f"""CREATE TABLE chat_changes (      -- each chat's changes, counted by the triggers below (store/changes.py)
        chat_id     INTEGER PRIMARY KEY,
        firm        INTEGER,            -- NULL until the chat's first change of its kind
        noise       INTEGER
    );

CREATE TRIGGER chat_changed_version AFTER INSERT ON message_versions BEGIN
        {_bump("chat_changes", "firm", "NEW.chat_id")}
    END;

CREATE TRIGGER chat_changed_event AFTER INSERT ON message_events BEGIN
        {_bump("chat_changes", "firm", "NEW.chat_id")}
    END;

CREATE TRIGGER chat_changed_tag AFTER INSERT ON overlay_message_tags BEGIN
        {_bump("chat_changes", "firm", _TAGGED_CHAT)}
    END;

CREATE TRIGGER chat_changed_file AFTER INSERT ON message_files BEGIN
        {_bump("chat_changes", "noise", "NEW.chat_id")}
    END;

CREATE TRIGGER chat_changed_file_status AFTER UPDATE OF status ON message_files WHEN NEW.status IS NOT OLD.status BEGIN
        {_bump("chat_changes", "noise", "NEW.chat_id")}
    END;

CREATE TRIGGER chat_changed_file_gone AFTER DELETE ON message_files BEGIN
        {_bump("chat_changes", "noise", "OLD.chat_id")}
    END;

CREATE TRIGGER chat_changed_capture AFTER INSERT ON link_captures BEGIN
        {_bump("chat_changes", "noise", "NEW.chat_id")}
    END;
"""

DERIVED = f"""CREATE TABLE IF NOT EXISTS derived.fingerprint_changes (  -- store/changes.py
        chat_id     INTEGER PRIMARY KEY,
        firm        INTEGER NOT NULL
    );

CREATE TRIGGER IF NOT EXISTS derived.fingerprint_taken AFTER INSERT ON picture_fingerprints
    WHEN NEW.fingerprint IS NOT NULL BEGIN
        {_bump("fingerprint_changes", "firm", "NEW.chat_id")}
    END;

CREATE TRIGGER IF NOT EXISTS derived.fingerprint_changed AFTER UPDATE OF fingerprint ON picture_fingerprints
    WHEN NEW.fingerprint IS NOT OLD.fingerprint BEGIN
        {_bump("fingerprint_changes", "firm", "NEW.chat_id")}
    END;

CREATE TRIGGER IF NOT EXISTS derived.fingerprint_dropped AFTER DELETE ON picture_fingerprints
    WHEN OLD.fingerprint IS NOT NULL BEGIN
        {_bump("fingerprint_changes", "firm", "OLD.chat_id")}
    END;
"""


def of(db: sqlite3.Connection, chat_id: int) -> tuple:
    """(firm, noise, fingerprints) of a chat: None where nothing was counted yet (or derived.sqlite is not there: a
    reader attaches only the files that exist)."""
    firm, noise = db.execute("SELECT firm, noise FROM chat_changes WHERE chat_id = ?", (chat_id,)).fetchone() or (
        None,
        None,
    )
    try:
        row = db.execute("SELECT firm FROM derived.fingerprint_changes WHERE chat_id = ?", (chat_id,)).fetchone()
    except sqlite3.OperationalError:
        row = None
    return firm, noise, row[0] if row else None
