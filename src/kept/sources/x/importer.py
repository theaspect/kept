"""Importing an X data export into the archive (D115): the account's posts, replies and reposts in one chat, its
likes in another, each conversation in its own; their pictures and videos into the media store.

Several exports merge, whatever the order they come in, losing nothing (the user: "merge it gracefully, to preserve
as much information as possible"):
- an item is one message by its id: a later export of it adds a version only when its content differs;
- an older export's different content, met after a newer one's, stays as an event (`x_earlier_content`, with the
  whole record), never replacing the newer text;
- its numbers (likes, reposts) are kept only when newer than those kept;
- nothing an export lacks is removed: `import_items` keeps the first and last export that held each item, so what a
  newer export dropped (deleted, unliked) shows, with the date of the last export that still had it;
- each export is recorded in `imports` with its own date and what it held.
"""

import hashlib
import json
import sqlite3
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core.progress import Progress
from kept.sources.x import posts
from kept.sources.x.export import Export, _x_time
from kept.store import archive, facts, ids, versions

BATCH = 300  # items per commit: a sync writing at the same time waits for one batch at most
SOURCE = "x export"


def _digest(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Importer:
    def __init__(
        self,
        db: sqlite3.Connection,
        export: Export,
        with_media: bool = True,
        say: Callable[[str], None] = print,
        progress: Progress | None = None,
    ) -> None:
        self.db, self.export, self.with_media, self.say, self.progress = db, export, with_media, say, progress
        self.at = export.generated_iso  # every version, state and sighting is dated by the export itself
        self.counts: dict[str, int] = {}
        self.names: dict[str, str] = {}  # X user id -> @name, from the posts' mentions and replies
        self.pending = 0
        self.temp = Path(tempfile.mkdtemp(prefix="x-import-", dir=self._temp_root()))

    @staticmethod
    def _temp_root() -> Path:
        from kept.core import config

        folder = config.rebuild_dir() / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    # ---- chats

    def _chat(self, chat_id: int, kind: str, title: str, raw: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', ?, ?) "
            "ON CONFLICT (chat_id) DO UPDATE SET title = excluded.title, raw = excluded.raw",
            (chat_id, kind, title, json.dumps(raw, ensure_ascii=False), _now()),
        )
        ids.container(self.db, chat_id, self.source_no)

    def _conversation_chat(self, conversation: str, title: str) -> int:
        row = self.db.execute(
            "SELECT chat_id FROM chats WHERE kind = 'x-dm' AND json_extract(raw, '$.account') = ? "
            "AND json_extract(raw, '$.conversation') = ?",
            (self.export.account_id, conversation),
        ).fetchone()
        if row:
            chat_id = row[0]
        else:
            low = self.db.execute(
                "SELECT min(chat_id) FROM chats WHERE kind = 'x-dm' AND json_extract(raw, '$.account') = ?",
                (self.export.account_id,),
            ).fetchone()[0]
            chat_id = posts.conversation_chat(self.source_no, 0) if low is None else low - 1
        self._chat(
            chat_id, "x-dm", title, {"@source": "x", "account": self.export.account_id, "conversation": conversation}
        )
        return chat_id

    # ---- the raw store

    def record(self, raw: dict[str, Any], sender: str = "", outgoing: bool = False) -> str:
        """Keep one item; 'new', 'changed', 'same' or 'earlier' (an older export's different content, kept as an
        event). The caller commits."""
        chat, mid = raw["chat_id"], raw["id"]
        db = self.db
        if db.execute(
            "INSERT OR IGNORE INTO messages (chat_id, message_id, date, sender_id, is_outgoing, "
            "first_seen_at) VALUES (?, ?, ?, ?, ?, ?)",  # never an album: a post holds its pictures
            (chat, mid, raw.get("date") or 0, sender, int(outgoing), self.at),
        ).rowcount:
            ids.item(db, chat, mid)
        db.execute(
            "INSERT INTO import_items (chat_id, message_id, first_seen, last_seen) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (chat_id, message_id) DO UPDATE SET first_seen = min(first_seen, excluded.first_seen), "
            "last_seen = max(last_seen, excluded.last_seen)",
            (chat, mid, self.at, self.at),
        )
        self._state(raw)
        digest = _digest(posts.content_of(raw))
        latest = db.execute(
            "SELECT version_no, content_hash, captured_at FROM message_versions WHERE chat_id = ? AND "
            "message_id = ? ORDER BY version_no DESC LIMIT 1",
            (chat, mid),
        ).fetchone()
        if latest and latest[1] == digest:
            return "same"
        if latest and self.at < latest[2]:  # an older export, met after a newer one: kept beside, not over it
            if not db.execute(
                "SELECT 1 FROM message_events WHERE chat_id = ? AND message_id = ? AND event = "
                "'x_earlier_content' AND json_extract(details, '$.content_hash') = ?",
                (chat, mid, digest),
            ).fetchone():
                db.execute(
                    "INSERT INTO message_events (chat_id, message_id, event, at, details) VALUES (?, ?, "
                    "'x_earlier_content', ?, ?)",
                    (chat, mid, self.at, json.dumps({"content_hash": digest, "raw": raw}, ensure_ascii=False)),
                )
            return "earlier"
        version_no = latest[0] + 1 if latest else 1
        db.execute(
            "INSERT INTO message_versions (chat_id, message_id, version_no, captured_at, edit_date, "
            "content_type, content_hash, text, source, raw) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
            (
                chat,
                mid,
                version_no,
                self.at,
                f"x{raw.get('kind', '')}",
                digest,
                posts.index_text(raw)[0],
                SOURCE,
                json.dumps(raw, ensure_ascii=False),
            ),
        )
        versions.index(db, chat, mid, raw)
        facts.store(db, raw, version_no)
        return "changed" if latest else "new"

    def _state(self, raw: dict[str, Any]) -> None:
        state = posts.state_of(raw)
        if len(state) <= 1:
            return
        digest = _digest(state)
        latest = self.db.execute(
            "SELECT state_hash, captured_at FROM message_states WHERE chat_id = ? AND "
            "message_id = ? ORDER BY id DESC LIMIT 1",
            (raw["chat_id"], raw["id"]),
        ).fetchone()
        if latest and (latest[0] == digest or self.at < latest[1]):  # the same, or older than what is kept
            return
        self.db.execute(
            "INSERT INTO message_states (chat_id, message_id, captured_at, state_hash, state) VALUES (?, ?, ?, ?, ?)",
            (raw["chat_id"], raw["id"], self.at, digest, json.dumps(state, ensure_ascii=False)),
        )

    # ---- files

    def _files(self, chat: int, mid: int, members: list, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The item's files: each stored once (content-addressed), named by the export's file."""
        from kept.core import settings
        from kept.store import media

        typed = [
            {"photo": "photo", "video": "video", "animated_gif": "animation"}.get(e.get("type"), "photo")
            for e in entities
        ]
        sizes = [((e.get("sizes") or {}).get("large") or {}) for e in entities]
        rules = settings.load().media
        found = []
        for i, info in enumerate(members):
            name = info.filename.rsplit("/", 1)[-1]
            kind = typed[i] if i < len(typed) else ("video" if name.lower().endswith(".mp4") else "photo")
            if name.lower().endswith(".mp4") and kind == "photo":
                kind = "video"
            key = f"x:{name}"
            entry = {"key": key, "type": kind}
            size = sizes[i] if i < len(sizes) else {}
            if size.get("w") and size.get("h"):
                entry.update(width=int(size["w"]), height=int(size["h"]))
            found.append(entry)
            if not self.with_media:
                continue
            row = self.db.execute(
                "SELECT status FROM message_files WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (chat, mid, key),
            ).fetchone()
            if row and row[0] == "stored":
                continue
            target = self.temp / name
            with self.export.open_member(info) as source, open(target, "wb") as out:
                while chunk := source.read(1 << 20):
                    out.write(chunk)
            try:
                stored = media.store(self.db, target, rules)
            finally:
                target.unlink(missing_ok=True)
            mime = "video/mp4" if name.lower().endswith(".mp4") else f"image/{name.rsplit('.', 1)[-1].lower()}"
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, "
                "tdlib_file_id, status, sha256, error, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, "
                "'stored', ?, NULL, ?) ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET "
                "status = 'stored', sha256 = excluded.sha256, updated_at = excluded.updated_at",
                (chat, mid, key, f"x.{kind}", info.file_size, mime, stored.sha256, _now()),
            )
            self._count("files stored")
            self._count("bytes stored", info.file_size)
        return found

    # ---- the kinds

    def _tick(self, outcome: str, what: str) -> None:
        self._count(f"{what} {outcome}")
        self.pending += 1
        if self.progress is not None:
            self.progress.update(1)
        if self.pending >= BATCH:
            self.db.commit()
            self.pending = 0

    def _learn_names(self) -> None:
        for record in self.export.records("tweets"):
            tweet = record.get("tweet") or {}
            for m in (tweet.get("entities") or {}).get("user_mentions") or []:
                if m.get("id_str") and m.get("screen_name"):
                    self.names[m["id_str"]] = "@" + m["screen_name"]
            if tweet.get("in_reply_to_user_id_str") and tweet.get("in_reply_to_screen_name"):
                self.names[tweet["in_reply_to_user_id_str"]] = "@" + tweet["in_reply_to_screen_name"]
        self.names[self.export.account_id] = "@" + self.export.username

    def _posts(self, posts_chat: int) -> None:
        for kind in ("tweets", "deletedTweets", "communityTweet"):
            media = self.export.media(kind)
            for record in self.export.records(kind):
                tweet = record.get("tweet") or {}
                x_id = str(tweet.get("id_str") or tweet.get("id") or "")
                if not x_id:
                    continue
                mid = posts.message_id_of(x_id)
                raw: dict[str, Any] = {
                    "@source": "x",
                    "kind": "post",
                    "chat_id": posts_chat,
                    "id": mid,
                    "date": _x_time(tweet.get("created_at") or "") or posts.time_of(x_id),
                    "x_id": x_id,
                    "account": self.export.account_id,
                    "record": tweet,
                }
                if kind == "deletedTweets":
                    raw["deleted_at"] = _x_time(tweet.get("deleted_at") or "")
                if kind == "communityTweet":
                    raw["community"] = str(tweet.get("community_id_str") or "")
                entities = (tweet.get("extended_entities") or {}).get("media") or []
                if media.get(x_id) or entities:
                    raw["files"] = self._files(posts_chat, mid, media.get(x_id, []), entities)
                self._tick(self.record(raw, sender=f"user:{self.export.account_id}", outgoing=True), "posts")
                if (
                    kind == "deletedTweets"
                    and not self.db.execute(
                        "SELECT 1 FROM message_events WHERE chat_id = ? AND message_id = ? AND event = 'deleted'",
                        (posts_chat, mid),
                    ).fetchone()
                ):
                    when = raw.get("deleted_at") or 0
                    self.db.execute(
                        "INSERT INTO message_events (chat_id, message_id, event, at, details) VALUES "
                        "(?, ?, 'deleted', ?, ?)",
                        (
                            posts_chat,
                            mid,
                            datetime.fromtimestamp(when, UTC).isoformat(timespec="seconds") if when else self.at,
                            json.dumps({"by": "the X export: deleted on X"}),
                        ),
                    )

    def _likes(self, likes_chat: int) -> None:
        for record in self.export.records("like"):
            like = record.get("like") or {}
            x_id = str(like.get("tweetId") or "")
            if not x_id:
                continue
            raw = {
                "@source": "x",
                "kind": "like",
                "chat_id": likes_chat,
                "id": posts.message_id_of(x_id),
                "date": posts.time_of(x_id),
                "x_id": x_id,
                "account": self.export.account_id,
                "record": like,
            }
            self._tick(self.record(raw), "likes")

    def _conversations(self) -> None:
        for kind in ("directMessages", "directMessagesGroup"):
            media = self.export.media(kind)
            for record in self.export.records(kind):
                conversation = record.get("dmConversation") or {}
                cid = str(conversation.get("conversationId") or "")
                messages = [m["messageCreate"] for m in conversation.get("messages") or [] if "messageCreate" in m]
                if not cid or not messages:
                    continue
                others = sorted(
                    {
                        p
                        for m in messages
                        for p in (m.get("senderId"), m.get("recipientId"))
                        if p and p != self.export.account_id
                    }
                )
                who = ", ".join(self.names.get(p, f"user {p}") for p in others) or "yourself"
                chat = self._conversation_chat(cid, f"X · {self.names[self.export.account_id]} ↔ {who}")
                for message in messages:
                    x_id = str(message.get("id") or "")
                    if not x_id:
                        continue
                    mid = posts.message_id_of(x_id)
                    sender = str(message.get("senderId") or "")
                    raw = {
                        "@source": "x",
                        "kind": "dm",
                        "chat_id": chat,
                        "id": mid,
                        "date": _x_time(message.get("createdAt") or "") or posts.time_of(x_id),
                        "x_id": x_id,
                        "account": self.export.account_id,
                        "conversation": cid,
                        "record": message,
                        "sender": self.names.get(sender, f"user {sender}"),
                    }
                    if media.get(x_id):
                        raw["files"] = self._files(chat, mid, media[x_id], [])
                    self._tick(
                        self.record(raw, sender=f"user:{sender}", outgoing=sender == self.export.account_id), "messages"
                    )

    def run(self) -> dict[str, int]:
        """The whole export, in batches; recorded in `imports` at the end. Returns what it did, by kind."""
        try:
            self.source_no = ids.account_source(self.db, "x", self.export.account_id)
            posts_chat, likes_chat = posts.chat_ids(self.source_no)
            me = "@" + self.export.username
            account = {
                "@source": "x",
                "account": self.export.account_id,
                "username": self.export.username,
                "name": self.export.display_name,
            }
            self._chat(posts_chat, "x-posts", f"X · {me}", account)
            self._chat(likes_chat, "x-likes", f"X · {me}'s likes", account)
            self.db.commit()
            self._learn_names()
            self._posts(posts_chat)
            self._likes(likes_chat)
            self._conversations()
            self.db.execute(
                "INSERT INTO imports (source_no, file, generated_at, imported_at, counts) VALUES (?, ?, ?, ?, ?)",
                (self.source_no, self.export.path.name, self.at, _now(), json.dumps(self.counts, ensure_ascii=False)),
            )
            self.db.commit()
            return self.counts
        finally:
            import shutil

            shutil.rmtree(self.temp, ignore_errors=True)


def run(path: Path, with_media: bool = True, say: Callable[[str], None] = print) -> dict[str, int]:
    """`kept x import PATH`: one export into the archive, with a live bar like a sync's."""
    from kept.core.progress import Progress

    with Export(path) as export:
        total = sum(export.declared(k) for k in ("tweets", "deletedTweets", "communityTweet", "like"))
        say(f"{export.path.name}: @{export.username}'s export of {export.generated_iso[:10]}")
        progress = Progress(f"X · @{export.username}", total=total, unit="items", phase="importing from X")
        db = archive.connect()
        db.execute("PRAGMA busy_timeout = 30000")  # a sync may be writing
        try:
            counts = Importer(db, export, with_media, say, progress).run()
        finally:
            progress.finish()
            db.close()
    return counts
