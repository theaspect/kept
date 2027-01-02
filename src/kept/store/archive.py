"""The archive database: its schema, upgrades and connections (D005, D009, D066).

Three files, one database (D066): `backup/archive.sqlite` holds what cannot be made again (the sources' raw data,
the user's overlay, settings, job runs); `backup/media.sqlite` (attached as `media_db`) the small media files,
static and keyed by hash; `rebuildable/derived.sqlite` (attached as `derived`) what is computed (facts, the
full-text index, fingerprints, probes, text read in pictures, descriptions, transcripts, vectors). Every connection
attaches both, so queries name tables without their file.

The schema constants are the *current* schema, at SCHEMA_VERSION: a new archive is made at once from them. An older
archive is brought to it by `kept.upgrade` (the transitions in `kept.transitional`, after a backup to
rebuildable/before-upgrade/, D064, 70-RELEASES) before anything opens it; `connect()` refuses an archive at another
version, untouched. A schema change edits the constants, bumps SCHEMA_VERSION and adds the transition to it.
"""

import json
import logging
import re
import shutil
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from kept.core import config, dataflow, registry, units
from kept.store import changes, originals, places, projections

log = logging.getLogger("kept.archive")
BACKUPS_KEPT = 2  # the archive's copies before upgrades: the last two (Q273)
MEDIA_FILE, DERIVED_FILE = "media.sqlite", "derived.sqlite"
COSTLY_FILE = "projections.sqlite"  # costly/: projections, their texts and history (D254)
SCHEMA_VERSION = 68  # the current schema: a new archive is made at it; kept.upgrade brings an older one here


# its point (D218): each module's own tables and their statements (Q117)
TABLES = registry.declare(registry.Point("kept.tables", registry.Tables))


class ArchiveError(Exception):
    """The archive cannot be opened safely by this version: the reason, and what to do."""


