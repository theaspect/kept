"""X's items in the archive (D115): their ids, their chats, and how the core reads them (the item, the card's body,
links, search text, numbers), from the raw record an export gave, kept verbatim under `record`.

A raw X item: {"@source": "x", "kind": "post" | "like" | "dm", "chat_id", "id", "date", "x_id", "account", "record":
the export's own object (a tweet, a like, a messageCreate), "files": [{"key", "type", "width", "height"}] (the
files the import stored), and per kind "deleted_at", "community", "conversation", "sender", "outgoing"}.

Ids: X's ids pass 2^53, which a browser's numbers do not hold, and the page does arithmetic on message ids. A post's
message id is its time in milliseconds × 1024 plus its id's last ten bits (the time is in every id since late 2010:
X's "snowflake"); an older id is its own message id (smaller than every later one: the order stays the time's).
Either way the same post always gets the same id, so exports merge. Chats: a band of ids per account, below
Telegram's (BAND, below): its posts, its likes, then one per conversation.
"""

import html
import sqlite3
from collections.abc import Sequence
from typing import Any

from kept.core.message_data import MediaUrl, where
from kept.store import items

SNOWFLAKE_EPOCH_MS = 1288834974657  # X's ids count milliseconds from here (2010-11-04)
SNOWFLAKE_MIN = 10**15  # an id this big has its time in it; older ids are smaller
# its chats' ids (D115): below every Telegram id, and within what a browser's numbers hold; declared to the core in
# its manifest (module.py, D217)
BAND = (-8_999_999_999_999_999, -7_000_000_000_000_000)
BAND_TOP = BAND[1]
ACCOUNT_SPAN = 10_000_000  # chat ids per account: its posts, its likes, its conversations


def message_id_of(x_id: str | int) -> int:
    n = int(x_id)
    if n < SNOWFLAKE_MIN:
        return n
    return ((n >> 22) + SNOWFLAKE_EPOCH_MS) * 1024 + n % 1024


def archived(db: sqlite3.Connection, ids: list[str]) -> dict[str, tuple[int, int]]:
    """The `posts-archived` service: the X posts of these ids archived as items (your posts and likes), id -> (chat,
    message): an item's number and date follow from its post's id (`message_id_of`, `time_of`)."""
    found = {}
    for x_id in ids:
        if not str(x_id).isdigit():
            continue
        when = time_of(x_id)
        row = db.execute(
            "SELECT chat_id, message_id FROM messages WHERE date BETWEEN ? AND ? AND message_id = ? LIMIT 1",
            (when - 1, when + 1, message_id_of(x_id)),
        ).fetchone()
        if row is not None:
            found[str(x_id)] = (row[0], row[1])
    return found


def time_of(x_id: str | int) -> int:
    """When an id was made (Unix time), from the id alone; 0 for an id older than late 2010."""
    n = int(x_id)
    return ((n >> 22) + SNOWFLAKE_EPOCH_MS) // 1000 if n >= SNOWFLAKE_MIN else 0


def chat_ids(source_no: int) -> tuple[int, int]:
    """(the account's posts, its likes); its conversations follow below."""
    base = BAND_TOP - source_no * ACCOUNT_SPAN
    return base, base - 1


def conversation_chat(source_no: int, n: int) -> int:
    return BAND_TOP - source_no * ACCOUNT_SPAN - 2 - n


# ---------------------------------------------------------------- text with its links, mentions and hashtags


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2  # the card's entities count UTF-16 units (as Telegram's do)


def _rich(
    text: str, marks: list[tuple[int, int, str, dict[str, Any]]], start: int = 0, end: int | None = None
) -> dict[str, Any]:
    """X's text (HTML-escaped, its marks counted in code points) as the card's {text, entities}: links shown as X
    displays them and opening where they lead, mentions and hashtags as links, the media's own link left out."""
    points = list(text)
    end = len(points) if end is None else min(end, len(points))
    out, entities, i = "", [], start
    for s, e, kind, data in sorted((m for m in marks if start <= m[0] and m[1] <= end), key=lambda m: m[:2]):
        if s < i:
            continue  # overlapping marks: the first wins
        out += html.unescape("".join(points[i:s]))
        shown = html.unescape("".join(points[s:e]))
        if kind == "media":
            shown = ""
        elif kind == "url":
            shown = data.get("display_url") or data.get("expanded_url") or shown
            entities.append(
                {
                    "offset": _units(out),
                    "length": _units(shown),
                    "type": "TextUrl",
                    "url": data.get("expanded_url") or data.get("url") or "",
                }
            )
        elif kind == "mention":
            entities.append(
                {
                    "offset": _units(out),
                    "length": _units(shown),
                    "type": "TextUrl",
                    "url": f"https://x.com/{data.get('screen_name', '')}",
                }
            )
        elif kind == "hashtag":
            entities.append({"offset": _units(out), "length": _units(shown), "type": "Hashtag"})
        out += shown
        i = e
    out += html.unescape("".join(points[i:end]))
    stripped = out.rstrip()
    return {"text": stripped, "entities": [e for e in entities if e["offset"] < _units(stripped)]}


