"""Each chat's own settings (D080): in "all chats" or not, incremental or full sync, which files, text in pictures,
transcripts.

kept in the overlay (`overlay_chat_settings`, read through the `chat_settings` view: the latest row per chat and name)
as words: "1"/"0" for a switch, the choice's key, digits for a number. A chat without a row has the default.
"""

import dataclasses
import sqlite3
from typing import Any

from kept.core.settings import Settings

MB = 1 << 20

# name: label, kind (bool | choice | int), default, help; a choice's choices; a number's min, max, unit
DECLARED: dict[str, dict[str, Any]] = {
    "in_all": dict(label="In all chats", kind="bool", default=True,
                   help="Synced when a job or the command line says all archived chats (--loaded)."),
    "sync_mode": dict(label="Sync", kind="choice", default="incremental",
                      choices={"incremental": "Incremental", "full": "Full"},
                      help="Incremental: new messages, and the last days again (Settings, Sync). Full: the whole "
                           "history every time, so a deletion anywhere is noticed."),
    "files": dict(label="Files", kind="choice", default="all",
                  choices={"all": "All", "small": "Up to a size", "none": "None"},
                  help="Files left out stay listed, to be downloaded after a change."),
    "files_max_mb": dict(label="Largest file", kind="int", default=50, min=1, max=1 << 20, unit="MB",
                         help="With files up to a size."),
    "ocr": dict(label="Text in pictures", kind="bool", default=True,
                help="Read the text in this chat's pictures and video frames."),
    "transcripts": dict(label="Transcripts", kind="bool", default=True,
                        help="Transcribe this chat's videos and voice messages (Telegram, X captions, Whisper)."),
    "hidden": dict(label="Hidden from the home page", kind="bool", default=False,
                   help="Left out of the home page's list (shown under Hidden chats there); still in All chats, in "
                        "search and in the Timeline, which can leave hidden chats out."),
}


class Invalid(ValueError):
    """A value a chat setting cannot take, with the reason in words."""


def _decode(spec: dict[str, Any], raw: str | None) -> Any:
    if raw is None:
        return spec["default"]
    if spec["kind"] == "bool":
        return raw == "1"
    if spec["kind"] == "int":
        return int(raw) if raw.isdigit() else spec["default"]
    return raw if raw in spec["choices"] else spec["default"]


def _check(name: str, value: Any) -> str:
    """The value as it is kept, or Invalid."""
    spec = DECLARED.get(name)
    if spec is None:
        raise Invalid(f"no chat setting {name!r}")
    if spec["kind"] == "bool":
        if not isinstance(value, bool):
            raise Invalid("on or off")
        return "1" if value else "0"
    if spec["kind"] == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
            raise Invalid("a whole number")
        if not spec["min"] <= value <= spec["max"]:
            raise Invalid(f"between {spec['min']} and {spec['max']} {spec['unit']}")
        return str(int(value))
    if value not in spec["choices"]:
        raise Invalid("one of " + ", ".join(spec["choices"]))
    return value


def values(db: sqlite3.Connection, chat_id: int) -> dict[str, Any]:
    """The chat's settings, defaults filled in."""
    kept = dict(db.execute("SELECT name, value FROM chat_settings WHERE chat_id = ?", (chat_id,)).fetchall())
    return {name: _decode(spec, kept.get(name)) for name, spec in DECLARED.items()}


