"""Copies removed from Telegram once they are in a primary chat (D258, Q310-Q314): the Telegram module's job "Remove
copies" (`kept telegram copies`), shaped like relinking (relink.py, D229).

A set (Settings > Copies in Telegram) names a primary chat and the chats to clean. A message of a chat to clean is a
copy when its own files are all stored and each is held by a message of the primary chat, or when it is a forward of
a post the primary holds (the card's "also in" rule, elsewhere.py); with `text` "same" its own text must be empty or
the primary copy's too. An album goes whole or not at all. The primary is never touched.

- **plan** (the default, a dry run): the archive alone, and only once every chat of the set is complete in kept (read
  to its first message, no gaps). The copies go to `crucial/copies/plan.json`; the summary counts them per chat, shows
  a few, and lists the copies found in chats outside the set (the user's own messages: those Telegram lets them
  delete) as suggestions, never removed.
- **apply** (`--apply`): the plan exactly. For each message (an album together) Telegram is asked first that it is
  still there and may be deleted, and that its primary copy is still there; then `deleteMessages`, in batches with a
  pause between them. Each removal is appended to `crucial/copies/removed.jsonl` and recorded in the archive as
  `deleted_by_cleanup` naming its primary copy (`is:deleted` finds it; the card starts collapsed). No undo.

Never a copy: a message already deleted, a message of any set's primary chat, and a forward of the primary's post in
a group: Telegram forwards each post of a channel to its discussion group itself, and the comments hang under it.
"""

import json
import logging
import sqlite3
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from kept.core import config

log = logging.getLogger("kept.copies")

SAMPLES = 3  # per chat, in the plan's summary
OWN = ("photo", "video", "animation", "document", "audio", "voice_note", "video_note", "pictures")  # a message's own
GROUPS = ("group", "supergroup")
TEXT = {
    "any": "Any: the copy's own text may differ (raw thoughts the post joined into one)",
    "same": "The same: a copy whose own text differs stays",
}


@dataclass(frozen=True)
class CopySet:
    name: str
    primary: int  # the chat whose copies stay
    clean: tuple[int, ...]  # the chats whose copies go


@dataclass(frozen=True)
class CopiesSettings:
    """Copies in Telegram (copies.py, D258)."""

    sets: tuple[CopySet, ...] = ()
    text: str = "any"  # any | same (Q311)
    others: bool = True  # list the copies in chats outside the set, as suggestions
    batch: int = 20  # messages deleted in one request
    pause_seconds: int = 30  # between two batches, on top of the throttle


SECTION = (
    "🧹",
    "Copies in Telegram",
    "What went to a primary chat is the one that stays: the job Remove copies removes its earlier copies from the chats "
    "you list, right in Telegram. kept keeps them, collapsed, with a link to the copy that stays.",
    True,
)
DECLARES = {
    "copies.sets": dict(
        label="Sets",
        kind="copy_sets",
        help="Each set: a primary chat, whose messages stay, and the chats to clean, whose copies of them go. The "
        "primary is never touched, nor its copies of one another. On the command line, a JSON list with chats by id "
        'or title: [{"name": "posts", "primary": "My channel", "clean": ["saved", "Drafts"]}].',
        applies="now",
        check=lambda db, value: checked_sets(db, value),
        extra=lambda db: chat_choices(db),
    ),
    "copies.text": dict(
        label="The copy's own text",
        kind="choice",
        choices=TEXT,
        help="A copy's own text beside its file: may it differ from the primary's? The source chat may hold raw "
        "thoughts over several messages, the post one text made of them.",
        applies="now",
    ),
    "copies.others": dict(
        label="Suggest other chats",
        kind="bool",
        help="The plan also lists the copies in chats outside the set that Telegram lets you delete (your own "
        "messages): a suggestion only, removed once the chat is added to the set.",
        applies="now",
    ),
    "copies.batch": dict(
        label="Batch",
        kind="int",
        min=1,
        max=100,
        unit="messages",
        help="Copies removed in one request to Telegram.",
        applies="now",
        advanced=True,
    ),
    "copies.pause_seconds": dict(
        label="Pause between batches",
        kind="int",
        min=0,
        max=3600,
        unit="s",
        help="On top of the usual pace and Telegram's flood waits: an account that deletes fast may be flagged.",
        applies="now",
        advanced=True,
    ),
}


