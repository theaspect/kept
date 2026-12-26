"""Each chat's own settings (D080): in "all chats" or not, incremental or full sync, which files, ★; and those the
modules add (D211: text in pictures, transcripts, YouTube videos), from their manifests' `chat_settings`.

kept in the overlay (`overlay_chat_settings`, read through the `chat_settings` view: the latest row per chat and name)
as words: "1"/"0" for a switch, the choice's key, digits for a number. A chat without a row has the default.
"""

import sqlite3
from typing import Any

from kept.core import registry
from kept.core.settings import Settings

MB = 1 << 20

# name: label, kind (bool | choice | int), default, help; a choice's choices; a number's min, max, unit; short: its
# header in the All chats table (a setting without one has no column there)
CORE: dict[str, dict[str, Any]] = {
    "kept": dict(
        label="In kept",
        kind="bool",
        default=True,
        internal=True,  # switched by Remove from kept and Keep, which also stop its jobs (Q217)
        help="Off: removed from kept. Its messages stay, hidden from the main page, the Timeline and search; nothing "
        "more is synced or worked on for it. Keep brings it back.",
    ),
    "in_all": dict(
        label="In all chats",
        kind="bool",
        default=True,
        short="In all",
        help="Synced when a job or the command line says all archived chats (--loaded).",
    ),
    "sync_mode": dict(
        label="Sync",
        kind="choice",
        default="incremental",
        short="Sync",
        choices={"incremental": "Incremental", "full": "Full"},
        help="Incremental: new messages, and the last days again (Settings, Sync). Full: the whole "
        "history every time, so a deletion anywhere is noticed.",
    ),
    "files": dict(
        label="Files",
        kind="choice",
        default="all",
        short="Files",
        choices={"all": "All", "small": "Up to a size", "none": "None"},
        help="Files left out stay listed, to be downloaded after a change.",
    ),
    "files_max_mb": dict(
        label="Largest file", kind="int", default=50, min=1, max=1 << 20, unit="MB", help="With files up to a size."
    ),
    "favourite": dict(
        label="★ On the main page",
        kind="bool",
        default=False,
        help="A chat you archive is ★ until you unstar it; one not archived yet is ★ once you star it "
        "(D130). Without ★ it is under Hidden chats there; still in All chats, in search and in "
        "the Timeline, which can show the ★ chats only.",
    ),
    "forwards_at_original": dict(
        label="Forwards at their original's time",
        kind="bool",
        default=True,
        help="A forward stands where its original was first posted (Settings, Copies, for "
        "every chat). Off: this chat's forwards stay where they were forwarded.",
    ),
    "home_order": dict(
        label="Place on the main page",
        kind="int",
        default=0,
        min=-(10**9),
        max=10**9,
        unit="",
        internal=True,
        help="Its place in its list there: dragged by the user (D130).",
    ),
}


# its point (D211, D218): each module's switches, name -> label, kind, default, help, short (the All chats table's
# header), choices; "applies": (settings, value) -> the settings a sync of that chat runs with
SWITCHES = registry.declare(registry.Point("kept.chat-settings", dict))


def declared() -> dict[str, dict[str, Any]]:
    """Every chat setting: the core's, then each module's (D211), in the build's order."""
    found = dict(CORE)
    for theirs in registry.contributions(SWITCHES):
        for name, spec in theirs.items():
            found.setdefault(name, spec)
    return found


class Invalid(ValueError):
    """A value a chat setting cannot take, with the reason in words."""


def _decode(spec: dict[str, Any], raw: str | None) -> Any:
    if raw is None:
        return spec["default"]
    if spec["kind"] == "bool":
        return raw == "1"
    if spec["kind"] == "int":
        return int(raw) if raw.removeprefix("-").isdigit() else spec["default"]
    return raw if raw in spec["choices"] else spec["default"]


def _check(name: str, value: Any) -> str:
    """The value as it is kept, or Invalid."""
    spec = declared().get(name)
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
    return {name: _decode(spec, kept.get(name)) for name, spec in _switchable()}


