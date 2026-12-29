"""A Telegram Desktop export into the archive (D233, Q271): the messages the archive lacks, added to their chat as
Telegram messages (their version's source `export`), marked imported (`is:imported`: an event naming the export) and, where the archive's sync
went through their number and did not find them, deleted (`is:deleted`).

- **Never twice:** a message is matched by its number in its chat; one the archive holds (synced, restored, imported
  before) is left as it is. The same export again adds nothing; an interrupted import goes on where it stopped.
- **Each message all or nothing** (a savepoint), a commit every BATCH: a sync writing at the same time waits for one
  batch at most. A failure of the archive itself stops the import; anything else about one message is said and the
  rest goes on.
- The export is read in place (`exports.py`), never changed; its files go into the media store, each content once.
"""

import json
import mimetypes
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core.progress import Progress
from kept.sources.telegram import exports, files, raw_messages
from kept.store import archive, ids, versions

BATCH = 100
SOURCE = "export"  # the source of the versions it adds
SHIFT = 20  # TDLib's message id is the server's number shifted by 20 (the archive's own rows show it, Q271)
KINDS = {  # an export's chat type -> the archive's chat kind, for a chat the archive does not hold yet
    "public_channel": "channel",
    "private_channel": "channel",
    "public_supergroup": "supergroup",
    "private_supergroup": "supergroup",
    "private_group": "group",
    "personal_chat": "private",
    "bot_chat": "private",
    "saved_messages": "saved",
}


class NoChat(Exception):
    """The export's chat cannot be told: the plain reason, naming --chat."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def chat_of(db: sqlite3.Connection, export: exports.Export, chat: int | None = None) -> int:
    """The chat the export's messages go to: `chat` when given, the one a JSON export names, else the archived chat
    with exactly the export's title."""
    if chat is not None:
        return chat
    if export.chat_id is not None:
        return export.chat_id
    named = (
        [r[0] for r in db.execute("SELECT chat_id FROM chats WHERE title = ?", (export.title,))] if export.title else []
    )
    if len(named) == 1:
        return named[0]
    if not named:
        raise NoChat(f"no archived chat is titled {export.title!r}: name it with --chat ID (kept telegram chats)")
    raise NoChat(f"{len(named)} archived chats are titled {export.title!r}: name one with --chat ID")


def held(db: sqlite3.Connection, chat: int) -> set[int]:
    """The numbers of the chat's archived messages."""
    return {r[0] >> SHIFT for r in db.execute("SELECT message_id FROM messages WHERE chat_id = ?", (chat,))}


def covered(db: sqlite3.Connection, chat: int) -> list[tuple[int, int]]:
    """The numbers the archive's syncs went through in the chat, (lowest, highest) per run."""
    return [
        (low >> SHIFT, high >> SHIFT)
        for low, high in db.execute("SELECT low_id, high_id FROM sync_coverage WHERE chat_id = ?", (chat,))
    ]


def _within(number: int, spans: list[tuple[int, int]]) -> bool:
    return any(low <= number <= high for low, high in spans)


def look(db: sqlite3.Connection, export: exports.Export, chat: int | None = None) -> dict[str, Any]:
    """What an import would do, nothing written: the chat, how many of the export's messages the archive holds, how
    many it would add (and of those, how many it would mark deleted), their files."""
    target = chat_of(db, export, chat)
    have, spans = held(db, target), covered(db, target)
    new = [m for m in export.messages if m.id and m.id not in have]
    paths = [f.path for m in new for f in m.files if export.files.has(f.path)]
    title = db.execute("SELECT title FROM chats WHERE chat_id = ?", (target,)).fetchone()
    return {
        "export": export.path.name,
        "format": export.format,
        "made": export.made,
        "chat": target,
        "chat_title": title[0] if title else "",
        "archived": title is not None,
        "messages": len(export.messages),
        "in_archive": sum(1 for m in export.messages if m.id and m.id in have),
        "new": len(new),
        "new_deleted": sum(1 for m in new if _within(m.id, spans)),
        "without_number": sum(1 for m in export.messages if not m.id),
        "files_new": len(paths),
        "bytes_new": sum(export.files.size(p) for p in paths),
    }


