"""Capturing more about the links in a message, through Telegram only (the sites see nothing).

Per message, during sync:
1. **Instant View** of a preview that has one (`instant_view_version > 0`): `getWebPageInstantView`.
2. **A preview that was not loaded:** the message has a link but no preview: `getLinkPreview` on the link.
3. **Mirrors** (settings `[[links.mirrors]]`, FixupX for x.com by default): the preview of the mirror URL
   (Telegram fetches it) and its Instant View; with `refresh_original`, also Telegram's current preview of the
   original link, which may have gained a video since the message was sent. A mirror can be a t.me/iv link: the
   page as an Instant View built with our own template (D098).
4. **A link to a Telegram post** (`t.me/<channel>/<id>`, `t.me/c/<chat>/<id>`): the post itself through
   `getMessageLinkInfo`, whatever the message's preview settings (such previews are often off, or 404). Kind
   `message_link`; its media is queued as `linked_message.*`. A post the account cannot see is "unavailable".
Links are asked about clean (clean_url): share trackers such as `?s=52&t=…` on x.com or any query on Instagram
make Telegram answer 404 or an old cached preview, where the clean link gets a fresh one with the video. Telegram's
own preview is asked for the link as shared too: that old cached preview may be all that is left of a deleted post.
A post a previewer (FixupX) has nothing for is deleted: none of its links are asked about again (_gone).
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
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from kept.sources.telegram import files
from kept.store import tags
from kept.viewer.render import bare_url_entities
from kept.core.settings import DEFAULT_MIRRORS, LinkSettings, MirrorRule
from kept.sources.telegram.tdjson import TdClient, TdError
from kept.core.throttle import Throttle

log = logging.getLogger("kept.links")



def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Query parameters that only say who shared a link and where from; anywhere.
TRACKERS = re.compile(r"^(utm_\w+|fbclid|gclid|yclid|dclid|msclkid|mc_cid|mc_eid|igsh|igshid|si|mibextid|ref_src|"
                      r"ref_url|share_id|feature|pp)$", re.IGNORECASE)
# Hosts whose post links need no query at all: x.com's ?s=…&t=… are share trackers too, and Instagram's share tag
# takes a new name every so often (igsh, then bqrl=…, fqnt=…).
INSTAGRAM_HOSTS = ("instagram.com", "uuinstagram.com", "kkinstagram.com", "vxinstagram.com", "ddinstagram.com")
NO_QUERY_HOSTS = tags.SITES["twitter"] + INSTAGRAM_HOSTS


def clean_url(url: str) -> str:
    """The link without share trackers and without a fragment: what Telegram is asked about."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("mobile.").removeprefix("m.")
    if host in NO_QUERY_HOSTS:
        query = ""
    else:
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKERS.match(k)])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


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


MESSAGE_LINK = re.compile(r"^https?://(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/(?:s/)?"
                          r"(?:c/\d+|[A-Za-z][A-Za-z0-9_]{3,})(?:/\d+){1,2}/?(?:[?#].*)?$", re.IGNORECASE)


def is_message_link(url: str) -> bool:
    """A link to one Telegram post: t.me/<username>/<id>, t.me/c/<chat>/<id>, with a topic id or not."""
    return bool(MESSAGE_LINK.match(url))


# FxEmbed's hosts build a preview for any post that exists: none there means the post was deleted (or its account
# went private or was suspended). Mirrors are such previewers by definition.
PREVIEWERS = ("fixupx.com", "fxtwitter.com")


