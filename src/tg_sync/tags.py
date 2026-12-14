"""Generated tags: named sets of messages in a chat, for quick filters in the viewer.

Each tag is a query returning message ids of one chat. Fixed tags cover content (video, photo), links (any link,
link preview, Instant View, Twitter/X with its mirrors, YouTube, broken link) and state (edited, deleted, download failed or pending); source tags are made per forward origin
(`from:<chat id>`, `from-user:<user id>`, `from-name:<hidden sender>`) plus `direct` for messages written in the
chat itself. The user's own tags (overlay) can join later as another kind of tag with the same shape.
"""

import json
import re
import sqlite3
from typing import Any

# Sites recognised in links, by host (any subdomain: www., m., mobile., music.).
SITES: dict[str, tuple[str, ...]] = {
    "twitter": ("x.com", "twitter.com", "fixupx.com", "fxtwitter.com", "vxtwitter.com", "fixvx.com", "twittpr.com",
                "xcancel.com", "nitter.net"),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
}
_SITE_PATTERNS = {
    site: re.compile(r"(?<![\w.-])(?:[\w-]+\.)*(?:" + "|".join(re.escape(h) for h in hosts) + r")(?![\w-]|\.\w)",
                     re.IGNORECASE)
    for site, hosts in SITES.items()}
_ANY_LINK = re.compile(r"https?://|textEntityType(?:Text)?Url", re.IGNORECASE)

# The parts of a message that hold its links: text or caption (with their entities) and the preview's URL.
LINK_TEXT = ("coalesce(json_extract(raw, '$.content.text'), '') || coalesce(json_extract(raw, '$.content.caption'), "
             "'') || coalesce(json_extract(raw, '$.content.link_preview.url'), '')")


def links_to(text: str | None, site: str) -> int:
    """SQL function link_site(text, site): 1 when the text links to the site ('any': to anything)."""
    if not text:
        return 0
    pattern = _ANY_LINK if site == "any" else _SITE_PATTERNS.get(site)
    return int(bool(pattern and pattern.search(text)))


# The formatted text of a message (text or caption) as JSON: where Telegram marks its hashtags.
HASHTAG_TEXT = "coalesce(json_extract(raw, '$.content.text'), json_extract(raw, '$.content.caption'))"


def hashtags_in(formatted_json: str | None) -> list[str]:
    """Hashtags Telegram marked in a formatted text (JSON), lowercase, without '#'. Only the message's own text:
    a hashtag in a link preview's description is not the user's."""
    if not formatted_json:
        return []
    formatted = json.loads(formatted_json)
    units = (formatted.get("text") or "").encode("utf-16-le")  # entity offsets count UTF-16 code units
    found = []
    for entity in formatted.get("entities") or []:
        if (entity.get("type") or {}).get("@type") == "textEntityTypeHashtag":
            start, length = int(entity.get("offset", 0)), int(entity.get("length", 0))
            tag = units[2 * start:2 * (start + length)].decode("utf-16-le", errors="replace").lstrip("#").lower()
            if tag:
                found.append(tag)
    return list(dict.fromkeys(found))


def hashtags_of(message: dict[str, Any]) -> list[str]:
    """Hashtags of a TDLib message (its text or caption)."""
    content = message.get("content") or {}
    formatted = content.get("text") or content.get("caption")
    return hashtags_in(json.dumps(formatted)) if isinstance(formatted, dict) else []


def has_hashtag(formatted_json: str | None, tag: str) -> int:
    """SQL function has_hashtag(text, tag)."""
    return int(tag.lower() in hashtags_in(formatted_json))


def install(db: sqlite3.Connection) -> None:
    """Register the SQL functions the tag queries use; call once per connection."""
    db.create_function("link_site", 2, links_to, deterministic=True)
    db.create_function("has_hashtag", 2, has_hashtag, deterministic=True)


def _site_sql(site: str) -> str:
    return "SELECT {cols} FROM latest_versions WHERE {chat} AND link_site(" + LINK_TEXT + f", '{site}')"


