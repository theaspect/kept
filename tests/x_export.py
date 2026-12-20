"""A made-up X data export, shaped like a real one (data/manifest.js, data/*.js as `window.YTD… = [ … ]`, media
named `<id>-<name>`), for the import's tests. Every name, text and id is invented."""

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ACCOUNT = "1111"
EPOCH_MS = 1288834974657


def snowflake(unix: int, seq: int = 1) -> str:
    """An X id made at `unix` (ids since late 2010 carry their time)."""
    return str(((unix * 1000 - EPOCH_MS) << 22) | seq)


def x_date(unix: int) -> str:
    return datetime.fromtimestamp(unix, UTC).strftime("%a %b %d %H:%M:%S +0000 %Y")


def tweet(
    x_id: str,
    unix: int,
    text: str,
    *,
    urls=(),
    hashtags=(),
    media=(),
    reply_to: str = "",
    reply_user: str = "",
    likes: int = 0,
    reposts: int = 0,
) -> dict:
    entities = {
        "hashtags": [{"text": h, "indices": list(text_span(text, "#" + h))} for h in hashtags],
        "urls": [
            {"url": short, "expanded_url": full, "display_url": shown, "indices": list(text_span(text, short))}
            for short, full, shown in urls
        ],
        "user_mentions": [],
        "symbols": [],
    }
    found = {
        "id_str": x_id,
        "id": x_id,
        "created_at": x_date(unix),
        "full_text": text,
        "display_text_range": ["0", str(len(text))],
        "entities": entities,
        "favorite_count": str(likes),
        "retweet_count": str(reposts),
        "lang": "en",
    }
    if media:
        found["extended_entities"] = {
            "media": [
                {
                    "type": kind,
                    "media_url": f"http://pbs.twimg.com/media/{name}",
                    "url": "https://t.co/media",
                    "indices": list(text_span(text, "https://t.co/media"))
                    if "https://t.co/media" in text
                    else [len(text), len(text)],
                    "sizes": {"large": {"w": "800", "h": "600"}},
                }
                for kind, name in media
            ]
        }
    if reply_to:
        found.update(
            in_reply_to_status_id_str=reply_to,
            in_reply_to_user_id_str=reply_user,
            in_reply_to_screen_name="someone" if reply_user == ACCOUNT else "other",
        )
    return found


def text_span(text: str, part: str) -> tuple[int, int]:
    start = text.index(part)
    return start, start + len(part)


def make(
    path: Path,
    generated: int,
    tweets: list[dict],
    likes: list[dict] = (),
    conversations: list[dict] = (),
    deleted: list[dict] = (),
    media: dict[str, bytes] | None = None,
) -> Path:
    """The export at `path`; `media`: file name -> bytes, in data/tweets_media (or a DM's, named by its id)."""

    def js(kind: str, records: list) -> str:
        return f"window.YTD.{kind}.part0 = " + json.dumps(records, ensure_ascii=False)

    files = {
        "tweets": ("data/tweets.js", [{"tweet": t} for t in tweets]),
        "like": ("data/like.js", [{"like": like} for like in likes]),
        "directMessages": ("data/direct-messages.js", [{"dmConversation": c} for c in conversations]),
        "deletedTweets": ("data/deleted-tweets.js", [{"tweet": t} for t in deleted]),
        "account": ("data/account.js", [{"account": {"accountId": ACCOUNT, "username": "someone"}}]),
    }
    manifest = {
        "userInfo": {"accountId": ACCOUNT, "userName": "someone", "displayName": "Someone"},
        "archiveInfo": {
            "generationDate": datetime.fromtimestamp(generated, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "isPartialArchive": False,
        },
        "dataTypes": {
            kind: {"files": [{"fileName": name, "globalName": f"YTD.{kind}.part0", "count": str(len(records))}]}
            for kind, (name, records) in files.items()
        },
    }
    manifest["dataTypes"]["tweets"]["mediaDirectory"] = "data/tweets_media"
    manifest["dataTypes"]["directMessages"]["mediaDirectory"] = "data/direct_messages_media"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data/manifest.js", "window.__THAR_CONFIG = " + json.dumps(manifest))
        for kind, (name, records) in files.items():
            z.writestr(name, js(kind, records))
        for name, data in (media or {}).items():
            folder = "data/direct_messages_media" if name.startswith("dm-") else "data/tweets_media"
            z.writestr(f"{folder}/{name.removeprefix('dm-')}", data)
    return path
