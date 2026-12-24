"""The capture log (`link_captures`): every attempt to capture more about a link or a message (a preview, an Instant
View, a thread, captions, a story, a transcript), whatever module made it: ok, unavailable (the source has nothing)
or error (asked again next run). A capture settled (ok, or unavailable) is not asked again."""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from kept.core import render
from kept.core.urls import clean_url, on_previewer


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
    """One attempt, for the message it was made for (TDLib's shape: chat_id, id). The caller commits."""
    db.execute(
        "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, "
        "raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message["chat_id"],
            message["id"],
            url,
            kind,
            source_url,
            datetime.now(UTC).isoformat(timespec="seconds"),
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
        elif c["status"] == "unavailable":
            dead[post] = (urlsplit(c["url"]).hostname or "a previewer", render.local(c["captured_at"], day=True))
    return {post: why for post, why in dead.items() if post not in alive}
