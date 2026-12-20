"""Blocks (D010, D023): several messages shown, and later exported, as one unit.

- **Manual blocks** (overlay, made in the viewer): an ordered list of messages anywhere in one chat, shown where the
  user dropped them (the anchor). Every other member leaves a placeholder at its own place in the timeline.
- **Automatic groups** (derived, D010's rules): consecutive messages with the same date (second) and the same
  sender, such as several messages forwarded in one action, whatever their sources: a discussion gathered from
  several chats is one group (Q35, D033). Also forwards one by one (D107): neighbours forwarded by the same sender
  from the same origin, within `forwards_within_minutes` of each other both when forwarded and when first posted. Shown joined, with a dashed handle. "Break" records manual separations; a
  message in a manual block never joins an automatic group.

State of one chat: `{"blocks": [{"anchor": id, "members": [ids in reading order]}], "separated": [[a, b], ...],
"unduplicated": [ids taken out of duplicate groups], "collapsed": {"id": true/false}, "hidden": [ids]}`.
Every change is logged with the state before and after (append-only `overlay_block_log`); undo restores "before".

The overlay keeps all of it in stable item ids (D111); this module works in the chat's message ids, translating as it
loads and saves (`ids`), so its order is the source's.
"""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

from kept.store import ids

State = dict[str, Any]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def empty() -> State:
    return {"blocks": [], "separated": [], "unduplicated": [], "collapsed": {}, "hidden": []}


def _ids_in(state: State) -> set[int]:
    return (
        {b["anchor"] for b in state["blocks"]}
        | {m for b in state["blocks"] for m in b["members"]}
        | {m for pair in state["separated"] for m in pair}
        | set(state.get("unduplicated", []))
        | {int(k) for k in state.get("collapsed", {})}
        | set(state.get("hidden", []))
    )


def translated(state: State, to: Callable[[int], int]) -> State:
    """The same state with every id made another (message ids to item ids, or back)."""
    return {
        "blocks": [{"anchor": to(b["anchor"]), "members": [to(m) for m in b["members"]]} for b in state["blocks"]],
        "separated": [[to(a), to(b)] for a, b in state["separated"]],
        "unduplicated": [to(m) for m in state.get("unduplicated", [])],
        "collapsed": {str(to(int(k))): v for k, v in state.get("collapsed", {}).items()},
        "hidden": [to(m) for m in state.get("hidden", [])],
    }


def _in_messages(db: sqlite3.Connection, state: State) -> State:
    """A state stored in item ids, in the chat's message ids."""
    to_message = ids.messages_of(db, _ids_in(state))
    found = translated(state, lambda item_id: to_message[item_id])
    found["separated"].sort()
    found["unduplicated"].sort()
    found["hidden"].sort()
    return found


def _in_items(db: sqlite3.Connection, chat_id: int, state: State) -> State:
    to_item = ids.items(db, chat_id, _ids_in(state))
    return translated(state, lambda message_id: to_item[message_id])


def load(db: sqlite3.Connection, chat_id: int) -> State:
    box = ids.container_of(db, chat_id)
    if box is None:
        return empty()
    blocks = []
    for block_id, anchor in db.execute(
        "SELECT block_id, anchor_item FROM overlay_blocks WHERE container_id = ? ORDER BY block_id", (box,)
    ).fetchall():
        members = [
            r[0]
            for r in db.execute(
                "SELECT item_id FROM overlay_block_members WHERE block_id = ? ORDER BY position", (block_id,)
            )
        ]
        blocks.append({"anchor": anchor, "members": members})
    separated = [
        [r[0], r[1]]
        for r in db.execute("SELECT before_item, after_item FROM overlay_separations WHERE container_id = ?", (box,))
    ]
    unduplicated = [r[0] for r in db.execute("SELECT item_id FROM overlay_unduplicated WHERE container_id = ?", (box,))]
    views = db.execute(
        "SELECT item_id, collapsed, hidden FROM overlay_message_view WHERE container_id = ?", (box,)
    ).fetchall()
    return _in_messages(
        db,
        {
            "blocks": blocks,
            "separated": separated,
            "unduplicated": unduplicated,
            "collapsed": {str(m): bool(c) for m, c, _ in views if c is not None},
            "hidden": [m for m, _, h in views if h],
        },
    )