# key: (section, label, SQL template). {cols} becomes "message_id" (one chat) or "chat_id, message_id" (every chat);
# {chat} becomes "chat_id = ?" or "1 = 1".
FIXED: dict[str, tuple[str, str, str]] = {
    "video": ("Content", "🎬 video",
              "SELECT {cols} FROM latest_versions WHERE {chat} AND content_type IN ('messageVideo', "
              "'messageAnimation', 'messageVideoNote') UNION SELECT {cols} FROM message_files WHERE {chat} "
              "AND role LIKE '%video%'"),
    "photo": ("Content", "🖼 photo",
              "SELECT {cols} FROM latest_versions WHERE {chat} AND content_type = 'messagePhoto' "
              "UNION SELECT {cols} FROM message_files WHERE {chat} AND role LIKE '%photo%'"),
    "voice": ("Content", "🎤 voice message",
              "SELECT {cols} FROM latest_versions WHERE {chat} AND content_type = 'messageVoiceNote'"),
    "link": ("Links", "🔗 has link", _site_sql("any")),
    "preview": ("Links", "🪧 link preview",
                "SELECT {cols} FROM latest_versions WHERE {chat} AND "
                "json_extract(raw, '$.content.link_preview') IS NOT NULL UNION SELECT {cols} FROM link_captures "
                "WHERE {chat} AND kind IN ('link_preview', 'mirror_preview') AND status = 'ok'"),
    "iv": ("Links", "📖 Instant View",
           "SELECT {cols} FROM link_captures WHERE {chat} AND kind = 'instant_view' AND status = 'ok'"),
    "twitter": ("Links", "🐦 Twitter / X", _site_sql("twitter")),
    "youtube": ("Links", "▶️ YouTube", _site_sql("youtube")),
    # Telegram had no preview (or mirror preview) for a link when asked, and has not had one since.
    "broken": ("Links", "⛓️‍💥 broken link",
               "SELECT {cols} FROM link_captures c WHERE {chat} AND kind IN ('link_preview', "
               "'mirror_preview') AND status = 'unavailable' AND NOT EXISTS (SELECT 1 FROM link_captures o "
               "WHERE o.url = c.url AND o.kind = c.kind AND o.status = 'ok' AND o.id > c.id)"),
    "edited": ("State", "✏️ edited",
               "SELECT {cols} FROM message_versions WHERE {chat} GROUP BY chat_id, message_id HAVING count(*) > 1"),
    "deleted": ("State", "🗑 deleted in Telegram",
                "SELECT {cols} FROM message_events WHERE {chat} AND event IN ('deleted', 'deleted_by_cleanup')"),
    "failed": ("State", "⚠ download failed",
               "SELECT {cols} FROM message_files WHERE {chat} AND status = 'failed'"),
    "gone": ("State", "🚫 file gone from Telegram",
             "SELECT {cols} FROM message_files WHERE {chat} AND status = 'gone'"),
    "pending": ("State", "⏳ pending download",
                "SELECT {cols} FROM message_files WHERE {chat} AND status = 'pending'"),
    "direct": ("Source", "✍️ written directly",
               "SELECT {cols} FROM latest_versions WHERE {chat} AND json_extract(raw, '$.forward_info') IS NULL"),
}

ORIGIN = "json_extract(raw, '$.forward_info.origin')"


def _template(key: str) -> str | None:
    if key in FIXED:
        return FIXED[key][2]
    kind, _, value = key.partition(":")
    if kind == "from" and value.lstrip("-").isdigit():
        return (f"SELECT {{cols}} FROM latest_versions WHERE {{chat}} AND "
                f"(json_extract(raw, '$.forward_info.origin.chat_id') = {int(value)} OR "
                f"json_extract(raw, '$.forward_info.origin.sender_chat_id') = {int(value)})")
    if kind == "from-user" and value.isdigit():
        return (f"SELECT {{cols}} FROM latest_versions WHERE {{chat}} AND "
                f"json_extract(raw, '$.forward_info.origin.sender_user_id') = {int(value)}")
    if kind == "hashtag" and value:
        # A joined message carries the hashtags of all its parts: the other members of a manual block, and the
        # messages sent with a tagged one (same second, same sender: an automatic group) come along.
        safe = value.lower().replace("'", "''")
        tagged = (f"SELECT chat_id, message_id FROM latest_versions WHERE {{chat}} AND "
                  f"has_hashtag({HASHTAG_TEXT}, '{safe}')")
        return (f"{tagged.replace('chat_id, message_id', '{cols}', 1)} "
                f"UNION SELECT {{cols}} FROM overlay_block_members WHERE {{chat}} AND block_id IN (SELECT block_id FROM "
                f"overlay_block_members WHERE (chat_id, message_id) IN ({tagged})) "
                f"UNION SELECT {{cols}} FROM messages WHERE {{chat}} AND (chat_id, date, sender_id) IN (SELECT chat_id, "
                f"date, sender_id FROM messages WHERE (chat_id, message_id) IN ({tagged}))")
    if kind == "from-name" and value:
        safe = value.replace("'", "''").replace("{", "{{").replace("}", "}}")
        return (f"SELECT {{cols}} FROM latest_versions WHERE {{chat}} AND "
                f"json_extract(raw, '$.forward_info.origin.sender_name') = '{safe}'")
    return None


