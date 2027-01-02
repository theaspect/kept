"""Duplicates (Q29-Q31, D028): the same thing saved more than once in a chat, joined automatically.

Two messages are copies when they share any of these:
- the same forwarded original (the same post of the same channel);
- the same own text, of some length, ignoring hashtags (they label a message, they do not say anything), for
  messages without a file of their own: a caption says nothing about which file it is under (a download bot puts
  the same "thanks for using us" under every video);
- the same link, the same post across mirrors (x.com, fixupx.com... status 123), with no other own text or the
  same short text;
- the same media file (Telegram's unique id), with no other own text or the same short text;
- the same file contents (the stored bytes' hash: one video uploaded twice, or posted and also inside a link
  preview), with the same own text;
- a picture that looks the same (its preview's fingerprint within `picture_join_distance` bits, the same shape),
  with the same own text (Q34, D030).
Not on a link or a picture alone with different comments: that is two thoughts about one thing.

A reply (or a quote) to a message of the same chat joins it too: a forwarded message cannot be edited, so a comment
on it is a reply to it (the user, 2026-12-14). Those groups are not copies: the replies stay open.

A duplicate group stands at its oldest copy (like automatic groups); newer copies leave placeholders there and are
shown collapsed in the group. A message in a manual block, or one the user took out of its group, is never grouped.
"""

import json
import re
import sqlite3
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

from kept.core.settings import DuplicateSettings
from kept.core.urls import SITES
from kept.store import blocks, items, picture

MIN_TEXT = 16  # characters of own text (hashtags and links removed) that make a text alone a duplicate key
MEDIA_ROLES = ("photo", "video", "animation", "document", "audio", "voice", "video_note")
TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|si|s|ref|ref_src|ref_url|igshid|feature)$")
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*", re.IGNORECASE)
_HASHTAG = re.compile(r"(?<!\w)#\w+")