def save(db: sqlite3.Connection, chat_id: int, state: State) -> None:
    """Replace the chat's current blocks and separations. The caller commits."""
    box = ids.container(db, chat_id)
    stored = _in_items(db, chat_id, state)
    db.execute("DELETE FROM overlay_block_members WHERE container_id = ?", (box,))
    db.execute("DELETE FROM overlay_blocks WHERE container_id = ?", (box,))
    db.execute("DELETE FROM overlay_separations WHERE container_id = ?", (box,))
    now = _now()
    for block in stored["blocks"]:
        block_id = db.execute(
            "INSERT INTO overlay_blocks (container_id, anchor_item, updated_at) VALUES (?, ?, ?)",
            (box, block["anchor"], now),
        ).lastrowid
        db.executemany(
            "INSERT INTO overlay_block_members (item_id, container_id, block_id, position) VALUES (?, ?, ?, ?)",
            [(m, box, block_id, i) for i, m in enumerate(block["members"])],
        )
    db.executemany(
        "INSERT INTO overlay_separations (container_id, before_item, after_item, decided_at) VALUES (?, ?, ?, ?)",
        [(box, a, b, now) for a, b in stored["separated"]],
    )
    db.execute("DELETE FROM overlay_unduplicated WHERE container_id = ?", (box,))
    db.executemany(
        "INSERT INTO overlay_unduplicated (item_id, container_id, decided_at) VALUES (?, ?, ?)",
        [(m, box, now) for m in stored["unduplicated"]],
    )
    db.execute("DELETE FROM overlay_message_view WHERE container_id = ?", (box,))
    collapsed, hidden = stored["collapsed"], set(stored["hidden"])
    db.executemany(
        "INSERT INTO overlay_message_view (item_id, container_id, collapsed, hidden, decided_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            (m, box, None if str(m) not in collapsed else int(collapsed[str(m)]), int(m in hidden), now)
            for m in sorted({int(k) for k in collapsed} | hidden)
        ],
    )


def tidy(blocks: list[dict[str, Any]], separated: set[tuple[int, int]], extras: dict[str, Any] | None = None) -> State:
    """Blocks of one message dissolve; the anchor is always a member (the first, if its own one left)."""
    kept = []
    for block in blocks:
        members = list(dict.fromkeys(block["members"]))
        if len(members) < 2:
            continue
        kept.append({"anchor": block["anchor"] if block["anchor"] in members else members[0], "members": members})
    extras = extras or {}
    return {
        "blocks": kept,
        "separated": [list(pair) for pair in sorted(separated)],
        "unduplicated": sorted(set(extras.get("unduplicated", []))),
        "collapsed": {str(k): bool(v) for k, v in sorted(extras.get("collapsed", {}).items(), key=lambda i: int(i[0]))},
        "hidden": sorted(set(extras.get("hidden", []))),
    }


def member_of(state: State) -> dict[int, dict[str, Any]]:
    return {m: block for block in state["blocks"] for m in block["members"]}


def _copy(state: State) -> tuple[list[dict[str, Any]], set[tuple[int, int]], dict[str, Any]]:
    return (
        [{"anchor": b["anchor"], "members": list(b["members"])} for b in state["blocks"]],
        {(a, b) for a, b in state["separated"]},
        {
            "unduplicated": list(state.get("unduplicated", [])),
            "collapsed": dict(state.get("collapsed", {})),
            "hidden": list(state.get("hidden", [])),
        },
    )


