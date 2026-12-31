"""Relinking the user's own messages in Telegram (D229): every link without its share trackers, and an X post's link
on fixupx.com, written into the messages Telegram lets the user edit (Q244, Q245, Q250).

Three steps, each a run of `kept telegram relink` (the job "Relink your messages"):

- **plan** (the default, a dry run): reads the archive alone. Every message `is:editable` (smart.py, D228) whose text
  or caption holds a link that would change gets its new text, formatting kept, in `backup/relink/plan.json`; the
  summary says how many per chat and shows a few before and after. Nothing is sent to Telegram.
- **apply** (`--apply`): the plan, exactly, message by message: Telegram is asked for the message first, and it is
  edited only if it still reads as planned and Telegram still lets the user edit it. Each edit is appended to
  `backup/relink/applied.jsonl` with the old text, and the message gets the user's tag `relinked` (`tag:relinked`
  finds them). Stopped, the next run goes on: what the log holds is not edited again.
- **undo** (`--undo`): each logged edit put back, if the message still reads as relinked; the tag comes off.

Paced like every request (core/throttle.py: Telegram's flood waits honoured), and one edit at most every
EDIT_GAP_SECONDS on top: an account that edits fast may be flagged.
"""

import json
import logging
import sqlite3
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from kept.core import config, urls

log = logging.getLogger("kept.relink")

TAG = "relinked"
EDIT_GAP_SECONDS = 3.0
SAMPLES = 5  # before and after, in the plan's summary


def folder() -> Path:
    return config.crucial_dir() / "relink"  # the plan and the log of edits: the old texts, needed to undo


def plan_path() -> Path:
    return folder() / "plan.json"


def log_path() -> Path:
    return folder() / "applied.jsonl"


# ---------------------------------------------------------------- the new text


class Overlap(ValueError):
    """Formatting that starts inside a link and ends past it (or the reverse): left as it is."""


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2  # TDLib's offsets and lengths count UTF-16 code units


def relink_text(text: dict[str, Any] | None) -> dict[str, Any] | None:
    """A formattedText with every link relinked (urls.relinked), each entity moved or stretched by what its text gained;
    None when nothing changes. Overlap when an entity crosses a link's edge."""
    if not text:
        return None
    data = text.get("text", "").encode("utf-16-le")
    entities: list[dict[str, Any]] = [{**e, "type": dict(e["type"])} for e in text.get("entities", [])]  # copies
    replaced: list[tuple[int, int, str]] = []  # (offset, length, new text), in UTF-16 units
    hidden = False
    for entity in entities:
        kind = entity["type"].get("@type")
        if kind == "textEntityTypeUrl":
            start, length = entity["offset"], entity["length"]
            old = data[start * 2 : (start + length) * 2].decode("utf-16-le")
            new = urls.relinked(old)
            if new != old:
                replaced.append((start, length, new))
        elif kind == "textEntityTypeTextUrl":
            new = urls.relinked(entity["type"]["url"])
            if new != entity["type"]["url"]:
                entity["type"]["url"] = new
                hidden = True
    if not replaced and not hidden:
        return None
    for start, length, new in sorted(replaced, reverse=True):  # from the end: earlier offsets stay as they are
        end, delta = start + length, _units(new) - length
        data = data[: start * 2] + new.encode("utf-16-le") + data[end * 2 :]
        for entity in entities:
            first, last = entity["offset"], entity["offset"] + entity["length"]
            if first >= end:
                entity["offset"] += delta
            elif first <= start and last >= end:  # the link's own entity, or formatting around it
                entity["length"] += delta
            elif last > start:
                raise Overlap(f"formatting crosses a link at {start}")
    return {"@type": "formattedText", "text": data.decode("utf-16-le"), "entities": entities}


