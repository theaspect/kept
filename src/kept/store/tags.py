"""Generated tags: named sets of messages in a chat, for quick filters in the viewer.

Each tag is a query returning message ids of one chat. Fixed tags cover content (video, photo), links (any link,
link preview, Instant View, Twitter/X with its mirrors, YouTube, broken link) and state (edited, deleted, download failed or pending); source tags are made per forward origin
(`from:<chat id>`, `from-user:<user id>`, `from-name:<hidden sender>`) plus `direct` for messages written in the
chat itself. The user's own tags (`tag:<name>`, D056) live in the overlay (`message_tags`): added and removed in the
viewer, filtered like any other. A source's own tags come with its items (`message_facts.source_tags`, D231): a
picture's folder, `folder:Trips/2019/Italy`, which `folder:Trips` finds too, every level down.
"""

import re
import sqlite3
from typing import Any

from kept.core.urls import SITES  # the sites recognised in links (core/urls.py: the home of addresses)

_SITE_PATTERNS = {
    site: re.compile(
        r"(?<![\w.-])(?:[\w-]+\.)*(?:" + "|".join(re.escape(h) for h in hosts) + r")(?![\w-]|\.\w)", re.IGNORECASE
    )
    for site, hosts in SITES.items()
}
_ANY_LINK = re.compile(r"https?://", re.IGNORECASE)

# A host name in a message's links: example.com, www.threadreaderapp.com (not an e-mail address)
_HOST = re.compile(r"(?<![\w@.-])((?:[a-z0-9-]+\.)+[a-z]{2,})(?![a-z0-9-])", re.IGNORECASE)


def links_to(text: str | None, site: str) -> int:
    """SQL function link_site(text, site): 1 when the text links to the site ('any': to anything; 'host:part': to any
    host whose name contains part, as `site:threadreader` searches)."""
    if not text:
        return 0
    if site.startswith("host:"):
        part = site[len("host:") :].lower()
        return int(any(part in host.lower() for host in _HOST.findall(text)))
    pattern = _ANY_LINK if site == "any" else _SITE_PATTERNS.get(site)
    return int(bool(pattern and pattern.search(text)))


def install(db: sqlite3.Connection) -> None:
    """Register the SQL functions the tag queries use; call once per connection."""
    db.create_function("link_site", 2, links_to, deterministic=True)


def _site_sql(site: str) -> str:
    """Messages linking to the site ('any': to anything), from the facts kept at archive time (facts.py)."""
    return (
        "SELECT {cols} FROM message_facts WHERE {chat} AND instr(sites, "
        + f"',{'link' if site == 'any' else site},') > 0"
    )