def join(state: State, moving: list[int], target: int, place: str = "after", run: list[int] | None = None) -> State:
    """Put `moving` (in this order) right before or after `target`, in target's block. Without a manual block, target
    starts one: with its whole automatic group when it has one (`run`), else alone; target is then the anchor."""
    moving = list(dict.fromkeys(m for m in moving if m != target))
    if not moving:
        return state
    blocks, separated, extras = _copy(state)
    home: dict[str, Any] | None = next((b for b in blocks if target in b["members"]), None)
    if home is None:
        home = {"anchor": target, "members": list(run) if run and target in run else [target]}
        blocks.append(home)
    for block in blocks:
        block["members"] = [m for m in block["members"] if m not in moving]
    at = home["members"].index(target) + (1 if place == "after" else 0)
    home["members"][at:at] = moving
    return tidy(blocks, separated, extras)


def detach(
    state: State, moving: list[int], natural_runs: dict[int, list[int]], duplicated: set[int] | None = None
) -> State:
    """Take messages out of their blocks, back to their own places. A message that would fall back into an automatic
    group (`natural_runs`: its group ignoring manual blocks) is separated from its neighbours there; one in a
    duplicate group (`duplicated`) is taken out of duplicate grouping."""
    blocks, separated, extras = _copy(state)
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
        if duplicated and m in duplicated:
            extras["unduplicated"].append(m)
    return tidy(blocks, separated, extras)


def break_group(state: State, run: list[int]) -> State:
    """Separate every neighbour pair of an automatic group: its messages show one by one."""
    blocks, separated, extras = _copy(state)
    separated.update(pairwise(run))
    return tidy(blocks, separated, extras)


def rejoin(state: State, ids: list[int]) -> State:
    """Undo the user's separations of these messages: they may join their automatic or duplicate group again."""
    blocks, separated, extras = _copy(state)
    chosen = set(ids)
    separated = {pair for pair in separated if not chosen & set(pair)}
    extras["unduplicated"] = [m for m in extras["unduplicated"] if m not in chosen]
    return tidy(blocks, separated, extras)


def view(state: State, ids: list[int], collapsed: bool | None = None, hidden: bool | None = None) -> State:
    """Collapse or expand messages, hide or show them inside their group."""
    blocks, separated, extras = _copy(state)
    for m in ids:
        if collapsed is not None:
            extras["collapsed"][str(m)] = collapsed
        if hidden is True:
            extras["hidden"].append(m)
        elif hidden is False:
            extras["hidden"] = [h for h in extras["hidden"] if h != m]
    return tidy(blocks, separated, extras)


def separated_by_user(state: State) -> set[int]:
    """Messages the user split off an automatic or duplicate group (shown with a flag and a way back)."""
    return {m for pair in state.get("separated", []) for m in pair} | set(state.get("unduplicated", []))


def joined(before: tuple, after: tuple, within: int) -> bool:
    """The rules of an automatic group, for two neighbours ((id, date, sender[, origin, origin date])): sent in the
    same second by the same sender, whatever their sources (Q35); or forwarded one by one (D107): the same sender,
    the same origin, within `within` seconds of each other when forwarded and when first posted (0: never)."""
    if before[2] != after[2]:
        return False
    if before[1] == after[1]:
        return True
    if within <= 0 or len(before) < 5 or len(after) < 5 or not after[3] or before[3] != after[3]:
        return False
    return abs(after[1] - before[1]) <= within and abs((after[4] or 0) - (before[4] or 0)) <= within


