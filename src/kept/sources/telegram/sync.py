"""Sync one chat into the archive for a date range (PLAN phase 3).

1. History, newest first, from the end of the range back to its start, a page at a time; every message recorded as
   a version (versions.py) and its files registered as pending. Committed after each page, so an interrupted run
   simply continues next time: recording is idempotent.
2. Media: each pending file downloaded (synchronously), stored by hash (media.py), then removed from TDLib's own
   cache so it is not kept twice.
Messages that cannot be saved (content protection) are skipped and counted (Q13, postponed).
"""

import json
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core import dataflow, space, units
from kept.core import progress as program
from kept.core.progress import Progress
from kept.core.settings import Settings
from kept.core.throttle import Throttle
from kept.sources.telegram import extras, files, links, origins, people, raw_messages
from kept.sources.telegram.tdjson import TdClient, TdError, TdTimeout
from kept.steps import pipeline
from kept.store import archive, captures, chat_settings, coverage, facts, media, picture, places, versions

log = logging.getLogger("kept.sync")
DOWNLOAD_TIMEOUT = 6 * 3600  # one file; big videos on a slow line


@dataclass
class SyncResult:
    messages: int = 0
    new_versions: int = 0
    unchanged: int = 0  # already archived with the same content: nothing written
    deleted_noticed: int = 0  # archived messages Telegram no longer has (complete reads only)
    protected_skipped: int = 0
    self_destructing: int = 0  # archived as placeholders only (Telegram's API terms)
    files_stored: int = 0
    files_reused: int = 0  # already in the archive from another message or chat: not downloaded again
    files_failed: int = 0
    files_gone: int = 0  # Telegram no longer has them: for good, never retried
    files_replaced: int = 0  # Telegram rebuilt the link preview: a new copy queued in their place (D054)
    space_short: str = ""  # why the downloads stopped short of the disk's floor (Q294), "" when they did not


def _stamp() -> str:  # the time a row changed, as every table keeps it (ISO 8601, UTC)
    return datetime.now(UTC).isoformat(timespec="seconds")


def _failure(row: sqlite3.Row, error: str) -> tuple[str, str]:
    """(status, error) for a download that failed: "try N: why", tried again by the next sync; tries counted by day
    (another sync the same day is the same try), so on the TRIES-th day it is gone, "skipped after 3 tries: why".
    A failure from before tries were counted is the first."""
    tried = 0
    if row["status"] == "failed":
        said = re.match(r"try (\d+): ", row["error"] or "")
        tried = int(said.group(1)) if said else 1
        if (row["updated_at"] or "")[:10] == _stamp()[:10]:
            tried -= 1  # failed already today: this is the same try
    n = tried + 1
    return ("gone", captures.skipped_after(error)) if n >= captures.TRIES else ("failed", f"try {n}: {error}")


# TDLib's file ids last one session (one TdClient) and are then reused for other files. The ids this session gave, by
# file: the reading's (each message it records), the renewals'. The downloads use these, and look any other id up
# again before trying it (D103: they start before the reading has refreshed anything).
_session_ids: dict[int, dict[tuple[int, int, str], int]] = {}  # id(TdClient) -> (chat, message, unique id) -> file id
_session_guard = threading.Lock()


def _given(td: TdClient, key: tuple[int, int, str], file_id: int) -> None:
    with _session_guard:
        _session_ids.setdefault(id(td), {})[key] = file_id


def _given_in(td: TdClient, message: dict) -> None:
    """The ids of a message's files as this session's TDLib gave them."""
    for ref in files.files_of(message):
        if ref.file_id:
            _given(td, (message["chat_id"], message["id"], ref.unique_id), ref.file_id)


def _session_id(td: TdClient, db: sqlite3.Connection, row: sqlite3.Row, chat_id: int) -> int | None:
    """The file's id in this TDLib session: given already (the reading, a renewal), else looked up by its permanent
    remote id (getRemoteFile: offline, no request to Telegram). None when neither can be had."""
    key = (chat_id, row["message_id"], row["unique_id"])
    with _session_guard:
        given = _session_ids.get(id(td), {}).get(key)
    if given:
        return given
    if not row["remote_id"]:
        return None
    try:
        file = td.request({"@type": "getRemoteFile", "remote_file_id": row["remote_id"], "file_type": None})
    except TdError as e:
        log.debug("getRemoteFile for %s: %s", row["unique_id"], e.message)
        return None
    _save_file_id(db, chat_id, row, file["id"], row["remote_id"])
    _given(td, key, file["id"])
    return file["id"]


def _register_files(db: sqlite3.Connection, message: dict) -> int:
    added = 0
    for ref in files.files_of(message):
        cursor = db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at, remote_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET tdlib_file_id = excluded.tdlib_file_id, "
            "remote_id = excluded.remote_id "
            "WHERE message_files.status != 'stored'",
            (
                message["chat_id"],
                message["id"],
                ref.unique_id,
                ref.role,
                ref.size,
                ref.mime,
                ref.file_id,
                _stamp(),
                ref.remote_id,
            ),
        )
        added += cursor.rowcount
    return added


@dataclass
class Incremental:
    """What an incremental read passes over (D079): the stretches earlier runs read, below a date."""

    spans: list[coverage.Span]
    before: int  # messages older than this (Unix time) inside a read stretch are not read again

    @property
    def top(self) -> int:
        return max(s.high for s in self.spans)


def _now() -> int:
    return int(time.time())


def incremental(db: sqlite3.Connection, chat_id: int, settings: Settings) -> Incremental | None:
    """The chat's incremental read, or None for a chat no run has read (read in full)."""
    found = coverage.spans(db, chat_id)
    if not found:
        return None
    return Incremental(found, _now() - settings.sync.reread_days * 86400)