def all_values(db: sqlite3.Connection) -> dict[int, dict[str, Any]]:
    """chat id -> its settings, for the chats that have any (the others have the defaults)."""
    kept: dict[int, dict[str, str]] = {}
    for chat_id, name, value in db.execute("SELECT chat_id, name, value FROM chat_settings"):
        kept.setdefault(chat_id, {})[name] = value
    return {
        chat_id: {name: _decode(spec, found.get(name)) for name, spec in _switchable()}
        for chat_id, found in kept.items()
    }


def defaults() -> dict[str, Any]:
    return {name: spec["default"] for name, spec in _switchable()}


def _switchable() -> list[tuple[str, dict[str, Any]]]:
    """The settings a user switches (the chat's dialog, `kept chats set`): not those a page keeps by itself (the main
    page's order, read by its own queries)."""
    return [(name, spec) for name, spec in declared().items() if not spec.get("internal")]


def change(db: sqlite3.Connection, chat_id: int, name: str, value: Any, how: str = "viewer") -> dict[str, Any]:
    """Validate and keep one change (the caller commits); the chat's settings after it."""
    kept = _check(name, value)
    from kept.store import ids

    db.execute(
        "INSERT INTO overlay_chat_settings (container_id, name, value, at, how) VALUES (?, ?, ?, datetime('now'), ?)",
        (ids.container(db, chat_id), name, kept, how),
    )
    if name == "forwards_at_original":  # its forwards placed again (D165)
        from kept.store import places

        places.refresh_chat(db, chat_id)
    return values(db, chat_id)


UNSTARRED_SQL = "SELECT chat_id FROM chat_settings WHERE name = 'favourite' AND value = '0'"


def archived_order(db: sqlite3.Connection) -> list[int]:
    """The chats with messages here, the most recently active first."""
    return [r[0] for r in db.execute("SELECT chat_id FROM messages GROUP BY chat_id ORDER BY max(date) DESC")]


def home_lists(db: sqlite3.Connection, archived: list[int] | None = None) -> tuple[list[int], list[int]]:
    """The main page's two lists (D130), each in the user's order: the ★ chats (an archived chat unless unstarred,
    and any chat starred), then the hidden ones (archived, unstarred). A chat never dragged comes after the dragged
    ones of its list, the most recently active first."""
    gone = removed(db)  # removed from kept: on neither list
    archived = [c for c in (archived_order(db) if archived is None else archived) if c not in gone]
    stars = {
        c: v
        for c, v in db.execute("SELECT chat_id, value FROM chat_settings WHERE name = 'favourite'").fetchall()
        if c not in gone
    }
    orders = {
        c: int(v)
        for c, v in db.execute("SELECT chat_id, value FROM chat_settings WHERE name = 'home_order'")
        if v.removeprefix("-").isdigit()
    }
    place = {c: i for i, c in enumerate(archived)}

    def key(chat: int) -> tuple:
        return (0, orders[chat], 0) if chat in orders else (1, 0, place.get(chat, len(place)))

    starred = [c for c in archived if stars.get(c) != "0"] + [
        c for c, v in stars.items() if v == "1" and c not in place
    ]
    hidden = [c for c in archived if stars.get(c) == "0"]
    return sorted(starred, key=key), sorted(hidden, key=key)


def home_rank(db: sqlite3.Connection) -> dict[int, int]:
    """chat id -> its place on the main page, the ★ list first, then the hidden one: the order the background run
    works in (the user: "higher priority chats will receive updates first")."""
    starred, hidden = home_lists(db)
    return {chat: i for i, chat in enumerate(starred + hidden)}


def star(db: sqlite3.Connection, chat_id: int, on: bool, how: str = "viewer") -> None:
    """★ on: at the bottom of the ★ list; off: at the top of the hidden one (Q149). The caller commits."""
    starred, hidden = home_lists(db)
    orders = dict(db.execute("SELECT chat_id, value FROM chat_settings WHERE name = 'home_order'").fetchall())
    others = [c for c in (starred if on else hidden) if c != chat_id]
    known = [int(orders[c]) for c in others if c in orders]
    if on and chat_id in removed(db):  # ★ brings a chat removed from kept back (Q217)
        change(db, chat_id, "kept", True, how)
    place = (max(known, default=0) + 1 if len(known) == len(others) else None) if on else min(known, default=1) - 1
    change(db, chat_id, "favourite", on, how)
    if place is None:  # the list was never dragged: it keeps its order, and this one goes to its end
        reorder(db, others + [chat_id], how)
    else:
        change(db, chat_id, "home_order", place, how)