# The archive file: the sources' raw data (append-only: D009, D015), the user's overlay, settings, job runs.
MAIN_SCHEMA = (
    """
CREATE TABLE chats (
        chat_id     INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,          -- saved, private, group, supergroup, channel, secret
        title       TEXT NOT NULL,
        lists       TEXT NOT NULL,          -- JSON array: "main", "archive", folder names
        raw         TEXT NOT NULL,          -- TDLib's chat object (JSON)
        fetched_at  TEXT NOT NULL           -- UTC, ISO 8601
    );

CREATE TABLE chat_usernames (          -- a public channel's or group's @username (D200): its posts' public links
        chat_id     INTEGER PRIMARY KEY,
        username    TEXT NOT NULL           -- its first active username, without '@'
    );

CREATE TABLE meta (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

CREATE TABLE messages (                 -- identity: what never changes about a message
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        date            INTEGER NOT NULL,   -- sent, Unix time
        sender_id       TEXT NOT NULL,      -- "user:<id>" or "chat:<id>"
        is_outgoing     INTEGER NOT NULL,
        media_album_id  INTEGER NOT NULL DEFAULT 0,
        first_seen_at   TEXT NOT NULL,      -- UTC, when we first archived it
        origin_time     INTEGER NOT NULL DEFAULT 0,  -- a forward's original's time, Unix (0: not a forward)
        place           INTEGER,            -- the time it stands at: its own, or its original's (store/places.py)
        PRIMARY KEY (chat_id, message_id)
    );

CREATE TABLE message_versions (         -- one row per distinct content; never updated or deleted
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        version_no      INTEGER NOT NULL,   -- 1, 2, ... per message
        captured_at     TEXT NOT NULL,      -- UTC, when we saw this content
        edit_date       INTEGER NOT NULL,   -- Telegram's last edit time at capture (0 = never edited); unchanged
                                            -- edit_date with new content = filled in by Telegram (a preview)
        content_type    TEXT NOT NULL,      -- messageText, messagePhoto, ...
        content_hash    TEXT NOT NULL,      -- SHA-256 of the canonical content (its source's canonical form)
        text            TEXT NOT NULL,      -- plain text and caption, for search
        source          TEXT NOT NULL,      -- history, update, recheck
        raw             TEXT NOT NULL,      -- the full TDLib message as received (JSON)
        UNIQUE (chat_id, message_id, version_no),
        FOREIGN KEY (chat_id, message_id) REFERENCES messages (chat_id, message_id)
    );

CREATE TABLE message_states (           -- reactions, tags, views, pinned: snapshots when they change
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        captured_at     TEXT NOT NULL,
        state_hash      TEXT NOT NULL,
        state           TEXT NOT NULL,      -- JSON: is_pinned, interaction_info
        FOREIGN KEY (chat_id, message_id) REFERENCES messages (chat_id, message_id)
    );

CREATE TABLE message_events (           -- deletions and other facts about a message; never removed
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        event           TEXT NOT NULL,      -- deleted (seen from Telegram), deleted_by_cleanup
        at              TEXT NOT NULL,
        details         TEXT NOT NULL DEFAULT '{}',
        FOREIGN KEY (chat_id, message_id) REFERENCES messages (chat_id, message_id)
    );

CREATE TABLE link_captures (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        url         TEXT NOT NULL,          -- the URL asked about (for a mirror: the mirror URL)
        kind        TEXT NOT NULL,          -- instant_view, link_preview, mirror_preview
        source_url  TEXT NOT NULL,          -- the link as it appears in the message
        captured_at TEXT NOT NULL,
        status      TEXT NOT NULL CHECK (status IN ('ok', 'unavailable', 'error')),
        detail      TEXT NOT NULL DEFAULT '',  -- error code and message, or a note
        raw         TEXT,                   -- TDLib's answer (JSON) when ok
        FOREIGN KEY (chat_id, message_id) REFERENCES messages (chat_id, message_id)
    );

CREATE TABLE users (
        user_id     INTEGER PRIMARY KEY,
        first_name  TEXT NOT NULL,
        last_name   TEXT NOT NULL,
        username    TEXT NOT NULL,          -- first active @username, or ''
        raw         TEXT NOT NULL,          -- TDLib's user object without phone_number and status
        fetched_at  TEXT NOT NULL
    );

CREATE TABLE forward_origins (
        id                  INTEGER PRIMARY KEY,
        chat_id             INTEGER NOT NULL,       -- the archived (forwarded) message
        message_id          INTEGER NOT NULL,
        origin_chat_id      INTEGER NOT NULL,       -- the original
        origin_message_id   INTEGER NOT NULL,
        status              TEXT NOT NULL CHECK (status IN ('exists', 'deleted', 'inaccessible')),
        link                TEXT NOT NULL DEFAULT '',  -- t.me link from getMessageLink, when it exists
        checked_at          TEXT NOT NULL
    , state TEXT NOT NULL DEFAULT '{}');

CREATE TABLE download_recoveries (
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        unique_id       TEXT NOT NULL,
        role            TEXT NOT NULL,
        error           TEXT NOT NULL,      -- the last error before it worked
        failed_at       TEXT NOT NULL,
        recovered_at    TEXT NOT NULL
    );

CREATE TABLE sources (                  -- one account or import of a source kind (D060, D111)
        source_no   INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,          -- its adapter: "telegram"
        account     TEXT,                   -- the account (Telegram: the user's own id); NULL until known
        added_at    TEXT NOT NULL
    );

CREATE TABLE registry_containers (      -- stable container ids (D111): given once, never rebuilt nor reused
        container_id INTEGER PRIMARY KEY,
        source_no   INTEGER NOT NULL,
        external_id TEXT NOT NULL,          -- the source's own id (Telegram: the chat id)
        UNIQUE (source_no, external_id)
    );

CREATE TABLE registry_items (           -- stable item ids (D111)
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        external_id TEXT NOT NULL,          -- the source's own id in the container (Telegram: the message id)
        sort_key    INTEGER NOT NULL,       -- the source's order in the container (Telegram: the message id; Q122)
        UNIQUE (container_id, external_id)
    );

CREATE TABLE imports (                  -- each export imported (D115): the file, and when its source made it
        import_id   INTEGER PRIMARY KEY,
        source_no   INTEGER NOT NULL,
        file        TEXT NOT NULL,          -- its file name (not where it was)
        generated_at TEXT NOT NULL,         -- when the source made it (X: archiveInfo.generationDate), UTC ISO
        imported_at TEXT NOT NULL,
        counts      TEXT NOT NULL           -- JSON: what it held, by kind
    );

CREATE TABLE import_items (             -- which exports held each item: the first and last by their own dates
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        first_seen  TEXT NOT NULL,          -- the oldest export (generated_at) that held it
        last_seen   TEXT NOT NULL,          -- the newest: older than the source's newest export, it was dropped there
        PRIMARY KEY (chat_id, message_id)
    );

CREATE TABLE overlay_blocks (
        block_id    INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        anchor_item INTEGER NOT NULL,       -- where the block stands in the timeline: where it was dropped
        updated_at  TEXT NOT NULL
    );

CREATE TABLE overlay_block_members (
        item_id     INTEGER PRIMARY KEY,    -- an item is in one manual block at most
        container_id INTEGER NOT NULL,
        block_id    INTEGER NOT NULL,
        position    INTEGER NOT NULL        -- reading order inside the block
    );

CREATE TABLE overlay_separations (
        container_id INTEGER NOT NULL,
        before_item INTEGER NOT NULL,
        after_item  INTEGER NOT NULL,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (container_id, before_item, after_item)
    );

CREATE TABLE overlay_block_log (
        id          INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        at          TEXT NOT NULL,
        how         TEXT NOT NULL,          -- viewer, command line
        action      TEXT NOT NULL,          -- join, detach, break, undo
        request     TEXT NOT NULL,          -- the viewer's request as sent (Telegram's ids)
        before      TEXT NOT NULL,          -- the chat's block state (JSON, in item ids) before and after the change
        after       TEXT NOT NULL,
        undone_by   INTEGER                 -- the undo entry that reverted this one
    );

CREATE TABLE sync_coverage (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        low_id      INTEGER NOT NULL,       -- oldest message id the run went through
        high_id     INTEGER NOT NULL,       -- newest
        to_start    INTEGER NOT NULL DEFAULT 0,  -- it reached the chat's first message
        at_newest   INTEGER NOT NULL DEFAULT 0,  -- it started at the newest message of its time
        finished    INTEGER NOT NULL DEFAULT 0,  -- 0: interrupted (or still running)
        started_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );

CREATE TABLE overlay_unduplicated (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        decided_at  TEXT NOT NULL
    );

CREATE TABLE overlay_message_view (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        collapsed   INTEGER,                -- NULL: the default (newer duplicates collapsed); 0 or 1: chosen
        hidden      INTEGER NOT NULL DEFAULT 0,  -- hidden inside its group
        decided_at  TEXT NOT NULL
    );

CREATE TABLE overlay_settings (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,          -- 'section.field', e.g. 'transcripts.whisper_batch'
        value       TEXT,                   -- JSON; NULL: back to settings.toml or the default
        set_at      TEXT NOT NULL,          -- UTC, ISO 8601
        how         TEXT NOT NULL           -- e.g. "settings page"
    );

CREATE TABLE overlay_message_tags (
        id          INTEGER PRIMARY KEY,
        item_id     INTEGER NOT NULL,
        tag         TEXT NOT NULL,          -- tags.normalize(): lower case, no '#', no spaces or commas
        added       INTEGER NOT NULL CHECK (added IN (0, 1)),  -- 1 added, 0 removed
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );

CREATE TABLE overlay_chat_settings (
        id          INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        name        TEXT NOT NULL,
        value       TEXT NOT NULL,
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );

CREATE TABLE job_runs (
        id              INTEGER PRIMARY KEY,
        job             TEXT NOT NULL,          -- sync, links, work, ocr, transcribe, verify, rebalance, chats
        argv            TEXT NOT NULL,          -- JSON: the command line
        how             TEXT NOT NULL,          -- "command line", "web page", later "schedule"
        pid             INTEGER,
        started_at      TEXT NOT NULL,
        finished_at     TEXT,
        exit_code       INTEGER,                -- 0 done, 130 stopped, 1 failed, -1 ended without saying
        log             TEXT NOT NULL DEFAULT '',  -- logs/jobs/<id>.log for a run started from the page
        stop_requested  INTEGER NOT NULL DEFAULT 0
    );

CREATE TABLE job_queue (                -- jobs waiting for a resource another run holds (D081), in `place` order
        id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- its number, never given twice (the user: "job numbers should be continious and permanent")
        place       REAL NOT NULL,          -- its place in line: a paused run goes first (below the smallest)
        job         TEXT NOT NULL,          -- a job of jobs.JOBS
        params      TEXT NOT NULL,          -- JSON: the job's parameters, as the Jobs page sends them
        how         TEXT NOT NULL,          -- "web page", "schedule"
        queued_at   TEXT NOT NULL           -- UTC
    );

CREATE TABLE job_schedules (
        id              INTEGER PRIMARY KEY,
        job             TEXT NOT NULL,          -- a job of jobs.JOBS
        params          TEXT NOT NULL,          -- JSON: the job's parameters, as the Jobs page sends them
        every_minutes   INTEGER NOT NULL,
        enabled         INTEGER NOT NULL DEFAULT 1,
        last_run_at     TEXT,
        next_run_at     TEXT NOT NULL,          -- UTC; a past one runs at the next tick (missed while off)
        created_at      TEXT NOT NULL
    );

CREATE TABLE "message_files" (
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        unique_id       TEXT NOT NULL,
        role            TEXT NOT NULL,
        size            INTEGER NOT NULL,
        mime            TEXT NOT NULL,
        tdlib_file_id   INTEGER NOT NULL,
        status          TEXT NOT NULL CHECK (status IN ('pending', 'stored', 'failed', 'gone')),
        sha256          TEXT,
        error           TEXT,
        updated_at      TEXT NOT NULL,
        remote_id       TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (chat_id, message_id, unique_id)
    );

CREATE TABLE "chat_photos" (
        chat_id     INTEGER PRIMARY KEY,
        unique_id   TEXT NOT NULL,
        sha256      TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );

CREATE TABLE "user_photos" (
        user_id     INTEGER PRIMARY KEY,
        unique_id   TEXT NOT NULL,
        sha256      TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );

CREATE TABLE "overlay_media_placement" (
        id          INTEGER PRIMARY KEY,
        sha256      TEXT NOT NULL,
        placement   TEXT NOT NULL CHECK (placement IN ('inline', 'file')),
        decided_at  TEXT NOT NULL,          -- UTC, ISO 8601
        how         TEXT NOT NULL           -- e.g. "command line: media move-out"
    );

CREATE TABLE overlay_people (           -- the user's word on a person (D144): its latest row wins
        id          INTEGER PRIMARY KEY,
        person      TEXT NOT NULL,          -- its key: "p" and 12 hex digits, made when the user first names, hides
                                            -- or merges a group of faces
        name        TEXT NOT NULL DEFAULT '',
        hidden      INTEGER NOT NULL DEFAULT 0,
        merged_into TEXT,                   -- set: this person is now that one
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );

CREATE TABLE overlay_face_people (      -- a face put with a person, or taken out of every one (D144): its latest row wins
        id          INTEGER PRIMARY KEY,
        sha256      TEXT NOT NULL,          -- the face: its picture,
        n           INTEGER NOT NULL,       -- and its place among the picture's faces, left to right
        person      TEXT,                   -- NULL: no one's (taken out)
        at          TEXT NOT NULL,
        how         TEXT NOT NULL
    );

CREATE INDEX messages_by_date ON messages (chat_id, date);

CREATE INDEX messages_in_time ON messages (date, chat_id, message_id);

CREATE INDEX message_states_by_message ON message_states (chat_id, message_id, id);

CREATE INDEX message_events_by_message ON message_events (chat_id, message_id);

CREATE INDEX link_captures_by_url ON link_captures (url, kind, status);

CREATE INDEX link_captures_by_message ON link_captures (chat_id, message_id);
CREATE INDEX link_captures_by_source ON link_captures (source_url, kind);

CREATE INDEX forward_origins_by_origin ON forward_origins (origin_chat_id, origin_message_id, id);

CREATE INDEX registry_items_in_order ON registry_items (container_id, sort_key);

CREATE INDEX overlay_blocks_by_chat ON overlay_blocks (container_id);

CREATE INDEX overlay_block_members_by_block ON overlay_block_members (block_id, position);

CREATE INDEX overlay_block_log_by_chat ON overlay_block_log (container_id, id);

CREATE INDEX sync_coverage_by_chat ON sync_coverage (chat_id, low_id);

CREATE INDEX overlay_settings_by_name ON overlay_settings (name, id);

CREATE INDEX overlay_message_tags_by_message ON overlay_message_tags (item_id, tag, id);

CREATE INDEX overlay_chat_settings_by_chat ON overlay_chat_settings (container_id, name, id);

CREATE INDEX job_runs_open ON job_runs (finished_at, id);

CREATE INDEX message_files_pending ON message_files (status, chat_id);

CREATE INDEX message_files_by_unique_id ON message_files (unique_id, status);

-- the same picture elsewhere (D235)
CREATE INDEX message_files_by_content ON message_files (sha256, status);

CREATE INDEX overlay_media_placement_sha ON overlay_media_placement (sha256, id);

CREATE INDEX overlay_people_by_person ON overlay_people (person, id);

CREATE INDEX overlay_face_people_by_face ON overlay_face_people (sha256, n, id);

CREATE VIEW latest_versions AS
        SELECT v.* FROM message_versions v
        WHERE v.version_no = (SELECT max(version_no) FROM message_versions
                              WHERE chat_id = v.chat_id AND message_id = v.message_id);

CREATE VIEW container_keys AS           -- the old keys, kept as the mapping (D111): every source's chat ids
        SELECT c.container_id, CAST(c.external_id AS INTEGER) AS chat_id FROM registry_containers c;

CREATE VIEW item_keys AS                -- and its message ids
        SELECT i.item_id, i.container_id, k.chat_id, CAST(i.external_id AS INTEGER) AS message_id, i.sort_key
        FROM registry_items i JOIN container_keys k USING (container_id);

CREATE VIEW block_members AS
        SELECT k.chat_id, k.message_id, b.block_id, b.position FROM overlay_block_members b
        JOIN item_keys k USING (item_id);

CREATE VIEW message_tags AS
        SELECT k.chat_id, k.message_id, o.tag FROM overlay_message_tags o JOIN item_keys k USING (item_id)
        WHERE o.added = 1 AND o.id = (SELECT max(id) FROM overlay_message_tags WHERE item_id = o.item_id
                                      AND tag = o.tag);

CREATE VIEW chat_settings AS
        SELECT k.chat_id, o.name, o.value FROM overlay_chat_settings o JOIN container_keys k USING (container_id)
        WHERE o.id = (SELECT max(id) FROM overlay_chat_settings WHERE container_id = o.container_id
                      AND name = o.name);
"""
    + f"""
{places.TABLE}

{places.INDEXES}

{places.TRIGGER}

{originals.TABLE}

{changes.MAIN}"""
)