def parse_settings(values: dict[str, Any]) -> CopiesSettings:
    d = CopiesSettings()
    sets = []
    for s in values.get("sets") or ():
        try:
            sets.append(CopySet(str(s["name"]), int(s["primary"]), tuple(int(c) for c in s.get("clean") or ())))
        except (KeyError, TypeError, ValueError):
            log.warning("copies: a set left out, not a name, a primary and chats to clean: %r", s)
    text = str(values.get("text", d.text))
    return CopiesSettings(
        sets=tuple(sets),
        text=text if text in TEXT else d.text,
        others=bool(values.get("others", d.others)),
        batch=min(100, max(1, int(values.get("batch", d.batch)))),  # deleteMessages takes at most 100
        pause_seconds=max(0, int(values.get("pause_seconds", d.pause_seconds))),
    )


# ---------------------------------------------------------------- the sets, as typed


def _chat(db: sqlite3.Connection, given: Any) -> int:
    """A chat by its id, its title (any case) or "saved"; ValueError naming what was not found."""
    if isinstance(given, int) and not isinstance(given, bool):
        if db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (given,)).fetchone():
            return given
        raise ValueError(f"no chat {given} in kept")
    text = str(given).strip()
    if text.lstrip("-").isdigit():
        return _chat(db, int(text))
    if text.lower() in ("saved", "saved messages"):
        row = db.execute("SELECT chat_id FROM chats WHERE kind = 'saved'").fetchone()
        if row:
            return row[0]
    found = [c for (c,) in db.execute("SELECT chat_id FROM chats WHERE lower(title) = lower(?)", (text,))]
    if len(found) == 1:
        return found[0]
    raise ValueError(f"{'several chats are' if found else 'no chat is'} called {text!r}: name it by its id")


def checked_sets(db: sqlite3.Connection, value: Any) -> list[dict[str, Any]]:
    """The sets as Settings keeps them (chats by id), from the page or the command line (chats by id or title)."""
    from kept.core.catalog import Invalid

    if not isinstance(value, list):
        raise Invalid('a list of sets: [{"name": ..., "primary": chat, "clean": [chats]}]')
    sets, names = [], set()
    for s in value:
        if not isinstance(s, dict) or not str(s.get("name", "")).strip():
            raise Invalid("each set needs a name")
        name = str(s["name"]).strip()
        if name in names:
            raise Invalid(f"two sets are called {name!r}")
        names.add(name)
        try:
            primary = _chat(db, s.get("primary"))
            clean = list(dict.fromkeys(_chat(db, c) for c in s.get("clean") or ()))
        except ValueError as e:
            raise Invalid(f"{name}: {e}") from None
        if not clean:
            raise Invalid(f"{name}: no chats to clean")
        if primary in clean:
            raise Invalid(f"{name}: the primary chat cannot be one to clean too")
        sets.append({"name": name, "primary": primary, "clean": clean})
    return sets


def chat_choices(db: sqlite3.Connection) -> dict[str, Any]:
    """What the page's editor of the sets picks from: every chat, by title."""
    rows = db.execute("SELECT chat_id, coalesce(title, chat_id) FROM chats ORDER BY kind != 'saved', lower(title)")
    return {"chats": [[chat, str(title)] for chat, title in rows]}


# ---------------------------------------------------------------- the plan (a dry run)


def folder() -> Path:
    return config.crucial_dir() / "copies"  # the plan and the log of removals: what went, and why


def plan_path() -> Path:
    return folder() / "plan.json"


def log_path() -> Path:
    return folder() / "removed.jsonl"


