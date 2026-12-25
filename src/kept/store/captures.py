"""The capture log (`link_captures`): every attempt to capture more about a link or a message (a preview, an Instant
View, a thread, captions, a story, a transcript), whatever module made it: ok, unavailable (the source has nothing)
or error (asked again next run). A capture settled (ok, or unavailable) is not asked again. An error on TRIES
different days settles it too: unavailable, its detail "skipped after 3 tries: <the last error>" (`skipped`), which
says nothing about the post itself (not deleted, not a broken link)."""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from kept.core import render
from kept.core.urls import clean_url, on_previewer

TRIES = 3  # days a capture or a download fails on before it is skipped (the user: "should also be limited, after few
# retries mark as skipped and go on"); counted by day, so several syncs on one day are one try
SKIPPED = "skipped after "  # how a skipped one's detail (a file's error) starts
NOT_SKIPPED = f"coalesce(detail, '') NOT LIKE '{SKIPPED}%'"  # for SQL: a capture unavailable at its source


def skipped(detail: str | None) -> bool:
    return (detail or "").startswith(SKIPPED)


def skipped_after(error: str) -> str:
    return f"{SKIPPED}{TRIES} tries: {error}"


SKIPPED_FILES = f"status = 'gone' AND error LIKE '{SKIPPED}%'"  # message_files skipped after TRIES failures


def retry_skipped(
    db: sqlite3.Connection, chat: int | None = None, files: list[tuple[int, int, str]] | None = None
) -> tuple[int, list[int]]:
    """Downloads skipped after TRIES failures, asked for again by hand (the user: "for download you still should be
    able to manually retry"): pending again, their tries from zero. `files`: (chat, message, unique id); `chat`: that
    chat's; neither: every skipped one. (how many, the chats they are in). The caller commits."""
    where, args = SKIPPED_FILES, []
    if chat is not None:
        where += " AND chat_id = ?"
        args.append(chat)
    if files is not None:
        where += (
            " AND (chat_id, message_id, unique_id) IN (SELECT json_extract(value, '$[0]'), "
            "json_extract(value, '$[1]'), json_extract(value, '$[2]') FROM json_each(?))"
        )
        args.append(json.dumps([list(f) for f in files]))
    chats = [r[0] for r in db.execute(f"SELECT DISTINCT chat_id FROM message_files WHERE {where}", args)]
    done = db.execute(
        f"UPDATE message_files SET status = 'pending', error = NULL, updated_at = ? WHERE {where}",
        [datetime.now(UTC).isoformat(timespec="seconds"), *args],
    ).rowcount
    return done, sorted(chats)


def settled(db: sqlite3.Connection, url: str, kind: str) -> bool:
    """Already captured ok, or known to be unavailable: not asked again."""
    return (
        db.execute(
            "SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status IN ('ok', 'unavailable') LIMIT 1",
            (url, kind),
        ).fetchone()
        is not None
    )


def record(
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    kind: str,
    source_url: str,
    status: str,
    detail: str = "",
    raw: dict[str, Any] | None = None,
) -> None:
    """One attempt, for the message it was made for (TDLib's shape: chat_id, id). The caller commits. An error on the
    TRIES-th day it fails is recorded as skipped (unavailable), not asked again."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if status == "error":
        days = db.execute(
            "SELECT count(DISTINCT substr(captured_at, 1, 10)) FROM link_captures WHERE url = ? AND kind = ? AND "
            "status = 'error' AND captured_at < ?",
            (url, kind, now[:10]),
        ).fetchone()[0]
        if days + 1 >= TRIES:
            status, detail = "unavailable", skipped_after(detail)
    db.execute(
        "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, "
        "raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message["chat_id"],
            message["id"],
            url,
            kind,
            source_url,
            now,
            status,
            detail,
            json.dumps(raw, ensure_ascii=False) if raw is not None else None,
        ),
    )


def dead_posts(caps: list[sqlite3.Row]) -> dict[str, tuple[str, str]]:
    """clean link -> (previewer asked, day) for posts gone for good: a previewer that shows any post that exists
    (a mirror, FixupX) had nothing for it, and none has had anything since. A link as shared (with a tracker) does
    not count: Telegram may answer it from an old cache."""
    dead: dict[str, tuple[str, str]] = {}
    alive: set[str] = set()
    for c in caps:
        if c["kind"] == "mirror_preview":
            post = clean_url(c["source_url"])
        elif c["kind"] == "link_preview" and on_previewer(c["url"]) and c["url"] == clean_url(c["url"]):
            post = clean_url(c["url"])
        else:
            continue
        if c["status"] == "ok":
            alive.add(post)
        elif c["status"] == "unavailable" and not skipped(c["detail"]):
            dead[post] = (urlsplit(c["url"]).hostname or "a previewer", render.local(c["captured_at"], day=True))
    return {post: why for post, why in dead.items() if post not in alive}