def runs(
    messages: list[tuple],
    state: State,
    ignore_manual: bool = False,
    exclude: set[int] | None = None,
    within: int | None = None,
) -> list[list[int]]:
    """Automatic groups among `messages` ((id, date, sender[, origin, origin date]) of every message around, any
    order: `around` gives them): neighbours that `joined` says belong together, not separated, not in a manual block
    (nor in `exclude`: members of duplicate groups). Groups of two or more."""
    if within is None:  # the settings only when there are forwards to judge
        within = forwards_within() if any(len(row) >= 5 and row[3] for row in messages) else 0
    separated = {(a, b) for a, b in state["separated"]}
    manual = (set() if ignore_manual else set(member_of(state))) | (exclude or set())
    found, current, last = [], [], None
    for row in sorted(messages):
        message_id = row[0]
        joins = (
            current
            and last is not None
            and joined(last, row, within)
            and (current[-1], message_id) not in separated
            and message_id not in manual
        )
        if not joins:
            if len(current) > 1:
                found.append(current)
            current = []
        if message_id in manual:
            last = None
            continue
        current.append(message_id)
        last = row
    if len(current) > 1:
        found.append(current)
    return found


def forwards_within() -> int:
    """Seconds between forwards one by one that still join (D107), from the settings."""
    from kept.core import settings

    return max(0, settings.load().duplicates.forwards_within_minutes) * 60


AROUND_ROUNDS = 200  # widenings at most while a chain of forwards goes on (each adds up to `within` either way)


def around(
    db: sqlite3.Connection, chat_id: int, message_ids: list[int], within: int | None = None
) -> list[tuple[int, int, str, str, int]]:
    """(id, date, sender, origin, origin date) of every message of the chat an automatic group of these could hold:
    the ones sent in the same seconds, and while forwards one by one go on, the ones within `within` seconds
    (dates follow message ids, so such messages are contiguous). The origin is '' for a message not forwarded."""
    if not message_ids:
        return []
    within = forwards_within() if within is None else within
    marks = ",".join("?" * len(message_ids))
    dates = sorted(
        {
            r[0]
            for r in db.execute(
                f"SELECT date FROM messages WHERE chat_id = ? AND message_id IN ({marks})", (chat_id, *message_ids)
            )
        }
    )
    spans = _merged([(d, d) for d in dates], within)
    rows: dict[int, tuple] = {}
    for _ in range(AROUND_ROUNDS):
        rows = {r[0]: r for lo, hi in spans for r in _between(db, chat_id, lo - within, hi + within)}
        wider = _merged(
            spans
            + [
                (min(rows[m][1] for m in run), max(rows[m][1] for m in run))
                for run in runs(list(rows.values()), empty(), ignore_manual=True, within=within)
            ],
            within,
        )
        if wider == spans:
            break
        spans = wider
    return sorted(rows.values())


def _merged(spans: list[tuple[int, int]], within: int) -> list[tuple[int, int]]:
    """Date spans, those whose widened windows meet made one."""
    out: list[tuple[int, int]] = []
    for lo, hi in sorted(spans):
        if out and lo - within <= out[-1][1] + within:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
            continue
        out.append((lo, hi))
    return out


def _between(db: sqlite3.Connection, chat_id: int, lo: int, hi: int) -> list[tuple[int, int, str, str, int]]:
    return [
        tuple(r)
        for r in db.execute(  # the forward's key and time: the neutral facts (D109)
            "SELECT m.message_id, m.date, coalesce(m.sender_id, ''), coalesce(f.forward_key, ''), "
            "coalesce(f.forward_time, 0) FROM messages m LEFT JOIN message_facts f ON f.chat_id = m.chat_id AND "
            "f.message_id = m.message_id WHERE m.chat_id = ? AND m.date BETWEEN ? AND ?",
            (chat_id, lo, hi),
        )
    ]


def group_of(
    db: sqlite3.Connection, chat_id: int, message_id: int, state: State, ignore_manual: bool = False
) -> list[int]:
    """The automatic group around a message, or [] when it stands alone."""
    for run in runs(around(db, chat_id, [message_id]), state, ignore_manual):
        if message_id in run:
            return run
    return []