@dataclass
class Copy:
    chat_id: int
    message_id: int
    primary_chat: int  # its copy that stays
    primary_message: int
    set_name: str
    album: int = 0  # removed together with the rest of its album


@dataclass
class Found:
    copies: list[Copy] = field(default_factory=list)  # in the set's chats to clean
    others: list[Copy] = field(default_factory=list)  # in other chats: suggestions only
    held: Counter[int] = field(default_factory=Counter)  # per chat, messages kept back with a part of their album


def incomplete(db: sqlite3.Connection, s: CopySet) -> list[str]:
    """The set's chats not read whole yet, by title: no copy is looked for until each is (the user's rule)."""
    from kept.store import coverage

    titles = _titles(db)
    return [titles.get(c, str(c)) for c in (s.primary, *s.clean) if not coverage.summary(db, c).get("complete")]


def _deleted(db: sqlite3.Connection) -> set[tuple[int, int]]:
    return {
        (c, m)
        for c, m in db.execute(
            "SELECT DISTINCT chat_id, message_id FROM message_events WHERE event IN ('deleted', 'deleted_by_cleanup')"
        )
    }


def find(db: sqlite3.Connection, s: CopySet, rules: CopiesSettings, primaries: set[int] | None = None) -> Found:
    """The set's copies, and the suggestions in other chats (`rules.others`). `primaries`: every set's primary chat,
    none of which is ever cleaned."""
    gone = _deleted(db)
    never = (primaries or set()) | {s.primary}
    kinds = dict(db.execute("SELECT chat_id, kind FROM chats").fetchall())

    # what the primary holds: its files' bytes and its posts (its own, and the originals of its forwards)
    by_sha: dict[str, tuple[int, int]] = {}
    for m, sha, role in db.execute(
        "SELECT message_id, sha256, role FROM message_files WHERE chat_id = ? AND status = 'stored' AND sha256 != '' "
        "ORDER BY message_id",
        (s.primary,),
    ):
        if role.split(".", 1)[0] in OWN and (s.primary, m) not in gone:
            by_sha.setdefault(sha, (s.primary, m))
    by_post: dict[tuple[int, int], tuple[int, int]] = {}
    texts: dict[tuple[int, int], str] = {}
    for m, oc, op, own in db.execute(
        "SELECT message_id, origin_chat, origin_post, own_text FROM message_facts WHERE chat_id = ?", (s.primary,)
    ):
        if (s.primary, m) in gone:
            continue
        by_post.setdefault((s.primary, m), (s.primary, m))
        if oc and op:
            by_post.setdefault((oc, op), (s.primary, m))
        texts[(s.primary, m)] = own or ""

    # each message's own files: all stored and all in the primary
    files: dict[tuple[int, int], list[tuple[int, int] | None]] = {}
    for c, m, sha, role, status in db.execute(
        "SELECT chat_id, message_id, sha256, role, status FROM message_files WHERE chat_id != ?", (s.primary,)
    ):
        if c in never or role.split(".", 1)[0] not in OWN:
            continue
        files.setdefault((c, m), []).append(by_sha.get(sha) if status == "stored" and sha else None)

    facts = {
        (c, m): (album, oc, op, own, out)
        for c, m, album, oc, op, own, out in db.execute(
            "SELECT f.chat_id, f.message_id, f.album, f.origin_chat, f.origin_post, f.own_text, m.is_outgoing "
            "FROM message_facts f JOIN messages m ON m.chat_id = f.chat_id AND m.message_id = f.message_id "
            "WHERE f.chat_id != ?",
            (s.primary,),
        )
        if c not in never
    }
    clean = set(s.clean)
    found = Found()
    albums: dict[tuple[int, int], list[int]] = {}  # (chat, album) -> its messages not deleted
    matched: dict[tuple[int, int], Copy] = {}
    for key, (album, oc, op, own, out) in facts.items():
        if key in gone:
            continue
        chat, message = key
        if album:
            albums.setdefault((chat, album), []).append(message)
        held = files.get(key)
        primary = held[0] if held and all(held) else None
        if held is None:  # no file of its own: a forward of a post the primary holds, or the original of one of its
            primary = (by_post.get((oc, op)) if oc and op else None) or by_post.get(key)
        if primary is None:
            continue
        if oc == s.primary and kinds.get(chat) in GROUPS:
            continue  # the discussion group's own copy of a post, the comments under it
        if chat not in clean and not (rules.others and (out or kinds.get(chat) == "saved")):
            continue
        if rules.text == "same" and (own or "").strip() and (own or "").strip() != texts.get(primary, "").strip():
            continue
        matched[key] = Copy(chat, message, primary[0], primary[1], s.name, album)
    for _key, copy in sorted(matched.items()):
        if copy.album and not all((copy.chat_id, m) in matched for m in albums.get((copy.chat_id, copy.album), [])):
            found.held[copy.chat_id] += 1  # a part of its album stays: so does it (Q313)
            continue
        (found.copies if copy.chat_id in clean else found.others).append(copy)
    return found