def canonical(url: str) -> str:
    """One name for one thing behind a URL: a tweet on any of its hosts is 'twitter:<id>', a YouTube video
    'youtube:<id>'; otherwise host and path without www., a trailing slash or tracking parameters."""
    parts = urlsplit(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    for prefix in ("www.", "m.", "mobile.", "music."):
        host = host.removeprefix(prefix)
    if host in SITES["twitter"]:
        status = re.match(r"/[^/]+/status(?:es)?/(\d+)", parts.path)
        if status:
            return f"twitter:{status.group(1)}"
    if host in ("youtube.com", "youtube-nocookie.com"):
        video = parse_qs(parts.query).get("v") or re.findall(r"^/(?:shorts|embed|live)/([\w-]+)", parts.path)
        if video:
            return f"youtube:{video[0]}"
    if host == "youtu.be" and parts.path.strip("/"):
        return f"youtube:{parts.path.strip('/').split('/')[0]}"
    query = sorted((k, v) for k, v in parse_qsl(parts.query) if not TRACKING.match(k))
    return host + parts.path.rstrip("/") + ("?" + urlencode(query) if query else "")


def own_text(message: dict[str, Any]) -> str:
    """The message's text or caption without links and hashtags, lowercase, spaces collapsed."""
    text = _HASHTAG.sub(" ", _URL.sub(" ", items.item(message).text))
    return " ".join(text.lower().split())


def keys(message: dict[str, Any]) -> list[tuple]:
    """Everything that makes two messages copies of each other."""
    found: list[tuple] = []
    origin = items.item(message).forward
    if origin and origin.original:
        found.append(("origin", *origin.original))
    text = own_text(message)
    media = next(
        (
            ref.unique_id
            for ref in items.files_of(message)
            if ref.unique_id and not ref.role.startswith("link_preview") and ref.role.rsplit(".", 1)[-1] in MEDIA_ROLES
        ),
        None,
    )  # its own file: video.video, photo...
    if media is not None:  # a file of its own decides: the same caption under another file is another message
        found.append(("media", media, text))
        return found
    if len(text) >= MIN_TEXT:
        found.append(("text", text))
        return found  # a long own text decides by itself: the same link with another comment is another thought
    urls = items.links_of(message)
    if urls:
        found.append(("link", canonical(urls[0]), text))
    return found


REASONS = {
    "origin": "same original post",
    "text": "same text",
    "link": "same link",
    "media": "same file",
    "bytes": "same file contents",
}


def stored_files(db: sqlite3.Connection, chat_id: int) -> dict[int, set[str]]:
    """message id -> sha256 of its stored main media (its own, or inside its link preview; not thumbnails or Instant
    View pictures): the same bytes under another Telegram id are the same file."""
    found: dict[int, set[str]] = {}
    for message_id, role, sha in db.execute(
        "SELECT message_id, role, sha256 FROM message_files WHERE chat_id = ? AND "
        "status = 'stored' AND sha256 IS NOT NULL",
        (chat_id,),
    ):
        last = role.rsplit(".", 1)[-1]
        if last in MEDIA_ROLES and "thumbnail" not in role and not role.startswith("instant_view"):
            found.setdefault(message_id, set()).add(sha)
    return found


def why(
    first: dict[str, Any],
    copy: dict[str, Any],
    prints: dict[int, tuple[int, float]] | None = None,
    stored: dict[int, set[str]] | None = None,
) -> list[str]:
    """What makes `copy` a copy of `first`, in words: shared keys, else a picture that looks the same."""
    shared = {k[0] for k in keys(first)} & {k[0] for k in keys(copy)}
    found = [
        REASONS[k] for k in REASONS if k in shared and any(a == b for a in keys(first) for b in keys(copy) if a[0] == k)
    ]
    if (
        stored
        and stored.get(first.get("id"), set()) & stored.get(copy.get("id"), set())
        and own_text(first) == own_text(copy)
    ):
        found.append(REASONS["bytes"])
    if not found and prints and first.get("id") in prints and copy.get("id") in prints:
        d = picture.distance(prints[first["id"]][0], prints[copy["id"]][0])
        found.append(f"picture looks the same ({d} of 64 bits differ)")
    return found


_scanned: dict[tuple[str, int], dict[int, tuple[tuple[int, int], str, list[tuple]]]] = {}


def scan(db: sqlite3.Connection, chat_id: int) -> list[tuple[int, str, list[tuple]]]:
    """(message id, own text, keys incl. stored file contents) of every message that can be a copy: the slow part
    of finding duplicates, done once and shared by the groupings that need it. Each message's keys are parsed again
    only when its facts changed (a new version, facts made again): a sync's few new messages made every page parse
    the whole chat again (0.7 s for 28,000 messages, 2026-12-17)."""
    from kept.store import archive

    stored = stored_files(db, chat_id)
    place = (str(archive.path()), chat_id)
    held = _scanned.get(place, {})
    now = {
        m: (v, d)
        for m, v, d in db.execute(  # facts.py: keys kept at archive time
            "SELECT message_id, version_no, derived FROM message_facts WHERE chat_id = ? AND dup_keys IS NOT NULL",
            (chat_id,),
        )
    }
    kept = {m: held[m] for m, stamp in now.items() if m in held and held[m][0] == stamp}
    changed = sorted(m for m in now if m not in kept)
    for start in range(0, len(changed), 500):
        chunk = changed[start : start + 500]
        for message_id, version, derived, text, dup_keys in db.execute(
            f"SELECT message_id, version_no, derived, own_text, dup_keys FROM message_facts WHERE chat_id = ? "
            f"AND message_id IN ({','.join('?' * len(chunk))})",
            (chat_id, *chunk),
        ):
            kept[message_id] = ((version, derived), text, [tuple(k) for k in json.loads(dup_keys)])
    _scanned[place] = kept
    return [
        (m, text, keys + [("bytes", sha, text) for sha in sorted(stored.get(m, ()))])
        for m, (_, text, keys) in sorted(kept.items())
    ]


def reply_links(db: sqlite3.Connection, chat_id: int) -> dict[int, int]:
    """reply -> the message it answers, for replies (and quotes) within this chat."""
    return {
        m: answered
        for m, answered in db.execute(
            "SELECT message_id, reply_to FROM message_facts WHERE chat_id = ? AND reply_to IS NOT NULL", (chat_id,)
        )
    }


def far_replies(
    db: sqlite3.Connection, chat_id: int, replies: dict[int, int], rules: DuplicateSettings
) -> dict[int, int]:
    """The replies that join the message they answer (Q321 "a"): those whose message is far back, sent at least
    `reply_join_minutes` before, or with `reply_join_messages` messages between them. A reply close by stays in its
    place in the conversation (moved up, a quick exchange read out of order, 2027-01-02)."""
    minutes, between = rules.reply_join_minutes, rules.reply_join_messages
    if not replies or (minutes <= 0 and between <= 0):
        return dict(replies)
    import bisect
    import json

    ids = [
        m
        for (m,) in db.execute("SELECT message_id FROM message_facts WHERE chat_id = ? ORDER BY message_id", (chat_id,))
    ]
    wanted = json.dumps(sorted({*replies, *replies.values()}))
    times = dict(
        db.execute(
            "SELECT message_id, time FROM message_facts WHERE chat_id = ? AND message_id IN "
            "(SELECT value FROM json_each(?))",
            (chat_id, wanted),
        )
    )
    far = {}
    for reply, answered in replies.items():
        apart = bisect.bisect_left(ids, reply) - bisect.bisect_right(ids, answered)
        late = (times.get(reply) or 0) - (times.get(answered) or 0)
        if (between > 0 and apart >= between) or (minutes > 0 and late >= minutes * 60):
            far[reply] = answered
    return far


def groups(
    db: sqlite3.Connection,
    chat_id: int,
    state: blocks.State,
    include_manual: bool = False,
    rules: DuplicateSettings | None = None,
    scanned: list[tuple[int, str, list[tuple]]] | None = None,
    prints: dict[int, tuple[int, float]] | None = None,
    replies: dict[int, int] | None = None,
    with_replies: bool = True,
) -> list[list[int]]:
    """The chat's duplicate groups (oldest first within each), with replies joined to what they answer unless
    `with_replies` is False (copies only), for messages not taken out by the user, and not in a manual block unless
    `include_manual` (to spot copies inside a block, which keeps its own members and order)."""
    excluded = (set() if include_manual else set(blocks.member_of(state))) | set(state.get("unduplicated", []))
    parent: dict[int, int] = {}

    def root(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first_with: dict[tuple, int] = {}
    texts: dict[int, str] = {}
    for message_id, text, found_keys in scanned if scanned is not None else scan(db, chat_id):
        if message_id in excluded:
            continue
        parent[message_id] = message_id
        texts[message_id] = text
        for key in found_keys:
            if key in first_with:
                a, b = root(first_with[key]), root(message_id)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                first_with[key] = message_id
    rules = rules or DuplicateSettings()
    if rules.picture_join_distance >= 0:  # pictures that look the same, with the same (or no) own text
        prints = {m: v for m, v in (prints if prints is not None else picture.load(db, chat_id)).items() if m in parent}
        for a, b, _ in picture.close_pairs(prints, rules.picture_join_distance, rules.picture_aspect_tolerance):
            if texts.get(a, "") == texts.get(b, ""):
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    if with_replies:
        joining = far_replies(db, chat_id, replies if replies is not None else reply_links(db, chat_id), rules)
        for reply, answered in joining.items():
            if reply in parent and answered in parent:
                ra, rb = root(reply), root(answered)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    found: dict[int, list[int]] = {}
    for message_id in parent:
        found.setdefault(root(message_id), []).append(message_id)
    return [sorted(g) for g in found.values() if len(g) > 1]