def sync_history(
    td: TdClient,
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    since: int | None,
    until: int | None,
    throttle: Throttle,
    settings: Settings,
    result: SyncResult,
    skip: int = 0,
    limit: int | None = None,
    with_links: bool = True,
    stop: Incremental | None = None,
) -> None:
    """Record the messages of the chat dated within [since, until] (Unix times; None = open). Counting newest
    first within those dates, the first `skip` are passed over and at most `limit` are recorded (OFFSET/LIMIT).
    `stop` (incremental, D079): a message older than its date inside a stretch an earlier run read ends the read
    when that stretch reaches the chat's first message; otherwise the read jumps below the stretch and goes on
    (an interrupted first sync is finished by the next run, holes are filled)."""
    from_id = 0
    if until is not None:
        try:
            from_id = throttle.request(
                td,
                {"@type": "getChatMessageByDate", "chat_id": chat_id, "date": until},
                expected_errors=frozenset({404}),
            )["id"]
        except TdError as e:
            if e.code == 404:
                log.info("%s: no messages before the end of the range", label)
                return
            raise
    progress = Progress(label, total=limit, phase="reading messages", chat_id=chat_id)
    # How much there is to read, for the live bar: the archived messages of these dates (exact for a chat archived
    # in full, a few short when new ones came); none archived (a first sync): how far down the message ids the
    # reading has gone (ids count up within a chat), set page by page below
    progress.estimate = db.execute(
        "SELECT count(*) FROM messages WHERE chat_id = ? AND (? IS NULL OR date >= ?) AND (? IS NULL OR date <= ?)"
        + (" AND (message_id > ? OR date >= ?)" if stop else ""),
        (chat_id, since, since, until, until, *((stop.top, stop.before) if stop else ())),
    ).fetchone()[0]
    boundary = None  # incremental: the first message met that was read before (deletions are concluded above it)
    jumped: set[int] = set()  # incremental: the stretches passed over (their low ids)
    newest_id, newest_date, first_date = 0, 0, None  # for the bar: where the reading began, where the chat begins
    # A chat not wholly archived: the bar says how much of its history is (by time, coverage.share_of_time), not this
    # run's own count (it said "52 of about 69" for a chat of 14,669 messages, 2026-12-16)
    whole = not coverage.summary(db, chat_id).get("complete")
    # Link capture, names and originals: their own line, so the reading line does not repeat unchanged while
    # these (1 request per second) run.
    # the links of each page are asked about right after it is read: a stage of its own beside the reading (Q103),
    # counted against every message read so far
    links_progress = Progress(
        f"{label} checking links", total=0, unit="messages checked", phase="checking links", chat_id=chat_id
    )
    seen: set[int] = set()
    in_range = 0  # messages within the dates met so far, newest first (what skip and limit count)
    present: set[int] = set()  # ids Telegram still returns within the dates (deletion detection)
    complete = skip == 0 and limit is None  # only a full read of the range can tell what is gone
    run_id, run_low, run_high, history_ended = None, 0, 0, False  # the span this run reads (coverage)
    while True:
        page = _history_page(
            td,
            throttle,
            label,
            {
                "@type": "getChatHistory",
                "chat_id": chat_id,
                "from_message_id": from_id,
                "offset": 0,
                "limit": settings.throttle.history_batch_size,
                "only_local": False,
            },
        )
        batch = [m for m in page.get("messages") or [] if m and m["id"] not in seen]
        if not batch:
            history_ended = True  # past the chat's first message
            break
        reached_start, jump = False, 0
        recorded = []
        for message in batch:
            seen.add(message["id"])
            if until is not None and message["date"] > until:
                continue
            if since is not None and message["date"] < since:
                reached_start = True
                break
            span = coverage.span_of(stop.spans, message["id"]) if stop and message["date"] < stop.before else None
            if span is not None and span.low not in jumped:  # read before, outside the window: pass it over
                boundary = boundary or message["id"]
                if run_id is None:  # nothing new: the span still says the newest was checked now
                    run_id = coverage.start(db, chat_id, message["id"], at_newest=True)
                    run_high = message["id"]
                run_low = span.low  # this run's span joins the one read before
                if span.to_start:
                    reached_start = history_ended = True
                else:
                    jump = span.low
                    jumped.add(span.low)
                break
            in_range += 1
            present.add(message["id"])
            if in_range <= skip:
                continue
            if limit is not None and in_range > skip + limit:
                reached_start = True
                complete = False
                break
            if run_id is None:  # read from here on, newest first: the span grows down page by page
                run_id = coverage.start(db, chat_id, message["id"], at_newest=until is None and skip == 0)
            run_low, run_high = message["id"], max(run_high, message["id"])
            if message.get("can_be_saved") is False:
                result.protected_skipped += 1
                progress.update(1, protected_skipped=1)
                continue
            if raw_messages.self_destructing(message):
                message = raw_messages.placeholder(message)  # no content, no files, no links
                result.self_destructing += 1
                progress.update(0, self_destructing=1)
            message = whole_rich_message(td, throttle, message)
            (_, added), pending = archive.writing(  # the page's first write waits for other jobs' (logged)
                db,
                lambda m=message: (raw_messages.record(db, m, "history"), _register_files(db, m)),
                f"{label}: recording message #{message['id'] >> 20}",
            )
            _given_in(td, message)  # its files' ids are this session's: the downloads may use them
            recorded.append(message)
            result.messages += 1
            result.new_versions += int(added)
            result.unchanged += int(not added)
            progress.update(1, new_versions=int(added), unchanged=int(not added), files_found=pending)
        if run_id is not None:  # saved with the page: an interrupted run keeps what it read
            coverage.extend(db, run_id, run_low, run_high)
        picture.fill_missing(db, chat_id)  # fingerprints of the page's photos and videos, from their tiny previews
        db.commit()
        if with_links:  # Instant View, missing previews, x.com mirrors: their files join this run's downloads
            links_progress.estimate = max(progress.estimate, links_progress.done + len(recorded))  # what the
            # reading expects in all, not only what it has read (the bar read 100% throughout, 2026-12-16)
            progress.doing("waiting while this page's links are checked (Links)")
            for _number, message in enumerate(recorded, 1):
                # a capture asked again is skipped once settled (captures.settled)
                def capture(m: dict[str, Any] = message) -> dict[str, int]:
                    found = links.capture(
                        td, db, m, throttle, settings.links.mirrors, settings.links, settings.transcripts.sources
                    )
                    found.update(extras.capture(td, db, m, throttle, settings.links))  # stories, transcripts
                    db.commit()  # message by message: never hold the archive's write lock across Telegram requests
                    return found

                counts = archive.writing(
                    db, capture, f"{label}: checking the links of #{message['id'] >> 20}", timed=False
                )  # Telegram is asked in there: its time is not a lock's
                links_progress.update(1, **counts)
        progress.doing("names and pictures of the people in this page")
        named = people.refresh(
            td,
            db,
            recorded,
            throttle,  # names and avatars for senders and forward origins
            lambda f: store_small_photo(td, db, f, throttle, settings),
        )
        if named:
            links_progress.update(0, **named)
        progress.doing("checking that forwarded originals still exist")
        checked = origins.check(td, db, recorded, throttle)  # do the forwarded originals still exist?
        if checked:
            links_progress.update(0, **checked)
        db.commit()
        log.debug("%s: page done, oldest id %s, date %s", label, batch[-1]["id"], batch[-1]["date"])
        newest_id, newest_date = newest_id or batch[0]["id"], newest_date or batch[0]["date"]
        if whole:
            oldest = batch[-1]
            progress.estimate = 0
            progress.reached = datetime.fromtimestamp(oldest["date"]).strftime("%Y-%m-%d")
            if first_date is None and len(page.get("messages") or []) >= settings.throttle.history_batch_size:
                first_date = first_message_date(td, chat_id, throttle) or 0  # once, not for a chat of one short page
            progress.fraction = coverage.share_of_time(db, chat_id, first_date or 0, newest_date)
            if progress.fraction is not None and progress.fraction_from is None:
                progress.fraction_from = progress.fraction
            links_progress.estimate = 0
            links_progress.fraction = (
                progress.fraction * min(1.0, links_progress.done / max(1, progress.done))
                if progress.fraction is not None
                else None
            )
            links_progress.reached = progress.reached
        elif not progress.estimate or progress.done > progress.estimate:  # the archive's count no longer fits
            progress.estimate = 0
            oldest = batch[-1]
            progress.reached = datetime.fromtimestamp(oldest["date"]).strftime("%Y-%m-%d")
            floor = stop.top if stop and stop.top < newest_id else 0  # incremental: down to what was read before
            if reached_start:  # this page ends the reading: no need to know how far back the chat goes
                pass
            elif stop and not jumped:  # incremental, still above what was read before: by ids, down to it
                progress.fraction = (
                    min(0.99, max(0.0, 1 - (oldest["id"] - floor) / (newest_id - floor))) if floor else None
                )
            else:  # history no run read (the ids say nothing there, and are the account's in Saved Messages):
                # by time, back to the chat's first message, asked for once; not after a short page (TDLib gives
                # fewer when the history is near its start: the next page will say so)
                if first_date is None and len(page.get("messages") or []) >= settings.throttle.history_batch_size:
                    first_date = first_message_date(td, chat_id, throttle) or 0
                progress.fraction = (
                    min(0.99, max(0.0, (newest_date - oldest["date"]) / (newest_date - first_date)))
                    if first_date and newest_date > first_date
                    else None
                )
            # the links follow the reading: its share, as much of it as they have checked, and how far back
            links_progress.estimate = 0
            links_progress.fraction = (
                progress.fraction * min(1.0, links_progress.done / max(1, progress.done))
                if progress.fraction is not None
                else None
            )
            links_progress.reached = progress.reached
        progress.doing("")
        if reached_start:
            break
        from_id = jump or batch[-1]["id"]
        throttle.after_history_page()
    if run_id is not None:
        coverage.extend(db, run_id, run_low, run_high, to_start=history_ended, finished=True)
        db.commit()
    progress.finish()
    links_progress.finish()
    program.mark_done("checking links")
    if complete:
        _detect_deletions(db, chat_id, label, since, until, present, result, above=boundary)


