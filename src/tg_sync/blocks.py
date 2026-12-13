"""Blocks (D010, D023): several messages shown, and later exported, as one unit.

- **Manual blocks** (overlay, made in the viewer): an ordered list of messages anywhere in one chat, shown where the
  user dropped them (the anchor). Every other member leaves a placeholder at its own place in the timeline.
- **Automatic groups** (derived, D010's rules): consecutive messages with the same date and sender, such as several
  messages forwarded in one action. Shown joined, with a dashed handle. "Break" records manual separations; a
  message in a manual block never joins an automatic group.

State of one chat: `{"blocks": [{"anchor": id, "members": [ids in reading order]}], "separated": [[a, b], ...]}`.
Every change is logged with the state before and after (append-only `overlay_block_log`); undo restores "before".
"""

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

State = dict[str, Any]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty() -> State:
    return {"blocks": [], "separated": []}


def load(db: sqlite3.Connection, chat_id: int) -> State:
    blocks = []
    for block_id, anchor in db.execute("SELECT block_id, anchor_id FROM overlay_blocks WHERE chat_id = ? "
                                       "ORDER BY block_id", (chat_id,)).fetchall():
        members = [r[0] for r in db.execute("SELECT message_id FROM overlay_block_members WHERE block_id = ? "
                                            "ORDER BY position", (block_id,))]
        blocks.append({"anchor": anchor, "members": members})
    separated = [[r[0], r[1]] for r in db.execute("SELECT before_id, after_id FROM overlay_separations WHERE "
                                                  "chat_id = ? ORDER BY before_id, after_id", (chat_id,))]
    return {"blocks": blocks, "separated": separated}


def save(db: sqlite3.Connection, chat_id: int, state: State) -> None:
    """Replace the chat's current blocks and separations. The caller commits."""
    db.execute("DELETE FROM overlay_block_members WHERE chat_id = ?", (chat_id,))
    db.execute("DELETE FROM overlay_blocks WHERE chat_id = ?", (chat_id,))
    db.execute("DELETE FROM overlay_separations WHERE chat_id = ?", (chat_id,))
    now = _now()
    for block in state["blocks"]:
        block_id = db.execute("INSERT INTO overlay_blocks (chat_id, anchor_id, updated_at) VALUES (?, ?, ?)",
                              (chat_id, block["anchor"], now)).lastrowid
        db.executemany("INSERT INTO overlay_block_members (chat_id, message_id, block_id, position) VALUES (?, ?, ?, ?)",
                       [(chat_id, m, block_id, i) for i, m in enumerate(block["members"])])
    db.executemany("INSERT INTO overlay_separations (chat_id, before_id, after_id, decided_at) VALUES (?, ?, ?, ?)",
                   [(chat_id, a, b, now) for a, b in state["separated"]])


def tidy(blocks: list[dict[str, Any]], separated: set[tuple[int, int]]) -> State:
    """Blocks of one message dissolve; the anchor is always a member (the first, if its own one left)."""
    kept = []
    for block in blocks:
        members = list(dict.fromkeys(block["members"]))
        if len(members) < 2:
            continue
        kept.append({"anchor": block["anchor"] if block["anchor"] in members else members[0], "members": members})
    return {"blocks": kept, "separated": [list(pair) for pair in sorted(separated)]}


def member_of(state: State) -> dict[int, dict[str, Any]]:
    return {m: block for block in state["blocks"] for m in block["members"]}


def _copy(state: State) -> tuple[list[dict[str, Any]], set[tuple[int, int]]]:
    return ([{"anchor": b["anchor"], "members": list(b["members"])} for b in state["blocks"]],
            {(a, b) for a, b in state["separated"]})


def join(state: State, moving: list[int], target: int, place: str = "after", run: list[int] | None = None) -> State:
    """Put `moving` (in this order) right before or after `target`, in target's block. Without a manual block, target
    starts one: with its whole automatic group when it has one (`run`), else alone; target is then the anchor."""
    moving = list(dict.fromkeys(m for m in moving if m != target))
    if not moving:
        return state
    blocks, separated = _copy(state)
    home = next((b for b in blocks if target in b["members"]), None)
    if home is None:
        home = {"anchor": target, "members": list(run) if run and target in run else [target]}
        blocks.append(home)
    for block in blocks:
        block["members"] = [m for m in block["members"] if m not in moving]
    at = home["members"].index(target) + (1 if place == "after" else 0)
    home["members"][at:at] = moving
    return tidy(blocks, separated)


def detach(state: State, moving: list[int], natural_runs: dict[int, list[int]]) -> State:
    """Take messages out of their blocks, back to their own places. A message that would fall back into an automatic
    group (`natural_runs`: its group ignoring manual blocks) is separated from its neighbours there."""
    blocks, separated = _copy(state)
    out = set(moving)
    for block in blocks:
        block["members"] = [m for m in block["members"] if m not in out]
    for m in moving:
        run = natural_runs.get(m) or []
        if m in run and len(run) > 1:
            i = run.index(m)
            if i > 0:
                separated.add((run[i - 1], m))
            if i < len(run) - 1:
                separated.add((m, run[i + 1]))
    return tidy(blocks, separated)


def break_group(state: State, run: list[int]) -> State:
    """Separate every neighbour pair of an automatic group: its messages show one by one."""
    blocks, separated = _copy(state)
    separated.update(zip(run, run[1:]))
    return tidy(blocks, separated)