def _log(
    db: sqlite3.Connection, chat_id: int, action: str, how: str, request: dict[str, Any], before: State, after: State
) -> int:
    """The change, its states in item ids (the request as the viewer sent it)."""
    return ids.inserted(
        db.execute(
            "INSERT INTO overlay_block_log (container_id, at, how, action, request, before, after) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                ids.container(db, chat_id),
                _now(),
                how,
                action,
                json.dumps(request),
                json.dumps(_in_items(db, chat_id, before)),
                json.dumps(_in_items(db, chat_id, after)),
            ),
        )
    )


def undo(db: sqlite3.Connection, chat_id: int, how: str = "viewer") -> dict[str, Any]:
    """Restore the state before the newest change not yet undone; repeated undos go further back."""
    box = ids.container_of(db, chat_id)
    row = (
        db.execute(
            "SELECT id, before, request FROM overlay_block_log WHERE container_id = ? AND action != 'undo' "
            "AND undone_by IS NULL ORDER BY id DESC LIMIT 1",
            (box,),
        ).fetchone()
        if box
        else None
    )
    if row is None:
        return {"changed": False, "message": "nothing to undo"}
    current, before = load(db, chat_id), _in_messages(db, json.loads(row[1]))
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
    known = {
        r[0]
        for r in db.execute(
            f"SELECT message_id FROM messages WHERE chat_id = ? AND message_id IN ({marks})", (chat_id, *wanted)
        )
    }
    if missing := [m for m in wanted if m not in known]:
        raise ValueError(f"not in this chat's archive: {missing}")
    from kept.store import duplicates  # duplicates builds on this module

    state = load(db, chat_id)
    members = member_of(state)
    duplicate_of = {m: g for g in duplicates.groups(db, chat_id, state) for m in g}
    if action == "join":
        if target is None:
            raise ValueError("join needs a target")
        place = request.get("place", "after")
        if place not in ("before", "after"):
            raise ValueError("place must be before or after")
        run = None if target in members else (duplicate_of.get(target) or group_of(db, chat_id, target, state))
        new = join(state, ids, target, place, run)
        message = f"joined {len(ids)} message{'s' if len(ids) != 1 else ''}"
        focus = member_of(new).get(target, {}).get("anchor", target)
    elif action == "detach":
        new = detach(
            state, ids, {m: group_of(db, chat_id, m, state, ignore_manual=True) for m in ids}, set(duplicate_of)
        )
        message = f"detached {len(ids)} message{'s' if len(ids) != 1 else ''}"
        focus = ids[0]
    elif action == "break" and ids[0] in duplicate_of:  # a duplicate group: every copy on its own again
        new = detach(state, duplicate_of[ids[0]], {}, set(duplicate_of))
        message = "duplicates split"
        focus = ids[0]
    elif action == "rejoin-group":  # everything split off together with these messages
        chosen = set(ids)
        pairs = [tuple(p) for p in state["separated"]]
        grew = True
        while grew:  # linked through the user's separations, transitively: the parts of a broken group
            grew = False
            for a, b in pairs:
                if (a in chosen) != (b in chosen):
                    chosen |= {a, b}
                    grew = True
        taken_out = set(state.get("unduplicated", []))
        for group in duplicates.groups(db, chat_id, {**state, "unduplicated": []}):  # the copies split with them
            if chosen & set(group):
                chosen |= set(group) & taken_out
        new = rejoin(state, sorted(chosen))
        message = f"rejoined {len(chosen)} message{'s' if len(chosen) != 1 else ''}"
        focus = ids[0]
    elif action == "rejoin":
        new = rejoin(state, ids)
        message = f"rejoined {len(ids)} message{'s' if len(ids) != 1 else ''}"
        focus = ids[0]
    elif action == "collapse":
        new = view(state, ids, collapsed=bool(request.get("value", True)))
        message = "collapsed" if request.get("value", True) else "expanded"
        focus = ids[0]
    elif action == "hide":
        new = view(state, ids, hidden=bool(request.get("value", True)))
        message = "hidden in the group" if request.get("value", True) else "shown again"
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