def first_message_date(td: TdClient, chat_id: int, throttle: Throttle) -> int | None:
    """When the chat's first message was sent: its history from message #1 (id 1 << 20), two messages newer
    (offset -2, limit 2): the two oldest (checked 2026-12-16; offset -1 and limit 1, or from id 1, give the newest).
    None when Telegram does not answer so."""
    try:
        found = throttle.request(
            td,
            {
                "@type": "getChatHistory",
                "chat_id": chat_id,
                "from_message_id": 1 << 20,
                "offset": -2,
                "limit": 2,
                "only_local": False,
            },
        )
    except TdError as e:
        log.info(
            "chat %s: its first message's date not found (%s): the bar says how far back, not a share",
            chat_id,
            e.message,
        )
        return None
    dates = [m["date"] for m in found.get("messages") or [] if m.get("date")]
    return min(dates) if dates else None


def _detect_deletions(
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    since: int | None,
    until: int | None,
    present: set[int],
    result: "SyncResult",
    above: int | None = None,
) -> None:
    """After a complete read of [since, until] (down to the message `above`, for an incremental read): archived
    messages in it that Telegram no longer returns were deleted. Recorded once as an event; the archived copy
    stays."""
    query = (
        "SELECT message_id FROM messages m WHERE chat_id = ?"
        + (" AND date >= ?" if since is not None else "")
        + (" AND date <= ?" if until is not None else "")
        + (" AND message_id > ?" if above is not None else "")
        + " AND NOT EXISTS (SELECT 1 FROM message_events e WHERE e.chat_id = m.chat_id AND "
        "e.message_id = m.message_id AND e.event IN ('deleted', 'deleted_by_cleanup'))"
    )
    args = (
        [chat_id]
        + ([since] if since is not None else [])
        + ([until] if until is not None else [])
        + ([above] if above is not None else [])
    )
    gone = [r[0] for r in db.execute(query, args) if r[0] not in present]
    if gone:
        versions.record_deletion(db, chat_id, gone, details={"noticed_by": "sync: missing from history"})
        db.commit()
        result.deleted_noticed += len(gone)
        log.info("%s: %d archived messages are no longer in Telegram (kept in the archive)", label, len(gone))


BIG_FILE = 1 << 20  # files at least this big get a progress line while downloading
UNCAPPED_CHUNK = 8 << 20  # with no speed cap, big files still come in parts of this size, for progress
FIRST_PART = 64 << 10  # an id that may name another file: this much is asked first, then the file is checked
PROGRESS_EVERY = 1.0  # seconds between progress lines of one file


TRANSIENT_RETRIES = 3  # "download has failed or was canceled": tries before counting a file as failed
TRANSIENT_PAUSE = 2.0  # seconds between those tries


def _transient(e: TdError) -> bool:
    """TDLib's catch-all for a download that broke locally, e.g. Windows denying the rename of its temp file while
    an antivirus scans it ("Can't rename ... Access denied" in tdlib.log): usually fine a moment later."""
    return e.code == 400 and "failed or was canceled" in e.message


def download_file(
    td: TdClient,
    file_id: int,
    throttle: Throttle,
    settings: Settings,
    size: int = 0,
    what: str = "",
    unique_id: str = "",
    on_part: Callable[[int, int], None] | None = None,
    unsure: bool = False,
) -> dict:
    """download_file_once, retried TRANSIENT_RETRIES times on a transient local failure."""
    for attempt in range(1, TRANSIENT_RETRIES + 1):
        try:
            return download_file_once(td, file_id, throttle, settings, size, what, unique_id, on_part, unsure)
        except TdError as e:
            if not _transient(e) or attempt == TRANSIENT_RETRIES:
                raise
            log.info(
                "%s: download broke locally (%s); trying again in %.0f s (%d/%d)",
                what or "file",
                e.message,
                TRANSIENT_PAUSE,
                attempt,
                TRANSIENT_RETRIES - 1,
            )
            throttle._wait_until(throttle.clock() + TRANSIENT_PAUSE, "transient download failure")
    raise AssertionError("unreachable")


def download_file_once(
    td: TdClient,
    file_id: int,
    throttle: Throttle,
    settings: Settings,
    size: int = 0,
    what: str = "",
    unique_id: str = "",
    on_part: Callable[[int, int], None] | None = None,
    unsure: bool = False,
) -> dict:
    """Download one file in parts (download_chunk_bytes under the speed cap, UNCAPPED_CHUNK without it), pausing
    between parts to hold the cap. TDLib keeps the parts; the last call reports the file complete. A file of
    BIG_FILE or more reports its progress every PROGRESS_EVERY seconds. `unsure`: the id may be from an earlier
    session and name another file now: the first part asked is small (FIRST_PART), and checked before the rest."""
    capped = settings.throttle.download_bytes_per_second > 0
    chunk = settings.throttle.download_chunk_bytes if capped else (UNCAPPED_CHUNK if size > UNCAPPED_CHUNK else 0)
    big = size >= BIG_FILE
    started = last_report = throttle.clock()
    if big:
        log.info("%s · %s", what or "downloading a file", units.size(size))
    offset = 0
    total = size  # Telegram's declared size, corrected from each answer: a preview's video can be far bigger
    throttle.before_telegram()  # starting a file counts as one of our requests
    while True:
        limit = FIRST_PART if unsure and offset == 0 and (chunk == 0 or chunk > FIRST_PART) else chunk
        file = throttle.request(
            td,
            {
                "@type": "downloadFile",
                "file_id": file_id,
                "priority": 1,
                "offset": offset,
                "limit": limit,
                "synchronous": True,
            },
            timeout=DOWNLOAD_TIMEOUT,
            paced=False,
            expected_errors=frozenset({400}),
        )  # stale id: renewed by the caller
        if offset == 0 and unique_id and _unique_id(file) not in ("", unique_id):
            # a reused id naming another file: stop now, not after downloading all of it (a preview video declared
            # at 6 MB was 237 MB and counting, 2026-12-14); the caller renews the id
            try:
                td.request({"@type": "cancelDownloadFile", "file_id": file_id, "only_if_pending": False})
            except TdError as e:
                log.debug("cancelDownloadFile %s: %s", file_id, e.message)
            raise WrongFile(f"file id {file_id} is now {_unique_id(file)}, not {unique_id}")
        local = file.get("local") or {}
        if local.get("is_downloading_completed"):
            throttle.after_download(max((file.get("size") or 0) - offset, 0))
            return file
        ready = local.get("downloaded_prefix_size", 0)  # contiguous bytes available from `offset`
        if ready <= 0:
            raise RuntimeError("download stopped without progress")
        throttle.after_download(ready)
        offset += ready
        total = max(file.get("size") or file.get("expected_size") or total, offset)  # never less than we have
        if on_part:
            on_part(offset, total)  # the viewer's bar moves within a big file too
        now = throttle.clock()
        if (big or total >= BIG_FILE) and now - last_report >= PROGRESS_EVERY:
            last_report = now
            rate = offset / max(now - started, 1e-9)
            left = max(total - offset, 0) / rate if rate else 0
            minutes, seconds = divmod(int(left), 60)
            log.info(
                "%s · %s of %s (%d%%) · %s/s · about %d:%02d left",
                what or "downloading",
                units.size(offset),
                units.size(total),
                100 * offset / total if total else 0,
                units.size(rate),
                minutes,
                seconds,
                extra={"live": True},
            )


class WrongFile(Exception):
    """TDLib returned a different file than the one asked for (a reused file id)."""


class FileGone(Exception):
    """The message no longer holds this file: Telegram replaced its link preview, or the message was edited."""


class FileReplaced(Exception):
    """Telegram rebuilt the message's link preview: this copy of the file is gone, a new one is queued (D054)."""


