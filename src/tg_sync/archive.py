"""The archive database, output/archive.sqlite: schema versions and connections (D005, D009).

Schema changes are appended to MIGRATIONS and applied in order; PRAGMA user_version records how many ran. Never edit
a migration that has shipped: add a new one. Upgrades keep everything (D064): before any migration the archive is
copied to output/backups/ (the last BACKUPS_KEPT copies are kept); an archive from a newer tg-sync is refused, never
opened; two processes starting at once do not apply a migration twice.

Three files, one database (D066): `archive.sqlite` holds what cannot be made again (the sources' raw data, the
user's overlay, settings, job runs) and is the only one backed up; `media.sqlite` (attached as `media_db`) holds the
small media files, static and keyed by hash; `derived.sqlite` (attached as `derived`) holds what is computed (facts,
the full-text index, fingerprints, probes, text read in pictures, transcripts, vectors). Every connection attaches
both, so queries name tables without their file. A migration that creates a derived table names it `derived.<table>`;
an older archive is split once (`_split`) after its SQL migrations.
"""

import logging
import re
import shutil
import sqlite3
from datetime import datetime

from . import config

log = logging.getLogger(__name__)
BACKUPS_KEPT = 3
MEDIA_FILE, DERIVED_FILE = "media.sqlite", "derived.sqlite"
MEDIA_TABLES = ("media",)
DERIVED_TABLES = ("media_info", "media_text", "media_speech", "message_facts", "picture_fingerprints", "vector_docs")
# tables of archive.sqlite whose sha256 pointed at media: a reference across files cannot be checked, so it goes
REFERRING = ("message_files", "chat_photos", "user_photos", "overlay_media_placement")
SEARCH_TABLE = ("CREATE VIRTUAL TABLE derived.message_search USING fts5(text, chat_id UNINDEXED, message_id UNINDEXED, "
                "tokenize = 'unicode61 remove_diacritics 2')")