def reorder(db: sqlite3.Connection, chat_ids: list[int], how: str = "viewer") -> None:
    """One list of the main page in the order the user dragged it into: places 1, 2, 3...; only the changed ones
    are written (the overlay keeps each change). The caller commits."""
    orders = dict(db.execute("SELECT chat_id, value FROM chat_settings WHERE name = 'home_order'").fetchall())
    for place, chat_id in enumerate(chat_ids, 1):
        if orders.get(chat_id) != str(place):
            change(db, chat_id, "home_order", place, how)


# The chats removed from kept (Q217: hidden, nothing deleted): a query's condition leaves them out with this
REMOVED_SQL = "SELECT chat_id FROM chat_settings WHERE name = 'kept' AND value = '0'"


def removed(db: sqlite3.Connection) -> set[int]:
    """The chats removed from kept (hidden everywhere, no work for them; Keep brings them back). A database without
    the settings (a step's own test archive) has none."""
    try:
        return {r[0] for r in db.execute(REMOVED_SQL)}
    except sqlite3.OperationalError:
        return set()


def not_removed_sql(column: str, db: sqlite3.Connection | None = None) -> str:
    """A condition leaving out the chats removed from kept. With `db`: none when no chat is removed, else their ids
    as a list (a page's query: the subquery on each row cost a search 33% more steps when nothing was removed)."""
    if db is None:
        return f" AND {column} NOT IN ({REMOVED_SQL})"
    gone = removed(db)
    return f" AND {column} NOT IN ({','.join(str(int(c)) for c in sorted(gone))})" if gone else ""


def left_out_of_all(db: sqlite3.Connection) -> set[int]:
    """The chats switched out of "all chats", and those removed from kept."""
    return {
        r[0] for r in db.execute("SELECT chat_id FROM chat_settings WHERE name = 'in_all' AND value = '0'")
    } | removed(db)


def loaded_chats(db: sqlite3.Connection) -> list[int]:
    """Chats that already have messages in the archive, most messages first; not those switched out of "all chats"
    in their own settings (D080)."""
    from kept.store import items

    left_out = left_out_of_all(db)
    return [
        r[0]
        for r in db.execute(
            f"SELECT chat_id FROM messages WHERE 1 = 1{items.telegram_only()} GROUP BY chat_id ORDER BY count(*) DESC"
        )
        if r[0] not in left_out
    ]


def off_sql(name: str, column: str = "f.chat_id") -> str:
    """A query's condition passing over the chats with this switch off ('ocr', 'transcripts')."""
    spec = declared().get(name)
    assert spec is not None and spec["kind"] == "bool", name
    return (
        f" AND {column} NOT IN (SELECT chat_id FROM chat_settings WHERE name = '{name}' AND value = '0')"
        + not_removed_sql(column)  # a chat removed from kept gets no work at all
    )


def file_cap(chosen: dict[str, Any]) -> int | None:
    """The largest file to download, in bytes: None for all, 0 for none."""
    if chosen["files"] == "none":
        return 0
    if chosen["files"] == "small":
        return chosen["files_max_mb"] * MB
    return None


def applied(settings: Settings, chosen: dict[str, Any]) -> Settings:
    """The settings a sync of this chat runs with: each module's switch applied as the module says (D211: text in
    pictures off empties its engines)."""
    for name, spec in declared().items():
        applies = spec.get("applies")
        if applies is not None and name in chosen:
            settings = applies(settings, chosen[name])
    return settings


def declared_json() -> list[dict[str, Any]]:
    """The declarations as the pages draw them (choices as [key, label] pairs)."""
    found = []
    for name, spec in declared().items():
        if spec.get("internal"):  # kept by its own page (the main page's order), not a setting to switch
            continue
        item = {"name": name, **{k: v for k, v in spec.items() if k not in ("choices", "applies")}}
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
    return {
        "declared": declared_json(),
        "chats": [
            {
                "chat_id": c,
                "title": titles.get(c) or str(c),
                "messages": counts.get(c, 0),
                "values": kept.get(c) or defaults(),
            }
            for c in ids
        ],
    }