# ---------------------------------------------------------------- one message, as TDLib's


def _file(size: int, sha256: str) -> dict[str, Any]:
    return {
        "@type": "file",
        "id": 0,
        "size": size,
        "expected_size": size,
        "remote": {"@type": "remoteFile", "id": "", "unique_id": f"export:{sha256}"},
    }


def _media(f: exports.File, file: dict[str, Any], mime: str, caption: dict[str, Any]) -> dict[str, Any]:
    """The message's content for its file, as TDLib gives it."""
    name = f.name or Path(f.path).name
    if f.kind == "photo":
        size = {"@type": "photoSize", "type": "x", "photo": file, "width": f.width, "height": f.height}
        return {"@type": "messagePhoto", "photo": {"@type": "photo", "sizes": [size]}, "caption": caption}
    if f.kind == "video":
        video = {"@type": "video", "duration": f.duration, "width": f.width, "height": f.height, "file_name": name,
                 "mime_type": mime, "video": file}  # fmt: skip
        return {"@type": "messageVideo", "video": video, "caption": caption}
    if f.kind == "animation":
        animation = {"@type": "animation", "duration": f.duration, "width": f.width, "height": f.height,
                     "file_name": name, "mime_type": mime, "animation": file}  # fmt: skip
        return {"@type": "messageAnimation", "animation": animation, "caption": caption}
    if f.kind == "voice":
        voice = {"@type": "voiceNote", "duration": f.duration, "mime_type": mime, "voice": file}
        return {"@type": "messageVoiceNote", "voice_note": voice, "caption": caption}
    if f.kind == "round":
        note = {"@type": "videoNote", "duration": f.duration, "length": f.width, "video": file}
        return {"@type": "messageVideoNote", "video_note": note}
    if f.kind == "audio":
        audio = {"@type": "audio", "duration": f.duration, "title": name, "file_name": name, "mime_type": mime,
                 "audio": file}  # fmt: skip
        return {"@type": "messageAudio", "audio": audio, "caption": caption}
    if f.kind == "sticker":
        sticker = {"@type": "sticker", "width": f.width, "height": f.height, "sticker": file}
        return {"@type": "messageSticker", "sticker": sticker}
    document = {"@type": "document", "file_name": name, "mime_type": mime, "document": file}
    return {"@type": "messageDocument", "document": document, "caption": caption}


def _sender(m: exports.Message, chat: int, channel: bool) -> dict[str, Any]:
    if channel:
        return {"@type": "messageSenderChat", "chat_id": chat}
    ref = m.sender_ref  # a JSON export's "user123", "channel123"
    if ref.startswith("user") and ref[4:].isdigit():
        return {"@type": "messageSenderUser", "user_id": int(ref[4:])}
    if ref.startswith("channel") and ref[7:].isdigit():
        return {"@type": "messageSenderChat", "chat_id": exports.json_chat_id("public_channel", int(ref[7:]))}
    return {"@type": "messageSenderUser", "user_id": 0}  # an HTML export names people only: the name is in @export


def _origin(m: exports.Message, titles: dict[str, int]) -> dict[str, Any]:
    """Where a forward came from: the chat or person the export names by id, an archived chat of that title, else the
    name alone."""
    ref = m.forward_ref
    if ref.startswith("channel") and ref[7:].isdigit():
        chat = exports.json_chat_id("public_channel", int(ref[7:]))
        return {"@type": "messageOriginChannel", "chat_id": chat, "message_id": 0, "author_signature": ""}
    if ref.startswith("user") and ref[4:].isdigit():
        return {"@type": "messageOriginUser", "sender_user_id": int(ref[4:])}
    if m.forward_name in titles:
        return {"@type": "messageOriginChannel", "chat_id": titles[m.forward_name], "message_id": 0,
                "author_signature": ""}  # fmt: skip
    return {"@type": "messageOriginHiddenUser", "sender_name": m.forward_name}