class ArchiveError(Exception):
    """The archive cannot be opened safely by this version: the reason, and what to do."""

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
    # 2: content-addressed media (D013): small files inline, large or always-external ones under output/media/
    """
    CREATE TABLE media (
        sha256      TEXT PRIMARY KEY,
        size        INTEGER NOT NULL,
        mime        TEXT NOT NULL,
        extension   TEXT NOT NULL,          -- with the dot, lower case; part of the file name on disk
        storage     TEXT NOT NULL CHECK (storage IN ('inline', 'file')),
        data        BLOB,                   -- the content when inline, else NULL
        created_at  TEXT NOT NULL,
        CHECK ((storage = 'inline') = (data IS NOT NULL))
    );
    """,
    # 3: overlay (D009): the user's manual media placements; `rebalance` never moves these. Append-only log; the
    #    newest row per sha256 is in force. Overlay tables are prefixed overlay_ and never written by sync.
    """
    CREATE TABLE overlay_media_placement (
        id          INTEGER PRIMARY KEY,
        sha256      TEXT NOT NULL REFERENCES media(sha256),
        placement   TEXT NOT NULL CHECK (placement IN ('inline', 'file')),
        decided_at  TEXT NOT NULL,          -- UTC, ISO 8601
        how         TEXT NOT NULL           -- e.g. "command line: media move-out"
    );
    CREATE INDEX overlay_media_placement_sha ON overlay_media_placement (sha256, id);
    """,
    # 4: messages and their versions (raw layer, append-only: D009, D015)
    """
    CREATE TABLE messages (                 -- identity: what never changes about a message
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        date            INTEGER NOT NULL,   -- sent, Unix time
        sender_id       TEXT NOT NULL,      -- "user:<id>" or "chat:<id>"
        is_outgoing     INTEGER NOT NULL,
        media_album_id  INTEGER NOT NULL DEFAULT 0,
        first_seen_at   TEXT NOT NULL,      -- UTC, when we first archived it
        PRIMARY KEY (chat_id, message_id)
    );
    CREATE INDEX messages_by_date ON messages (chat_id, date);

    CREATE TABLE message_versions (         -- one row per distinct content; never updated or deleted
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        version_no      INTEGER NOT NULL,   -- 1, 2, ... per message
        captured_at     TEXT NOT NULL,      -- UTC, when we saw this content
        edit_date       INTEGER NOT NULL,   -- Telegram's last edit time at capture (0 = never edited); unchanged
                                            -- edit_date with new content = filled in by Telegram (a preview)
        content_type    TEXT NOT NULL,      -- messageText, messagePhoto, ...
        content_hash    TEXT NOT NULL,      -- SHA-256 of the canonical content (versions.canonical)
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
    CREATE INDEX message_states_by_message ON message_states (chat_id, message_id, id);

    CREATE TABLE message_events (           -- deletions and other facts about a message; never removed
        id              INTEGER PRIMARY KEY,
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        event           TEXT NOT NULL,      -- deleted (seen from Telegram), deleted_by_cleanup
        at              TEXT NOT NULL,
        details         TEXT NOT NULL DEFAULT '{}',
        FOREIGN KEY (chat_id, message_id) REFERENCES messages (chat_id, message_id)
    );
    CREATE INDEX message_events_by_message ON message_events (chat_id, message_id);
    """,
    # 5: files referenced by messages and their download status (bookkeeping; content lives in `media`)
    """
    CREATE TABLE message_files (
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        unique_id       TEXT NOT NULL,      -- Telegram's permanent file id (remote.unique_id)
        role            TEXT NOT NULL,      -- where in the message: photo, video, link_preview.type.photo, ...
        size            INTEGER NOT NULL,   -- bytes, as Telegram reports (0 if unknown)
        mime            TEXT NOT NULL,
        tdlib_file_id   INTEGER NOT NULL,   -- TDLib's local id, valid in this TDLib database only
        status          TEXT NOT NULL CHECK (status IN ('pending', 'stored', 'failed')),
        sha256          TEXT REFERENCES media (sha256),
        error           TEXT,
        updated_at      TEXT NOT NULL,
        PRIMARY KEY (chat_id, message_id, unique_id)
    );
    CREATE INDEX message_files_pending ON message_files (status, chat_id);
    """,
    # 6: derived (D009): the newest version per message, and a full-text index over it (rowid = messages.rowid)
    """
    CREATE VIEW latest_versions AS
        SELECT v.* FROM message_versions v
        WHERE v.version_no = (SELECT max(version_no) FROM message_versions
                              WHERE chat_id = v.chat_id AND message_id = v.message_id);
    CREATE VIRTUAL TABLE message_search USING fts5(
        text, chat_id UNINDEXED, message_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2');
    INSERT INTO message_search (rowid, text, chat_id, message_id)
        SELECT m.rowid, l.text, l.chat_id, l.message_id
        FROM latest_versions l JOIN messages m USING (chat_id, message_id);
    """,
    # 7: link captures (raw layer, append-only): every attempt to get more about a link, with its outcome
    """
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
    CREATE INDEX link_captures_by_url ON link_captures (url, kind, status);
    CREATE INDEX link_captures_by_message ON link_captures (chat_id, message_id);
    """,
    # 8: chat avatars (the small profile photo), refreshed by sync when Telegram's photo changes
    """
    CREATE TABLE chat_photos (
        chat_id     INTEGER PRIMARY KEY,
        unique_id   TEXT NOT NULL,
        sha256      TEXT NOT NULL REFERENCES media (sha256),
        updated_at  TEXT NOT NULL
    );
    """,
    # 9: people seen in messages (senders, forward origins): a cache of names, looked up once
    """
    CREATE TABLE users (
        user_id     INTEGER PRIMARY KEY,
        first_name  TEXT NOT NULL,
        last_name   TEXT NOT NULL,
        username    TEXT NOT NULL,          -- first active @username, or ''
        raw         TEXT NOT NULL,          -- TDLib's user object without phone_number and status
        fetched_at  TEXT NOT NULL
    );
    """,
    # 10: the permanent remote file id: TDLib's numeric file ids last one session only (getRemoteFile renews them)
    """
    ALTER TABLE message_files ADD COLUMN remote_id TEXT NOT NULL DEFAULT '';
    """,
    # 11: avatars of people named in messages (their small profile photo)
    """
    CREATE TABLE user_photos (
        user_id     INTEGER PRIMARY KEY,
        unique_id   TEXT NOT NULL,
        sha256      TEXT NOT NULL REFERENCES media (sha256),
        updated_at  TEXT NOT NULL
    );
    """,
    # 12: checks of forwarded messages' originals (append-only; the newest row per original is in force)
    """
    CREATE TABLE forward_origins (
        id                  INTEGER PRIMARY KEY,
        chat_id             INTEGER NOT NULL,       -- the archived (forwarded) message
        message_id          INTEGER NOT NULL,
        origin_chat_id      INTEGER NOT NULL,       -- the original
        origin_message_id   INTEGER NOT NULL,
        status              TEXT NOT NULL CHECK (status IN ('exists', 'deleted', 'inaccessible')),
        link                TEXT NOT NULL DEFAULT '',  -- t.me link from getMessageLink, when it exists
        checked_at          TEXT NOT NULL
    );
    CREATE INDEX forward_origins_by_origin ON forward_origins (origin_chat_id, origin_message_id, id);
    """,
    # 13: the original's views, forwards and reactions at each check
    """
    ALTER TABLE forward_origins ADD COLUMN state TEXT NOT NULL DEFAULT '{}';
    """,
    # 14: derived: technical facts read from each stored file's header (probe.py)
    """
    CREATE TABLE media_info (
        sha256      TEXT PRIMARY KEY REFERENCES media (sha256),
        format      TEXT NOT NULL,
        codec       TEXT NOT NULL,
        width       INTEGER NOT NULL,
        height      INTEGER NOT NULL,
        seconds     REAL NOT NULL,
        probed_at   TEXT NOT NULL
    );
    """,
    # 15: downloads that failed and later succeeded (append-only), for the errors page's "recovered" list
    """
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
    """,
    # 16: blocks made in the viewer (D023): ordered members at an anchor, separated automatic groups, and the
    # append-only log of changes with the state before and after (undo restores "before")
    """
    CREATE TABLE overlay_blocks (
        block_id    INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        anchor_id   INTEGER NOT NULL,       -- where the block stands in the timeline: where it was dropped
        updated_at  TEXT NOT NULL
    );
    CREATE INDEX overlay_blocks_by_chat ON overlay_blocks (chat_id);
    CREATE TABLE overlay_block_members (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        block_id    INTEGER NOT NULL,
        position    INTEGER NOT NULL,       -- reading order inside the block
        PRIMARY KEY (chat_id, message_id)   -- a message is in one manual block at most
    );
    CREATE INDEX overlay_block_members_by_block ON overlay_block_members (block_id, position);
    CREATE TABLE overlay_separations (
        chat_id     INTEGER NOT NULL,
        before_id   INTEGER NOT NULL,
        after_id    INTEGER NOT NULL,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (chat_id, before_id, after_id)
    );
    CREATE TABLE overlay_block_log (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        at          TEXT NOT NULL,
        how         TEXT NOT NULL,          -- viewer, command line
        action      TEXT NOT NULL,          -- join, detach, break, undo
        request     TEXT NOT NULL,
        before      TEXT NOT NULL,          -- the chat's block state (JSON) before and after the change
        after       TEXT NOT NULL,
        undone_by   INTEGER                 -- the undo entry that reverted this one
    );
    CREATE INDEX overlay_block_log_by_chat ON overlay_block_log (chat_id, id);
    """,
    # 17: find a file already stored under the same Telegram unique_id, from any chat or message (not downloaded twice)
    """
    CREATE INDEX message_files_by_unique_id ON message_files (unique_id, status);
    """,
    # 18: the span of history each sync run read (saved page by page), to show what is complete and where gaps are
    """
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
    CREATE INDEX sync_coverage_by_chat ON sync_coverage (chat_id, low_id);
    """,
    # 19: duplicate groups (D028): messages the user took out of one; per-message view choices (collapsed, hidden in
    # a group). Part of the block state: logged and undoable with it.
    """
    CREATE TABLE overlay_unduplicated (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (chat_id, message_id)
    );
    CREATE TABLE overlay_message_view (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        collapsed   INTEGER,                -- NULL: the default (newer duplicates collapsed); 0 or 1: chosen
        hidden      INTEGER NOT NULL DEFAULT 0,  -- hidden inside its group
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (chat_id, message_id)
    );
    """,
    # 20: a fingerprint of each photo and video from Telegram's own tiny preview (derived; D030)
    """
    CREATE TABLE picture_fingerprints (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        version_no  INTEGER NOT NULL,       -- of the version it was taken from: a replaced photo gets a new one
        fingerprint INTEGER,                -- 64-bit difference hash, stored minus 2^63; NULL: no readable preview
        aspect      REAL,                   -- width / height
        PRIMARY KEY (chat_id, message_id)
    );
    """,
    # 21: a file Telegram no longer has in its message is 'gone' (for good, never retried), not 'failed'
    """
    CREATE TABLE message_files_new (
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        unique_id       TEXT NOT NULL,
        role            TEXT NOT NULL,
        size            INTEGER NOT NULL,
        mime            TEXT NOT NULL,
        tdlib_file_id   INTEGER NOT NULL,
        status          TEXT NOT NULL CHECK (status IN ('pending', 'stored', 'failed', 'gone')),
        sha256          TEXT REFERENCES media (sha256),
        error           TEXT,
        updated_at      TEXT NOT NULL,
        remote_id       TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (chat_id, message_id, unique_id)
    );
    INSERT INTO message_files_new (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, sha256,
                                   error, updated_at, remote_id)
        SELECT chat_id, message_id, unique_id, role, size, mime, tdlib_file_id,
               CASE WHEN status = 'failed' AND error LIKE 'Telegram no longer has this file%' THEN 'gone'
                    ELSE status END,
               sha256, error, updated_at, remote_id FROM message_files;
    DROP TABLE message_files;
    ALTER TABLE message_files_new RENAME TO message_files;
    CREATE INDEX message_files_pending ON message_files (status, chat_id);
    CREATE INDEX message_files_by_unique_id ON message_files (unique_id, status);
    """,
    # 22: derived (facts.py): what tags, duplicates and source filters need from each message's newest version, as
    #     columns instead of parsing raw JSON on every page; written with each version, filled at start for the rest
    """
    CREATE TABLE message_facts (
        chat_id         INTEGER NOT NULL,
        message_id      INTEGER NOT NULL,
        version_no      INTEGER NOT NULL,   -- the version these facts are of
        derived         INTEGER NOT NULL,   -- facts.DERIVED that computed them: an older one is recomputed
        content_type    TEXT NOT NULL,
        has_preview     INTEGER NOT NULL,   -- its own link preview
        sites           TEXT NOT NULL,      -- ',link,twitter,youtube,': links in its text, caption or preview
        forwarded       INTEGER NOT NULL,
        origin_chat     INTEGER,            -- forwarded from: a chat (channel post or group)...
        origin_user     INTEGER,            -- ... a person
        origin_name     TEXT,               -- ... a person who hides their account
        hashtags        TEXT NOT NULL,      -- ',cats,later,': marked by Telegram in its own text
        reply_to        INTEGER,            -- the message of this chat it answers
        own_text        TEXT NOT NULL,      -- duplicates.own_text
        dup_keys        TEXT,               -- duplicates.keys as JSON; NULL: never a copy (self-destructing)
        PRIMARY KEY (chat_id, message_id)
    );
    """,
    # 23: derived (ocr.py): the text read in each stored picture, per OCR engine (a better one can read again)
    """
    CREATE TABLE media_text (
        sha256      TEXT NOT NULL REFERENCES media (sha256),
        engine      TEXT NOT NULL,          -- "windows", ...
        version     TEXT NOT NULL,          -- of the engine's reading: a newer one reads the picture again
        language    TEXT NOT NULL,          -- what it was read as ("ru", "en-US")
        text        TEXT NOT NULL,          -- lines joined by newlines; empty: no text found
        read_at     TEXT NOT NULL,
        PRIMARY KEY (sha256, engine)
    );
    """,
    # 24: derived (speech.py): what is said in each stored video, per speech engine (Whisper first)
    """
    CREATE TABLE media_speech (
        sha256      TEXT NOT NULL REFERENCES media (sha256),
        engine      TEXT NOT NULL,          -- "whisper"
        version     TEXT NOT NULL,          -- the model: a newer one hears the video again
        language    TEXT NOT NULL,          -- what the engine heard ("ru", "en"); empty: no sound
        text        TEXT NOT NULL,          -- empty: nothing said
        read_at     TEXT NOT NULL,
        PRIMARY KEY (sha256, engine)
    );
    """,
    # 25: overlay (Q45): changes made in the settings page, over the defaults and settings.toml (never written).
    #     Append-only: the newest row per name is in force; a NULL value puts the lower layers back (Reset).
    """
    CREATE TABLE overlay_settings (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,          -- 'section.field', e.g. 'transcripts.whisper_batch'
        value       TEXT,                   -- JSON; NULL: back to settings.toml or the default
        set_at      TEXT NOT NULL,          -- UTC, ISO 8601
        how         TEXT NOT NULL           -- e.g. "settings page"
    );
    CREATE INDEX overlay_settings_by_name ON overlay_settings (name, id);
    """,
    # 26: D054: a link-preview file marked gone may only have been replaced (Telegram rebuilt the shared preview with
    #     new copies under new ids): back to the queue once, where a rebuilt preview now brings the new copy
    """
    UPDATE message_files SET status = 'pending',
           error = 'recheck: Telegram may have rebuilt the link preview with a new copy'
    WHERE status = 'gone' AND role LIKE 'link_preview%' AND error LIKE 'Telegram no longer has this file%';
    """,
    # 27: overlay (D056): the user's own tags on messages, append-only (the newest row per message and tag is in force)
    """
    CREATE TABLE overlay_message_tags (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        tag         TEXT NOT NULL,          -- tags.normalize(): lower case, no '#', no spaces or commas
        added       INTEGER NOT NULL CHECK (added IN (0, 1)),  -- 1 added, 0 removed
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );
    CREATE INDEX overlay_message_tags_by_message ON overlay_message_tags (chat_id, message_id, tag, id);
    CREATE VIEW message_tags AS
        SELECT chat_id, message_id, tag FROM overlay_message_tags o
        WHERE added = 1 AND id = (SELECT max(id) FROM overlay_message_tags
                                  WHERE chat_id = o.chat_id AND message_id = o.message_id AND tag = o.tag);
    """,
    # 28: overlay (D059): settings of one chat, append-only (the newest row per chat and name is in force); first one:
    #     'mcp' = '1' shares the chat with AI assistants through the MCP server
    """
    CREATE TABLE overlay_chat_settings (
        id          INTEGER PRIMARY KEY,
        chat_id     INTEGER NOT NULL,
        name        TEXT NOT NULL,
        value       TEXT NOT NULL,
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );
    CREATE INDEX overlay_chat_settings_by_chat ON overlay_chat_settings (chat_id, name, id);
    CREATE VIEW chat_settings AS
        SELECT chat_id, name, value FROM overlay_chat_settings o
        WHERE id = (SELECT max(id) FROM overlay_chat_settings WHERE chat_id = o.chat_id AND name = o.name);
    """,
    # 29: derived (vectors.py, D053): what each vector of the search index is; the vectors themselves are in the vec1
    #     table vector_index (rowid = id), created with the extension loaded
    """
    CREATE TABLE vector_docs (
        id          INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,          -- message, picture_text, transcript
        ref         TEXT NOT NULL,          -- "<chat_id>:<message_id>", or a file's sha256
        chunk       INTEGER NOT NULL,       -- the passage's number within its text
        text_hash   TEXT NOT NULL,          -- the passage as embedded: a changed text is embedded again
        model       TEXT NOT NULL,          -- "<model file>:<dimensions>": a new model embeds everything again
        made_at     TEXT NOT NULL,
        UNIQUE (kind, ref, chunk, model)
    );
    """,
    # 30: jobs (jobs.py, D065): every run of a job, from the command line or the web page
    """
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
    CREATE INDEX job_runs_open ON job_runs (finished_at, id);
    """,
    # 31: the scheduler (scheduler.py, D069): jobs that run by themselves while `serve` runs
    """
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
    """,
    # 32: derived (vision.py, Q72): a vision model's one-sentence description of each picture it read, per engine
    """
    CREATE TABLE IF NOT EXISTS derived.media_description (  -- the rebuildable file may have it already
        sha256      TEXT NOT NULL,
        engine      TEXT NOT NULL,          -- vision-4b, vision-0.8b
        version     TEXT NOT NULL,
        text        TEXT NOT NULL,
        made_at     TEXT NOT NULL,
        PRIMARY KEY (sha256, engine)
    );
    """,
]