def all_values(db: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    """chat id -> its settings, for the chats that have any (the others have the defaults)."""
    kept: dict[int, dict[str, str]] = {}
    for chat_id, name, value in db.execute("SELECT chat_id, name, value FROM chat_settings"):
        kept.setdefault(chat_id, {})[name] = value
    return {chat_id: {name: _decode(spec, found.get(name)) for name, spec in DECLARED.items()}
            for chat_id, found in kept.items()}


def defaults() -> dict[str, Any]:
    return {name: spec["default"] for name, spec in DECLARED.items()}


def change(db: sqlite3.Connection, chat_id: int, name: str, value: Any, how: str = "viewer") -> dict[str, Any]:
    """Validate and keep one change (the caller commits); the chat's settings after it."""
    kept = _check(name, value)
    from kept.store import ids
    db.execute("INSERT INTO overlay_chat_settings (container_id, name, value, at, how) "
               "VALUES (?, ?, ?, datetime('now'), ?)", (ids.container(db, chat_id), name, kept, how))
    return values(db, chat_id)


def hidden(db: sqlite3.Connection) -> set[int]:
    """The chats hidden from the home page (the eye on their row)."""
    return {r[0] for r in db.execute("SELECT chat_id FROM chat_settings WHERE name = 'hidden' AND value = '1'")}


HIDDEN_SQL = "SELECT chat_id FROM chat_settings WHERE name = 'hidden' AND value = '1'"


def left_out_of_all(db: sqlite3.Connection) -> set[int]:
    """The chats switched out of "all chats"."""
    return {r[0] for r in db.execute("SELECT chat_id FROM chat_settings WHERE name = 'in_all' AND value = '0'")}


def loaded_chats(db: sqlite3.Connection) -> list[int]:
    """Chats that already have messages in the archive, most messages first; not those switched out of "all chats"
    in their own settings (D080)."""
    from kept.store import items
    left_out = left_out_of_all(db)
    return [r[0] for r in db.execute(f"SELECT chat_id FROM messages WHERE 1 = 1{items.telegram_only()} "
                                     f"GROUP BY chat_id ORDER BY count(*) DESC") if r[0] not in left_out]


def off_sql(name: str, column: str = "f.chat_id") -> str:
    """A query's condition passing over the chats with this switch off ('ocr', 'transcripts')."""
    assert name in DECLARED and DECLARED[name]["kind"] == "bool"
    return f" AND {column} NOT IN (SELECT chat_id FROM chat_settings WHERE name = '{name}' AND value = '0')"


def file_cap(chosen: dict[str, Any]) -> int | None:
    """The largest file to download, in bytes: None for all, 0 for none."""
    if chosen["files"] == "none":
        return 0
    if chosen["files"] == "small":
        return chosen["files_max_mb"] * MB
    return None


def applied(settings: Settings, chosen: dict[str, Any]) -> Settings:
    """The settings a sync of this chat runs with: its text in pictures and transcripts switches applied."""
    if not chosen["ocr"]:
        settings = settings.with_section("ocr", dataclasses.replace(settings.ocr, engines=()))
    if not chosen["transcripts"]:
        settings = settings.with_section("transcripts", dataclasses.replace(settings.transcripts, sources=(),
                                                                            voice_sources=()))
        settings = settings.with_section("links", dataclasses.replace(settings.links, transcripts=False))
    return settings


def declared_json() -> list[dict[str, Any]]:
    """The declarations as the pages draw them (choices as [key, label] pairs)."""
    found = []
    for name, spec in DECLARED.items():
        item = {"name": name, **{k: v for k, v in spec.items() if k != "choices"}}
        if "choices" in spec:
            item["choices"] = [[key, label] for key, label in spec["choices"].items()]
        found.append(item)
    return found


def catalog_json(db: sqlite3.Connection, chat_id: int | None = None) -> dict[str, Any]:
    """GET /api/chat-settings: the declarations, and each archived chat (or the one asked for) with its title, its
    message count and its settings."""
    counts = dict(db.execute("SELECT chat_id, count(*) FROM messages GROUP BY chat_id").fetchall())
    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    kept = all_values(db)
    ids = [chat_id] if chat_id is not None else sorted(set(counts) | set(kept), key=lambda c: -counts.get(c, 0))
    return {"declared": declared_json(),
            "chats": [{"chat_id": c, "title": titles.get(c) or str(c), "messages": counts.get(c, 0),
                       "values": kept.get(c) or defaults()} for c in ids]}