def message_of(
    m: exports.Message,
    chat: int,
    channel: bool,
    stored: tuple[exports.File, int, str, str] | None,
    titles: dict[str, int],
    export: dict[str, Any],
) -> dict[str, Any]:
    """The export's message as TDLib would have given it, with what the export said kept under `@export`.
    `stored`: its file, stored (the export's file, size, SHA-256, MIME type)."""
    text = {"@type": "formattedText", "text": m.text, "entities": m.entities}
    if stored is not None:
        f, size, sha256, mime = stored
        content = _media(f, _file(size, sha256), mime, text)
    else:
        shown = m.text or (f"({m.note})" if m.note else "")
        content = {"@type": "messageText", "text": {**text, "text": shown}}
    found: dict[str, Any] = {
        "@type": "message",
        "id": m.id << SHIFT,
        "chat_id": chat,
        "sender_id": _sender(m, chat, channel),
        "is_outgoing": False,
        "is_channel_post": channel,
        "date": m.date,
        "edit_date": m.edited,
        "author_signature": "",
        "media_album_id": "0",
        "content": content,
        "@export": {**export, **({"sender": m.sender} if m.sender else {}), **({"note": m.note} if m.note else {})},
    }
    if m.reply_to:
        found["reply_to"] = {"@type": "messageReplyToMessage", "chat_id": chat, "message_id": m.reply_to << SHIFT}
    if m.forward_name or m.forward_ref:
        found["forward_info"] = {"@type": "messageForwardInfo", "origin": _origin(m, titles), "date": m.forward_date}
    return found


# ---------------------------------------------------------------- the import


