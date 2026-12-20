"""Where forwarded messages came from, and whether the original still exists in Telegram.

For each forwarded message whose origin names a message (a channel post, or the source of a Saved Messages copy),
sync asks Telegram once whether that message still exists (`getMessage`) and for its link (`getMessageLink`), and
asks again after RECHECK_DAYS, so deletions get noticed. One row per check in `forward_origins` (append-only):
exists, deleted (404) or inaccessible (400: a private chat this account cannot read).
"""

import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from kept.core.throttle import Throttle
from kept.sources.telegram import raw_messages
from kept.sources.telegram.tdjson import TdClient, TdError

log = logging.getLogger("kept.origins")
RECHECK_DAYS = 7


def _now() -> datetime:
    return datetime.now(UTC)


def origin_of(message: dict[str, Any]) -> tuple[int, int] | None:
    """(chat id, message id) of the original a forwarded message points to, if it names one."""
    info = message.get("forward_info") or {}
    origin = info.get("origin") or {}
    if origin.get("@type") == "messageOriginChannel" and origin.get("message_id"):
        return origin["chat_id"], origin["message_id"]
    source = info.get("source") or {}
    if source.get("chat_id") and source.get("message_id"):
        return source["chat_id"], source["message_id"]
    return None


def _recent(db: sqlite3.Connection, chat_id: int, message_id: int) -> bool:
    row = db.execute(
        "SELECT checked_at FROM forward_origins WHERE origin_chat_id = ? AND origin_message_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (chat_id, message_id),
    ).fetchone()
    if not row:
        return False
    return datetime.fromisoformat(row[0]) > _now() - timedelta(days=RECHECK_DAYS)


def check(td: TdClient, db: sqlite3.Connection, messages: list[dict[str, Any]], throttle: Throttle) -> dict[str, int]:
    """Check the originals of these forwarded messages (not checked within RECHECK_DAYS). Caller commits."""
    counts = {"source_posts_ok": 0, "source_posts_deleted": 0}  # the Telegram posts these were forwarded from
    seen: set[tuple[int, int]] = set()
    for message in messages:
        origin = origin_of(message)
        if not origin or origin in seen or _recent(db, *origin):
            continue
        seen.add(origin)
        chat_id, message_id = origin
        status, link, state = "exists", "", {}
        try:
            original = throttle.request(
                td,
                {"@type": "getMessage", "chat_id": chat_id, "message_id": message_id},
                expected_errors=frozenset({400, 404}),
            )
            state = raw_messages.state_of(original)  # its views, forwards and reactions now
            try:
                link = throttle.request(
                    td,
                    {
                        "@type": "getMessageLink",
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "media_timestamp": 0,
                        "checklist_task_id": 0,
                        "poll_option_id": "",
                        "for_album": False,
                        "in_message_thread": False,
                    },
                    expected_errors=frozenset({400}),
                )["link"]
            except TdError as e:
                log.debug("no link for %s/%s: %s", chat_id, message_id, e.message)
            counts["source_posts_ok"] += 1
        except TdError as e:
            status = "deleted" if e.code == 404 else "inaccessible"
            counts["source_posts_deleted"] += status == "deleted"
        db.execute(
            "INSERT INTO forward_origins (chat_id, message_id, origin_chat_id, origin_message_id, status, "
            "link, checked_at, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message["chat_id"],
                message["id"],
                chat_id,
                message_id,
                status,
                link,
                _now().isoformat(timespec="seconds"),
                json.dumps(state, ensure_ascii=False),
            ),
        )
        db.commit()  # before the next request: never hold the archive's write lock across Telegram requests
    return {k: v for k, v in counts.items() if v}