# key: (section, label, SQL template). {cols} becomes "message_id" (one chat) or "chat_id, message_id" (every chat);
# {chat} becomes "chat_id = ?" or "1 = 1".
FIXED: dict[str, tuple[str, str, str]] = {
    "video": (
        "Content",
        "🎬 video",
        "SELECT {cols} FROM message_facts WHERE {chat} AND kind IN ('video', 'animation', 'round') UNION SELECT {cols} FROM message_files WHERE {chat} "
        "AND role LIKE '%video%'",
    ),
    "photo": (
        "Content",
        "🖼 photo",
        "SELECT {cols} FROM message_facts WHERE {chat} AND kind = 'photo' "
        "UNION SELECT {cols} FROM message_files WHERE {chat} AND role LIKE '%photo%'",
    ),
    "voice": ("Content", "🎤 voice message", "SELECT {cols} FROM message_facts WHERE {chat} AND kind = 'voice'"),
    "document": (
        "Content",
        "📄 document",
        "SELECT {cols} FROM message_facts WHERE {chat} AND kind = 'document' "
        "UNION SELECT {cols} FROM message_files WHERE {chat} AND role LIKE '%document%'",
    ),
    "audio": (
        "Content",
        "🎵 audio file",
        "SELECT {cols} FROM message_facts WHERE {chat} AND kind = 'audio' "
        "UNION SELECT {cols} FROM message_files WHERE {chat} AND role LIKE '%audio%'",
    ),
    "file": ("Content", "📎 any file", "SELECT {cols} FROM message_files WHERE {chat}"),
    "link": ("Links", "🔗 has link", _site_sql("any")),
    "preview": (
        "Links",
        "🪧 link preview",
        "SELECT {cols} FROM message_facts WHERE {chat} AND has_preview = 1 "
        "UNION SELECT {cols} FROM link_captures "
        "WHERE {chat} AND kind IN ('link_preview', 'mirror_preview') AND status = 'ok'",
    ),
    "iv": (
        "Links",
        "📖 Instant View",
        "SELECT {cols} FROM link_captures WHERE {chat} AND kind = 'instant_view' AND status = 'ok'",
    ),
    "twitter": ("Links", "🐦 Twitter / X", _site_sql("twitter")),
    "youtube": ("Links", "▶️ YouTube", _site_sql("youtube")),
    # Telegram had no preview (or mirror preview) for a link when asked, and has not had one since.
    "broken": (
        "Links",
        "⛓️‍💥 broken link",
        "SELECT {cols} FROM link_captures c WHERE {chat} AND kind IN ('link_preview', "
        "'mirror_preview') AND status = 'unavailable' AND coalesce(detail, '') NOT LIKE 'skipped after %' AND NOT EXISTS (SELECT 1 FROM link_captures o "
        "WHERE o.url = c.url AND o.kind = c.kind AND o.status = 'ok' AND o.id > c.id)",
    ),
    "edited": (
        "State",
        "✏️ edited",
        "SELECT {cols} FROM message_versions WHERE {chat} GROUP BY chat_id, message_id HAVING count(*) > 1",
    ),
    "deleted": (
        "State",
        "🗑 deleted in Telegram",
        "SELECT {cols} FROM message_events WHERE {chat} AND event IN ('deleted', 'deleted_by_cleanup')",
    ),
    "failed": ("State", "⚠ download failed", "SELECT {cols} FROM message_files WHERE {chat} AND status = 'failed'"),
    "gone": (
        "State",
        "🚫 file gone from Telegram",
        "SELECT {cols} FROM message_files WHERE {chat} AND status = 'gone'",
    ),
    "pending": ("State", "⏳ pending download", "SELECT {cols} FROM message_files WHERE {chat} AND status = 'pending'"),
    "direct": ("Source", "✍️ written directly", "SELECT {cols} FROM message_facts WHERE {chat} AND forwarded = 0"),
    # its text, its preview's, translated on this PC: words in the index's `translation` column (45-TRANSLATION)
    "translated": (
        "State",
        "🌐 translated",
        "SELECT {cols} FROM message_text_kinds WHERE kind = 'translation' AND {chat}",
    ),
    # added from a Telegram Desktop export (D233): the message the archive lacked, an event naming the export (a
    # small table: its versions' source, `export`, would be read for every message of the chat)
    "imported": (
        "Source",
        "📦 from an export",
        "SELECT {cols} FROM message_events WHERE {chat} AND event = 'imported'",
    ),
}