# media.sqlite: small media files inline, keyed by SHA-256 (D013, D066).
MEDIA_SCHEMA = """
CREATE TABLE media_db.media (
        sha256      TEXT PRIMARY KEY,
        size        INTEGER NOT NULL,
        mime        TEXT NOT NULL,
        extension   TEXT NOT NULL,          -- with the dot, lower case; part of the file name on disk
        storage     TEXT NOT NULL CHECK (storage IN ('inline', 'file')),
        data        BLOB,                   -- the content when inline, else NULL
        created_at  TEXT NOT NULL,
        place       TEXT NOT NULL DEFAULT '',  -- a file beside it: '' here, else the other disk's folder (D256)
        CHECK ((storage = 'inline') = (data IS NOT NULL))
    );
CREATE INDEX media_db.media_by_place ON media (place) WHERE place != '';
-- the files on this PC, their count and bytes read from the index alone (archive 67: the table's rows walk an inline
-- file's overflow pages to reach place)
CREATE INDEX media_db.media_here ON media (created_at, size) WHERE storage = 'file' AND place = '';
"""

# derived.sqlite: computed, made again when lost (D066). The core's tables; each module adds its own (D101: the
# `schema` of its manifest, derived_scripts()).
DERIVED_SCHEMA = """
CREATE TABLE derived.media_info (
        sha256      TEXT PRIMARY KEY,
        format      TEXT NOT NULL,
        codec       TEXT NOT NULL,
        width       INTEGER NOT NULL,
        height      INTEGER NOT NULL,
        seconds     REAL NOT NULL,
        probed_at   TEXT NOT NULL
    );

CREATE TABLE derived.message_facts (
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        version_no      INTEGER NOT NULL,   -- the version these facts are of
        derived         INTEGER NOT NULL,   -- facts.DERIVED that computed them: an older one is recomputed
        time            INTEGER NOT NULL,   -- sent (Unix time; 0 unknown)
        kind            TEXT NOT NULL,      -- items.Item.kind: text, photo, video, round, voice...
        album           INTEGER NOT NULL,   -- sent as one album (0: none)
        has_preview     INTEGER NOT NULL,   -- its own link preview
        links           TEXT NOT NULL,      -- its links, space-separated (items.links_of)
        sites           TEXT NOT NULL,      -- ',link,twitter,youtube,': the sites it links to
        forwarded       INTEGER NOT NULL,
        forward_key     TEXT NOT NULL,      -- items.Forward.key: the same for every forward from that chat or person
        forward_time    INTEGER NOT NULL,   -- when the original was first posted (0 unknown)
        origin_chat     INTEGER,            -- forwarded from: a chat (channel post or group)...
        origin_post     INTEGER,            -- ... and its post there, when the source names it (D235)
        origin_user     INTEGER,            -- ... a person
        origin_name     TEXT,               -- ... a person who hides their account
        hashtags        TEXT NOT NULL,      -- ',cats,later,': marked by its source in its own text
        source_tags     TEXT NOT NULL,      -- ',folder:Trips/2019/Italy,': tags it came with from its source (D231)
        reply_to        INTEGER,            -- the message of this chat it answers
        transcribed     INTEGER NOT NULL,   -- its source gave its own transcript (Telegram's of a voice message)
        own_text        TEXT NOT NULL,      -- duplicates.own_text
        dup_keys        TEXT,               -- duplicates.keys as JSON; NULL: never a copy (self-destructing)
        PRIMARY KEY (chat_id, message_id)
    );

CREATE TABLE derived.message_text_kinds (
        kind        TEXT NOT NULL,      -- a column of the word index beside `text` with words of it: ocr, translation...
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        PRIMARY KEY (kind, chat_id, message_id)
    ) WITHOUT ROWID;

CREATE TABLE derived.picture_fingerprints (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        version_no  INTEGER NOT NULL,       -- of the version it was taken from: a replaced photo gets a new one
        fingerprint INTEGER,                -- 64-bit difference hash, stored minus 2^63; NULL: no readable preview
        aspect      REAL,                   -- width / height
        PRIMARY KEY (chat_id, message_id)
    );
"""