def path():
    return config.backup_dir() / "archive.sqlite"


def backup_dir():
    """The archive copied before each migration (the last BACKUPS_KEPT): rebuildable/before-upgrade (D064, D074)."""
    return config.rebuild_dir() / "before-upgrade"


def _schema(db: sqlite3.Connection) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def backup(db: sqlite3.Connection, reason: str):
    """A consistent copy of the archive (SQLite's online backup: others may keep reading) in output/backups/; the
    oldest copies beyond BACKUPS_KEPT are removed. Refuses when the disk cannot hold it. Media files beside the
    archive are content-addressed and never changed by a migration: they are not copied."""
    from . import units
    size = path().stat().st_size + (path().with_name(path().name + "-wal").stat().st_size
                                    if path().with_name(path().name + "-wal").exists() else 0)
    free = shutil.disk_usage(path().parent).free
    if free < size * 1.2 + (100 << 20):
        raise ArchiveError(f"the archive ({units.size(size)}) is not backed up before {reason}: only "
                           f"{units.size(free)} free on its disk; free some space and start again")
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
    log.info("archive backed up before %s: %s (%s)", reason, target.name, units.size(target.stat().st_size))
    return target


def _file(name: str):
    """media.sqlite sits with the archive (backup: it cannot be made again); derived.sqlite is rebuildable (D066)."""
    return (config.rebuild_dir() if name == DERIVED_FILE else config.backup_dir()) / name


