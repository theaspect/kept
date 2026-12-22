"""Listing and naming chats: `chats` prints them; `resolve` turns `saved`, an id, `@username` or a title into an id.

The list is cached in the archive's `chats` table, so listing needs no session (and no fingerprint) until `--refresh`.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from kept.sources.telegram.tdjson import TdClient, TdError
from kept.store import archive

MAIN = {"@type": "chatListMain"}
ARCHIVE = {"@type": "chatListArchive"}


@dataclass
class ChatInfo:
    id: int
    kind: str
    title: str
    lists: list[str] = field(default_factory=list)  # "main", "archive", folder names
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)  # TDLib's chat object
    username: str = ""  # a public channel's or group's (D200)


def _load_list(td: TdClient, chat_list: dict[str, Any], limit: int = 1000) -> list[int]:
    """Make TDLib load the whole list (it answers 404 once everything is loaded), then return its chat ids."""
    while True:
        try:
            td.request({"@type": "loadChats", "chat_list": chat_list, "limit": 100}, expected_errors=frozenset({404}))
        except TdError as e:
            if e.code == 404:
                break
            raise
    return td.request({"@type": "getChats", "chat_list": chat_list, "limit": limit})["chat_ids"]


def _kind(chat: dict[str, Any], my_id: int) -> str:
    chat_type = chat["type"]
    match chat_type["@type"]:
        case "chatTypePrivate":
            return "saved" if chat_type["user_id"] == my_id else "private"
        case "chatTypeBasicGroup":
            return "group"
        case "chatTypeSupergroup":
            return "channel" if chat_type["is_channel"] else "supergroup"
        case "chatTypeSecret":
            return "secret"
    return chat_type["@type"]


def public_username(td: TdClient, chat: dict[str, Any]) -> str:
    """A channel's or supergroup's first active @username (without '@'), '' for a private one or another kind of
    chat. getSupergroup answers from TDLib's own database (an offline method for a user): no request to Telegram."""
    chat_type = chat.get("type") or {}
    if chat_type.get("@type") != "chatTypeSupergroup":
        return ""
    try:
        group = td.request({"@type": "getSupergroup", "supergroup_id": chat_type["supergroup_id"]})
    except TdError:
        return ""
    return next(iter((group.get("usernames") or {}).get("active_usernames") or []), "")


def save_username(db: Any, chat_id: int, username: str) -> None:
    """Keep the chat's public username (D200); none: forgotten (it went private, or gave its name up)."""
    if username:
        db.execute(
            "INSERT INTO chat_usernames (chat_id, username) VALUES (?, ?) "
            "ON CONFLICT (chat_id) DO UPDATE SET username = excluded.username",
            (chat_id, username),
        )
    else:
        db.execute("DELETE FROM chat_usernames WHERE chat_id = ?", (chat_id,))


def folders(td: TdClient) -> list[tuple[int, str]]:
    """The user's Telegram chat folders as (id, name)."""
    update = td.wait_for("updateChatFolders")
    if not update:
        return []
    return [(f["id"], f["name"]["text"]["text"]) for f in update["chat_folders"]]


def list_chats(td: TdClient) -> list[ChatInfo]:
    my_id = td.request({"@type": "getMe"})["id"]
    infos: dict[int, ChatInfo] = {}

    def add(chat_ids: list[int], list_name: str) -> None:
        for chat_id in chat_ids:
            if chat_id not in infos:
                chat = td.request({"@type": "getChat", "chat_id": chat_id})
                title = "Saved Messages" if _kind(chat, my_id) == "saved" else chat["title"]
                infos[chat_id] = ChatInfo(chat_id, _kind(chat, my_id), title, raw=chat,
                                          username=public_username(td, chat))  # fmt: skip
            infos[chat_id].lists.append(list_name)

    add(_load_list(td, MAIN), "main")
    add(_load_list(td, ARCHIVE), "archive")
    for folder_id, name in folders(td):
        add(_load_list(td, {"@type": "chatListFolder", "chat_folder_id": folder_id}), name)
    if my_id not in infos:  # Saved Messages may be hidden from the lists
        add([td.request({"@type": "createPrivateChat", "user_id": my_id, "force": False})["id"]], "main")
    return sorted(infos.values(), key=lambda c: (c.kind != "saved", c.title.lower()))


def save_cache(rows: list[ChatInfo]) -> None:
    """Replace the cached chat list with `rows`."""
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    db = archive.connect()
    try:
        with db:
            # Chats added by sync (forward origins, synced chats) stay; they just are not in any of your lists.
            db.execute("UPDATE chats SET lists = '[]'")
            db.executemany(
                "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (chat_id) DO UPDATE SET kind = excluded.kind, title = excluded.title, "
                "lists = excluded.lists, raw = excluded.raw, fetched_at = excluded.fetched_at",
                [
                    (
                        c.id,
                        c.kind,
                        c.title,
                        json.dumps(c.lists, ensure_ascii=False),
                        json.dumps(c.raw, ensure_ascii=False),
                        fetched_at,
                    )
                    for c in rows
                ],
            )
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('chats_fetched_at', ?)", (fetched_at,))
            from kept.store import ids

            for c in rows:  # each chat's stable id (D111), its public username (D200)
                ids.container(db, c.id)
                save_username(db, c.id, c.username)
    finally:
        db.close()


def load_cache() -> tuple[list[ChatInfo], str] | None:
    """(chats, fetched_at in UTC ISO format), or None if the list was never fetched."""
    if not archive.exists():
        return None
    db = archive.connect()
    try:
        fetched = db.execute("SELECT value FROM meta WHERE key = 'chats_fetched_at'").fetchone()
        if fetched is None:
            return None
        rows = [
            ChatInfo(r["chat_id"], r["kind"], r["title"], json.loads(r["lists"]), json.loads(r["raw"]))
            for r in db.execute("SELECT * FROM chats WHERE lists != '[]' ORDER BY kind != 'saved', lower(title)")
        ]
        return rows, fetched["value"]
    finally:
        db.close()


def resolve(td: TdClient, spec: str) -> int:
    """`saved`, a numeric chat id, `@username`, or a unique part of a title."""
    if spec.lower() == "saved":
        my_id = td.request({"@type": "getMe"})["id"]
        return td.request({"@type": "createPrivateChat", "user_id": my_id, "force": False})["id"]
    if spec.lstrip("-").isdigit():
        return td.request({"@type": "getChat", "chat_id": int(spec)})["id"]
    if spec.startswith("@"):
        return td.request({"@type": "searchPublicChat", "username": spec[1:]})["id"]
    cached = load_cache()
    rows = cached[0] if cached else list_chats(td)
    matches = [c for c in rows if spec.lower() in c.title.lower()]
    if len(matches) != 1:
        found = ", ".join(f"{c.title} ({c.id})" for c in matches[:10]) or "none"
        raise ValueError(f"'{spec}' must match exactly one chat title; matches: {found}")
    return matches[0].id