def path() -> Path:
    return config.crucial_dir() / "archive.sqlite"


def backup_dir() -> Path:
    """The archive copied before each migration (the last BACKUPS_KEPT): scratch/before-upgrade (D064, D074, D254)."""
    return config.scratch_dir() / "before-upgrade"


def _schema(db: sqlite3.Connection) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def backup(db: sqlite3.Connection, reason: str) -> Path:
    """A consistent copy of the archive (SQLite's online backup: others may keep reading) in output/backups/; the
    oldest copies beyond BACKUPS_KEPT are removed. Refuses when the disk cannot hold it. Media files beside the
    archive are content-addressed and never changed by a migration: they are not copied."""
    from kept.core import units

    size = path().stat().st_size + (
        path().with_name(path().name + "-wal").stat().st_size if path().with_name(path().name + "-wal").exists() else 0
    )
    free = shutil.disk_usage(path().parent).free
    if free < size * 1.2 + (100 << 20):
        raise ArchiveError(
            f"the archive ({units.size(size)}) is not backed up before {reason}: only "
            f"{units.size(free)} free on its disk; free some space and start again"
        )
    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"archive-schema{_schema(db)}-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite"
    copy = sqlite3.connect(target)
    try:
        db.backup(copy)
    finally:
        copy.close()
    for old in sorted(folder.glob("archive-schema*.sqlite"), key=lambda p: p.stat().st_mtime)[:-BACKUPS_KEPT]:
        old.unlink(missing_ok=True)
    for side in [*folder.glob("archive-schema*.sqlite-shm"), *folder.glob("archive-schema*.sqlite-wal")]:
        if not side.with_name(side.name.rsplit("-", 1)[0]).exists():  # a removed copy's: left behind before (Q273)
            side.unlink(missing_ok=True)
    log.info("archive backed up before %s: %s (%s)", reason, target.name, units.size(target.stat().st_size))
    return target