def on_previewer(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.") in PREVIEWERS


def is_instant_view_link(url: str) -> bool:
    """A t.me/iv link: a page as an Instant View built with a template (D098)."""
    parts = urlsplit(url)
    return (parts.hostname or "").lower() == "t.me" and parts.path.rstrip("/") == "/iv"


def tells_deleted(mirror: str) -> bool:
    """Whether a mirror having nothing means the post is gone. Not a template's Instant View: it has none when one of
    the page's pictures cannot be fetched (NO_MEDIA_FOUND), the page itself still there."""
    return not is_instant_view_link(mirror)


def _gone(db: sqlite3.Connection, url: str, rules: tuple[MirrorRule, ...]) -> bool:
    """A previewer had nothing for this post when last asked: it is gone for good, nothing more is asked about it."""
    asked = [(mirror, "mirror_preview") for _, mirror in mirrors_of(url, rules) if tells_deleted(mirror)]
    if on_previewer(url):
        asked.append((url, "link_preview"))
    for target, kind in asked:
        last = db.execute("SELECT status FROM link_captures WHERE url = ? AND kind = ? ORDER BY id DESC LIMIT 1",
                          (target, kind)).fetchone()
        if last is not None and last[0] == "unavailable":
            return True
    return False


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


def _timed_out_before(db: sqlite3.Connection, url: str, kind: str) -> bool:
    return db.execute("SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status = 'error' AND "
                      "detail LIKE '%timeout%' LIMIT 1", (url, kind)).fetchone() is not None


def _preview(td, throttle, db, message, url: str, kind: str, source_url: str,
             note: str = "", force: bool = False) -> tuple[dict[str, int], dict | None]:
    if not force and _settled(db, url, kind):
        return {}, None
    length = len(url.encode("utf-16-le")) // 2
    text = {"@type": "formattedText", "text": url, "entities": [
        {"@type": "textEntity", "offset": 0, "length": length, "type": {"@type": "textEntityTypeUrl"}}]}
    status, detail, preview = _ask(td, throttle, {"@type": "getLinkPreview", "text": text,
                                                 "link_preview_options": None})
    if status == "error" and "timeout" in detail.lower() and _timed_out_before(db, url, kind):
        # Telegram's server waited 120 s for the site twice (Instagram does not answer it): settled, not retried
        status, detail = "unavailable", "the site does not answer Telegram (timed out twice)"
    _record(db, message, url, kind, source_url, status, detail or note, preview)
    queued = _queue_files(db, message, preview, kind) if preview else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"{kind}_{status}": 1, "files_found": queued}, preview


def refresh_preview(td: TdClient, throttle: Throttle, db: sqlite3.Connection, message: dict[str, Any],
                    url: str) -> dict | None:
    """Telegram's preview of `url` as it is now, asked even when one was captured before, its files queued: the
    message's own preview lost a file (D054). None when Telegram has none."""
    _, preview = _preview(td, throttle, db, message, url, "link_preview", clean_url(url), note="rebuilt", force=True)
    return preview


def _message_link(td, throttle, db, message, url: str) -> dict[str, int]:
    """The linked post as Telegram has it now, with its chat's title (TDLib has just loaded the chat)."""
    if _settled(db, url, "message_link"):
        return {}
    status, detail, info = _ask(td, throttle, {"@type": "getMessageLinkInfo", "url": url.replace("/s/", "/", 1)})
    linked = (info or {}).get("message")
    if status == "ok" and not linked:  # a private chat the account is not in, or a deleted post
        status, detail = "unavailable", "the account cannot see this post"
    if linked:
        try:
            chat = throttle.request(td, {"@type": "getChat", "chat_id": info["chat_id"]})
            info["tgsync_chat_title"] = chat.get("title", "")
        except TdError as e:
            log.debug("getChat %s for a linked post: %s", info.get("chat_id"), e.message)
    _record(db, message, url, "message_link", url, status, detail, info if linked else None)
    queued = _queue_files(db, message, linked.get("content"), "linked_message") if linked else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"message_link_{status}": 1, "files_found": queued}


NO_LANGUAGE = ("zxx", "und", "qme", "qam", "qct", "qht", "qst")  # X: no text, undetermined, media, mentions...
CYRILLIC = re.compile(r"[\u0400-\u04ff]")
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]")
NOT_RUSSIAN = re.compile(r"[іїєґўІЇЄҐЎ]")  # letters of Ukrainian and Belarusian that Russian has not


def reads_as_russian(text: str) -> bool:
    """Most of the letters are Cyrillic, and none only Ukrainian or Belarusian have."""
    cyrillic, latin = len(CYRILLIC.findall(text)), len(LATIN.findall(text))
    return cyrillic >= 10 and cyrillic > 2 * latin and not NOT_RUSSIAN.search(text)


def needs_translation(db: sqlite3.Connection, message: dict[str, Any], url: str, language: str) -> bool:
    """Whether the linked post is worth translating into `language`: X's own language for it when FxEmbed told us
    (threads.language_of), else, for Russian, its text as Telegram previewed it does not already read as Russian."""
    from kept.sources.x import threads
    said = threads.language_of(db, url)
    if said:
        return said.lower().split("-")[0] != language and said.lower() not in NO_LANGUAGE
    if language != "ru":
        return True  # no way to tell without X's answer: ask
    texts = [((message.get("content") or {}).get("link_preview") or {})]
    texts += [json.loads(r[0]) for r in db.execute(
        "SELECT raw FROM link_captures WHERE source_url = ? AND kind = 'mirror_preview' AND status = 'ok' AND "
        "raw IS NOT NULL", (url,))]
    words = " ".join(f"{p.get('title') or ''} {(p.get('description') or {}).get('text') or ''}" for p in texts)
    return not reads_as_russian(words)