class Importer:
    def __init__(
        self,
        db: sqlite3.Connection,
        export: exports.Export,
        chat: int,
        say: Callable[[str], None] = print,
        progress: Progress | None = None,
    ) -> None:
        self.db, self.export, self.chat, self.say, self.progress = db, export, chat, say, progress
        self.counts: dict[str, int] = {}
        self.pending = 0
        self.about = {"from": export.path.name, "format": export.format, "made": export.made, "imported": _now()}

    def _count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def _tick(self) -> None:
        self.pending += 1
        if self.progress is not None:
            self.progress.update(1)
        if self.pending >= BATCH:
            self.db.commit()
            self.pending = 0

    def _chat(self) -> bool:
        """The chat, made when the archive does not hold it yet; whether it is a channel (its posts are its own)."""
        row = self.db.execute("SELECT kind FROM chats WHERE chat_id = ?", (self.chat,)).fetchone()
        if row:
            return row[0] == "channel"
        kind = KINDS.get(self.export.kind, "group")
        self.db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', ?, ?)",
            (self.chat, kind, self.export.title or str(self.chat), json.dumps({"@export": self.about}), _now()),
        )
        ids.container(self.db, self.chat)
        return kind == "channel"

    def _store(self, f: exports.File, rules: Any) -> tuple[exports.File, int, str, str]:
        """The export's file into the media store (once per content): from the folder as it is, from a .zip by way of
        a copy in kept's temp folder."""
        from kept.core import config
        from kept.store import media

        mime = f.mime or mimetypes.guess_type(f.path)[0] or ""
        info = self.export.files.infos.get(exports.Files._clean(f.path))
        if isinstance(info, Path):
            stored = media.store(self.db, info, rules, mime=mime)
            return f, stored.size, stored.sha256, mime
        folder = Path(tempfile.mkdtemp(dir=config.temp_dir(), prefix=".export-"))
        try:
            copy = folder / Path(f.path).name
            with self.export.files.open(f.path) as source, open(copy, "wb") as target:
                shutil.copyfileobj(source, target)
            stored = media.store(self.db, copy, rules, mime=mime)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return f, stored.size, stored.sha256, mime

    def _one(self, m: exports.Message, channel: bool, deleted: bool, titles: dict[str, int], rules: Any) -> None:
        present = [f for f in m.files if self.export.files.has(f.path)]
        if len(m.files) > len(present):
            self._count("files the export left out", len(m.files) - len(present))
        stored = self._store(present[0], rules) if present else None
        message = message_of(m, self.chat, channel, stored, titles, self.about)
        now = _now()
        for ref in files.files_of(message):
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, 'stored', ?, ?) "
                "ON CONFLICT (chat_id, message_id, unique_id) DO NOTHING",
                (self.chat, message["id"], ref.unique_id, ref.role, ref.size, ref.mime or (stored and stored[3]) or "",
                 ref.unique_id.removeprefix("export:"), now),
            )  # fmt: skip
            self._count("files stored")
            self._count("bytes stored", ref.size)
        raw_messages.record(self.db, message, SOURCE)
        self.db.execute(  # `is:imported`, and the message's page names the export
            "INSERT INTO message_events (chat_id, message_id, event, at, details) VALUES (?, ?, 'imported', ?, ?)",
            (self.chat, message["id"], now, json.dumps(self.about, ensure_ascii=False)),
        )
        self._count("messages added")
        if deleted:  # the sync went through its number and Telegram did not have it
            versions.record_deletion(
                self.db, self.chat, [message["id"]], details={"found": "only in an export", "export": self.about}
            )
            self._count("marked deleted")

    def _safely(self, m: exports.Message, channel: bool, deleted: bool, titles: dict[str, int], rules: Any) -> None:
        """One message, all or nothing (a savepoint); a failure of the archive itself stops the import, what was
        committed stays, and the same import again goes on from there."""
        if not self.db.in_transaction:
            self.db.execute("BEGIN IMMEDIATE")
        self.db.execute("SAVEPOINT message")
        try:
            self._one(m, channel, deleted, titles, rules)
        except sqlite3.Error:
            self.db.execute("ROLLBACK TO message")
            raise
        except Exception as e:  # a file gone or unreadable meanwhile: said, and the rest goes on
            self.db.execute("ROLLBACK TO message")
            self._count("not imported")
            why = (e.strerror or str(e)) if isinstance(e, OSError) else f"{type(e).__name__}: {e}"
            self.say(f"not imported: message {m.id}: {why}")
        finally:
            self.db.execute("RELEASE message")

    def run(self) -> dict[str, int]:
        """Every message of the export the archive lacks, in batches; the import recorded in `imports` at the end."""
        from kept.core import settings

        rules = settings.load().media
        channel = self._chat()
        self.db.commit()
        have, spans = held(self.db, self.chat), covered(self.db, self.chat)
        titles: dict[str, int] = {}
        for chat, title in self.db.execute("SELECT chat_id, title FROM chats"):
            titles[title] = 0 if title in titles else chat  # a title two chats share names neither
        titles = {t: c for t, c in titles.items() if c}
        for m in self.export.messages:
            if not m.id:
                self._count("without a number (left out)")
            elif m.id in have:
                self._count("already in the archive")
            else:
                self._safely(m, channel, _within(m.id, spans), titles, rules)
                have.add(m.id)
            self._tick()
        if completed := complete(self.db, self.chat):
            self._count("forwards given their original post", completed)
        self.db.execute(
            "INSERT INTO imports (source_no, file, generated_at, imported_at, counts) VALUES (?, ?, ?, ?, ?)",
            (ids.source(self.db), self.export.path.name, self.export.made, _now(),
             json.dumps(self.counts, ensure_ascii=False)),
        )  # fmt: skip
        self.db.commit()
        return self.counts


# ---------------------------------------------------------------- a forward's original post, from its copies


def _own(db: sqlite3.Connection, chat: int, message: int) -> tuple[set[str], str]:
    """A message's stored files (by content) and its own text, to tell which post it is."""
    shas = {r[0] for r in db.execute(
        "SELECT sha256 FROM message_files WHERE chat_id = ? AND message_id = ? AND status = 'stored' AND sha256 != ''",
        (chat, message),
    )}  # fmt: skip
    row = db.execute(
        "SELECT own_text FROM message_facts WHERE chat_id = ? AND message_id = ?", (chat, message)
    ).fetchone()
    return shas, row[0] if row else ""