def _file(name: str) -> Path:
    """media.sqlite with the stored files (the media level); derived.sqlite rebuildable (D066); projections.sqlite
    costly (D254)."""
    if name == DERIVED_FILE:
        return config.rebuild_dir() / name
    if name == COSTLY_FILE:
        return config.costly_dir() / name
    return config.media_level_dir() / name


def own_files() -> list[tuple[str, Path]]:
    """The modules' own files in the costly level (registry.Tables.file): (alias, path), in the build's order."""
    from kept.core import registry

    return [
        (t.file.removesuffix(".sqlite"), config.costly_dir() / t.file) for t in registry.contributions(TABLES) if t.file
    ]


def _attach(db: sqlite3.Connection, readonly: bool) -> None:
    """media.sqlite as media_db, derived.sqlite as derived, projections.sqlite as costly, each module's own costly
    file under its name (read-only: only those that exist)."""
    core = [(alias, _file(name)) for alias, name in (("media_db", MEDIA_FILE), ("derived", DERIVED_FILE),
                                                      ("costly", COSTLY_FILE))]  # fmt: skip
    for alias, file in (*core, *own_files()):
        if readonly and not file.exists():
            continue
        if not readonly:
            file.parent.mkdir(parents=True, exist_ok=True)  # its level's folder, before anything made it (an upgrade)
        db.execute(f"ATTACH DATABASE ? AS {alias}", (f"file:{file.as_posix()}" + ("?mode=ro" if readonly else ""),))
        if not readonly:
            db.execute(f"PRAGMA {alias}.journal_mode = WAL")


def optimize(db: sqlite3.Connection) -> None:
    """SQLite's statistics where they are missing or stale (`PRAGMA optimize`), each table sampled rather than read
    whole (`analysis_limit`): the query planner's row counts per index (D167). Cheap when nothing changed much. The
    archive's, the media's and the projections' (costly/, since archive 62: without theirs a chat page's texts read in
    pictures went through every file's projection first, 903 ms a page of Saved Messages, 1 ms with them, 2027-01-01);
    not derived.sqlite's nor the vectors': with them the search by meaning took a slower plan (0.5 -> 0.7 s,
    scripts/benchmark.py)."""
    db.execute("PRAGMA analysis_limit = 1000")
    for schema in ("main", "media_db", "costly"):
        if db.execute("SELECT 1 FROM pragma_database_list WHERE name = ?", (schema,)).fetchone():
            db.execute(f"PRAGMA {schema}.optimize = 0x10002")  # every table, not only those this connection used