@dataclass
class Change:
    chat_id: int
    message_id: int
    field: str  # "text" (editMessageText) or "caption" (editMessageCaption)
    old: dict[str, Any]  # the formattedText as the archive holds it: edited only if Telegram's still reads so
    new: dict[str, Any]
    preview: dict[str, Any] | None = None  # a text's linkPreviewOptions, its url relinked; None: the defaults
    caption_above: bool = False  # a caption's show_caption_above_media, kept


def change_of(raw: dict[str, Any]) -> Change | None:
    """The change a message's content would get, or None (nothing to relink, or formatting crossing a link)."""
    content = raw.get("content") or {}
    field = "text" if content.get("@type") == "messageText" else "caption"
    old = content.get(field)
    try:
        new = relink_text(old)
    except Overlap as e:
        log.info("relink: %s:%s left as it is: %s", raw.get("chat_id"), raw.get("id"), e)
        return None
    if new is None or old is None:
        return None
    preview = content.get("link_preview_options") or None
    if preview and preview.get("url"):
        preview = dict(preview, url=urls.relinked(preview["url"]))
    return Change(
        int(raw["chat_id"]),
        int(raw["id"]),
        field,
        old,
        new,
        preview if field == "text" else None,
        bool(content.get("show_caption_above_media")),
    )


# ---------------------------------------------------------------- the plan (a dry run)