def runs(messages: list[tuple[int, int, str]], state: State, ignore_manual: bool = False) -> list[list[int]]:
    """Automatic groups among `messages` ((id, date, sender) of every message on those dates, any order):
    consecutive ids with the same date and sender, not separated, not in a manual block. Groups of two or more."""
    separated = {(a, b) for a, b in state["separated"]}
    manual = set() if ignore_manual else set(member_of(state))
    found, current, key = [], [], None
    for message_id, date, sender in sorted(messages):
        joins = (current and (date, sender) == key and (current[-1], message_id) not in separated
                 and message_id not in manual)
        if not joins:
            if len(current) > 1:
                found.append(current)
            current = []
        if message_id in manual:
            key = None
            continue
        current.append(message_id)
        key = (date, sender)
    if len(current) > 1:
        found.append(current)
    return found


def same_second(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> list[tuple[int, int, str]]:
    """(id, date, sender) of every message of the chat sent in the same seconds as these: all an automatic group
    can be made of (dates follow message ids, so such messages are contiguous)."""
    if not message_ids:
        return []
    marks = ",".join("?" * len(message_ids))
    return [tuple(r) for r in db.execute(
        f"SELECT message_id, date, coalesce(sender_id, '') FROM messages WHERE chat_id = ? AND date IN "
        f"(SELECT date FROM messages WHERE chat_id = ? AND message_id IN ({marks}))",
        (chat_id, chat_id, *message_ids))]


def group_of(db: sqlite3.Connection, chat_id: int, message_id: int, state: State,
             ignore_manual: bool = False) -> list[int]:
    """The automatic group around a message, or [] when it stands alone."""
    for run in runs(same_second(db, chat_id, [message_id]), state, ignore_manual):
        if message_id in run:
            return run
    return []


def _log(db: sqlite3.Connection, chat_id: int, action: str, how: str, request: dict[str, Any], before: State,
         after: State) -> int:
    return db.execute("INSERT INTO overlay_block_log (chat_id, at, how, action, request, before, after) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (chat_id, _now(), how, action, json.dumps(request), json.dumps(before),
                       json.dumps(after))).lastrowid


def undo(db: sqlite3.Connection, chat_id: int, how: str = "viewer") -> dict[str, Any]:
    """Restore the state before the newest change not yet undone; repeated undos go further back."""
    row = db.execute("SELECT id, before, request FROM overlay_block_log WHERE chat_id = ? AND action != 'undo' AND "
                     "undone_by IS NULL ORDER BY id DESC LIMIT 1", (chat_id,)).fetchone()
    if row is None:
        return {"changed": False, "message": "nothing to undo"}
    current, before = load(db, chat_id), json.loads(row[1])
    save(db, chat_id, before)
    undo_id = _log(db, chat_id, "undo", how, {"undoes": row[0]}, current, before)
    db.execute("UPDATE overlay_block_log SET undone_by = ? WHERE id = ?", (undo_id, row[0]))
    request = json.loads(row[2])
    focus = request.get("target") or (request.get("messages") or [None])[0]
    return {"changed": True, "undo": True, "message": "undone", "focus": focus}


def apply(db: sqlite3.Connection, request: dict[str, Any], how: str = "viewer") -> dict[str, Any]:
    """One change from the viewer: join, detach, break, or undo. Raises ValueError on a bad request.
    Returns {"changed", "message", "focus": the message to show afterwards}. The caller commits."""
    action = request.get("action")
    chat_id = int(request["chat_id"])
    if action == "undo":
        return undo(db, chat_id, how)
    ids = [int(m) for m in request.get("messages") or []]
    target = int(request["target"]) if request.get("target") is not None else None
    wanted = ids + ([target] if target is not None else [])
    if not wanted:
        raise ValueError("no messages given")
    marks = ",".join("?" * len(wanted))
    known = {r[0] for r in db.execute(f"SELECT message_id FROM messages WHERE chat_id = ? AND message_id IN ({marks})",
                                      (chat_id, *wanted))}
    if missing := [m for m in wanted if m not in known]:
        raise ValueError(f"not in this chat's archive: {missing}")
    state = load(db, chat_id)
    members = member_of(state)
    if action == "join":
        if target is None:
            raise ValueError("join needs a target")
        place = request.get("place", "after")
        if place not in ("before", "after"):
            raise ValueError("place must be before or after")
        run = None if target in members else group_of(db, chat_id, target, state)
        new = join(state, ids, target, place, run)
        message = f"joined {len(ids)} message{'s' if len(ids) != 1 else ''}"
        focus = member_of(new).get(target, {}).get("anchor", target)
    elif action == "detach":
        new = detach(state, ids, {m: group_of(db, chat_id, m, state, ignore_manual=True) for m in ids})
        message = f"detached {len(ids)} message{'s' if len(ids) != 1 else ''}"
        focus = ids[0]
    elif action == "break":
        run = group_of(db, chat_id, ids[0], state)
        if not run:
            return {"changed": False, "message": "not a group"}
        new = break_group(state, run)
        message = "group broken"
        focus = ids[0]
    else:
        raise ValueError(f"unknown action: {action!r}")
    if new == state:
        return {"changed": False, "message": "nothing changed"}
    save(db, chat_id, new)
    _log(db, chat_id, action, how, request, state, new)
    return {"changed": True, "message": message, "focus": focus}