def complete(db: sqlite3.Connection, chat: int) -> int:
    """The chat's imported forwards from a channel whose export gave no post number (HTML gives the channel's name and
    the original's time): the number taken from the archive, where one post fits, by the same channel and time and
    then the same picture (by content) or text: the channel's own post, or another forward of it (the published copy,
    D233). The version is kept's own reading of the export, so it is completed in place: a new one would read as an
    edit. Returns how many were completed; the caller commits. Run again, it finds nothing left to do."""
    from kept.store import facts

    open_ones = []
    for message_id, version_no, raw in db.execute(
        "SELECT v.message_id, v.version_no, v.raw FROM message_versions v JOIN message_events e ON e.chat_id = v.chat_id "
        "AND e.message_id = v.message_id AND e.event = 'imported' WHERE v.chat_id = ? AND v.source = ?",
        (chat, SOURCE),
    ):
        message = json.loads(raw)
        forward = message.get("forward_info") or {}
        origin = forward.get("origin") or {}
        if origin.get("@type") == "messageOriginChannel" and not origin.get("message_id") and forward.get("date"):
            open_ones.append((message_id, version_no, message))
    if not open_ones:
        return 0
    wanted = {(m["forward_info"]["origin"]["chat_id"], m["forward_info"]["date"]) for _, _, m in open_ones}
    chats = sorted({c for c, _ in wanted})
    forwards: dict[tuple[int, int], list[tuple[int, int]]] = {}  # (channel, time) -> the archived forwards of it
    for i in range(0, len(chats), 400):
        part = chats[i : i + 400]
        for c, m, origin_chat, when in db.execute(
            f"SELECT chat_id, message_id, origin_chat, forward_time FROM message_facts WHERE origin_chat IN "
            f"({','.join('?' * len(part))})",
            part,
        ):
            if (origin_chat, when) in wanted:
                forwards.setdefault((origin_chat, when), []).append((c, m))
    done = 0
    for message_id, version_no, message in open_ones:
        forward = message["forward_info"]
        channel, when = forward["origin"]["chat_id"], forward["date"]
        mine = _own(db, chat, message_id)
        candidates: list[tuple[int, tuple[set[str], str]]] = [  # (the post's number, what the candidate holds)
            (m, _own(db, channel, m))
            for (m,) in db.execute("SELECT message_id FROM messages WHERE chat_id = ? AND date = ?", (channel, when))
        ]  # the channel's own post, archived
        for c, m in forwards.get((channel, when), []):
            if (c, m) == (chat, message_id):
                continue
            row = db.execute("SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (c, m)).fetchone()
            number = (
                ((json.loads(row[0]).get("forward_info") or {}).get("origin") or {}).get("message_id") if row else 0
            )
            if number:
                candidates.append((number, _own(db, c, m)))
        same = {n for n, (shas, text) in candidates if (mine[0] and shas & mine[0]) or (mine[1] and text == mine[1])}
        numbers = same or ({n for n, _ in candidates} if not mine[0] and not mine[1] else set())
        if len(numbers) != 1:
            continue  # none, or several posts of that time (an album) and nothing to tell them apart
        forward["origin"]["message_id"] = numbers.pop()
        db.execute(
            "UPDATE message_versions SET raw = ?, content_hash = ? WHERE chat_id = ? AND message_id = ? AND version_no = ?",
            (json.dumps(message, ensure_ascii=False), raw_messages.content_hash(message), chat, message_id, version_no),
        )
        latest = db.execute(
            "SELECT max(version_no) FROM message_versions WHERE chat_id = ? AND message_id = ?", (chat, message_id)
        ).fetchone()[0]
        if latest == version_no:
            facts.store(db, message, version_no)
        done += 1
    return done


def run(path: Path, chat: int | None = None, say: Callable[[str], None] | None = None) -> dict[str, int]:
    """`kept telegram import EXPORT`: an export into its chat, with a live bar like a sync's."""
    say = say or print
    db = archive.connect()
    db.execute("PRAGMA busy_timeout = 30000")  # a sync may be writing
    try:
        with exports.Export(path) as export:
            target = chat_of(db, export, chat)
            progress = Progress(
                f"Telegram export · {export.path.name}", total=len(export.messages), unit="messages",
                phase="importing an export",
            )  # fmt: skip
            try:
                return Importer(db, export, target, say, progress).run()
            finally:
                progress.finish()
    finally:
        db.close()