def _unique_id(file: dict) -> str:
    return (file.get("remote") or {}).get("unique_id", "")


def repair_mismatched(db: sqlite3.Connection, chat_id: int) -> int:
    """Stored files whose type contradicts their role (a 'video' that is a JPEG: the work of a reused file id before
    downloads were checked) go back to the queue, with an id that must be renewed. Returns how many."""
    rows = db.execute(
        "SELECT f.message_id, f.unique_id FROM message_files f JOIN media_info i USING (sha256) "
        "WHERE f.chat_id = ? AND f.status = 'stored' AND ((f.role LIKE '%video%' AND i.format IN ('JPEG', 'PNG', "
        "'WebP', 'GIF')) OR (f.role LIKE '%photo' AND i.format IN ('MP4', 'MOV', 'WebM')))",
        (chat_id,),
    ).fetchall()
    for message_id, unique_id in rows:
        db.execute(
            "UPDATE message_files SET status = 'pending', sha256 = NULL, tdlib_file_id = 0, "
            "error = 'repair: stored file did not match its role', updated_at = ? "
            "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
            (_stamp(), chat_id, message_id, unique_id),
        )
    db.commit()
    return len(rows)


def _save_file_id(db: sqlite3.Connection, chat_id: int, row: sqlite3.Row, file_id: int, remote_id: str) -> None:
    db.execute(
        "UPDATE message_files SET tdlib_file_id = ?, remote_id = ? WHERE chat_id = ? AND message_id = ? "
        "AND unique_id = ?",
        (file_id, remote_id, chat_id, row["message_id"], row["unique_id"]),
    )
    db.commit()  # before the download: an open write would lock the viewer out for the whole file (2026-12-14)
    log.debug("renewed file id for %s: %s -> %s", row["unique_id"], row["tdlib_file_id"], file_id)


def whole_rich_message(td: TdClient, throttle: Throttle, message: dict) -> dict:
    """The message with its whole rich content (D199): Telegram may send a long rich message's start only
    (`is_full` false), the rest asked for with getFullRichMessage. Any other message as it is; the start when the
    whole cannot be had."""
    content = message.get("content") or {}
    rich = content.get("message") or {}
    if content.get("@type") != raw_messages.RICH or rich.get("is_full") is not False:
        return message
    try:
        whole = throttle.request(
            td,
            {"@type": "getFullRichMessage", "chat_id": message["chat_id"], "message_id": message["id"]},
            expected_errors=frozenset({400, 404}),
        )
    except TdError as e:
        log.info("message %s: only the start of its rich content kept (%s)", message["id"] >> 20, e.message)
        return message
    return {**message, "content": {**content, "message": whole}}


def _record_fresh(db: sqlite3.Connection, fresh: dict) -> int | None:
    """The message as getMessage has it now, kept as a new version when it differs (a link preview Telegram
    rebuilt, an edit), and its new files queued. The version number in force, or None when it may not be kept."""
    if fresh.get("can_be_saved") is False or raw_messages.self_destructing(fresh):
        return None
    version_no, _ = raw_messages.record(db, fresh, "download")
    _register_files(db, fresh)
    db.commit()
    return version_no


def _missing(
    td: TdClient,
    db: sqlite3.Connection,
    row: sqlite3.Row,
    old: dict,
    fresh: dict,
    version_no: int | None,
    throttle: Throttle,
) -> Exception:
    """What became of a file the fresh message no longer holds (D054). Telegram rebuilds a link preview now and then
    (one preview is shared by every message linking there), and a rebuilt preview carries new copies of its files
    under new ids: FileReplaced when the fresh message has one of the same kind, or else Telegram's preview of the
    link asked afresh has; FileGone when neither does."""
    kind = files.describe_role(row["role"])
    if version_no is not None and any(files.describe_role(f.role) == kind for f in files.files_of(fresh)):
        return FileReplaced(f"Telegram rebuilt the link preview; the new copy is in version {version_no}")
    url = ((old.get("content") or {}).get("link_preview") or {}).get("url")
    if row["role"].startswith("link_preview") and url:
        preview = links.refresh_preview(td, throttle, db, fresh, url)
        if preview and any(files.describe_role(f.role) == kind for f in files.files_in(preview, "link_preview")):
            return FileReplaced(
                "Telegram rebuilt the link preview without it; a fresh preview of the link brought a new copy"
            )
    return FileGone(
        "Telegram no longer has this file in the message (its link preview was replaced, or the message was edited)"
    )


def renew_from_message(
    td: TdClient, db: sqlite3.Connection, row: sqlite3.Row, chat_id: int, throttle: Throttle
) -> int | None:
    """The file's id in the message as Telegram has it now. Unlike getRemoteFile's, this id knows its source, so
    TDLib can refresh an expired file reference (getRemoteFile's ids fail with "File source is not found" in
    tdlib.log). The fresh message is kept as a version when it changed. None if the message cannot be had;
    FileReplaced or FileGone if it no longer holds the file (_missing). Files of link captures (mirrors, linked
    posts, previews built later) were never in the message: None.
    The file is looked for in every kept version, newest first: one that an older version held and the newest does
    not (a link preview Telegram took away) was retried as failed on every sync, for ever (a YouTube preview's
    video, 2026-12-23), when it is gone."""
    held = _version_holding(db, chat_id, row["message_id"], row["unique_id"])
    if held is None:
        return None
    try:
        fresh = throttle.request(
            td,
            {"@type": "getMessage", "chat_id": chat_id, "message_id": row["message_id"]},
            expected_errors=frozenset({400, 404}),
        )
    except TdError as e:
        log.debug("getMessage %s for its file %s: %s", row["message_id"], row["unique_id"], e.message)
        return None
    fresh = whole_rich_message(td, throttle, fresh)  # its start alone would be a version of its own
    version_no = _record_fresh(db, fresh)
    file = files.find_file(fresh, row["unique_id"])
    if file is None:
        raise _missing(td, db, row, held, fresh, version_no, throttle)
    _save_file_id(db, chat_id, row, file["id"], (file.get("remote") or {}).get("id") or row["remote_id"])
    _given(td, (chat_id, row["message_id"], row["unique_id"]), file["id"])
    return file["id"]


def _version_holding(db: sqlite3.Connection, chat_id: int, message_id: int, unique_id: str) -> dict | None:
    """The newest kept version of the message holding this file, None when none did (a link capture's file)."""
    for (raw,) in db.execute(
        "SELECT raw FROM message_versions WHERE chat_id = ? AND message_id = ? ORDER BY version_no DESC",
        (chat_id, message_id),
    ):
        message = json.loads(raw)
        if files.find_file(message, unique_id) is not None:
            return message
    return None


def renew_file_id(
    td: TdClient, db: sqlite3.Connection, row: sqlite3.Row, chat_id: int, throttle: Throttle
) -> int | None:
    """A fresh TDLib file id for a queued file whose id is from an earlier session ("File not found") or whose
    file reference expired: from the message itself first (renew_from_message), else via its permanent remote id:
    from the row, or found again in the stored message or link capture. None if impossible."""
    file_id = renew_from_message(td, db, row, chat_id, throttle)
    if file_id is not None:
        return file_id
    remote_id = row["remote_id"]
    if not remote_id:
        from kept.store import captures

        sources = [
            r[0]
            for r in db.execute(
                "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat_id, row["message_id"])
            )
        ]
        sources += [  # its captures' answers, a page kind's from the page (D252)
            c["raw"]
            for c in captures.answers(
                db,
                db.execute(
                    "SELECT * FROM link_captures WHERE chat_id = ? AND message_id = ?", (chat_id, row["message_id"])
                ),
            )
            if c["raw"]
        ]
        remote_id = next(
            (found for raw in sources if (found := files.find_remote_id(json.loads(raw), row["unique_id"]))), ""
        )
    if not remote_id:
        return None
    try:
        file = throttle.request(td, {"@type": "getRemoteFile", "remote_file_id": remote_id, "file_type": None})
    except TdError as e:
        log.debug("getRemoteFile for %s: %s", row["unique_id"], e.message)
        return None
    _save_file_id(db, chat_id, row, file["id"], remote_id)
    _given(td, (chat_id, row["message_id"], row["unique_id"]), file["id"])
    return file["id"]


