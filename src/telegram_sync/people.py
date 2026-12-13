"""Names for the people and chats that messages mention (senders, forward origins), looked up once and cached.

Users go to `users`, without their phone number (contacts' numbers are personal data and the archive is not
encrypted, D007) and without their online status (it changes constantly). Chats named in forward origins that are
not in the chat list yet are added to `chats`. Telegram can only describe users and chats this account has seen;
the rest (hidden forwards, inaccessible channels) stay unnamed.
"""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .tdjson import TdClient, TdError
from .throttle import Throttle

log = logging.getLogger("telegram_sync.people")
DROPPED_USER_FIELDS = ("phone_number", "status")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mentioned(message: dict[str, Any]) -> tuple[set[int], set[int]]:
    """(user ids, chat ids) the message refers to: its sender and its forward origin."""
    users, chats = set(), set()
    sender = message.get("sender_id") or {}
    if sender.get("@type") == "messageSenderUser":
        users.add(sender["user_id"])
    elif sender.get("@type") == "messageSenderChat":
        chats.add(sender["chat_id"])
    origin = (message.get("forward_info") or {}).get("origin") or {}
    if origin.get("@type") == "messageOriginUser":
        users.add(origin["sender_user_id"])
    elif origin.get("@type") == "messageOriginChat":
        chats.add(origin["sender_chat_id"])
    elif origin.get("@type") == "messageOriginChannel":
        chats.add(origin["chat_id"])
    return users, chats


def display_name(first: str, last: str, username: str) -> str:
    name = f"{first} {last}".strip() or "deleted account"
    return f"{name} (@{username})" if username else name


def refresh(td: TdClient, db: sqlite3.Connection, messages: list[dict[str, Any]], throttle: Throttle) -> dict[str, int]:
    """Look up every user and chat the messages mention that is not cached yet. Returns counters. Caller commits."""
    users, chats = set(), set()
    for message in messages:
        more_users, more_chats = mentioned(message)
        users |= more_users
        chats |= more_chats
    counts = {"people_named": 0}
    for user_id in sorted(users):
        if db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone():
            continue
        try:
            user = throttle.request(td, {"@type": "getUser", "user_id": user_id}, expected_errors=frozenset({400, 404}))
        except TdError as e:
            log.debug("user %s: %s", user_id, e.message)
            continue
        kept = {k: v for k, v in user.items() if k not in DROPPED_USER_FIELDS}
        usernames = (user.get("usernames") or {}).get("active_usernames") or []
        db.execute("INSERT OR REPLACE INTO users (user_id, first_name, last_name, username, raw, fetched_at) "
                   "VALUES (?, ?, ?, ?, ?, ?)",
                   (user_id, user.get("first_name", ""), user.get("last_name", ""), usernames[0] if usernames else "",
                    json.dumps(kept, ensure_ascii=False), _now()))
        counts["people_named"] += 1
    for chat_id in sorted(chats):
        if db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (chat_id,)).fetchone():
            continue
        try:
            chat = throttle.request(td, {"@type": "getChat", "chat_id": chat_id}, expected_errors=frozenset({400, 404}))
        except TdError as e:
            log.debug("chat %s: %s", chat_id, e.message)
            continue
        kind_type = (chat.get("type") or {})
        kind = {"chatTypePrivate": "private", "chatTypeBasicGroup": "group", "chatTypeSecret": "secret"}.get(
            kind_type.get("@type"), "channel" if kind_type.get("is_channel") else "supergroup")
        db.execute("INSERT OR IGNORE INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', ?, ?)",
                   (chat_id, kind, chat.get("title", str(chat_id)), json.dumps(chat, ensure_ascii=False), _now()))
        counts["people_named"] += 1
    return {k: v for k, v in counts.items() if v}
