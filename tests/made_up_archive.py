"""A made-up archive shaped like a real one, for the speed tests (D170): about 40,000 messages, the same every time
(seeded). Saved Messages with forwards from 2,500 sources and 400 hashtags, a channel, a group of 30 people and 40
small chats; pictures with their files stored, waiting or failed; links with previews; edits; forwards of the
channel's posts, so the copies have something to find. Every word, name and link is made up (example.com, user ids
1111...). Recorded through the real store (raw_messages.record, as a sync does), so its derived tables are as a sync
leaves them. Made once and kept in the system's temp folder (a folder named by a key of this file and the schema): a
later run copies it (seconds instead of a minute)."""

import hashlib
import random
import shutil
import sqlite3
import tempfile
from pathlib import Path

SAVED, CHANNEL, GROUP = -1001111000001, -1001111000002, -1001111000003
SMALL = [-1001111100000 - n for n in range(40)]
SIZES = {SAVED: 20000, CHANNEL: 10000, GROUP: 5000, **{chat: 100 for chat in SMALL}}
NOW = 1767225600  # 2026-01-01
WORDS = ["video", "dog", "cat", "news", "photo", "river", "train", "garden", "music", "recipe", "bridge", "winter"]


def _text(rng: random.Random) -> str:
    return " ".join(
        rng.choice(WORDS) if rng.random() > 0.08 else f"#tag{rng.randrange(400)}" for _ in range(rng.randrange(3, 30))
    )


def _formatted(text: str) -> dict:
    return {"@type": "formattedText", "text": text, "entities": []}


def _content(rng: random.Random, n: int) -> dict:
    kind = rng.random()
    text = _text(rng)
    if kind < 0.35:  # a picture
        size = {
            "@type": "photoSize",
            "type": "y",
            "width": 1280,
            "height": 960,
            "photo": {
                "@type": "file",
                "id": n,
                "size": 200000 + n,
                "expected_size": 200000 + n,
                "remote": {"@type": "remoteFile", "id": f"remote{n}", "unique_id": f"unique{n}"},
                "local": {"@type": "localFile", "path": ""},
            },
        }
        return {"@type": "messagePhoto", "photo": {"@type": "photo", "sizes": [size]}, "caption": _formatted(text)}
    if kind < 0.45:  # a link with its preview
        url = f"https://example.com/page/{n}"
        return {
            "@type": "messageText",
            "text": _formatted(f"{text} {url}"),
            "link_preview": {
                "@type": "linkPreview",
                "url": url,
                "display_url": url,
                "site_name": "Example",
                "title": f"Page {n}",
                "description": _formatted(text),
            },
        }
    return {"@type": "messageText", "text": _formatted(text)}


def _messages():
    """Every message, in the order a sync would meet them: (message, its status for a picture's file)."""
    rng = random.Random(20261220)
    channel_posts: list[dict] = []
    n = 0
    for chat, count in SIZES.items():
        for i in range(count):
            n += 1
            date = NOW - (count - i) * 600
            message = {
                "@type": "message",
                "id": (i + 1) << 20,
                "chat_id": chat,
                "date": date,
                "edit_date": 0,
                "is_outgoing": chat == SAVED,
                "content": _content(rng, n),
                "sender_id": {"@type": "messageSenderUser", "user_id": 1111 + rng.randrange(30)},
            }
            if chat == CHANNEL:
                channel_posts.append(message)
            if chat == SAVED and rng.random() < 0.6:  # forwarded from many sources, at their own times (D165)
                if channel_posts and rng.random() < 0.15:  # the channel's post again: a copy
                    post = rng.choice(channel_posts)
                    message["content"] = post["content"]
                    origin = {
                        "@type": "messageOriginChannel",
                        "chat_id": CHANNEL,
                        "message_id": post["id"],
                        "author_signature": "",
                    }
                    message["forward_info"] = {"@type": "messageForwardInfo", "date": post["date"], "origin": origin}
                else:
                    origin = {
                        "@type": "messageOriginChannel",
                        "chat_id": -1002000000000 - rng.randrange(2500),
                        "message_id": n,
                        "author_signature": "",
                    }
                    message["forward_info"] = {
                        "@type": "messageForwardInfo",
                        "date": date - rng.randrange(0, 86400 * 30),
                        "origin": origin,
                    }
            status = "stored" if rng.random() < 0.9 else rng.choice(["pending", "failed"])
            yield message, status
            if rng.random() < 0.05:  # edited later: a second version
                edited = {
                    **message,
                    "edit_date": date + 300,
                    "content": {**message["content"], "@type": message["content"]["@type"]},
                }
                if edited["content"]["@type"] == "messageText":
                    edited["content"] = {**edited["content"], "text": _formatted(_text(rng))}
                yield edited, None


def _key() -> str:
    from kept.store import archive

    digest = hashlib.sha256(Path(__file__).read_bytes() + str(archive.SCHEMA_VERSION).encode()).hexdigest()
    return digest[:16]


def _make(target: Path) -> None:
    """The archive made from scratch at `target` (the data folder config points at)."""
    from kept.core import config
    from kept.sources.telegram import raw_messages, sync
    from kept.store import archive

    saved = config.OUTPUT_DIR, config.DATA_DIR
    config.OUTPUT_DIR = config.DATA_DIR = target
    try:
        db = archive.connect()
        kinds = {SAVED: "saved", CHANNEL: "channel", GROUP: "group"}
        for chat in SIZES:
            db.execute(
                "INSERT INTO chats VALUES (?, ?, ?, '[\"main\"]', '{}', 'now')",
                (chat, kinds.get(chat, "private"), f"Made-up chat {chat % 1000}"),
            )
        for message, status in _messages():
            raw_messages.record(db, message, "history")
            if status is not None and sync._register_files(db, message):
                db.execute(
                    "UPDATE message_files SET status = ?, sha256 = CASE WHEN ? = 'stored' THEN "
                    "printf('%064x', message_id) END, error = CASE WHEN ? = 'failed' THEN 'made-up error' "
                    "END WHERE chat_id = ? AND message_id = ?",
                    (status, status, status, message["chat_id"], message["id"]),
                )
        db.commit()
        db.close()
    finally:
        config.OUTPUT_DIR, config.DATA_DIR = saved


def build(folder: Path) -> None:
    """The made-up data in data folder `folder` (backup/ and rebuildable/: the archive, its media database, the search
    index): copied from the cache, made first when the cache has none for this generator and schema."""
    cache = Path(tempfile.gettempdir()) / f"kept-made-up-{_key()}"
    if not cache.exists():
        work = Path(tempfile.mkdtemp(prefix="kept-made-up-"))
        try:
            _make(work)
            for made in work.rglob("*.sqlite"):
                db = sqlite3.connect(made)
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.close()
            partial = cache.with_name(cache.name + ".partial")
            shutil.rmtree(partial, ignore_errors=True)
            shutil.copytree(work, partial, ignore=shutil.ignore_patterns("*-wal", "*-shm", "logs", "run"))
            partial.rename(cache)  # whole or not there: a run stopped half way leaves no half archive
        finally:
            shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(cache, folder, dirs_exist_ok=True)
