"""Capturing more about the links in a message, through Telegram only (the sites see nothing).

Per message, during sync:
1. **Instant View** of a preview that has one (`instant_view_version > 0`): `getWebPageInstantView`.
2. **A preview that was not loaded:** the message has a link but no preview: `getLinkPreview` on the link.
3. **Mirrors** (settings `[[links.mirrors]]`, FixupX for x.com by default): the preview of the mirror URL
   (Telegram fetches it) and its Instant View; with `refresh_original`, also Telegram's current preview of the
   original link, which may have gained a video since the message was sent.
Every attempt is a row in `link_captures` (ok, unavailable = Telegram has nothing, error = retried next run).
Files found in what was captured are queued in `message_files` (roles `instant_view.*`, `mirror_preview.*`, ...)
and downloaded with the message's own media. A link already captured ok, or found unavailable, is not asked again.
"""

import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from . import files
from .render import bare_url_entities
from .settings import DEFAULT_MIRRORS, MirrorRule
from .tdjson import TdClient, TdError
from .throttle import Throttle

log = logging.getLogger("tg_sync.links")



def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mirrors_of(url: str, rules: tuple[MirrorRule, ...]) -> list[tuple[MirrorRule, str]]:
    """(rule, mirror URL) for every configured mirror whose pattern matches the URL."""
    found = []
    for rule in rules:
        match = re.match(rule.match, url, re.IGNORECASE)
        if match:
            try:
                found.append((rule, rule.mirror.format(**match.groupdict())))
            except (KeyError, IndexError) as e:
                log.warning("mirror rule %s: template needs a group the pattern does not have: %s", rule.name, e)
    return found


def mirror_of(url: str, rules: tuple[MirrorRule, ...] = DEFAULT_MIRRORS) -> str | None:
    """The first mirror URL for this link, else None."""
    found = mirrors_of(url, rules)
    return found[0][1] if found else None


def _utf16_slice(text: str, offset: int, length: int) -> str:
    units = text.encode("utf-16-le")
    return units[2 * offset:2 * (offset + length)].decode("utf-16-le", errors="replace")


def urls_of(message: dict[str, Any]) -> list[str]:
    """Links in the message: its preview's URL, then URLs and text links in the text or caption, in order."""
    content = message.get("content") or {}
    found: list[str] = []
    preview_url = (content.get("link_preview") or {}).get("url")
    if preview_url:
        found.append(preview_url)
    for key in ("text", "caption"):
        formatted = content.get(key) or {}
        text = formatted.get("text") or ""
        marked = list(formatted.get("entities") or [])
        for entity in marked + bare_url_entities(text, marked):  # unmarked addresses count too
            kind = (entity.get("type") or {}).get("@type")
            if kind == "textEntityTypeUrl":
                url = _utf16_slice(text, entity.get("offset", 0), entity.get("length", 0))
                found.append(url if "://" in url else "https://" + url)
            elif kind == "textEntityTypeTextUrl":
                found.append(entity["type"].get("url", ""))
    return list(dict.fromkeys(u for u in found if u))


def _settled(db: sqlite3.Connection, url: str, kind: str) -> bool:
    """Already captured ok, or known to be unavailable: do not ask Telegram again."""
    return db.execute("SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status IN ('ok', 'unavailable') "
                      "LIMIT 1", (url, kind)).fetchone() is not None


def _record(db: sqlite3.Connection, message: dict[str, Any], url: str, kind: str, source_url: str, status: str,
            detail: str = "", raw: dict[str, Any] | None = None) -> None:
    db.execute("INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, "
               "raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (message["chat_id"], message["id"], url, kind, source_url, _now(), status, detail,
                json.dumps(raw, ensure_ascii=False) if raw is not None else None))


