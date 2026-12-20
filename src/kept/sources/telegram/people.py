"""Names for the people and chats that messages mention (senders, forward origins), looked up once and cached.

Users go to `users`, without their phone number (contacts' numbers are personal data and the archive is not
encrypted, D007) and without their online status (it changes constantly). Chats named in forward origins that are
not in the chat list yet are added to `chats`. Telegram can only describe users and chats this account has seen;
the rest (hidden forwards, inaccessible channels) stay unnamed.
"""

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from kept.core.throttle import Throttle
from kept.sources.telegram.tdjson import TdClient, TdError

log = logging.getLogger("kept.people")
DROPPED_USER_FIELDS = ("phone_number", "status")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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


StorePhoto = Callable[[dict[str, Any]], str | None]  # a TDLib file (small photo) -> sha256 in the media store


def _avatar(
    db: sqlite3.Connection,
    table: str,
    key: str,
    owner_id: int,
    small: dict[str, Any] | None,
    store_photo: StorePhoto | None,
) -> bool:
    """Store the small photo unless the same one is already stored. True if a photo was stored."""
    if small is None or store_photo is None:
        return False
    unique_id = (small.get("remote") or {}).get("unique_id")
    if not unique_id:
        return False
    known = db.execute(f"SELECT unique_id FROM {table} WHERE {key} = ?", (owner_id,)).fetchone()
    if known and known[0] == unique_id:
        return False
    sha = store_photo(small)
    if not sha:
        return False
    db.execute(
        f"INSERT INTO {table} ({key}, unique_id, sha256, updated_at) VALUES (?, ?, ?, ?) "
        f"ON CONFLICT ({key}) DO UPDATE SET unique_id = excluded.unique_id, sha256 = excluded.sha256, "
        f"updated_at = excluded.updated_at",
        (owner_id, unique_id, sha, _now()),
    )
    return True


def refresh(
    td: TdClient,
    db: sqlite3.Connection,
    messages: list[dict[str, Any]],
    throttle: Throttle,
    store_photo: StorePhoto | None = None,
) -> dict[str, int]:
    """Look up every user and chat the messages mention that is not cached yet, with their avatars (also for ones
    cached earlier without an avatar). Returns counters. Caller commits."""
    users, chats = set(), set()
    for message in messages:
        more_users, more_chats = mentioned(message)
        users |= more_users
        chats |= more_chats
    counts = {"people_named": 0, "avatars": 0}
    for user_id in sorted(users):
        cached = db.execute("SELECT raw FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if cached:  # named before; fetch the avatar if it was never stored
            if not db.execute("SELECT 1 FROM user_photos WHERE user_id = ?", (user_id,)).fetchone():
                small = (json.loads(cached[0]).get("profile_photo") or {}).get("small")
                counts["avatars"] += _avatar(db, "user_photos", "user_id", user_id, small, store_photo)
            continue
        try:
            user = throttle.request(td, {"@type": "getUser", "user_id": user_id}, expected_errors=frozenset({400, 404}))
        except TdError as e:
            log.debug("user %s: %s", user_id, e.message)
            continue
        kept = {k: v for k, v in user.items() if k not in DROPPED_USER_FIELDS}
        usernames = (user.get("usernames") or {}).get("active_usernames") or []
        db.execute(
            "INSERT OR REPLACE INTO users (user_id, first_name, last_name, username, raw, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                user_id,
                user.get("first_name", ""),
                user.get("last_name", ""),
                usernames[0] if usernames else "",
                json.dumps(kept, ensure_ascii=False),
                _now(),
            ),
        )
        db.commit()  # before the next request or the avatar download: never hold the write lock across them
        counts["people_named"] += 1
        small = (user.get("profile_photo") or {}).get("small")
        counts["avatars"] += _avatar(db, "user_photos", "user_id", user_id, small, store_photo)
    for chat_id in sorted(chats):
        cached = db.execute("SELECT raw FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
        if cached:
            if not db.execute("SELECT 1 FROM chat_photos WHERE chat_id = ?", (chat_id,)).fetchone():
                small = (json.loads(cached[0]).get("photo") or {}).get("small")
                counts["avatars"] += _avatar(db, "chat_photos", "chat_id", chat_id, small, store_photo)
            continue
        try:
            chat = throttle.request(td, {"@type": "getChat", "chat_id": chat_id}, expected_errors=frozenset({400, 404}))
        except TdError as e:
            log.debug("chat %s: %s", chat_id, e.message)
            continue
        kind_type = chat.get("type") or {}
        kind = {"chatTypePrivate": "private", "chatTypeBasicGroup": "group", "chatTypeSecret": "secret"}.get(
            kind_type.get("@type"), "channel" if kind_type.get("is_channel") else "supergroup"
        )
        db.execute(
            "INSERT OR IGNORE INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', ?, ?)",
            (chat_id, kind, chat.get("title", str(chat_id)), json.dumps(chat, ensure_ascii=False), _now()),
        )
        db.commit()
        counts["people_named"] += 1
        small = (chat.get("photo") or {}).get("small")
        counts["avatars"] += _avatar(db, "chat_photos", "chat_id", chat_id, small, store_photo)
    return {k: v for k, v in counts.items() if v}