def plan(db: sqlite3.Connection, rules: CopiesSettings, names: list[str] | None = None) -> dict[str, Found]:
    """The copies of each set asked for (every set: None), written to plan.json (replacing an older plan). A set with
    a chat not read whole is left out; `incomplete` names those chats."""
    sets = [s for s in rules.sets if names is None or s.name in names]
    primaries = {s.primary for s in rules.sets}
    found = {s.name: find(db, s, rules, primaries) for s in sets if not incomplete(db, s)}
    folder().mkdir(parents=True, exist_ok=True)
    path = plan_path()
    copies = [asdict(c) for f in found.values() for c in f.copies]
    path.with_suffix(".tmp").write_text(
        json.dumps({"made_at": time.strftime("%Y-%m-%d %H:%M:%S"), "sets": list(found), "copies": copies}),
        encoding="utf-8",
    )
    path.with_suffix(".tmp").replace(path)
    return found


def load_plan() -> list[Copy]:
    if not plan_path().exists():
        raise FileNotFoundError("no plan yet: run `kept telegram copies` first (a dry run)")
    return [Copy(**c) for c in json.loads(plan_path().read_text(encoding="utf-8"))["copies"]]


def _titles(db: sqlite3.Connection) -> dict[int, str]:
    return {chat: title or str(chat) for chat, title in db.execute("SELECT chat_id, title FROM chats").fetchall()}


def _address(db: sqlite3.Connection, chat_id: int, message_id: int) -> str:
    """The message's page in kept when it has an item id already (read only: a dry run writes nothing)."""
    from kept.core import settings
    from kept.store import ids

    box = ids.container_of(db, chat_id)
    item = ids.known(db, box, [message_id]).get(message_id) if box is not None else None
    if item is None:
        return ""
    viewer = settings.load().viewer
    return f"http://{viewer.name}:{viewer.port}/message/{item}"


def summary(
    db: sqlite3.Connection, rules: CopiesSettings, found: dict[str, Found], names: list[str] | None
) -> list[str]:
    """The plan in a few lines per set: its copies per chat with a few samples, the album parts kept back, and the
    suggestions in other chats."""
    from kept.core import units

    titles = _titles(db)
    lines: list[str] = []
    if not rules.sets:
        return ["No sets yet: Settings, Copies in Telegram (or `kept settings set copies.sets ...`)."]
    for s in rules.sets:
        if names is not None and s.name not in names:
            continue
        head = f"{s.name}: the primary {titles.get(s.primary, s.primary)}"
        if s.name not in found:
            lines.append(
                f"{head}: not looked at, as not every chat of it is read whole yet in kept: "
                f"{', '.join(incomplete(db, s))}. Sync them whole first."
            )
            continue
        f = found[s.name]
        per_chat = Counter(c.chat_id for c in f.copies)
        lines.append(
            f"{head}: {units.count(len(f.copies), 'copy', 'copies')} to remove in {units.count(len(per_chat), 'chat')}"
        )
        for chat, n in per_chat.most_common():
            lines.append(f"  {units.count(n, 'message'):>14}  {titles.get(chat, chat)}")
            for copy in [c for c in f.copies if c.chat_id == chat][:SAMPLES]:
                here = _address(db, copy.chat_id, copy.message_id) or f"message {copy.message_id}"
                there = _address(db, copy.primary_chat, copy.primary_message) or f"message {copy.primary_message}"
                lines.append(f"      {here}  (its copy: {there})")
        if f.held:
            lines.append(
                "  Kept back, a part of an album whose other parts are not in the primary: "
                + ", ".join(f"{titles.get(c, c)} {n}" for c, n in f.held.most_common())
            )
        if f.others:
            others = Counter(c.chat_id for c in f.others)
            lines.append("  Also in other chats (not touched; add a chat to the set's chats to clean to remove them):")
            lines += [f"  {units.count(n, 'message'):>14}  {titles.get(c, c)}" for c, n in others.most_common()]
    lines.append(f"The plan: {plan_path()}. Nothing was sent to Telegram; `--apply` removes these copies.")
    return lines