def _queue_files(db: sqlite3.Connection, message: dict[str, Any], obj: Any, role_prefix: str) -> int:
    queued = 0
    for ref in files.files_in(obj, role_prefix):
        cursor = db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at, remote_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET tdlib_file_id = excluded.tdlib_file_id, "
            "remote_id = excluded.remote_id "
            "WHERE message_files.status != 'stored'",
            (message["chat_id"], message["id"], ref.unique_id, ref.role, ref.size, ref.mime, ref.file_id, _now(), ref.remote_id))
        queued += cursor.rowcount
    return queued


def _ask(td: TdClient, throttle: Throttle, request: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    """(status, detail, answer) for one capture request."""
    try:
        return "ok", "", throttle.request(td, request, expected_errors=frozenset({404}))
    except TdError as e:
        status = "unavailable" if e.code == 404 else "error"
        return status, f"{e.code} {e.message}", None


def _instant_view(td, throttle, db, message, url: str, source_url: str, role: str) -> dict[str, int]:
    if _settled(db, url, "instant_view"):
        return {}
    status, detail, page = _ask(td, throttle, {"@type": "getWebPageInstantView", "url": url, "only_local": False})
    _record(db, message, url, "instant_view", source_url, status, detail, page)
    queued = _queue_files(db, message, page.get("blocks"), role) if page else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"instant_view_{status}": 1, "files_found": queued}


def _preview(td, throttle, db, message, url: str, kind: str, source_url: str,
             note: str = "") -> tuple[dict[str, int], dict | None]:
    if _settled(db, url, kind):
        return {}, None
    length = len(url.encode("utf-16-le")) // 2
    text = {"@type": "formattedText", "text": url, "entities": [
        {"@type": "textEntity", "offset": 0, "length": length, "type": {"@type": "textEntityTypeUrl"}}]}
    status, detail, preview = _ask(td, throttle, {"@type": "getLinkPreview", "text": text,
                                                 "link_preview_options": None})
    _record(db, message, url, kind, source_url, status, detail or note, preview)
    queued = _queue_files(db, message, preview, kind) if preview else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"{kind}_{status}": 1, "files_found": queued}, preview


def capture(td: TdClient, db: sqlite3.Connection, message: dict[str, Any], throttle: Throttle,
            rules: tuple[MirrorRule, ...] = DEFAULT_MIRRORS) -> dict[str, int]:
    """Capture what Telegram can tell about the message's links. Returns counters for progress. Caller commits."""
    counts: dict[str, int] = {}

    def add(more: dict[str, int]) -> None:
        for key, value in more.items():
            counts[key] = counts.get(key, 0) + value

    content = message.get("content") or {}
    preview = content.get("link_preview")
    # Only text messages can show a link preview (captions of media never do), and not when the sender turned it off.
    can_have_preview = (content.get("@type") == "messageText" and
                        not (content.get("link_preview_options") or {}).get("is_disabled"))
    if preview and preview.get("instant_view_version") and preview.get("url"):
        add(_instant_view(td, throttle, db, message, preview["url"], preview["url"], "instant_view"))

    for url in urls_of(message):
        if not preview and can_have_preview:  # a link without a preview: ask Telegram to build one
            more, built = _preview(td, throttle, db, message, url, "link_preview", url)
            add(more)
            if built and built.get("instant_view_version"):
                add(_instant_view(td, throttle, db, message, built.get("url") or url, url, "instant_view"))
            preview = preview or built
        for rule, mirror in mirrors_of(url, rules):
            more, built = _preview(td, throttle, db, message, mirror, "mirror_preview", url, note=rule.name)
            add(more)
            if built and built.get("instant_view_version"):
                add(_instant_view(td, throttle, db, message, built.get("url") or mirror, url,
                                  "mirror_preview.instant_view"))
            if rule.refresh_original and can_have_preview and preview is not None and preview is not built:
                # Telegram's preview as it is now: it may have gained a video since the message was sent
                more, _ = _preview(td, throttle, db, message, url, "link_preview", url, note="refreshed")
                add(more)
    return counts