def fx_urls(url: str, rules: tuple[MirrorRule, ...]) -> list[str]:
    """The post on FxEmbed's hosts: its mirrors there, or the link itself when it is one already."""
    found = [mirror for _, mirror in mirrors_of(url, rules) if on_previewer(mirror)]
    return found + ([url.rstrip("/")] if on_previewer(url) and "/status/" in url else [])


def capture(td: TdClient, db: sqlite3.Connection, message: dict[str, Any], throttle: Throttle,
            rules: tuple[MirrorRule, ...] = DEFAULT_MIRRORS, options: LinkSettings | None = None,
            transcript_sources: tuple[str, ...] = ()) -> dict[str, int]:
    """Capture what Telegram can tell about the message's links. Returns counters for progress. Caller commits."""
    options = options or LinkSettings(mirrors=rules)
    counts: dict[str, int] = {}

    def add(more: dict[str, int]) -> None:
        for key, value in more.items():
            counts[key] = counts.get(key, 0) + value

    content = message.get("content") or {}
    preview = content.get("link_preview")
    # Only text messages can show a link preview (captions of media never do), and not when the sender turned it off;
    # with hidden_previews the others are asked too (once), to archive what the link is (Q39)
    can_have_preview = (content.get("@type") == "messageText" and
                        not (content.get("link_preview_options") or {}).get("is_disabled"))
    ask_preview = can_have_preview or options.hidden_previews
    if preview and preview.get("instant_view_version") and preview.get("url"):
        add(_instant_view(td, throttle, db, message, preview["url"], preview["url"], "instant_view"))
    own_url = clean_url(preview["url"]) if preview and preview.get("url") else ""  # the link it shows already

    for written in urls_of(message):
        url = clean_url(written)
        if is_message_link(url):  # a Telegram post: the post itself says more than any preview
            add(_message_link(td, throttle, db, message, url))
            continue
        if _gone(db, url, rules):  # deleted: retrying cannot bring it back
            continue
        # Telegram's preview: of the clean link, and of the link as shared, which may still get Telegram's older
        # cached preview (all that is left of a deleted post)
        both = list(dict.fromkeys((url, written)))
        if ask_preview and url != own_url:  # every link its own preview and Instant View (Q93), not only the first
            for asked in both:
                more, built = _preview(td, throttle, db, message, asked, "link_preview", url)
                add(more)
                if built and built.get("instant_view_version"):
                    add(_instant_view(td, throttle, db, message, built.get("url") or asked, url, "instant_view"))
                preview = preview or built
        for rule, mirror in mirrors_of(url, rules):
            more, built = _preview(td, throttle, db, message, mirror, "mirror_preview", url, note=rule.name)
            add(more)
            if built and built.get("instant_view_version"):
                add(_instant_view(td, throttle, db, message, built.get("url") or mirror, url,
                                  "mirror_preview.instant_view"))
            if rule.refresh_original and can_have_preview and preview is not None and preview is not built:
                # Telegram's preview as it is now: it may have gained a video since the message was sent
                for asked in both:
                    more, _ = _preview(td, throttle, db, message, asked, "link_preview", url, note="refreshed")
                    add(more)
        from kept.sources.x import threads, xcaptions  # lazily: they use this module's helpers
        caption_order = tuple(s for s in transcript_sources if s in ("fxembed", "x"))  # the user's order (Q65)
        more, answer = threads.capture(td, db, message, url, throttle, options,  # an X post: its thread
                                       with_captions="fxembed" in caption_order)
        add(more)
        if caption_order and threads.post_id(url):  # X's own captions of its video
            add(xcaptions.capture(db, message, url, throttle, answer, order=caption_order))
        for post in fx_urls(url, rules):  # FxEmbed translates: one tab per language (kind translation)
            for language in options.translations:
                if not needs_translation(db, message, url, language.language):
                    continue
                more, _ = _preview(td, throttle, db, message, f"{post}/{language.language}", "translation", url,
                                   note=language.label)
                add(more)
    return counts
