"""Generated tags: named sets of messages in a chat, for quick filters in the viewer.

Each tag is a query returning message ids of one chat. Fixed tags cover content (video, photo, link preview,
Instant View) and state (edited, deleted, download failed or pending); source tags are made per forward origin
(`from:<chat id>`, `from-user:<user id>`, `from-name:<hidden sender>`) plus `direct` for messages written in the
chat itself. The user's own tags (overlay) can join later as another kind of tag with the same shape.
"""

import sqlite3
from typing import Any

# key: (section, label, SQL selecting message_id; every ? is the chat id)
FIXED: dict[str, tuple[str, str, str]] = {
    "video": ("Content", "🎬 video",
              "SELECT message_id FROM latest_versions WHERE chat_id = ? AND content_type IN ('messageVideo', "
              "'messageAnimation', 'messageVideoNote') UNION SELECT message_id FROM message_files WHERE chat_id = ? "
              "AND role LIKE '%video%'"),
    "photo": ("Content", "🖼 photo",
              "SELECT message_id FROM latest_versions WHERE chat_id = ? AND content_type = 'messagePhoto' "
              "UNION SELECT message_id FROM message_files WHERE chat_id = ? AND role LIKE '%photo%'"),
    "preview": ("Content", "🔗 link preview",
                "SELECT message_id FROM latest_versions WHERE chat_id = ? AND "
                "json_extract(raw, '$.content.link_preview') IS NOT NULL UNION SELECT message_id FROM link_captures "
                "WHERE chat_id = ? AND kind IN ('link_preview', 'mirror_preview') AND status = 'ok'"),
    "iv": ("Content", "📖 Instant View",
           "SELECT message_id FROM link_captures WHERE chat_id = ? AND kind = 'instant_view' AND status = 'ok'"),
    "edited": ("State", "✏️ edited",
               "SELECT message_id FROM message_versions WHERE chat_id = ? GROUP BY message_id HAVING count(*) > 1"),
    "deleted": ("State", "🗑 deleted in Telegram",
                "SELECT message_id FROM message_events WHERE chat_id = ? AND event IN ('deleted', 'deleted_by_cleanup')"),
    "failed": ("State", "⚠ download failed",
               "SELECT message_id FROM message_files WHERE chat_id = ? AND status = 'failed'"),
    "pending": ("State", "⏳ pending download",
                "SELECT message_id FROM message_files WHERE chat_id = ? AND status = 'pending'"),
    "direct": ("Source", "✍️ written directly",
               "SELECT message_id FROM latest_versions WHERE chat_id = ? AND json_extract(raw, '$.forward_info') IS NULL"),
}

ORIGIN = "json_extract(raw, '$.forward_info.origin')"


def tag_sql(key: str) -> tuple[str, int] | None:
    """(SQL selecting message ids, how many chat-id parameters it takes), or None for an unknown tag."""
    if key in FIXED:
        sql = FIXED[key][2]
        return sql, sql.count("?")
    kind, _, value = key.partition(":")
    if kind == "from" and value.lstrip("-").isdigit():
        return (f"SELECT message_id FROM latest_versions WHERE chat_id = ? AND "
                f"(json_extract(raw, '$.forward_info.origin.chat_id') = {int(value)} OR "
                f"json_extract(raw, '$.forward_info.origin.sender_chat_id') = {int(value)})"), 1
    if kind == "from-user" and value.isdigit():
        return (f"SELECT message_id FROM latest_versions WHERE chat_id = ? AND "
                f"json_extract(raw, '$.forward_info.origin.sender_user_id') = {int(value)}"), 1
    if kind == "from-name" and value:
        safe = value.replace("'", "''")
        return (f"SELECT message_id FROM latest_versions WHERE chat_id = ? AND "
                f"json_extract(raw, '$.forward_info.origin.sender_name') = '{safe}'"), 1
    return None


def filter_sql(keys: list[str], chat_id: int, column: str = "l.message_id") -> tuple[str, list[Any]]:
    """' AND column IN (...) AND ...' for every known tag (all must match), and its parameters."""
    sql, args = "", []
    for key in keys:
        found = tag_sql(key)
        if found:
            sql += f" AND {column} IN ({found[0]})"
            args += [chat_id] * found[1]
    return sql, args


def counts(db: sqlite3.Connection, chat_id: int, active: list[str]) -> list[dict[str, Any]]:
    """Every tag with its count within the current filter: fixed ones, then one per forward origin."""
    narrow, narrow_args = filter_sql(active, chat_id, "message_id")
    found = []
    for key, (section, label, _) in FIXED.items():
        sql, n = tag_sql(key)
        total = db.execute(f"SELECT count(DISTINCT message_id) FROM ({sql}) WHERE 1 = 1{narrow}",
                           [chat_id] * n + narrow_args).fetchone()[0]
        found.append({"key": key, "section": section, "label": label, "count": total})
    origins = db.execute(
        f"SELECT json_extract({ORIGIN}, '$.\"@type\"') AS kind, coalesce(json_extract({ORIGIN}, '$.chat_id'), "
        f"json_extract({ORIGIN}, '$.sender_chat_id')) AS chat, json_extract({ORIGIN}, '$.sender_user_id') AS user, "
        f"json_extract({ORIGIN}, '$.sender_name') AS name, count(*) AS n FROM latest_versions "
        f"WHERE chat_id = ? AND json_extract(raw, '$.forward_info') IS NOT NULL{narrow} GROUP BY 1, 2, 3, 4 "
        f"ORDER BY n DESC", [chat_id] + narrow_args).fetchall()
    for kind, chat, user, name, n in origins:
        if chat is not None:
            key, who = f"from:{chat}", ("chat", chat)
        elif user is not None:
            key, who = f"from-user:{user}", ("user", user)
        elif name:
            key, who = f"from-name:{name}", ("name", name)
        else:
            continue
        found.append({"key": key, "section": "Source", "label": None, "who": who, "count": n})
    return found


def parse(text: str | None) -> list[str]:
    """'video,from:-100123' -> known tag keys, in order, without duplicates."""
    keys = [k.strip() for k in (text or "").split(",") if k.strip()]
    return list(dict.fromkeys(k for k in keys if tag_sql(k)))