def _marks(entities: dict[str, Any], extended: dict[str, Any] | None) -> list[tuple[int, int, str, dict[str, Any]]]:
    found = []
    for kind, key in (("url", "urls"), ("mention", "user_mentions"), ("hashtag", "hashtags")):
        for e in entities.get(key) or []:
            if len(e.get("indices") or []) == 2:
                found.append((int(e["indices"][0]), int(e["indices"][1]), kind, e))
    for e in (extended or {}).get("media") or entities.get("media") or []:
        if len(e.get("indices") or []) == 2:
            found.append((int(e["indices"][0]), int(e["indices"][1]), "media", e))
    return found


def _post_text(tweet: dict[str, Any]) -> dict[str, Any]:
    text = tweet.get("full_text") or tweet.get("text") or ""
    span = tweet.get("display_text_range") or [0, len(text)]
    return _rich(text, _marks(tweet.get("entities") or {}, tweet.get("extended_entities")), int(span[0]), int(span[1]))


def _dm_text(message: dict[str, Any]) -> dict[str, Any]:
    text = html.unescape(message.get("text") or "")
    entities = []
    for u in message.get("urls") or []:
        short, shown = u.get("url") or "", u.get("display") or u.get("expanded") or ""
        if short and short in text:
            at = text.index(short)
            text = text[:at] + shown + text[at + len(short) :]
            entities.append(
                {
                    "offset": _units(text[:at]),
                    "length": _units(shown),
                    "type": "TextUrl",
                    "url": u.get("expanded") or short,
                }
            )
    for media in message.get("mediaUrls") or []:  # the attachment's own link: the file is shown instead
        text = text.replace(media, "")
    stripped = text.strip()
    return {"text": stripped, "entities": entities}


# ---------------------------------------------------------------- what the core asks of an item


def _repost_of(raw: dict[str, Any]) -> str:
    """'@name' when the post is a repost (X's "RT @name: …"), else ""."""
    text = (raw.get("record") or {}).get("full_text") or ""
    if raw.get("kind") == "post" and text.startswith("RT @"):
        return text[3:].split(":", 1)[0].strip()
    return ""


def rich_text(raw: dict[str, Any]) -> dict[str, Any]:
    record = raw.get("record") or {}
    if raw.get("kind") == "post":
        found = _post_text(record)
        if (name := _repost_of(raw)) and found["text"].startswith(f"RT {name}:"):  # said in the header instead
            cut = len(f"RT {name}:")
            rest = found["text"][cut:].lstrip()
            shift = _units(found["text"]) - _units(rest)
            found = {
                "text": rest,
                "entities": [{**e, "offset": e["offset"] - shift} for e in found["entities"] if e["offset"] >= shift],
            }
        return found
    if raw.get("kind") == "like":
        text = (raw.get("preview") or {}).get("text") or html.unescape(record.get("fullText") or "")
        return {"text": text, "entities": []}
    return _dm_text(record)


def _kind(raw: dict[str, Any]) -> str:
    types = [f.get("type") for f in raw.get("files") or []]
    return types[0] if types else "text"


def item_of(raw: dict[str, Any]) -> items.Item:
    record = raw.get("record") or {}
    chat = int(raw.get("chat_id") or 0)
    reply = None
    if (
        raw.get("kind") == "post"
        and record.get("in_reply_to_status_id_str")
        and str(record.get("in_reply_to_user_id_str") or "") == str(raw.get("account") or "")
    ):
        reply = items.Reply(chat, message_id_of(record["in_reply_to_status_id_str"]))  # a thread of one's own
    forward = None
    if name := _repost_of(raw):
        forward = items.Forward(key=f"hidden:{name.lower()}", kind="hidden", name=name)
    author = ((raw.get("preview") or {}).get("author") or {}) if raw.get("kind") == "like" else {}
    if author.get("screen_name"):  # a liked post: its author, from its preview (D138)
        shown = f"{author.get('name') or author['screen_name']} (@{author['screen_name']})"
        forward = items.Forward(key=f"hidden:@{author['screen_name'].lower()}", kind="hidden", name=shown)
    hashtags = tuple(
        dict.fromkeys(
            h.get("text", "").lower() for h in (record.get("entities") or {}).get("hashtags") or [] if h.get("text")
        )
    )
    edited = len(((record.get("edit_info") or {}).get("initial") or {}).get("editTweetIds") or []) > 1
    return items.Item(
        chat=chat,
        id=int(raw.get("id") or 0),
        time=int(raw.get("date") or 0),
        edited=int(raw.get("date") or 0) if edited else 0,
        kind=_kind(raw),
        text=rich_text(raw)["text"],
        reply=reply,
        forward=forward,
        hashtags=hashtags,
    )