def connect_readonly() -> sqlite3.Connection:
    """The archive for reading only (the viewer, the command line, the settings page), with its media and derived files."""
    db = sqlite3.connect(f"file:{path().as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    _attach(db, readonly=True)
    return db


def _statements(script: str) -> list[str]:
    """A script's statements, each whole as SQLite judges it (a ';' in a comment does not end one)."""
    found, buffer = [], ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            found.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        raise ArchiveError(f"an unfinished statement in the schema: {buffer.strip()[:80]}")
    return found


def derived_scripts() -> list[str]:
    """derived.sqlite's tables: the core's, the word index, then each registered module's own (D101, Q117: in the
    shared files)."""
    from kept.core import registry

    return [
        DERIVED_SCHEMA,
        changes.DERIVED,
        search_schema(),
        *(t.schema for t in registry.contributions(TABLES) if t.schema and not t.file),
    ]


def own_scripts() -> dict[str, str]:
    """Each module's own costly file's tables, by its alias (registry.Tables.file)."""
    from kept.core import registry

    return {t.file.removesuffix(".sqlite"): t.schema for t in registry.contributions(TABLES) if t.file and t.schema}


def search_columns() -> list[str]:
    """The word index's columns (D105): the message's own text (its text, caption, link preview), then each kind of
    text a module adds to it (text read in pictures, transcripts, captions), so a search can ask where (`seen:`)."""

    return ["text", *(kind for kind, _ in dataflow.text_kinds())]


def search_schema() -> str:
    return (
        f"CREATE VIRTUAL TABLE derived.message_search USING fts5({', '.join(search_columns())}, "
        "chat_id UNINDEXED, message_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2');\n"
    )


def _ensure_facts_columns(db: sqlite3.Connection) -> None:
    """The messages' facts with this build's columns (D109: the neutral item row): a table made by an older build is
    made again and filled from every message's newest version, at once (derived.sqlite is rebuildable)."""
    statement = next(s for s in _statements(DERIVED_SCHEMA) if "derived.message_facts" in s)
    wanted = re.findall(r"^\s+([a-z_]+)\s+(?:INTEGER|TEXT)", statement, flags=re.M)
    if [r[1] for r in db.execute("PRAGMA derived.table_info(message_facts)")] == wanted:
        return
    from kept.store import facts

    db.execute("BEGIN IMMEDIATE")
    try:
        if [r[1] for r in db.execute("PRAGMA derived.table_info(message_facts)")] != wanted:  # not made meanwhile
            log.info(
                "archive: each message's facts get this build's columns (time, kind, album, links, forwards): "
                "made again from every message, a minute or so"
            )
            db.execute("DROP TABLE IF EXISTS derived.message_facts")
            db.execute(statement)
            log.info("archive: the facts of %s made again", units.count(facts.fill_missing(db), "message"))  # commits
        else:
            db.commit()
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise


FACTS_INDEX = "message_facts_small"
FACTS_INDEXES = {
    # the tag filters read it, not the wide rows (own text, keys); 651 -> 300 ms for the 18 filters of a chat of
    # 43,570 messages (D113)
    FACTS_INDEX: "(chat_id, kind, has_preview, forwarded, sites, message_id)",
    # the other forwards of one post, for a card's "also in" (D235)
    "message_facts_by_original": "(origin_chat, origin_post)",
}


def _ensure_facts_index(db: sqlite3.Connection) -> None:
    """The facts' indexes, in derived.sqlite: made when missing, at once."""
    made = False
    for name, columns in FACTS_INDEXES.items():
        if not db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = ?", (name,)).fetchone():
            db.execute(f"CREATE INDEX IF NOT EXISTS derived.{name} ON message_facts {columns}")
            made = True
    if made:
        db.commit()


# what a message's words in the index are (derived.sqlite's user_version): 1, with a reply's quote; 2, with a rich
# message's blocks (D199); 3, an X post's Grok translation in `translation`, no longer in `captions` (D246)
INDEX_TEXT = 3

# each version's messages to index again: those whose words it added
_INDEX_TEXT_GREW = {
    1: "json_extract(raw, '$.reply_to.quote.text.text') IS NOT NULL",
    2: "json_extract(raw, '$.content.@type') = 'messageRichMessage'",
    3: "latest_versions.source IN ('x export', 'FxEmbed')",  # every X post: Grok's old answers are gone (schema 61)
}


def _ensure_index_text(db: sqlite3.Connection) -> None:
    """The word index of the messages whose searchable text grew since it was made, made again once (D183: a reply's
    quote, 141 messages of 316,967 on the user's archive; D199: a rich message's blocks, 6), their facts too (a rich
    message's kind and links); a derived.sqlite made at this version has it already."""
    if db.execute("PRAGMA derived.user_version").fetchone()[0] >= INDEX_TEXT:
        return
    from kept.store import facts, versions

    db.execute("BEGIN IMMEDIATE")
    try:
        made = db.execute("PRAGMA derived.user_version").fetchone()[0]  # read again: not done meanwhile
        grew = " OR ".join(f"({where})" for version, where in _INDEX_TEXT_GREW.items() if version > made)
        if grew:
            again = db.execute(
                f"SELECT chat_id, message_id, version_no, raw FROM latest_versions WHERE {grew}"
            ).fetchall()
            for chat_id, message_id, version_no, raw in again:
                versions.reindex(db, chat_id, message_id)
                facts.store(db, json.loads(raw), version_no)
            db.execute(f"PRAGMA derived.user_version = {INDEX_TEXT}")
            if again:
                log.info("archive: %d messages indexed again with the words they hold", len(again))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_text_kinds(db: sqlite3.Connection) -> None:
    """Which kinds of text each message has in the word index (`message_text_kinds`, for `is:translated`), in a
    derived.sqlite made before it: made when missing and filled once from the index as it is (0.5 s for the user's
    419,000 messages, 2026-12-30), before the index is made again with other columns."""
    if db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = 'message_text_kinds'").fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = 'message_text_kinds'").fetchone():
            db.execute(next(s for s in _statements(DERIVED_SCHEMA) if "derived.message_text_kinds" in s))
            have = [r[1] for r in db.execute("PRAGMA derived.table_info(message_search)")]
            for kind in [c for c in have if c not in ("text", "chat_id", "message_id")]:
                db.execute(
                    f"INSERT INTO derived.message_text_kinds SELECT ?, chat_id, message_id FROM derived.message_search "
                    f"WHERE {kind} != ''",
                    (kind,),
                )
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_change_counters(db: sqlite3.Connection) -> None:
    """derived.sqlite's fingerprint counter and its triggers (D171), in a file made before them: made when missing."""
    if db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = 'fingerprint_dropped'").fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        for statement in _statements(changes.DERIVED):
            db.execute(statement)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_search_columns(db: sqlite3.Connection) -> None:
    """The word index with this build's columns: one made with others (an older build: one column; a module added
    or removed) is made again, at once (D105). Only columns added, each for a kind of text no message has yet (a new
    module): the others carried over, in seconds rather than half an hour."""
    wanted = [*search_columns(), "chat_id", "message_id"]
    if [r[1] for r in db.execute("PRAGMA derived.table_info(message_search)")] == wanted:
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        have = [r[1] for r in db.execute("PRAGMA derived.table_info(message_search)")]
        added = [c for c in wanted if c not in have]
        if have == wanted:  # made meanwhile
            pass
        elif have and set(have) <= set(wanted) and not any(dataflow.holds_texts(db, c) for c in added):
            log.info("archive: the word index gets the column %s, empty so far; the others carried over", added)
            _add_empty_search_columns(db, have)
        else:
            log.info(
                "archive: the word index gets a column per kind of text (%s): made again, a minute or so",
                ", ".join(search_columns()),
            )
            db.execute("DROP TABLE IF EXISTS derived.message_search")
            db.execute(search_schema())
            log.info("archive: the word index holds %s again", units.count(rebuild_search(db), "message"))
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _add_empty_search_columns(db: sqlite3.Connection, have: list[str]) -> None:
    """The word index made with this build's columns and filled from the one it replaces, column by column: an FTS5
    table takes no new column, but copying its words is fast beside reading every message again."""
    db.execute("ALTER TABLE derived.message_search RENAME TO message_search_before")
    db.execute(search_schema())
    columns = ", ".join(have)
    db.execute(
        f"INSERT INTO derived.message_search (rowid, {columns}) SELECT rowid, {columns} "
        "FROM derived.message_search_before"
    )
    db.execute("DROP TABLE derived.message_search_before")