def candidates(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every message is:editable with a link in its text or caption, its latest version's raw record (newest first)."""
    from kept.store import smart

    cond, args = smart.conditions(smart.parse("is:editable"))
    rows = db.execute(
        "SELECT l.raw FROM messages m JOIN latest_versions l ON l.chat_id = m.chat_id AND l.message_id = m.message_id "
        f"WHERE l.raw LIKE '%textEntityType%Url%'{cond} ORDER BY m.date DESC",
        args,
    ).fetchall()
    return [json.loads(raw) for (raw,) in rows if raw]


def plan(db: sqlite3.Connection) -> list[Change]:
    """The changes for every editable message, written to plan.json (replacing an older plan)."""
    changes = [c for c in (change_of(raw) for raw in candidates(db)) if c is not None]
    folder().mkdir(parents=True, exist_ok=True)
    path = plan_path()
    path.with_suffix(".tmp").write_text(
        json.dumps({"made_at": time.strftime("%Y-%m-%d %H:%M:%S"), "changes": [asdict(c) for c in changes]}),
        encoding="utf-8",
    )
    path.with_suffix(".tmp").replace(path)
    return changes


def load_plan() -> list[Change]:
    if not plan_path().exists():
        raise FileNotFoundError("no plan yet: run `kept telegram relink` first (a dry run)")
    return [Change(**c) for c in json.loads(plan_path().read_text(encoding="utf-8"))["changes"]]


def summary(db: sqlite3.Connection, changes: list[Change]) -> list[str]:
    """The plan in a few lines: how many messages per chat, and a few links before and after."""
    from kept.core import units

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    per_chat = Counter(c.chat_id for c in changes)
    lines = [f"{units.count(len(changes), 'message')} to relink in {units.count(len(per_chat), 'chat')}:"]
    lines += [f"  {units.count(n, 'message'):>14}  {titles.get(chat) or chat}" for chat, n in per_chat.most_common()]
    shown = 0
    for change in changes:
        for before, after in _links(change):
            if shown < SAMPLES:
                lines.append(f"  {before}\n    -> {after}")
                shown += 1
    lines.append(f"The plan: {plan_path()}. Nothing was sent to Telegram; `--apply` edits these messages.")
    return lines


def _links(change: Change) -> list[tuple[str, str]]:
    """A change's links, before and after: shown or hidden behind words."""

    def found(text: dict[str, Any]) -> list[str]:
        data = text.get("text", "").encode("utf-16-le")
        out = []
        for e in text.get("entities", []):
            if e["type"].get("@type") == "textEntityTypeUrl":
                out.append(data[e["offset"] * 2 : (e["offset"] + e["length"]) * 2].decode("utf-16-le"))
            elif e["type"].get("@type") == "textEntityTypeTextUrl":
                out.append(e["type"]["url"])
        return out

    return [(a, b) for a, b in zip(found(change.old), found(change.new), strict=False) if a != b]


# ---------------------------------------------------------------- applying, undoing


def applied() -> list[dict[str, Any]]:
    if not log_path().exists():
        return []
    return [json.loads(line) for line in log_path().read_text(encoding="utf-8").splitlines() if line.strip()]


def _record(entry: dict[str, Any]) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    with log_path().open("a", encoding="utf-8") as out:  # one line per edit, at once: a stop loses none
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _request(change: Change, text: dict[str, Any]) -> dict[str, Any]:
    if change.field == "text":
        return {
            "@type": "editMessageText",
            "chat_id": change.chat_id,
            "message_id": change.message_id,
            "input_message_content": {
                "@type": "inputMessageText",
                "text": text,
                "link_preview_options": change.preview,
                "clear_draft": False,
            },
        }
    return {
        "@type": "editMessageCaption",
        "chat_id": change.chat_id,
        "message_id": change.message_id,
        "caption": text,
        "show_caption_above_media": change.caption_above,
    }


# getMessage answers 404 Not Found for a message that is no longer there, in a chat whose other messages it returns
# (the first run, 2026-12-27): the archive records it as deleted in Telegram, as a sync that misses it would
GONE = "deleted in Telegram: it answers 404 Not Found"


def _gone(db: sqlite3.Connection, change: Change) -> None:
    """The message recorded as deleted in Telegram (is:deleted), once; the archived copy stays."""
    from kept.store import archive, versions

    def record() -> None:
        known = db.execute(
            "SELECT 1 FROM message_events WHERE chat_id = ? AND message_id = ? AND event IN ('deleted', "
            "'deleted_by_cleanup')",
            (change.chat_id, change.message_id),
        ).fetchone()
        if not known:
            details = {"noticed_by": "relink: getMessage answered 404 Not Found"}
            versions.record_deletion(db, change.chat_id, [change.message_id], details=details)
            db.commit()

    archive.writing(db, record, "relink: a message deleted in Telegram")


def _current(td: Any, throttle: Any, change: Change) -> tuple[dict[str, Any] | None, str]:
    """The message's text now and whether Telegram lets the user edit it: (its formattedText, "") or (None, why not)."""
    from kept.sources.telegram.tdjson import TdError

    try:
        message = throttle.request(
            td, {"@type": "getMessage", "chat_id": change.chat_id, "message_id": change.message_id}
        )
        properties = throttle.request(
            td, {"@type": "getMessageProperties", "chat_id": change.chat_id, "message_id": change.message_id}
        )
    except TdError as e:
        return None, GONE if e.code == 404 else f"Telegram: {e}"
    if not properties.get("can_be_edited"):
        return None, "Telegram no longer lets you edit it"
    return (message.get("content") or {}).get(change.field), ""


def _same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    def plain(t: dict[str, Any] | None) -> tuple[str, list[Any]]:
        t = t or {}
        return t.get("text", ""), [{k: v for k, v in e.items() if k != "@type"} for e in t.get("entities", [])]

    return plain(a) == plain(b)


def _indented(text: dict[str, Any] | None) -> str:
    return "\n".join("      " + line for line in ((text or {}).get("text", "") or "(empty)").splitlines() or [""])


def _say(
    title: str, change: Change, what: str, before: dict[str, Any] | None = None, after: Any = None, link: str = ""
) -> None:
    """One message's line in the run's log (its own file, logs/jobs/<run>.log: the user asked to see each message
    before and after, and its link in kept, D229; kept.log keeps message text out unless payloads are on)."""
    print(f"{what}: {title} · message {change.message_id}{f' · {link}' if link else ''}", flush=True)
    if before is not None:
        print(f"    before:\n{_indented(before)}\n    after:\n{_indented(after)}", flush=True)


def _link(db: sqlite3.Connection, change: Change) -> str:
    """The message's page in kept, as serve's address is opened (http://<viewer.name>:<viewer.port>/, D070)."""
    from kept.core import settings
    from kept.store import archive, ids

    def given() -> int:
        item = ids.item(db, change.chat_id, change.message_id)  # given now if it has none yet
        db.commit()
        return item

    viewer = settings.load().viewer
    try:
        item = archive.writing(db, given, "relink: a message's link")
    except sqlite3.Error as e:  # no link is no reason to stop editing
        log.info("relink: no link for %s:%s: %s", change.chat_id, change.message_id, e)
        return ""
    return f"http://{viewer.name}:{viewer.port}/message/{item}"


def _titles(db: sqlite3.Connection) -> dict[int, str]:
    return {chat: title or str(chat) for chat, title in db.execute("SELECT chat_id, title FROM chats").fetchall()}


def apply(
    td: Any, db: sqlite3.Connection, throttle: Any, changes: list[Change], undo: bool = False, limit: int | None = None
) -> Counter[str]:
    """Edit each planned message (or put each logged one back), as the module's docstring says; returns the counts.
    `limit`: at most that many messages looked at in this run (the plan's first ones not done yet; a test on a few)."""
    from kept.core.progress import Progress
    from kept.sources.telegram.tdjson import TdError
    from kept.store import archive, tags

    last_edit: dict[tuple[int, int], dict[str, Any]] = {}  # each message's latest line: relinked, or put back
    for entry in applied():
        last_edit[(entry["chat_id"], entry["message_id"])] = entry
    done = {key for key, entry in last_edit.items() if not entry.get("undone")}
    if undo:
        fields = Change.__dataclass_fields__
        ordered = [key for key in last_edit if key in done]  # the log's order: a limit takes the same ones each time
        changes = [Change(**{k: v for k, v in last_edit[key].items() if k in fields}) for key in ordered]
    else:
        changes = [c for c in changes if (c.chat_id, c.message_id) not in done]
    if limit is not None:
        changes = changes[:limit]
    counts: Counter[str] = Counter()
    titles = _titles(db)
    progress = Progress(
        "your messages", total=len(changes), unit="messages", phase="putting links back" if undo else "relinking"
    )
    last = 0.0
    for change in changes:
        expected, wanted = (change.new, change.old) if undo else (change.old, change.new)
        now, why = _current(td, throttle, change)
        if not why and not _same(now, expected):
            why = "it reads differently now than when planned" if not undo else "it was changed after relinking"
        title = titles.get(change.chat_id, str(change.chat_id))
        if why == GONE:
            _gone(db, change)
            counts["deleted"] += 1
        if why:
            log.info("relink: %s:%s skipped: %s", change.chat_id, change.message_id, why)
            _say(title, change, f"skipped ({why})", link=_link(db, change))
            counts["skipped"] += 1
            progress.update(1, skipped=1)
            continue
        time.sleep(max(0.0, last + EDIT_GAP_SECONDS - time.monotonic()))
        try:
            throttle.request(td, _request(change, wanted))
        except TdError as e:
            log.warning("relink: %s:%s not edited: %s", change.chat_id, change.message_id, e)
            _say(title, change, f"refused by Telegram ({e})", link=_link(db, change))
            counts["failed"] += 1
            progress.update(1, failed=1)
            continue
        last = time.monotonic()
        _say(title, change, "put back" if undo else "relinked", expected, wanted, _link(db, change))
        _record({**asdict(change), "at": time.strftime("%Y-%m-%d %H:%M:%S"), **({"undone": True} if undo else {})})
        archive.writing(
            db,
            lambda c=change: (tags.set_custom(db, c.chat_id, c.message_id, TAG, not undo, "relink"), db.commit()),
            "relink: tagging a message",
        )
        counts["undone" if undo else "edited"] += 1
        progress.update(1, kept=1)
    progress.finish()
    return counts