def _fill(template: str, cols: str, chat: str) -> str:
    return template.replace("{cols}", cols).replace("{chat}", chat).replace("{{", "{").replace("}}", "}")


def tag_sql(key: str) -> tuple[str, int] | None:
    """(SQL selecting the message ids of one chat, how many chat-id parameters it takes), or None if unknown."""
    template = _template(key)
    if template is None:
        return None
    return _fill(template, "message_id", "chat_id = ?"), template.count("{chat}")


def every_chat_sql(key: str) -> str | None:
    """SQL selecting (chat_id, message_id) of the tag's messages in every chat, without parameters."""
    template = _template(key)
    return _fill(template, "chat_id, message_id", "1 = 1") if template else None


def filter_sql(keys: list[str], chat_id: int, column: str = "l.message_id") -> tuple[str, list[Any]]:
    """' AND column IN (...) AND ...' for every known tag (all must match), and its parameters."""
    sql, args = "", []
    for key in keys:
        found = tag_sql(key)
        if found:
            sql += f" AND {column} IN ({found[0]})"
            args += [chat_id] * found[1]
    return sql, args


def members(db: sqlite3.Connection, chat_id: int, key: str) -> set[int]:
    """Message ids carrying the tag (empty for an unknown one)."""
    found = tag_sql(key)
    if not found:
        return set()
    return {row[0] for row in db.execute(found[0], [chat_id] * found[1])}


def counts(db: sqlite3.Connection, chat_id: int, active: list[str]) -> list[dict[str, Any]]:
    """Every tag with its count within the current filter: fixed ones, then one per forward origin.

    Each tag's set is read once and the filter is intersected in Python: a SQL filter per count re-ran every
    active tag's query for every tag (150 ms on 434 messages with one tag on, 2026-12-14).
    """
    sets = {key: members(db, chat_id, key) for key in FIXED}
    narrowed: set[int] | None = None
    for key in active:
        chosen = sets[key] if key in sets else members(db, chat_id, key)
        narrowed = chosen if narrowed is None else narrowed & chosen
    found = []
    for key, (section, label, _) in FIXED.items():
        ids = sets[key] if narrowed is None else sets[key] & narrowed
        found.append({"key": key, "section": section, "label": label, "count": len(ids)})
    rows = db.execute(
        f"SELECT message_id, coalesce(json_extract({ORIGIN}, '$.chat_id'), json_extract({ORIGIN}, '$.sender_chat_id')), "
        f"json_extract({ORIGIN}, '$.sender_user_id'), json_extract({ORIGIN}, '$.sender_name') FROM latest_versions "
        f"WHERE chat_id = ? AND json_extract(raw, '$.forward_info') IS NOT NULL", [chat_id]).fetchall()
    origins: dict[str, tuple[tuple[str, Any], int]] = {}
    for message_id, chat, user, name in rows:
        if narrowed is not None and message_id not in narrowed:
            continue
        if chat is not None:
            key, who = f"from:{chat}", ("chat", chat)
        elif user is not None:
            key, who = f"from-user:{user}", ("user", user)
        elif name:
            key, who = f"from-name:{name}", ("name", name)
        else:
            continue
        origins[key] = (who, origins.get(key, (who, 0))[1] + 1)
    for key, (who, n) in sorted(origins.items(), key=lambda item: -item[1][1]):
        found.append({"key": key, "section": "Source", "label": None, "who": who, "count": n})
    hashtags: dict[str, int] = {}
    for message_id, text in db.execute(f"SELECT message_id, {HASHTAG_TEXT} FROM latest_versions WHERE chat_id = ?",
                                       [chat_id]):
        if narrowed is not None and message_id not in narrowed:
            continue
        for tag in hashtags_in(text):
            hashtags[tag] = hashtags.get(tag, 0) + 1
    for tag, n in sorted(hashtags.items(), key=lambda item: (-item[1], item[0])):
        found.append({"key": f"hashtag:{tag}", "section": "Hashtags", "label": f"#{tag}", "count": n})
    return found


def parse(text: str | None) -> list[str]:
    """'video,from:-100123' -> known tag keys, in order, without duplicates."""
    keys = [k.strip() for k in (text or "").split(",") if k.strip()]
    return list(dict.fromkeys(k for k in keys if tag_sql(k)))