def body(raw: dict[str, Any], media_url: MediaUrl) -> dict[str, Any]:
    """The card's body (message_data's format): its text with links, and its pictures and videos."""
    files = [
        {
            "type": f.get("type") or "photo",
            **where(media_url(f.get("key") or "")),
            **({"width": f["width"], "height": f["height"]} if f.get("width") and f.get("height") else {}),
        }
        for f in raw.get("files") or []
    ]
    found: dict[str, Any] = {"kind": _kind(raw).capitalize()}
    said = rich_text(raw)
    if said["text"]:
        found["text"] = said
    if len(files) == 1:
        found["file"] = files[0]
    elif files:
        found["files"] = files
    if files:
        found["above"] = True  # X shows a post's text above its pictures
    if raw.get("kind") == "like" and (raw.get("record") or {}).get("expandedUrl"):
        found.setdefault("text", {"text": "", "entities": []})
    return found


def capture_parts(raw: dict[str, Any], caps: Sequence[Any], media_url: MediaUrl, score: Any = None,
                  archived: Any = None) -> tuple:  # fmt: skip
    """What was captured about a post, as its card shows it (items.capture_parts' shape): a liked post FxEmbed has
    not (deleted, private, suspended: its answer kept, never asked again) says so, as a Telegram message's linked post
    does; a post FxEmbed has is the like's newer version already."""
    from kept.core import render

    notes = [
        {
            "type": "capture:none",
            "what": "liked post",
            "why": c["detail"] or "FxEmbed has none",
            "day": render.local(c["captured_at"], day=True),
        }  # fmt: skip
        for c in caps
        if c["kind"] == "x_post" and c["status"] == "unavailable"
    ]
    return None, [], notes[-1:], 0, []


def links_of(raw: dict[str, Any]) -> list[str]:
    record = raw.get("record") or {}
    if raw.get("kind") == "like":
        found = [record.get("expandedUrl") or ""]
    elif raw.get("kind") == "dm":
        found = [u.get("expanded") or "" for u in record.get("urls") or []]
    else:
        found = [u.get("expanded_url") or "" for u in (record.get("entities") or {}).get("urls") or []]
    return list(dict.fromkeys(u for u in found if u))


def index_text(raw: dict[str, Any]) -> tuple[str, str]:
    return rich_text(raw)["text"], ""


def version_change(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    if before is None:
        return "as the export had it"
    if this.get("preview") and not before.get("preview"):
        return "with its author, full text, pictures and videos from X (FxEmbed)"
    if rich_text(this)["text"] != rich_text(before)["text"]:
        return "its text changed in a later export (edited on X)"
    return "changed in a later export"


def numbers(state: dict[str, Any] | None) -> dict[str, Any]:
    state = state or {}
    reactions = [("❤", int(state.get("likes") or 0))] if state.get("likes") else []
    reactions += [(r, n) for r, n in (state.get("reactions") or {}).items()]
    return {"forwards": int(state.get("reposts") or 0), "reactions": reactions}


def state_of(raw: dict[str, Any]) -> dict[str, Any]:
    """The item's changing numbers, kept apart from its content (they change without the post changing)."""
    record = raw.get("record") or {}
    if raw.get("kind") == "post":
        return {
            "@source": "x",
            "likes": int(record.get("favorite_count") or 0),
            "reposts": int(record.get("retweet_count") or 0),
        }
    if raw.get("kind") == "dm" and record.get("reactions"):
        counted: dict[str, int] = {}
        for r in record["reactions"]:
            counted[r.get("reactionKey") or "?"] = counted.get(r.get("reactionKey") or "?", 0) + 1
        return {"@source": "x", "reactions": counted}
    return {"@source": "x"}


STATE_FIELDS = ("favorite_count", "retweet_count", "favorited", "retweeted", "reactions")


def content_of(raw: dict[str, Any]) -> dict[str, Any]:
    """What defines a version: the raw item without its changing numbers."""
    record = {k: v for k, v in (raw.get("record") or {}).items() if k not in STATE_FIELDS}
    found = {**raw, "record": record}
    if raw.get("kind") == "like":  # what FxEmbed added (D138) is not the export's: the same export is "the same"
        found.pop("preview", None)
        found.pop("files", None)
    return found


def web_link(chat: int, message: int) -> str | None:
    return None  # a post's address needs its X id, not in the message id: message_link reads it from the item


def message_link(raw: dict[str, Any]) -> dict[str, str] | None:
    """The card's number and its link on X: a post or a liked post opens on x.com (by its id alone, whoever wrote
    it); a direct message has no public address, and its id means nothing to a reader: no number."""
    x_id = str(raw.get("x_id") or "")
    if raw.get("kind") == "dm" or not x_id.isdigit():
        return {"number": "", "href": "", "site": "X"}
    return {"number": x_id, "href": f"https://x.com/i/web/status/{x_id}", "site": "X"}


def file_role(role: str, mirror_name: str = "") -> str:
    return {"x.photo": "photo", "x.video": "video", "x.animation": "GIF"}.get(role, role.removeprefix("x."))


def files_of(raw: dict[str, Any]) -> list:
    return []  # X's files come with the export: the import stores them, nothing to download
