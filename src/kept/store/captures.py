"""The capture log (`link_captures`): every attempt to capture more about a link or a message (a preview, an Instant
View, a thread, captions, a story, a transcript), whatever module made it: ok, unavailable (the source has nothing)
or error (asked again next run). A capture settled (ok, or unavailable) is not asked again."""

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def settled(db: sqlite3.Connection, url: str, kind: str) -> bool:
    """Already captured ok, or known to be unavailable: not asked again."""
    return db.execute("SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status IN ('ok', 'unavailable') "
                      "LIMIT 1", (url, kind)).fetchone() is not None


def record(db: sqlite3.Connection, message: dict[str, Any], url: str, kind: str, source_url: str, status: str,
           detail: str = "", raw: dict[str, Any] | None = None) -> None:
    """One attempt, for the message it was made for (TDLib's shape: chat_id, id). The caller commits."""
    db.execute("INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, "
               "raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (message["chat_id"], message["id"], url, kind, source_url,
                datetime.now(timezone.utc).isoformat(timespec="seconds"), status, detail,
                json.dumps(raw, ensure_ascii=False) if raw is not None else None))