# ---------------------------------------------------------------- removing


def removed() -> set[tuple[int, int]]:
    if not log_path().exists():
        return set()
    lines = log_path().read_text(encoding="utf-8").splitlines()
    return {(e["chat_id"], e["message_id"]) for e in (json.loads(line) for line in lines if line.strip())}


def _record(entry: dict[str, Any]) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    with log_path().open("a", encoding="utf-8") as out:  # one line per message, at once: a stop loses none
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _units_of(copies: list[Copy]) -> list[list[Copy]]:
    """The copies as they go: an album's together, the rest one by one, in the plan's order."""
    out: list[list[Copy]] = []
    albums: dict[tuple[int, int], list[Copy]] = {}
    for copy in copies:
        if not copy.album:
            out.append([copy])
            continue
        key = (copy.chat_id, copy.album)
        if key not in albums:
            albums[key] = []
            out.append(albums[key])
        albums[key].append(copy)
    return out


# getMessage answers 404 Not Found for a message that is no longer there (relink.py)
GONE = "deleted in Telegram already"


def _why_not(td: Any, throttle: Any, copy: Copy, checked: dict[tuple[int, int], str]) -> tuple[str, bool]:
    """Why the copy may not go now ("" when it may), and whether Telegram deletes it for everyone."""
    from kept.sources.telegram.tdjson import TdError

    try:
        throttle.request(td, {"@type": "getMessage", "chat_id": copy.chat_id, "message_id": copy.message_id})
        properties = throttle.request(
            td, {"@type": "getMessageProperties", "chat_id": copy.chat_id, "message_id": copy.message_id}
        )
    except TdError as e:
        return (GONE if e.code == 404 else f"Telegram: {e}"), False
    everyone = bool(properties.get("can_be_deleted_for_all_users"))
    if not everyone and not properties.get("can_be_deleted_only_for_self"):
        return "Telegram does not let you delete it", False
    primary = (copy.primary_chat, copy.primary_message)
    if primary not in checked:
        try:
            throttle.request(td, {"@type": "getMessage", "chat_id": primary[0], "message_id": primary[1]})
            checked[primary] = ""
        except TdError as e:
            checked[primary] = "its copy in the primary chat is no longer there" if e.code == 404 else f"Telegram: {e}"
    return checked[primary], everyone


def _gone(db: sqlite3.Connection, copy: Copy) -> None:
    """Deleted in Telegram by someone else already: recorded as such (is:deleted), once."""
    from kept.store import archive, versions

    def record() -> None:
        details = {"noticed_by": "copies: getMessage answered 404 Not Found"}
        versions.record_deletion(db, copy.chat_id, [copy.message_id], details=details)
        db.commit()

    if (copy.chat_id, copy.message_id) not in _deleted(db):
        archive.writing(db, record, "copies: a message deleted in Telegram")