def _create(db: sqlite3.Connection) -> None:
    """A new archive's three files at SCHEMA_VERSION, in one transaction (a second process waits, then finds it)."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if _schema(db) == 0:
            for script in (MAIN_SCHEMA, MEDIA_SCHEMA, projections.SCHEMA, *derived_scripts(), *own_scripts().values()):
                for statement in _statements(script):
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            db.execute(f"PRAGMA derived.user_version = {INDEX_TEXT}")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_derived(db: sqlite3.Connection) -> None:
    """derived.sqlite is rebuildable (D066, D074): deleted, it is attached empty, so its tables are made here from
    DERIVED_SCHEMA (the current one), and what fills them (the search index, facts, probes, fingerprints, the
    offline steps) does the rest."""
    if db.execute("SELECT 1 FROM derived.sqlite_master LIMIT 1").fetchone() is not None:
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM derived.sqlite_master LIMIT 1").fetchone() is None:  # not made meanwhile
            for statement in (st for script in derived_scripts() for st in _statements(script)):
                db.execute(statement)
            db.execute(f"PRAGMA derived.user_version = {INDEX_TEXT}")  # its index is made with today's text
            log.info("archive: derived.sqlite made again (empty); it fills as kept runs")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_costly(db: sqlite3.Connection) -> None:
    """projections.sqlite lost or deleted (it is costly, not crucial: D254): attached empty, its tables made again
    here; the steps make the projections again as kept runs."""
    if db.execute("SELECT 1 FROM costly.sqlite_master LIMIT 1").fetchone() is not None:
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM costly.sqlite_master LIMIT 1").fetchone() is None:  # not made meanwhile
            for statement in _statements(projections.SCHEMA):
                db.execute(statement)
            log.info("archive: projections.sqlite made again (empty); the steps make the projections again")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _ensure_own(db: sqlite3.Connection) -> None:
    """A module's own costly file lost or deleted, or new: attached empty, its tables made here; its step makes
    what was in it again as kept runs (the vectors, the faces)."""
    for alias, script in own_scripts().items():
        if db.execute(f"SELECT 1 FROM {alias}.sqlite_master LIMIT 1").fetchone() is not None:
            continue
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute(f"SELECT 1 FROM {alias}.sqlite_master LIMIT 1").fetchone() is None:  # not made meanwhile
                for statement in _statements(script):
                    db.execute(statement)
            db.commit()
        except BaseException:
            db.rollback()
            raise


def connect() -> sqlite3.Connection:
    """Open the archive, making it when there is none; an archive at another schema is refused untouched (an older
    one is upgraded by `kept upgrade`, which every command runs first)."""
    for level in (config.crucial_dir(), config.media_level_dir(), config.costly_dir(), config.rebuild_dir()):
        level.mkdir(parents=True, exist_ok=True)
    config.write_readme()
    db = sqlite3.connect(f"file:{path().as_posix()}", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 30000")  # the runner's steps and a sync write at once (D061): wait, not fail
    _attach(db, readonly=False)
    db.isolation_level = None  # transactions are explicit here
    try:
        version = _schema(db)
        if version > SCHEMA_VERSION:
            raise ArchiveError(
                f"the archive was upgraded by a newer kept (schema {version}; this version knows "
                f"{SCHEMA_VERSION}): update kept to open it. Nothing was changed."
            )
        if 0 < version < SCHEMA_VERSION:
            raise ArchiveError(
                f"the archive is at schema {version}, this kept's is {SCHEMA_VERSION}: run `kept "
                f"upgrade` (it backs it up first). Nothing was changed."
            )
        if version == 0:
            _create(db)
        _ensure_derived(db)
        _ensure_costly(db)
        _ensure_own(db)
        _ensure_text_kinds(db)
        _ensure_search_columns(db)
        _ensure_facts_columns(db)
        _ensure_facts_index(db)
        _ensure_change_counters(db)
        _ensure_index_text(db)
    except BaseException:
        db.close()  # never leave the files locked behind a refused or failed upgrade
        raise
    # Write transactions take the write lock on every attached file at once (BEGIN IMMEDIATE): a deferred one read
    # derived.sqlite, then failed at once when another job had written it meanwhile (a stale snapshot is refused
    # without waiting); the sync of Saved Messages died so while the offline steps wrote (2026-12-16)
    db.isolation_level = "IMMEDIATE"
    return db


LOCK_TRIES = 6  # a write that finds the archive locked after busy_timeout: tried again this many times
SLOW_LOCK = 2.0  # seconds: a write that waited longer for the lock is logged (contention between jobs)


def writing[T](
    db: sqlite3.Connection,
    fn: Callable[[], T],
    what: str,
    sleep: Callable[[float], object] | None = None,
    clock: Callable[[], float] | None = None,
    timed: bool = True,
) -> T:
    """Run `fn` (writes, the caller's commit included or not) and return its result; when the archive is locked
    (another job writes for longer than busy_timeout), log it, wait and try again, LOCK_TRIES times, then raise. Only
    a write that started no transaction yet is tried again: a failure inside one would drop what it already wrote,
    so it is raised. A write that waited long for the lock is logged too, unless `timed` is False: `fn` asks Telegram
    as well (its time is mostly the network's, not a wait for the lock)."""
    import time

    sleep, clock = sleep or time.sleep, clock or time.monotonic
    for attempt in range(1, LOCK_TRIES + 1):
        fresh, started = not db.in_transaction, clock()
        try:
            found = fn()
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            if not fresh or attempt == LOCK_TRIES:
                log.warning("archive locked: %s gave up after %d tries (%s)", what, attempt, e)
                raise
            if db.in_transaction:
                db.rollback()  # nothing of ours in it yet: it began with the write that failed
            from kept.core import waiting

            pause = waiting.jittered(min(30.0, 2.0**attempt), 0.25)  # two jobs locked out together: not in step
            log.warning(
                "archive locked by another job's write: %s waits %.0f s and tries again (try %d of %d)",
                what,
                pause,
                attempt + 1,
                LOCK_TRIES,
            )
            sleep(pause)
            continue
        waited = clock() - started
        if timed and fresh and waited >= SLOW_LOCK:
            log.info("archive busy: %s took %.1f s, most of it waiting for another job's write", what, waited)
        return found
    raise AssertionError("not reached: the last try returns or raises")


def rebuild_search(db: sqlite3.Connection) -> int:
    """The full-text index made again from the newest versions and the text in their pictures (derived.sqlite is
    rebuildable: deleted, it comes back empty); returns how many messages were indexed. The caller commits."""
    from kept.store import versions

    db.execute("DELETE FROM message_search")
    db.execute("DELETE FROM message_text_kinds")
    rows = db.execute("SELECT chat_id, message_id FROM latest_versions").fetchall()
    for chat_id, message_id in rows:
        versions.reindex(db, chat_id, message_id)
    return len(rows)


def archived_chats(db: sqlite3.Connection) -> list[dict]:
    """Every archived chat, the most recently active first: its messages, first and last dates (Unix time), and its
    stored files (pictures, videos, other files, bytes). The home page and `kept chats list` both show these (D095)."""
    files = {
        r[0]: r[1:]
        for r in db.execute(
            "SELECT f.chat_id, sum(m.mime LIKE 'image/%'), sum(m.mime LIKE 'video/%'), "
            "sum(m.mime NOT LIKE 'image/%' AND m.mime NOT LIKE 'video/%'), sum(m.size) "
            "FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' GROUP BY f.chat_id"
        )
    }
    found = []
    for chat_id, count, first, last in db.execute(
        "SELECT chat_id, count(*), min(date), max(date) FROM messages GROUP BY chat_id ORDER BY max(date) DESC"
    ):
        images, videos, others, size = files.get(chat_id, (0, 0, 0, 0))
        found.append(
            {
                "chat_id": chat_id,
                "messages": count,
                "first": first,
                "last": last,
                "images": images or 0,
                "videos": videos or 0,
                "files": others or 0,
                "bytes": size or 0,
            }
        )
    return found


def search_missing(db: sqlite3.Connection) -> bool:
    """Whether the full-text index is empty while there are messages: derived.sqlite was deleted or is new."""
    return (
        db.execute("SELECT 1 FROM message_search LIMIT 1").fetchone() is None
        and db.execute("SELECT 1 FROM messages LIMIT 1").fetchone() is not None
    )


def exists() -> bool:
    return path().exists()
