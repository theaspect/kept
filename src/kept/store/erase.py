"""A removed chat's data deleted from kept (Q319, D266): a step of its own after Remove from kept, which only hides.

Only a chat removed from kept (Q217): its messages, their versions, states and events, link captures, files' records,
sync coverage, import records, tags, blocks and views, search entries, facts and fingerprints, the search's vectors;
and the files no other chat holds (nor a chat's or a person's picture, nor another picture's original), with what
was worked out from them (text read, speech, faces, their vectors). The archive is copied first (as before an
upgrade, scratch/before-upgrade); each file goes to the Recycle Bin, a small one kept inside media.sqlite written out
to it first; a file on the other disk is deleted there (a share has no Recycle Bin of Windows': the NAS's own keeps
it when set up so, D257). Kept as they were: the chat's row in the chat list, its picture, its settings (so it stays
removed), the pages its links led to (shared with every other message linking them), the item ids (never reused).
"""

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from kept.core import config, units

log = logging.getLogger("kept.erase")

# the chat list's own facts and the chat's settings: kept, so it stays known, and removed
KEEP = {"chats", "chat_photos", "chat_changes", "chat_usernames", "place_rules", "registry_items",
        "registry_containers", "overlay_chat_settings"}  # fmt: skip
LAST = "messages"  # the others refer to it (foreign keys)