def _removed(db: sqlite3.Connection, copies: list[Copy]) -> None:
    """Removed by kept: the archive's record (the card says where its copy is) and the log's lines."""
    from kept.store import archive, versions

    def record() -> None:
        for c in copies:
            details = {"by": "copies", "set": c.set_name, "copy_in": [c.primary_chat, c.primary_message]}
            versions.record_deletion(db, c.chat_id, [c.message_id], by_cleanup=True, details=details)
        db.commit()

    archive.writing(db, record, "copies: recording removed copies")
    at = time.strftime("%Y-%m-%d %H:%M:%S")
    for c in copies:
        _record({**asdict(c), "at": at})


def apply(
    td: Any,
    db: sqlite3.Connection,
    throttle: Any,
    copies: list[Copy],
    rules: CopiesSettings,
    limit: int | None = None,
    sleep: Any = time.sleep,
) -> Counter[str]:
    """Remove each planned copy not removed yet, as the module's docstring says; returns the counts. `limit`: at most
    that many messages in this run (an album is not split: it may go a little over)."""
    from kept.core.progress import Progress
    from kept.sources.telegram.tdjson import TdError

    done = removed() | _deleted(db)  # removed by an earlier run, or found deleted already: not asked again
    todo = _units_of([c for c in copies if (c.chat_id, c.message_id) not in done])
    if limit is not None:
        kept_units, n = [], 0
        for unit in todo:
            if n >= limit:
                break
            kept_units.append(unit)
            n += len(unit)
        todo = kept_units
    counts: Counter[str] = Counter()
    titles = _titles(db)
    progress = Progress("copies in Telegram", total=sum(len(u) for u in todo), unit="messages", phase="removing")
    checked: dict[tuple[int, int], str] = {}
    batch: list[tuple[Copy, bool]] = []

    def send() -> None:
        for everyone in (True, False):
            part = [c for c, e in batch if e == everyone]
            if not part:
                continue
            chat = part[0].chat_id
            # what goes, written down before it goes (85-BUG-PATTERNS 13); the plan holds each one's copy
            log.info("copies: removing %s:%s (for everyone: %s)", chat, [c.message_id for c in part], everyone)
            try:
                throttle.request(
                    td,
                    {
                        "@type": "deleteMessages",
                        "chat_id": chat,
                        "message_ids": [c.message_id for c in part],
                        "revoke": everyone,
                    },
                )
            except TdError as e:
                log.warning("copies: %s messages of %s not removed: %s", len(part), chat, e)
                print(f"refused by Telegram ({e}): {titles.get(chat, chat)} · {len(part)} messages", flush=True)
                counts["failed"] += len(part)
                progress.update(len(part), failed=len(part))
                continue
            _removed(db, part)
            for c in part:
                print(
                    f"removed: {titles.get(c.chat_id, c.chat_id)} · message {c.message_id} · its copy in "
                    f"{titles.get(c.primary_chat, c.primary_chat)} stays",
                    flush=True,
                )
            counts["removed"] += len(part)
            progress.update(len(part), kept=len(part))
        batch.clear()

    for unit in todo:
        chat = unit[0].chat_id
        if batch and (batch[0][0].chat_id != chat or len(batch) + len(unit) > rules.batch):
            send()
            sleep(rules.pause_seconds)
        verdicts = [(copy, *_why_not(td, throttle, copy, checked)) for copy in unit]
        why = next((w for _, w, _ in verdicts if w), "")
        if why:
            for copy, w, _ in verdicts:
                if w == GONE:
                    _gone(db, copy)
                    counts["deleted"] += 1
                reason = w or f"another part of its album: {why}"
                log.info("copies: %s:%s skipped: %s", copy.chat_id, copy.message_id, reason)
                print(f"skipped ({reason}): {titles.get(chat, chat)} · message {copy.message_id}", flush=True)
            counts["skipped"] += len(unit)
            progress.update(len(unit), skipped=len(unit))
            continue
        batch.extend((copy, everyone) for copy, _, everyone in verdicts)
    if batch:
        send()
    progress.finish()
    return counts