def _template(key: str) -> str | None:
    if key in FIXED:
        return FIXED[key][2]
    kind, _, value = key.partition(":")
    if kind == "from" and value.lstrip("-").isdigit():
        return f"SELECT {{cols}} FROM message_facts WHERE {{chat}} AND origin_chat = {int(value)}"
    if kind == "from-user" and value.isdigit():
        return f"SELECT {{cols}} FROM message_facts WHERE {{chat}} AND origin_user = {int(value)}"
    if kind == "hashtag" and value:
        # A joined message carries the hashtags of all its parts: the other members of a manual block, and the
        # messages sent with a tagged one (same second, same sender: an automatic group) come along.
        safe = value.lower().replace("'", "''").replace("{", "{{").replace("}", "}}")
        tagged = f"SELECT chat_id, message_id FROM message_facts WHERE {{chat}} AND instr(hashtags, ',{safe},') > 0"
        return (
            f"{tagged.replace('chat_id, message_id', '{cols}', 1)} "
            f"UNION SELECT {{cols}} FROM block_members WHERE {{chat}} AND block_id IN (SELECT block_id FROM "
            f"block_members WHERE (chat_id, message_id) IN ({tagged})) "
            f"UNION SELECT {{cols}} FROM messages WHERE {{chat}} AND (chat_id, date, sender_id) IN (SELECT chat_id, "
            f"date, sender_id FROM messages WHERE (chat_id, message_id) IN ({tagged}))"
        )
    if kind == "tag" and value:
        safe = normalize(value).replace("'", "''").replace("{", "{{").replace("}", "}}")
        return f"SELECT {{cols}} FROM message_tags WHERE {{chat}} AND tag = '{safe}'"
    if kind == "from-name" and value:
        safe = value.replace("'", "''").replace("{", "{{").replace("}", "}}")
        return f"SELECT {{cols}} FROM message_facts WHERE {{chat}} AND origin_name = '{safe}'"
    if kind == "folder" and folder_of(value):
        safe = folder_of(value).lower().replace("'", "''").replace("{", "{{").replace("}", "}}")
        return (  # the folder itself and every folder under it, in any case (Windows' names are)
            f"SELECT {{cols}} FROM message_facts WHERE {{chat}} AND (instr(lower(source_tags), ',folder:{safe},') > 0 "
            f"OR instr(lower(source_tags), ',folder:{safe}/') > 0)"
        )
    return None


def folder_of(value: str) -> str:
    """A folder as typed to the form its tag holds: forward slashes, none at either end, no empty parts."""
    return "/".join(part.strip() for part in value.replace("\\", "/").split("/") if part.strip())


def source_tags(marked: str) -> list[str]:
    """',folder:a/b,list:x,' -> its tags, in order."""
    return [t for t in marked.strip(",").split(",") if t]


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
    mine: dict[str, int] = {}
    for message_id, tag in db.execute("SELECT message_id, tag FROM message_tags WHERE chat_id = ?", [chat_id]):
        if narrowed is None or message_id in narrowed:
            mine[tag] = mine.get(tag, 0) + 1
    for tag, n in sorted(mine.items(), key=lambda item: (-item[1], item[0])):  # the user's own first
        found.append({"key": f"tag:{tag}", "section": "My tags", "label": f"{CUSTOM_ICON} {tag}", "count": n})
    for key, (section, label, _) in FIXED.items():
        ids = sets[key] if narrowed is None else sets[key] & narrowed
        found.append({"key": key, "section": section, "label": label, "count": len(ids)})
    rows = db.execute(
        "SELECT message_id, origin_chat, origin_user, origin_name FROM message_facts "
        "WHERE chat_id = ? AND forwarded = 1",
        [chat_id],
    ).fetchall()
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
    for message_id, marked in db.execute(
        "SELECT message_id, hashtags FROM message_facts WHERE chat_id = ? AND hashtags != ''", [chat_id]
    ):
        if narrowed is not None and message_id not in narrowed:
            continue
        for tag in marked.strip(",").split(","):
            hashtags[tag] = hashtags.get(tag, 0) + 1
    for tag, n in sorted(hashtags.items(), key=lambda item: (-item[1], item[0])):
        found.append({"key": f"hashtag:{tag}", "section": "Hashtags", "label": f"#{tag}", "count": n})
    folders: dict[str, int] = {}  # each folder with everything under it, as `folder:` finds it (D231)
    for message_id, marked in db.execute(
        "SELECT message_id, source_tags FROM message_facts WHERE chat_id = ? AND source_tags != ''", [chat_id]
    ):
        if narrowed is not None and message_id not in narrowed:
            continue
        parents = {
            "/".join(parts[:depth])
            for tag in source_tags(marked)
            if tag.startswith("folder:")
            for parts in [tag.removeprefix("folder:").split("/")]
            for depth in range(1, len(parts) + 1)
        }
        for folder in parents:
            folders[folder] = folders.get(folder, 0) + 1
    for folder, n in sorted(folders.items(), key=lambda item: item[0].lower()):  # as a tree: a folder, then its own
        found.append(
            {"key": f"folder:{folder}", "section": "Folders", "label": label_of(f"folder:{folder}"), "count": n}
        )
    return found