def _tables(db: sqlite3.Connection, column: str) -> list[tuple[str, str]]:
    """(schema, table) of every table of every attached database with this column, but KEEP's; the messages last."""
    found = []
    for schema in [r[1] for r in db.execute("PRAGMA database_list")]:
        names = [r[0] for r in db.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table'")]
        for name in names:
            if name in KEEP or name.startswith("sqlite_"):
                continue
            try:
                columns = {r[1] for r in db.execute(f'PRAGMA {schema}.table_info("{name}")')}
            except sqlite3.DatabaseError:  # a virtual table whose module this connection lacks
                continue
            if column in columns:
                found.append((schema, name))
    return sorted(found, key=lambda t: t[1] == LAST)


def _alone(db: sqlite3.Connection, chat: int) -> list[sqlite3.Row]:
    """The stored files of this chat that no other chat holds, nor a chat's or a person's picture, nor a picture
    staying as its original; with the originals of its pictures that no picture staying has."""
    candidates = {
        sha
        for (sha,) in db.execute(
            "SELECT DISTINCT f.sha256 FROM message_files f WHERE f.chat_id = ? AND f.sha256 IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM message_files o WHERE o.sha256 = f.sha256 AND o.chat_id != ?) "
            "AND NOT EXISTS (SELECT 1 FROM chat_photos p WHERE p.sha256 = f.sha256) "
            "AND NOT EXISTS (SELECT 1 FROM user_photos p WHERE p.sha256 = f.sha256)",
            (chat, chat),
        )
    }

    def kept_by_another(sha: str, going: set[str]) -> bool:  # the original of a picture that stays
        return bool(db.execute(
            "SELECT 1 FROM picture_originals WHERE original = ? AND sha256 NOT IN (SELECT value FROM json_each(?))",
            (sha, _json(going)),
        ).fetchone())  # fmt: skip

    alone = {s for s in candidates if not kept_by_another(s, candidates)}
    originals = {
        o for (o,) in db.execute(
            "SELECT original FROM picture_originals WHERE sha256 IN (SELECT value FROM json_each(?))", (_json(alone),)
        )
    }  # fmt: skip
    alone |= {o for o in originals if not kept_by_another(o, alone)}
    return db.execute(
        "SELECT sha256, extension, storage, place, size FROM media WHERE sha256 IN (SELECT value FROM json_each(?))",
        (_json(alone),),
    ).fetchall()


def _json(values: Any) -> str:
    import json

    return json.dumps(sorted(values))


def plan(db: sqlite3.Connection, chat: int) -> dict[str, Any]:
    """What deleting the chat's data would delete: its messages, its files alone (count and bytes), and its files
    kept because another chat (or a picture) holds them too."""
    messages = db.execute("SELECT count(*) FROM messages WHERE chat_id = ?", (chat,)).fetchone()[0]
    alone = _alone(db, chat)
    stored = db.execute(
        "SELECT count(DISTINCT sha256) FROM message_files WHERE chat_id = ? AND sha256 IS NOT NULL", (chat,)
    ).fetchone()[0]
    return {
        "chat": chat,
        "messages": messages,
        "files": len(alone),
        "bytes": sum(r["size"] or 0 for r in alone),
        "shared": max(0, stored - len({r["sha256"] for r in alone})),
        "removed": _is_removed(db, chat),
    }


def _is_removed(db: sqlite3.Connection, chat: int) -> bool:
    from kept.store import chat_settings

    return chat in chat_settings.removed(db)


def said(found: dict[str, Any]) -> str:
    """A plan or an outcome in words: 489 messages, 270 files (525 MB), 12 files other chats hold stay."""
    text = f"{units.count(found['messages'], 'message')}, {units.count(found['files'], 'file')} ({units.size(found['bytes'])})"
    if found.get("shared"):
        text += f"; {units.count(found['shared'], 'file')} other chats hold too stay"
    return text


def erase(db: sqlite3.Connection, chat: int, recycle: Callable[[Any], bool] | None = None) -> dict[str, Any]:
    """Delete a removed chat's data (this module's description). Refused for a chat still in kept. What was deleted,
    and the files that could not go to the Recycle Bin (left on disk, named in the log)."""
    from kept.store import archive, media, otherdisk

    if not _is_removed(db, chat):
        raise ValueError("the chat is still in kept: remove it from kept first (Chat settings, Remove from kept)")
    before = plan(db, chat)
    alone = _alone(db, chat)
    shas = _json({r["sha256"] for r in alone})
    archive.backup(db, f"deleting the data of chat {chat}")
    container = db.execute("SELECT container_id FROM container_keys WHERE chat_id = ?", (chat,)).fetchone()
    items = _json([r[0] for r in db.execute("SELECT item_id FROM item_keys WHERE chat_id = ?", (chat,))])
    inline = {r["sha256"]: media.bytes_of(db, r["sha256"]) for r in alone if r["storage"] == "inline"}
    rows = 0
    db.execute("BEGIN IMMEDIATE")
    try:
        for schema, table in _tables(db, "item_id"):
            rows += db.execute(
                f'DELETE FROM {schema}."{table}" WHERE item_id IN (SELECT value FROM json_each(?))', (items,)
            ).rowcount
        if container:
            for schema, table in _tables(db, "container_id"):
                rows += db.execute(f'DELETE FROM {schema}."{table}" WHERE container_id = ?', (container[0],)).rowcount
        rows += _vectors(db, chat, shas)
        for schema, table in _tables(db, "sha256"):
            if table in ("message_files", "media"):  # by chat below; media once nothing refers to it
                continue
            rows += db.execute(
                f'DELETE FROM {schema}."{table}" WHERE sha256 IN (SELECT value FROM json_each(?))', (shas,)
            ).rowcount
        for schema, table in _tables(db, "resource_key"):  # what was worked out from a file: keyed by its hash
            rows += db.execute(
                f'DELETE FROM {schema}."{table}" WHERE resource_key IN (SELECT value FROM json_each(?))', (shas,)
            ).rowcount
        for schema, table in _tables(db, "chat_id"):
            rows += db.execute(f'DELETE FROM {schema}."{table}" WHERE chat_id = ?', (chat,)).rowcount
        rows += db.execute("DELETE FROM media WHERE sha256 IN (SELECT value FROM json_each(?))", (shas,)).rowcount
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    left = _files_away(alone, inline, recycle, otherdisk, media)
    log.info("chat %s: its data deleted (%s; %d rows), %d files left on disk", chat, said(before), rows, len(left))
    return {**before, "rows": rows, "left": left}


def _vectors(db: sqlite3.Connection, chat: int, shas: str) -> int:
    """The search's vectors of the chat's messages and of its files alone (their passages' rows and the index's)."""
    if not db.execute("SELECT 1 FROM pragma_database_list WHERE name = 'vectors'").fetchone():
        return 0
    ids = [
        r[0]
        for r in db.execute(
            "SELECT id FROM vectors.vector_docs WHERE (kind = 'message' AND ref LIKE ?) "
            "OR ref IN (SELECT value FROM json_each(?))",
            (f"{chat}:%", shas),
        )
    ]
    for one in ids:
        try:
            db.execute("DELETE FROM vectors.vector_index WHERE rowid = ?", (one,))
        except sqlite3.OperationalError:  # the index's module not loaded here: rebuilt from vector_docs later
            break
    db.executemany("DELETE FROM vectors.vector_docs WHERE id = ?", [(i,) for i in ids])
    return len(ids)


def _files_away(alone: list, inline: dict, recycle: Callable[[Any], bool] | None, otherdisk: Any, media: Any) -> list:
    """Each file alone to the Recycle Bin (one inside media.sqlite written out first); one on the other disk deleted
    there. The paths that did not go."""
    from kept.core import recycle as bin_

    to_bin = recycle or bin_.to_recycle_bin
    out = config.scratch_dir() / "deleted"
    left = []
    for r in alone:
        if r["storage"] == "inline":
            data = inline.get(r["sha256"])
            if data is None:
                continue
            out.mkdir(parents=True, exist_ok=True)
            path = out / f"{r['sha256']}{r['extension']}"
            path.write_bytes(data)
        else:
            path = media.file_path(r["sha256"], r["extension"], r["place"])
        try:
            if r["place"] and r["storage"] != "inline":
                if otherdisk.reachable(r["place"]):
                    path.unlink(missing_ok=True)
                else:
                    left.append(str(path))
                continue
            if path.exists() and not to_bin(path):
                left.append(str(path))
        except OSError as e:
            log.warning("chat data: %s not deleted: %s", path, e)
            left.append(str(path))
    return left