def mirror_name(db: sqlite3.Connection, chat_id: int, message_id: int) -> str:
    rule = db.execute(
        "SELECT detail FROM link_captures WHERE chat_id = ? AND message_id = ? AND "
        "kind = 'mirror_preview' AND status = 'ok' ORDER BY id DESC LIMIT 1",
        (chat_id, message_id),
    ).fetchone()
    return rule[0] if rule and rule[0] else ""


def describe_file(db: sqlite3.Connection, chat_id: int, message_id: int, role: str) -> str:
    """'FixupX video · message of 2026-11-30 00:39' from a file's role and its message."""
    what = files.describe_role(role, mirror_name(db, chat_id, message_id))
    sent = db.execute(
        "SELECT date FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()
    when = datetime.fromtimestamp(sent[0]).strftime("%Y-%m-%d %H:%M") if sent else f"message {message_id >> 20}"
    return f"{what} · message of {when}"


def _reuse_stored(db: sqlite3.Connection, chat_id: int, row: sqlite3.Row) -> bool:
    """Point the file at a copy already in the archive under the same unique_id (Telegram's permanent id of a file,
    the same in every chat). Media is content-addressed, so it was never stored twice; this saves the download."""
    if not row["unique_id"]:
        return False
    found = db.execute(
        "SELECT f.sha256 FROM message_files f JOIN media USING (sha256) WHERE f.unique_id = ? AND "
        "f.status = 'stored' LIMIT 1",
        (row["unique_id"],),
    ).fetchone()
    if found is None:
        return False
    key = (chat_id, row["message_id"], row["unique_id"])
    if row["status"] == "failed":  # it had failed before: keep a record that it recovered
        db.execute(
            "INSERT INTO download_recoveries (chat_id, message_id, unique_id, role, error, failed_at, "
            "recovered_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (*key, row["role"], row["error"] or "", row["updated_at"], _stamp()),
        )
    db.execute(
        "UPDATE message_files SET status = 'stored', sha256 = ?, error = NULL, updated_at = ? "
        "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
        (found[0], _stamp(), *key),
    )
    db.commit()
    log.debug("file %s of message %s: already stored from another message, reused", row["unique_id"], row["message_id"])
    return True


def _files_share(db: sqlite3.Connection, chat_id: int, progress: Progress, last: float) -> float:
    """The download ring in messages (Q118): of the chat's messages with files, those whose every file is stored;
    counted again at most every 30 seconds. Returns when it was."""
    if last and time.monotonic() - last < 30:
        return last
    total, done = db.execute(
        "SELECT count(*), coalesce(sum(done), 0) FROM (SELECT min(status = 'stored') AS done "
        "FROM message_files WHERE chat_id = ? GROUP BY message_id)",
        (chat_id,),
    ).fetchone()
    progress.share = done / total if total else None
    return time.monotonic()


def download_pending(
    td: TdClient,
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    throttle: Throttle,
    settings: Settings,
    result: SyncResult,
    only: set[int] | None = None,
    on_stored: Callable[[], None] | None = None,
    again: bool = False,
    stop: threading.Event | None = None,
    asked: set[str] | None = None,
) -> None:
    """Download the chat's pending and failed files; `asked` (their unique ids): those alone, asked for on a card
    (download on demand), whatever the chat's files setting holds back. `only`: the new copies queued for these messages in this run
    (files Telegram replaced), downloaded in a second pass. `on_stored`: called after each file is kept (the runner's
    steps wake up for it). `again`: a later pass of the same run, for the files the reading found since: the pending
    ones only (what failed was tried already), said quietly. `stop`: set, no further file is begun. The chat's own
    files setting (D080) leaves bigger files, or all, pending."""
    cap = None if asked else chat_settings.file_cap(chat_settings.values(db, chat_id))
    if cap == 0:
        if not again:
            log.info("%s: files are off in this chat's settings: none downloaded", label)
        return
    columns = (
        "SELECT message_id, unique_id, role, size, mime, tdlib_file_id, remote_id, status, error, updated_at "
        "FROM message_files WHERE chat_id = ? "
    )
    if asked:
        marks = ",".join("?" * len(asked))
        rows = db.execute(
            columns + f"AND status IN ('pending', 'failed') AND unique_id IN ({marks}) ORDER BY message_id DESC",
            (chat_id, *sorted(asked)),
        ).fetchall()
    elif only is None:
        wanted = "('pending')" if again else "('pending', 'failed')"
        rows = db.execute(columns + f"AND status IN {wanted} ORDER BY message_id DESC", (chat_id,)).fetchall()
    else:
        marks = ",".join("?" * len(only))
        rows = db.execute(
            columns + f"AND status = 'pending' AND message_id IN ({marks}) ORDER BY message_id DESC",
            (chat_id, *sorted(only)),
        ).fetchall()
    if cap is not None:
        bigger = [r for r in rows if (r["size"] or 0) > cap]
        if bigger and not again:
            log.info(
                "%s: %s over %s left for later (this chat's settings)",
                label,
                units.count(len(bigger), "file"),
                units.size(cap),
            )
            rows = [r for r in rows if (r["size"] or 0) <= cap]
    if not rows:
        return
    replaced: set[int] = set()
    if settings.throttle.parallel_downloads > 1:
        log.warning(
            "parallel_downloads = %d is not implemented yet; downloading one file at a time",
            settings.throttle.parallel_downloads,
        )
    progress = Progress(
        f"{label} media",
        total=len(rows),
        unit="files",
        phase="downloading files",
        chat_id=chat_id,
        total_bytes=sum(r["size"] or 0 for r in rows),
    )
    if (
        only is None and not asked
    ):  # the bar against the whole chat (the user, 2026-12-16): its files stored before this run
        stored, stored_bytes = db.execute(
            "SELECT count(*), coalesce(sum(size), 0) FROM message_files WHERE chat_id = ? AND status = 'stored'",
            (chat_id,),
        ).fetchone()
        progress.earlier = {"done": stored, "bytes": stored_bytes}
    shared_at = _files_share(db, chat_id, progress, 0.0)
    for index, row in enumerate(rows):
        if stop is not None and stop.is_set():
            break
        if _reuse_stored(db, chat_id, row):  # the same file came with another message or chat: no download
            result.files_reused += 1
            progress.update(1, reused=1)
            if on_stored:
                on_stored()
            continue
        if not throttle.download_budget_left():
            log.info("%s: max_download_bytes_per_run reached; %d files left for the next run", label, len(rows) - index)
            break
        # TDLib's copy, then the store's: twice its size for a moment (Q294)
        if short := space.short_of(2 * (row["size"] or 0), settings):
            log.info("%s: downloads wait: %s; %d files left", label, short, len(rows) - index)
            result.space_short = short
            break
        if index:
            throttle.between_files()
        key = (chat_id, row["message_id"], row["unique_id"])
        described = describe_file(db, chat_id, row["message_id"], row["role"])
        what = f"{label}: file {index + 1}/{len(rows)} · {described}"

        def on_part(got: int, of: int, described: str = described) -> None:
            progress.current_file(described, got, of)

        file_id = _session_id(td, db, row, chat_id)  # never an id an earlier session gave: it may name another file
        unsure = file_id is None  # no id of this session to be had: the old one, its first part checked first
        file_id = file_id or row["tdlib_file_id"]
        try:
            # TDLib's file ids last one session and get reused: an old id can fail ("File not found") or, worse,
            # name a different file. Either way, renew it from the permanent remote id and try again.
            try:
                file = download_file(
                    td, file_id, throttle, settings, row["size"], what, row["unique_id"], on_part, unsure
                )
                if _unique_id(file) not in ("", row["unique_id"]):
                    raise WrongFile(f"file id {file_id} is now {_unique_id(file)}, not {row['unique_id']}")
            except (TdError, WrongFile) as e:
                if isinstance(e, TdError) and e.code != 400:
                    raise
                log.debug("%s: renewing file id for %s: %s", label, row["unique_id"], e)
                file_id = renew_file_id(td, db, row, chat_id, throttle)
                if file_id is None:
                    raise
                file = download_file(td, file_id, throttle, settings, row["size"], what, row["unique_id"], on_part)
                if _unique_id(file) not in ("", row["unique_id"]):
                    raise WrongFile(f"renewed file id {file_id} is {_unique_id(file)}, not {row['unique_id']}") from e
            local = file.get("local") or {}
            if not local.get("is_downloading_completed") or not local.get("path"):
                raise RuntimeError("download did not complete")

            def keep(
                path: Path = Path(local["path"]), row: sqlite3.Row = row, key: tuple[int, int, str] = key
            ) -> media.Stored:
                kept = media.store(db, path, settings.media, row["mime"])
                if row["status"] == "failed":  # it had failed before: keep a record that it recovered
                    db.execute(
                        "INSERT INTO download_recoveries (chat_id, message_id, unique_id, role, error, "
                        "failed_at, recovered_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (*key, row["role"], row["error"] or "", row["updated_at"], _stamp()),
                    )
                db.execute(
                    "UPDATE message_files SET status = 'stored', sha256 = ?, error = NULL, updated_at = ? "
                    "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                    (kept.sha256, _stamp(), *key),
                )
                db.commit()
                return kept

            stored = archive.writing(db, keep, f"{label}: keeping {described}", timed=False)  # a big file's copying
            result.files_stored += 1
            progress.update(1, stored=1, bytes=stored.size)
            shared_at = _files_share(db, chat_id, progress, shared_at)
            if on_stored:
                on_stored()
            try:  # the archive holds it now; free TDLib's copy
                td.request({"@type": "deleteFile", "file_id": file_id})
            except TdError as e:
                log.debug("deleteFile %s: %s", file_id, e.message)
        except FileReplaced as e:  # this copy is gone; the new one is queued and downloaded below
            db.execute(
                "UPDATE message_files SET status = 'gone', error = ?, updated_at = ? "
                "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (str(e), _stamp(), *key),
            )
            db.commit()
            result.files_replaced += 1
            replaced.add(row["message_id"])
            log.info("%s: file %s of message %s was replaced: %s", label, row["role"], row["message_id"], e)
            progress.update(1, replaced=1)
        except FileGone as e:  # not a failure: nothing left to retry
            db.execute(
                "UPDATE message_files SET status = 'gone', error = ?, updated_at = ? "
                "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (str(e), _stamp(), *key),
            )
            db.commit()
            result.files_gone += 1
            log.info("%s: file %s of message %s is gone: %s", label, row["role"], row["message_id"], e)
            progress.update(1, gone=1)
        except (TdError, RuntimeError, OSError, WrongFile) as e:
            status, error = _failure(row, str(e))
            db.execute(
                "UPDATE message_files SET status = ?, error = ?, updated_at = ? "
                "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (status, error, _stamp(), *key),
            )
            db.commit()
            if status == "gone":
                result.files_gone += 1
                log.warning("%s: file %s of message %s %s", label, row["role"], row["message_id"], error)
                progress.update(1, gone=1)
                continue
            result.files_failed += 1
            log.warning("%s: file %s of message %s failed (%s)", label, row["role"], row["message_id"], error)
            progress.update(1, failed=1)
    progress.finish()
    if replaced and only is None:
        download_pending(td, db, chat_id, label, throttle, settings, result, only=replaced, on_stored=on_stored)
    if only is None and extras.keep_transcripts(db, chat_id):  # its voice files given Telegram's transcripts (Q299)
        db.commit()


def store_small_photo(
    td: TdClient, db: sqlite3.Connection, file_obj: dict[str, Any], throttle: Throttle, settings: Settings
) -> str | None:
    """Download a small profile photo into the media store; returns its sha256, or None if it cannot be had.
    The file id may be from an earlier TDLib session (a chat or a person saved before the login was made again) and
    name another file now: what comes back is checked against the photo's unique id, and the id renewed from the
    photo's remote id when it fails or names another file (a group showed someone else's picture, 2026-12-20)."""
    remote = file_obj.get("remote") or {}
    remote_id, unique_id = remote.get("id"), remote.get("unique_id", "")
    try:
        file_id: int = file_obj["id"]  # TDLib's file objects always carry their id
        try:
            file = _small_photo(td, file_id, unique_id, throttle, settings)
        except (TdError, WrongFile) as e:
            if isinstance(e, TdError) and e.code != 400 or not remote_id:
                raise
            log.debug("small photo %s: renewing its file id: %s", unique_id, e)
            file_id = throttle.request(td, {"@type": "getRemoteFile", "remote_file_id": remote_id, "file_type": None})[
                "id"
            ]
            file = _small_photo(td, file_id, unique_id, throttle, settings)
        stored = media.store(db, Path(file["local"]["path"]), settings.media, "image/jpeg")
        td.request({"@type": "deleteFile", "file_id": file_id})
        return stored.sha256
    except (TdError, RuntimeError, OSError, KeyError, WrongFile) as e:
        log.debug("small photo %s not saved: %s", unique_id, e)
        return None


def _small_photo(td: TdClient, file_id: int, unique_id: str, throttle: Throttle, settings: Settings) -> dict:
    """The downloaded small photo, if `file_id` still names the photo `unique_id` (WrongFile if not)."""
    file = download_file(td, file_id, throttle, settings, unique_id=unique_id, unsure=True)
    if _unique_id(file) not in ("", unique_id):
        raise WrongFile(f"file id {file_id} is now {_unique_id(file)}, not {unique_id}")
    return file


def refresh_chat(td: TdClient, db: sqlite3.Connection, chat_id: int, throttle: Throttle, settings: Settings) -> None:
    """Update the chat's row in the chat list (title, kind) and its avatar, fetched only when Telegram's changed."""
    from kept.sources.telegram import chats

    chat = throttle.request(td, {"@type": "getChat", "chat_id": chat_id})
    my_id = throttle.request(td, {"@type": "getMe"})["id"]
    kind = chats._kind(chat, my_id)
    title = "Saved Messages" if kind == "saved" else chat.get("title", str(chat_id))
    db.execute(
        "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', ?, ?) "
        "ON CONFLICT (chat_id) DO UPDATE SET kind = excluded.kind, title = excluded.title, raw = excluded.raw",
        (chat_id, kind, title, json.dumps(chat, ensure_ascii=False), _stamp()),
    )
    from kept.store import ids

    ids.container(db, chat_id)  # its stable id (D111)
    chats.save_username(db, chat_id, chats.public_username(td, chat))  # its posts' public links (D200)
    db.commit()  # before the avatar download
    small = (chat.get("photo") or {}).get("small") or {}
    unique_id = (small.get("remote") or {}).get("unique_id")
    if not unique_id:
        db.commit()
        return
    known = db.execute("SELECT unique_id FROM chat_photos WHERE chat_id = ?", (chat_id,)).fetchone()
    if known and known[0] == unique_id:
        db.commit()
        return
    sha = store_small_photo(td, db, small, throttle, settings)
    if sha:
        db.execute(
            "INSERT INTO chat_photos (chat_id, unique_id, sha256, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (chat_id) DO UPDATE SET unique_id = excluded.unique_id, sha256 = excluded.sha256, "
            "updated_at = excluded.updated_at",
            (chat_id, unique_id, sha, _stamp()),
        )
    else:
        log.warning("chat %s: avatar not saved", chat_id)
    db.commit()


def capture_links(
    td: TdClient,
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    settings: Settings,
    throttle: Throttle,
    with_media: bool = True,
    no_files: str = "off for this run (--no-media)",
    asked: links.Asked | None = None,
) -> SyncResult:
    """The links of every message already archived, without reading the history again: only links not yet
    captured (or failed) reach Telegram. Then the files found are downloaded, unless with_media is False (`no_files`
    says why on the page: the background run's files pass downloads them, 2026-12-22).

    Its bar counts the messages with a link never asked about (`asked`, read once by a pass over many chats), as
    the run's links pass counts each chat's share: the chat's figure is part of the run's whole, never the chat's
    every message (its Links said "3.1k left" while the run's said 7, 2026-12-28)."""
    result = SyncResult()
    rows = db.execute("SELECT raw FROM latest_versions WHERE chat_id = ? ORDER BY message_id DESC", (chat_id,))
    found = rows.fetchall()
    asked = asked or links.Asked(db, settings)
    to_ask = {i for i, (raw,) in enumerate(found) if asked.needs(db, json.loads(raw))}
    program.plan(
        ["checking links", *(["downloading files"] if with_media else [])],
        {} if with_media else {"downloading files": no_files},
    )
    progress = Progress(f"{label} links", total=len(to_ask), unit="messages", phase="checking links", chat_id=chat_id)
    from kept.core import limits

    try:
        with limits.take(f"chat:{chat_id}", f"{limits.who()} (capturing the links of {label})"):  # D150
            return _capture(td, db, found, to_ask, chat_id, label, settings, throttle, with_media, result, progress)
    finally:
        program.plan([])


def _capture(
    td: TdClient,
    db: sqlite3.Connection,
    found: list[sqlite3.Row],
    to_ask: set[int],
    chat_id: int,
    label: str,
    settings: Settings,
    throttle: Throttle,
    with_media: bool,
    result: SyncResult,
    progress: Progress,
) -> SyncResult:
    for i, (raw,) in enumerate(found):
        message = json.loads(raw)
        counts = links.capture(
            td, db, message, throttle, settings.links.mirrors, settings.links, settings.transcripts.sources
        )
        counts.update(extras.capture(td, db, message, throttle, settings.links))
        db.commit()  # message by message: never hold the archive's write lock across Telegram requests
        progress.update(1 if i in to_ask else 0, **counts)  # a message with nothing to ask is no step forward
    progress.finish()
    program.mark_done("checking links")
    if with_media:
        download_pending(td, db, chat_id, label, throttle, settings, result)
        program.mark_done("downloading files")
    return result


class TimedChat(Exception):
    """The chat deletes its messages after a while (Telegram's auto-delete timer): not synced."""


def auto_delete_time(td: TdClient, chat_id: int, throttle: Throttle) -> int:
    """Seconds after which Telegram deletes the chat's messages (its auto-delete timer), 0 when it keeps them."""
    return int(throttle.request(td, {"@type": "getChat", "chat_id": chat_id}).get("message_auto_delete_time") or 0)


HISTORY_RETRY_PAUSE = 30.0  # seconds (varied) before asking again for a page of history TDLib did not answer


def _history_page(td: TdClient, throttle: Throttle, label: str, request: dict[str, Any]) -> dict[str, Any]:
    """A page of history, asked once more after a pause when TDLib did not answer in time: one slow answer ended a
    whole sync (2026-12-17). A second timeout ends it, recorded."""
    try:
        return throttle.request(td, request)
    except TdTimeout:
        from kept.core import waiting

        pause = waiting.jittered(HISTORY_RETRY_PAUSE)
        log.warning("%s: Telegram did not answer a page of history in time; asking again in %.0f s", label, pause)
        throttle._wait_until(throttle.clock() + pause, "a page of history timed out")
        return throttle.request(td, request)


def sync_chat(
    td: TdClient,
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    since: int | None,
    until: int | None,
    settings: Settings,
    throttle: Throttle | None = None,
    with_media: bool = True,
    skip: int = 0,
    limit: int | None = None,
    with_links: bool = True,
    full: bool = False,
    with_steps: bool = True,
    leftover: list | None = None,
) -> SyncResult:
    """Sync one chat: its history (incremental unless `full`, the chat is set to full, or a range is given: D079),
    then its files and the offline steps, as the chat's own settings allow (D080). Without `with_steps` (the
    background run, which runs the offline steps beside its passes over every chat: D135) no step runs here.
    Its Telegram part writes the chat (`chat:<id>`, to write, D150), let go when that part ends; the offline steps,
    started beside the downloads, go on reading it. Given `leftover` (a list), the steps still running are handed
    over in it (a Leftover), to be finished once Telegram's session is closed; without, they are finished here."""
    throttle = throttle or Throttle(settings.throttle)
    chosen = chat_settings.values(db, chat_id)
    asked = settings
    settings = chat_settings.applied(settings, chosen)
    no_files = (
        "no downloads asked for this run"
        if not with_media
        else "files are off in this chat's settings"
        if chosen["files"] == "none"
        else ""
    )
    with_media = with_media and not no_files
    ranged = since is not None or until is not None or skip or limit is not None
    stop = None if full or chosen["sync_mode"] == "full" or ranged else incremental(db, chat_id, settings)
    if timer := auto_delete_time(td, chat_id, throttle):  # its messages could only be kept as placeholders
        from kept.core.render import duration

        raise TimedChat(
            f"its messages disappear after {duration(timer)} (Telegram's auto-delete timer); "
            f"Telegram's API terms forbid keeping them, so it is not synced"
        )
    result = SyncResult()
    window = (f", skipping the newest {skip}" if skip else "") + (f", at most {limit}" if limit is not None else "")
    # a plain sentence: "Made-up chat: syncing messages from the chat's first message to its newest" (no --from/--to)
    if stop:
        log.info(
            "%s: incremental sync: the new messages, then the last %s again (Settings, Sync)",
            label,
            units.count(settings.sync.reread_days, "day"),
        )
    else:
        log.info(
            "%s: syncing messages from %s to %s%s",
            label,
            _fmt(since, "the chat's first message"),
            _fmt(until, "its newest" if since is None else "the newest"),
            window,
        )
    facts.fill_missing(db, chat_id)  # facts missing (derived.sqlite remade), or from an older derivation
    if moved := places.refresh(db, asked.duplicates):  # the forwards' rules changed in settings.toml (D165)
        log.info("placed %s again by the settings' rules for forwards", units.count(moved, "message"))
    db.commit()
    program.plan(*_program(asked, chosen, no_files, "" if with_links else "off for this run (--no-links)"))
    from kept.core import limits

    rest = None
    try:
        with limits.take(f"chat:{chat_id}", f"{limits.who()} (syncing {label})"):
            rest = _sync_steps(
                td,
                db,
                chat_id,
                label,
                since,
                until,
                settings,
                throttle,
                with_media,
                skip,
                limit,
                with_links,
                result,
                stop,
                with_steps,
            )
    finally:
        if rest is None:  # failed or stopped: no steps go on
            program.plan([])
    log.info(
        "%s: Telegram's part done: %d messages (%d unchanged), %d new versions, %d files stored (%.1f MB), %d "
        "reused from the archive, %d failed, %d gone, %d replaced by new copies, %d protected skipped, %d "
        "self-destructing kept as placeholders, %.0f s spent waiting on the throttle",
        label,
        result.messages,
        result.unchanged,
        result.new_versions,
        result.files_stored,
        throttle.downloaded_bytes / 1e6,
        result.files_reused,
        result.files_failed,
        result.files_gone,
        result.files_replaced,
        result.protected_skipped,
        result.self_destructing,
        throttle.total_waited,
    )
    if leftover is not None:
        leftover.append(rest)
    else:
        rest.finish()
    return result


class Leftover:
    """A chat's offline steps still running when its Telegram part is done (D150; the user: "you should not lock a
    resource you are not writing"): finished once Telegram's session is closed, or stopped after their batch for the
    next chat's turn at Telegram and run again after it (`again`)."""

    def __init__(
        self,
        runner: pipeline.Runner,
        worker: threading.Thread,
        label: str,
        chat_id: int | None,
        make: Callable[[], list],
    ) -> None:
        self.runner, self.worker, self.label, self.chat_id, self.make = runner, worker, label, chat_id, make

    @classmethod
    def start(
        cls,
        steps: list,
        label: str,
        chat_id: int | None,
        make: Callable[[], list],
        runner: pipeline.Runner | None = None,
    ) -> "Leftover":
        runner = runner or pipeline.Runner(archive.connect, label=label, chat_id=chat_id)
        worker = threading.Thread(target=runner.run, args=(steps,), name="offline-steps", daemon=True)
        worker.start()
        return cls(runner, worker, label, chat_id, make)

    def finish(self) -> None:
        """Wait for the steps to end (in short waits: Stop reaches it, D089); say which stopped on an error."""
        try:
            pipeline.join(self.worker)
        except KeyboardInterrupt:
            self.runner.stop()
            raise
        finally:
            program.plan([])
        for name, why in self.runner.report.errors.items():
            log.warning("%s: the %s step stopped: %s", self.label, name, why)

    def stop(self) -> None:
        """Stop the steps after their current batch: what they kept stays."""
        self.runner.stop()
        pipeline.join(self.worker)

    def again(self) -> None:
        """The steps stopped for another chat's turn, run again now to the end."""
        fresh = Leftover.start(self.make(), self.label, self.chat_id, self.make)
        self.runner, self.worker = fresh.runner, fresh.worker
        self.finish()


FILES_ORDER = 30  # the downloads' place on the strip (module.py's stages): the offline steps' come after


def _program(asked: Settings, chosen: dict, no_files: str, no_links: str = "") -> tuple[list[str], dict[str, str]]:
    """A chat's sync as stages (progress.stages()): the ones it runs, and the others with why they do not run; each
    stage after the downloads says its own reason (registry.Stage.off, D212)."""
    wanted = {"downloading files": no_files}
    for stage in program.every_stage():
        if stage.order <= FILES_ORDER:  # Telegram's own: said above
            continue
        if stage.needs_files and no_files:
            wanted[stage.name] = "no files this run"
            continue
        wanted[stage.name] = stage.off(asked, chosen) if stage.off is not None else ""
    steps = ["reading messages", *(["checking links"] if not no_links else [])] + [
        stage for stage, why in wanted.items() if not why
    ]
    off = {stage: why for stage, why in wanted.items() if why}
    if no_links:
        off["checking links"] = no_links
    return steps, off


PENDING_EVERY = 20.0  # seconds between two looks for files the reading found, while it goes on


def _download_beside(
    td: TdClient,
    chat_id: int,
    label: str,
    throttle: Throttle,
    settings: Settings,
    result: SyncResult,
    on_stored: Callable[[], None],
    reading: threading.Event,
    halt: threading.Event,
    failed: list[BaseException],
) -> None:
    """The downloads' thread of a sync (its own connection): the pending files, again and again while the reading goes
    on, once more after it ends. An error is handed to the sync in `failed`."""
    db = archive.connect()
    try:
        again = False
        while not halt.is_set():
            last = reading.is_set()  # the reading had ended before this pass began: nothing new comes after it
            download_pending(
                td, db, chat_id, label, throttle, settings, result, on_stored=on_stored, again=again, stop=halt
            )
            if last:
                return
            again = True
            reading.wait(PENDING_EVERY)
    except BaseException as e:  # noqa: BLE001 (handed to the sync's thread, which raises it)
        failed.append(e)
    finally:
        db.close()


def _sync_steps(
    td: TdClient,
    db: sqlite3.Connection,
    chat_id: int,
    label: str,
    since: int | None,
    until: int | None,
    settings: Settings,
    throttle: Throttle,
    with_media: bool,
    skip: int,
    limit: int | None,
    with_links: bool,
    result: SyncResult,
    stop: Incremental | None = None,
    with_steps: bool = True,
) -> Leftover:
    """The chat's Telegram part, with the offline steps beside its downloads; returns those steps, still going."""
    if not with_media:
        sync_history(td, db, chat_id, label, since, until, throttle, settings, result, skip, limit, with_links, stop)
        program.mark_done("reading messages")
        refresh_chat(td, db, chat_id, throttle, settings)  # last: a small file, outside the run's byte budget
        indexing = with_steps and "making the search index" in program.STEPS

        def index() -> list:
            return _index_steps(label, settings) if indexing else []

        return Leftover.start(index(), label, None, index)
    repaired = repair_mismatched(db, chat_id)
    if repaired:
        log.info("%s: %d stored files did not match their role; downloading them again", label, repaired)
    # the offline steps (text in pictures, speech) run while the files download, each woken by a stored file;
    # they share no resource with Telegram, so nothing waits for the download phase to end (D061)
    runner = pipeline.Runner(archive.connect, label=label, chat_id=chat_id)
    runner.producer("downloads", produces=("file:",))

    def make() -> list:
        return offline_steps(settings, chat_id, label) if with_steps else []

    steps = make()
    every = program.stages()
    offline = every[every.index("downloading files") + 1 :]
    for stage in offline:  # planned, but its engine cannot run here (or the background run does them beside)
        if not any(step.phase.startswith(stage) for step in steps):
            program.drop(
                stage,
                "cannot run on this PC (Settings, This PC)"
                if with_steps
                else "the background run does them beside its passes",
            )
    rest = Leftover.start(steps, label, chat_id, make, runner)
    # The files download beside the reading (the user, 2026-12-16: "don't waste time waiting if you have work to
    # do"): the ones pending from earlier runs at once, then those the reading finds, pass after pass. Both share
    # the throttle, so Telegram sees the same pace of requests.
    reading, halt, failed = threading.Event(), threading.Event(), []
    downloads = threading.Thread(
        target=_download_beside,
        name="downloads",
        daemon=True,
        args=(
            td,
            chat_id,
            label,
            throttle,
            settings,
            result,
            lambda: runner.produced("downloads"),
            reading,
            halt,
            failed,
        ),
    )
    downloads.start()
    try:
        try:
            sync_history(
                td, db, chat_id, label, since, until, throttle, settings, result, skip, limit, with_links, stop
            )
        finally:
            program.mark_done("reading messages")
            reading.set()
        pipeline.join(downloads)  # in short waits: Stop reaches this thread (D089)
        if failed:
            raise failed[0]
        refresh_chat(td, db, chat_id, throttle, settings)  # last: a small file, outside the run's byte budget
    except KeyboardInterrupt:  # Stop: the threads end with the process, nothing waits for their batch
        halt.set()
        runner.stop()
        raise
    except BaseException:
        halt.set()  # an error: no further file begins; the steps stop after their current batch
        rest.stop()
        raise
    finally:
        program.mark_done("downloading files")
        runner.finished("downloads")
    return rest


def _index_steps(label: str, settings: Settings) -> list:
    """No files this run: the messages' texts still go into the search by meaning (D053), through the steps of the
    modules that take text (the core names none)."""
    from kept.core import dataflow

    steps = dataflow.steps(settings, None, label, accepting="text:")
    if not steps:
        program.drop("making the search index", "cannot run on this PC (Settings, This PC)")
    return steps


def offline_steps(settings: Settings, chat_id: int | None = None, label: str = "") -> list:
    """The steps that need no Telegram: every registered module's that can run here, as the settings enable them
    (D101; text in pictures, speech, the search index). The runner orders them by what they accept and produce."""

    return dataflow.steps(settings, chat_id, label)


def _fmt(moment: int | None, missing: str) -> str:
    """A --from/--to bound for the log: its date, or `missing` ("(start)", "(end)") when not given."""
    return datetime.fromtimestamp(moment).strftime("%Y-%m-%d %H:%M") if moment is not None else missing