CUSTOM_ICON = "🏷"
FOLDER_ICON = "📁"


def normalize(name: str | None) -> str:
    """A tag as typed to its stored form: no leading '#', lower case, spaces as '_', no commas (filters are
    comma-separated in links), at most 64 characters."""
    return "_".join((name or "").replace(",", " ").strip().lstrip("#").lower().split())[:64]


def label_of(key: str) -> str:
    """'🎬 video', '#cats', '🏷 later': how a tag key reads on a card."""
    if key in FIXED:
        return FIXED[key][1]
    kind, _, value = key.partition(":")
    if kind == "hashtag":
        return f"#{value}"
    if kind == "tag":
        return f"{CUSTOM_ICON} {value}"
    if kind == "folder":
        return f"{FOLDER_ICON} {value}"
    return key


def of_messages(db: sqlite3.Connection, chat_id: int) -> dict[int, list[str]]:
    """The tag keys each message of the chat carries, for the chips on its card: the user's own tags, its hashtags,
    then every fixed filter it matches (in the sidebar's order)."""
    found: dict[int, list[str]] = {}
    for message_id, tag in db.execute(
        "SELECT message_id, tag FROM message_tags WHERE chat_id = ? ORDER BY tag", [chat_id]
    ):
        found.setdefault(message_id, []).append(f"tag:{tag}")
    for message_id, marked in db.execute(
        "SELECT message_id, hashtags FROM message_facts WHERE chat_id = ? AND hashtags != ''", [chat_id]
    ):
        found.setdefault(message_id, []).extend(f"hashtag:{t}" for t in marked.strip(",").split(",") if t)
    for message_id, marked in db.execute(
        "SELECT message_id, source_tags FROM message_facts WHERE chat_id = ? AND source_tags != ''", [chat_id]
    ):
        found.setdefault(message_id, []).extend(t for t in source_tags(marked) if t.startswith("folder:"))
    for key in FIXED:
        for message_id in members(db, chat_id, key):
            found.setdefault(message_id, []).append(key)
    return found


def set_custom(db: sqlite3.Connection, chat_id: int, message_id: int, name: str, add: bool, how: str = "viewer") -> str:
    """Add or remove one of the user's own tags on a message (the caller commits); returns the stored name."""
    tag = normalize(name)
    if not tag:
        raise ValueError("a tag needs a name")
    if (
        db.execute("SELECT 1 FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)).fetchone()
        is None
    ):
        raise ValueError("no such message in the archive")
    from kept.store import ids

    item_id = ids.item(db, chat_id, message_id)  # the overlay's own key (D111)
    last = db.execute(
        "SELECT added FROM overlay_message_tags WHERE item_id = ? AND tag = ? ORDER BY id DESC LIMIT 1", (item_id, tag)
    ).fetchone()
    if bool(last and last[0]) == add:
        return tag  # already so
    db.execute(
        "INSERT INTO overlay_message_tags (item_id, tag, added, at, how) VALUES (?, ?, ?, datetime('now'), ?)",
        (item_id, tag, int(add), how),
    )
    return tag


def names(db: sqlite3.Connection) -> list[str]:
    """Tag names to suggest when adding one: the user's own (most used first), then the hashtags of every chat."""
    used: dict[str, int] = {}
    for (tag,) in db.execute("SELECT tag FROM message_tags"):
        used[tag] = used.get(tag, 0) + 1
    seen: dict[str, int] = {}
    for (marked,) in db.execute("SELECT hashtags FROM message_facts WHERE hashtags != ''"):
        for tag in marked.strip(",").split(","):
            if tag and tag not in used:
                seen[tag] = seen.get(tag, 0) + 1

    def by_use(found: dict[str, int]) -> list[str]:
        return [t for t, _ in sorted(found.items(), key=lambda item: (-item[1], item[0]))]

    return by_use(used) + by_use(seen)


def parse(text: str | None) -> list[str]:
    """'video,from:-100123' -> known tag keys, in order, without duplicates."""
    keys = [k.strip() for k in (text or "").split(",") if k.strip()]
    return list(dict.fromkeys(k for k in keys if tag_sql(k)))