def _attach(db: sqlite3.Connection, readonly: bool) -> None:
    """media.sqlite as media_db, derived.sqlite as derived (read-only: only those that exist)."""
    for alias, name in (("media_db", MEDIA_FILE), ("derived", DERIVED_FILE)):
        file = _file(name)
        if readonly and not file.exists():
            continue
        db.execute(f"ATTACH DATABASE ? AS {alias}", (f"file:{file.as_posix()}" + ("?mode=ro" if readonly else ""),))
        if not readonly:
            db.execute(f"PRAGMA {alias}.journal_mode = WAL")


def connect_readonly() -> sqlite3.Connection:
    """The archive for reading only (the viewer, MCP, the settings page), with its media and derived files."""
    db = sqlite3.connect(f"file:{path().as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    _attach(db, readonly=True)
    return db


def _without_references(sql: str, only: str | None = None) -> str:
    """A CREATE TABLE without its column references (to `only`, if given): they cannot cross files."""
    target = re.escape(only) if only else r"\w+"
    return re.sub(rf"\s+REFERENCES\s+{target}\s*\([^)]*\)", "", sql)


def _split(db: sqlite3.Connection) -> None:
    """Move the media and derived tables of an older archive into their own files (D066), once. Copies first and
    checks every count, then drops them from archive.sqlite in one transaction, compacts it and rebuilds the
    full-text index (compacting may renumber the rows it points at)."""
    if not db.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = 'media'").fetchone():
        return
    from . import units
    log.info("archive: moving media into %s and derived data into %s (once)", MEDIA_FILE, DERIVED_FILE)
    db.execute("PRAGMA foreign_keys = OFF")  # the old references point across what is being moved; counts are checked
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = 'media'").fetchone():
            db.rollback()  # another process split it while we waited
            return
        moves = [(t, "media_db") for t in MEDIA_TABLES] + [(t, "derived") for t in DERIVED_TABLES]
        for table, alias in moves:
            row = db.execute("SELECT sql FROM main.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
            if row is None:
                continue
            db.execute(f"DROP TABLE IF EXISTS {alias}.{table}")  # a split interrupted before: start it again
            create = re.sub(rf'^CREATE TABLE\s+"?{table}"?', f"CREATE TABLE {alias}.{table}", _without_references(row[0]))
            db.execute(create)
            for (index,) in db.execute("SELECT sql FROM main.sqlite_master WHERE type = 'index' AND tbl_name = ? AND "
                                       "sql IS NOT NULL", (table,)).fetchall():
                db.execute(re.sub(r"^CREATE (UNIQUE )?INDEX\s+(\w+)", rf"CREATE \1INDEX {alias}.\2", index))
            db.execute(f"INSERT INTO {alias}.{table} SELECT * FROM main.{table}")
            copied = db.execute(f"SELECT count(*) FROM {alias}.{table}").fetchone()[0]
            if copied != db.execute(f"SELECT count(*) FROM main.{table}").fetchone()[0]:
                raise ArchiveError(f"moving {table} copied {copied} rows of a different count: nothing was removed")
        db.execute("DROP TABLE IF EXISTS derived.message_search")
        db.execute(SEARCH_TABLE)
        for table in REFERRING:  # the same table without its reference to media
            row = db.execute("SELECT sql FROM main.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
            if row is None:
                continue
            indexes = [i for (i,) in db.execute("SELECT sql FROM main.sqlite_master WHERE type = 'index' AND "
                                                "tbl_name = ? AND sql IS NOT NULL", (table,))]
            create = re.sub(rf'^CREATE TABLE\s+"?{table}"?', f"CREATE TABLE {table}__new",
                            _without_references(row[0], only="media"))
            db.execute(create)
            db.execute(f"INSERT INTO {table}__new SELECT * FROM main.{table}")
            db.execute(f"DROP TABLE main.{table}")
            db.execute(f"ALTER TABLE {table}__new RENAME TO {table}")
            for index in indexes:
                db.execute(index)
        for table, _ in moves:
            db.execute(f"DROP TABLE IF EXISTS main.{table}")
        db.execute("DROP TABLE IF EXISTS main.message_search")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")
    before = path().stat().st_size
    db.execute("VACUUM main")
    rebuild_search(db)
    log.info("archive: split done; archive.sqlite %s -> %s", units.size(before), units.size(path().stat().st_size))


def rebuild_search(db: sqlite3.Connection) -> int:
    """The full-text index made again from the newest versions and the text in their pictures; returns how many."""
    from . import versions
    db.execute("DELETE FROM message_search")
    count = 0
    for chat_id, message_id in db.execute("SELECT chat_id, message_id FROM latest_versions").fetchall():
        versions.reindex(db, chat_id, message_id)
        count += 1
    db.commit()
    return count


def connect() -> sqlite3.Connection:
    """Open (creating if needed) and migrate the archive; backed up first when there is something to migrate."""
    config.backup_dir().mkdir(parents=True, exist_ok=True)
    config.rebuild_dir().mkdir(parents=True, exist_ok=True)
    config.write_readme()
    existed = path().exists()
    db = sqlite3.connect(f"file:{path().as_posix()}", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 30000")  # the runner's steps and a sync write at once (D061): wait, not fail
    _attach(db, readonly=False)
    version = _schema(db)
    if version > len(MIGRATIONS):
        db.close()
        raise ArchiveError(f"the archive was upgraded by a newer tg-sync (schema {version}; this version knows "
                           f"{len(MIGRATIONS)}): update tg-sync to open it. Nothing was changed.")
    if version < len(MIGRATIONS) and existed and version > 0:
        backup(db, f"upgrading it from schema {version} to {len(MIGRATIONS)}")
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        if _schema(db) >= number:  # another process applied it while we were starting
            continue
        try:
            with db:
                db.executescript(f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {number}; COMMIT;")
        except sqlite3.Error:
            if db.in_transaction:
                db.rollback()
            if _schema(db) >= number:  # it raced us and won: the migration is there
                continue
            raise
        log.info("archive upgraded to schema %d", number)
    db.isolation_level = None  # the split manages its own transactions
    try:
        _split(db)
    except BaseException:
        db.close()  # never leave the files locked behind a failed upgrade
        raise
    db.isolation_level = ""
    return db


def exists() -> bool:
    return path().exists()
