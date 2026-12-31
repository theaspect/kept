"""Capturing more about the links in a message, through Telegram only (the sites see nothing).

Per message, during sync:
1. **Instant View** of a preview that has one (`instant_view_version > 0`): `getWebPageInstantView`. A link to
   an article site (settings `links.articles`, telegra.ph by default: D117) gets it whatever the message shows. A
   page captured already with another message is copied to this one (its card links it; its files are in the
   archive under the same unique ids, not downloaded again).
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
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from kept.core.settings import DEFAULT_MIRRORS, LinkSettings, MirrorRule, Settings
from kept.core.throttle import Throttle
from kept.core.urls import clean_url, is_short, mirrors_of, on_previewer
from kept.sources.telegram import files
from kept.sources.telegram.tdjson import TdClient, TdError
from kept.store import captures, items

log = logging.getLogger("kept.links")


# An http(s) address in plain text, without the punctuation that usually ends a sentence after it.
BARE_URL = re.compile(r"https?://[^\s<>\"'«»]+[^\s<>\"'«».,;:!?)\]]")
LINK_ENTITIES = {
    "textEntityTypeUrl",
    "textEntityTypeTextUrl",
    "textEntityTypeEmailAddress",
    "textEntityTypeMention",
    "textEntityTypeMentionName",
    "textEntityTypeCode",
    "textEntityTypePre",
    "textEntityTypePreCode",
}


def bare_url_entities(text: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """URL entities for http(s) addresses Telegram left unmarked (some forwards have none), in UTF-16 offsets;
    none inside an existing link, mention or code."""
    taken = [
        (int(e.get("offset", 0)), int(e.get("offset", 0)) + int(e.get("length", 0)))
        for e in entities
        if (e.get("type") or {}).get("@type") in LINK_ENTITIES
    ]
    found = []
    for match in BARE_URL.finditer(text):
        start = len(text[: match.start()].encode("utf-16-le")) // 2
        length = len(match.group().encode("utf-16-le")) // 2
        if not any(start < end and start + length > begin for begin, end in taken):
            found.append(
                {"@type": "textEntity", "offset": start, "length": length, "type": {"@type": "textEntityTypeUrl"}}
            )
    return found


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _utf16_slice(text: str, offset: int, length: int) -> str:
    units = text.encode("utf-16-le")
    return units[2 * offset : 2 * (offset + length)].decode("utf-16-le", errors="replace")


def _formatted_urls(formatted: dict[str, Any]) -> list[str]:
    """The URLs and text links in a formatted text, unmarked addresses too, in order."""
    text = formatted.get("text") or ""
    marked = list(formatted.get("entities") or [])
    found = []
    for entity in marked + bare_url_entities(text, marked):  # unmarked addresses count too
        kind = (entity.get("type") or {}).get("@type")
        if kind == "textEntityTypeUrl":
            url = _utf16_slice(text, entity.get("offset", 0), entity.get("length", 0))
            found.append(url if "://" in url else "https://" + url)
        elif kind == "textEntityTypeTextUrl":
            found.append(entity["type"].get("url", ""))
    return found


def urls_of(message: dict[str, Any]) -> list[str]:
    """Links in the message: its preview's URL, then URLs and text links in the text or caption (or a rich
    message's blocks), in order."""
    content = message.get("content") or {}
    found: list[str] = []
    preview_url = (content.get("link_preview") or {}).get("url")
    if preview_url:
        found.append(preview_url)
    for key in ("text", "caption"):
        found += _formatted_urls(content.get(key) or {})
    if content.get("@type") == "messageRichMessage":  # a rich message's links (D199), in order
        found += _rich_urls(content.get("message"))
    return list(dict.fromkeys(u for u in found if u))


def followed(message: dict[str, Any], follow: str = "message") -> list[str]:
    """The links kept fetches for a message (D255): its own (urls_of), and with follow "previews" those in its link
    preview's description too; never deeper."""
    found = urls_of(message)
    if follow == "previews":
        description = ((message.get("content") or {}).get("link_preview") or {}).get("description") or {}
        found += _formatted_urls(description if isinstance(description, dict) else {})
    return list(dict.fromkeys(u for u in found if u))


def _rich_urls(value: Any) -> list[str]:
    """The links in a rich message's blocks: its URL texts and embedded pages."""
    if isinstance(value, list):
        return [u for v in value for u in _rich_urls(v)]
    if not isinstance(value, dict):
        return []
    kind = value.get("@type", "")
    own = [value.get("url") or ""] if kind in ("richTextUrl", "pageBlockEmbedded", "pageBlockEmbeddedPost") else []
    return own + [u for v in value.values() for u in _rich_urls(v)]


MESSAGE_LINK = re.compile(
    r"^https?://(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/(?:s/)?"
    r"(?:c/\d+|[A-Za-z][A-Za-z0-9_]{3,})(?:/\d+){1,2}/?(?:[?#].*)?$",
    re.IGNORECASE,
)


def is_message_link(url: str) -> bool:
    """A link to one Telegram post: t.me/<username>/<id>, t.me/c/<chat>/<id>, with a topic id or not."""
    return bool(MESSAGE_LINK.match(url))


def is_article(url: str, sites: tuple[str, ...]) -> bool:
    """A page of an article site (D117), not one of its files (telegra.ph/file/...: a picture)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.strip("/")
    return host in sites and bool(path) and not path.startswith("file/")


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
        last = db.execute(
            "SELECT status, detail FROM link_captures WHERE url = ? AND kind = ? ORDER BY id DESC LIMIT 1",
            (target, kind),
        ).fetchone()
        if last is not None and last[0] == "unavailable" and not captures.skipped(last[1]):
            return True
    return False


def short_target(db: sqlite3.Connection, url: str) -> str:
    """Where a short link (t.co) leads, as Telegram's preview of it says (display_url, without its scheme); "" when
    it is not short or Telegram's preview of it was not asked yet or named nothing."""
    if not is_short(url):
        return ""
    from kept.store import captures

    rows = db.execute(
        "SELECT * FROM link_captures WHERE url = ? AND kind = 'link_preview' AND status = 'ok' ORDER BY id DESC LIMIT 1",
        (url,),
    )
    found = [c["raw"] for c in captures.answers(db, rows) if c["raw"]]  # its answer from the page (D252)
    shown = (json.loads(found[0]).get("display_url") or "") if found else ""
    return clean_url(shown if "://" in shown else f"https://{shown}") if shown else ""


def _mirrors(db: sqlite3.Connection, url: str, rules: tuple[MirrorRule, ...]) -> list[tuple[MirrorRule, str]]:
    """The link's mirrors, and for a short link those of where it leads (t.co to an x.com post: FixupX)."""
    target = short_target(db, url)
    return mirrors_of(url, rules) + (mirrors_of(target, rules) if target else [])


def _queue_files(db: sqlite3.Connection, message: dict[str, Any], obj: Any, role_prefix: str) -> int:
    queued = 0
    for ref in files.files_in(obj, role_prefix):
        cursor = db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at, remote_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET tdlib_file_id = excluded.tdlib_file_id, "
            "remote_id = excluded.remote_id "
            "WHERE message_files.status != 'stored'",
            (
                message["chat_id"],
                message["id"],
                ref.unique_id,
                ref.role,
                ref.size,
                ref.mime,
                ref.file_id,
                _now(),
                ref.remote_id,
            ),
        )
        queued += cursor.rowcount
    return queued


def _ask(td: TdClient, throttle: Throttle, request: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    """(status, detail, answer) for one capture request."""
    try:
        return "ok", "", throttle.request(td, request, expected_errors=frozenset({404}))
    except TdError as e:
        status = "unavailable" if e.code == 404 else "error"
        return status, f"{e.code} {e.message}", None


def _instant_view(
    td: TdClient,
    throttle: Throttle,
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    source_url: str,
    role: str,
) -> dict[str, int]:
    if captures.settled(db, url, "instant_view"):
        return _same_page(db, message, url, source_url, role)
    status, detail, page = _ask(td, throttle, {"@type": "getWebPageInstantView", "url": url, "only_local": False})
    captures.record(db, message, url, "instant_view", source_url, status, detail, page)
    queued = _queue_files(db, message, page.get("blocks"), role) if page else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"instant_view_{status}": 1, "files_found": queued}


def _same_page(db: sqlite3.Connection, message: dict[str, Any], url: str, source_url: str, role: str) -> dict[str, int]:
    """A page captured already with another message: a copy for this one, so its card links the article too (the
    same article shared twice showed it once). Its files are queued for this message: the downloads find them in
    the archive by Telegram's permanent id (not downloaded again)."""
    if db.execute(
        "SELECT 1 FROM link_captures WHERE chat_id = ? AND message_id = ? AND url = ? AND "
        "kind = 'instant_view' AND status IN ('ok', 'unavailable') LIMIT 1",
        (message["chat_id"], message["id"], url),
    ).fetchone():
        return {}
    rows = db.execute(
        "SELECT * FROM link_captures WHERE url = ? AND kind = 'instant_view' AND status = 'ok' ORDER BY id DESC LIMIT 1",
        (url,),
    )
    found = [c for c in captures.answers(db, rows) if c["raw"]]  # the page's article (D252)
    if not found:  # settled as unavailable: nothing to copy
        return {}
    page = json.loads(found[0]["raw"])
    captures.record(
        db, message, url, "instant_view", source_url, "ok", f"the same page as capture {found[0]['id']}", page
    )
    queued = _queue_files(db, message, page.get("blocks"), role)
    db.commit()
    return {"instant_view_copied": 1, "files_found": queued}


def look_again(td: TdClient, throttle: Throttle, db: sqlite3.Connection, capture_id: int) -> dict[str, Any]:
    """An archived Instant View asked for again (Q133: when the user asks; an author may have edited the article).
    Telegram's server answers from its own copy of the page, which it keeps by a hash: unchanged, nothing is
    recorded; changed, a new capture beside the old one (both stay, the card shows the newest). Gone from Telegram,
    the archived copy stays and nothing is recorded."""
    row = db.execute(
        "SELECT * FROM link_captures WHERE id = ? AND kind = 'instant_view' AND status = 'ok'", (capture_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no archived Instant View {capture_id}")
    newest_rows = db.execute(
        "SELECT * FROM link_captures WHERE chat_id = ? AND message_id = ? AND url = ? AND "
        "kind = 'instant_view' AND status = 'ok' ORDER BY id DESC LIMIT 1",
        (row["chat_id"], row["message_id"], row["url"]),
    )
    newest_found = captures.answers(db, newest_rows)[0]  # its answer: the page's article now (D252)
    newest = (newest_found["id"], newest_found["raw"])
    status, detail, page = _ask(
        td, throttle, {"@type": "getWebPageInstantView", "url": row["url"], "only_local": False}
    )
    if page is None:
        return {
            "changed": False,
            "capture": newest[0],
            "said": f"Telegram has no Instant View of it now ({detail}): the archived copy stays",
        }
    before = json.loads(newest[1] or "{}")
    if _page_text(before) == _page_text(page):
        return {"changed": False, "capture": newest[0], "said": "unchanged since it was archived"}
    message = {"chat_id": row["chat_id"], "id": row["message_id"]}
    captures.record(
        db,
        message,
        row["url"],
        "instant_view",
        row["source_url"],
        "ok",
        f"looked at again: changed since capture {newest[0]}",
        page,
    )
    new_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    queued = _queue_files(db, message, page.get("blocks"), "instant_view")
    db.commit()
    return {
        "changed": True,
        "capture": new_id,
        "files_found": queued,
        "said": f"changed: a new version kept beside the old one{f', {queued} new files queued' if queued else ''}",
    }


def _page_text(page: dict[str, Any]) -> str:
    """What an Instant View says: its blocks, without TDLib's session-local file ids nor its view count."""

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in ("id", "local", "expected_size")}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    return json.dumps(strip(page.get("blocks") or []), sort_keys=True, ensure_ascii=False)


def _timed_out_before(db: sqlite3.Connection, url: str, kind: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status = 'error' AND "
            "detail LIKE '%timeout%' LIMIT 1",
            (url, kind),
        ).fetchone()
        is not None
    )


def preview_of(
    td: TdClient,
    throttle: Throttle,
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    kind: str,
    source_url: str,
    note: str = "",
    force: bool = False,
) -> tuple[dict[str, int], dict[str, Any] | None]:
    """Telegram's preview of an address, kept as a capture of `kind` for the message's link `source_url` (once: a
    settled one is not asked again unless forced). Counters, and the preview when there is one."""
    if not force and captures.settled(db, url, kind):
        return {}, None
    length = len(url.encode("utf-16-le")) // 2
    text = {
        "@type": "formattedText",
        "text": url,
        "entities": [{"@type": "textEntity", "offset": 0, "length": length, "type": {"@type": "textEntityTypeUrl"}}],
    }
    status, detail, preview = _ask(
        td, throttle, {"@type": "getLinkPreview", "text": text, "link_preview_options": None}
    )
    if status == "error" and "timeout" in detail.lower() and _timed_out_before(db, url, kind):
        # Telegram's server waited 120 s for the site twice (Instagram does not answer it): settled, not retried
        status, detail = "unavailable", "the site does not answer Telegram (timed out twice)"
    captures.record(db, message, url, kind, source_url, status, detail or note, preview)
    queued = _queue_files(db, message, preview, kind) if preview else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"{kind}_{status}": 1, "files_found": queued}, preview


def refresh_preview(
    td: TdClient, throttle: Throttle, db: sqlite3.Connection, message: dict[str, Any], url: str
) -> dict | None:
    """Telegram's preview of `url` as it is now, asked even when one was captured before, its files queued: the
    message's own preview lost a file (D054). None when Telegram has none."""
    _, preview = preview_of(td, throttle, db, message, url, "link_preview", clean_url(url), note="rebuilt", force=True)
    return preview


def _message_link(
    td: TdClient, throttle: Throttle, db: sqlite3.Connection, message: dict[str, Any], url: str
) -> dict[str, int]:
    """The linked post as Telegram has it now, with its chat's title (TDLib has just loaded the chat)."""
    if captures.settled(db, url, "message_link"):
        return {}
    status, detail, found = _ask(td, throttle, {"@type": "getMessageLinkInfo", "url": url.replace("/s/", "/", 1)})
    info = found or {}
    linked = info.get("message")
    if status == "ok" and not linked:  # a private chat the account is not in, or a deleted post
        status, detail = "unavailable", "the account cannot see this post"
    if linked:
        try:
            chat = throttle.request(td, {"@type": "getChat", "chat_id": info["chat_id"]})
            info["tgsync_chat_title"] = chat.get("title", "")
        except TdError as e:
            log.debug("getChat %s for a linked post: %s", info.get("chat_id"), e.message)
    captures.record(db, message, url, "message_link", url, status, detail, info if linked else None)
    queued = _queue_files(db, message, linked.get("content"), "linked_message") if linked else 0
    db.commit()  # before the next request: the viewer may want to write
    return {f"message_link_{status}": 1, "files_found": queued}


def capture(
    td: TdClient,
    db: sqlite3.Connection,
    message: dict[str, Any],
    throttle: Throttle,
    rules: tuple[MirrorRule, ...] = DEFAULT_MIRRORS,
    options: LinkSettings | None = None,
    transcript_sources: tuple[str, ...] = (),
) -> dict[str, int]:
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
    can_have_preview = content.get("@type") == "messageText" and not (content.get("link_preview_options") or {}).get(
        "is_disabled"
    )
    ask_preview = can_have_preview or options.hidden_previews
    if preview and preview.get("instant_view_version") and preview.get("url"):
        add(_instant_view(td, throttle, db, message, preview["url"], preview["url"], "instant_view"))
    own_url = clean_url(preview["url"]) if preview and preview.get("url") else ""  # the link it shows already

    for written in followed(message, options.follow):
        url = clean_url(written)
        if is_message_link(url):  # a Telegram post: the post itself says more than any preview
            add(_message_link(td, throttle, db, message, url))
            continue
        if _gone(db, url, rules):  # deleted: retrying cannot bring it back
            continue
        if is_article(url, options.articles):  # an article kept whole (D117): its Instant View, asked directly
            add(_instant_view(td, throttle, db, message, url, written, "instant_view"))
        # Telegram's preview: of the clean link, and of the link as shared, which may still get Telegram's older
        # cached preview (all that is left of a deleted post)
        both = list(dict.fromkeys((url, written)))
        if ask_preview and url != own_url:  # every link its own preview and Instant View (Q93), not only the first
            for asked in both:
                more, built = preview_of(td, throttle, db, message, asked, "link_preview", url)
                add(more)
                if built and built.get("instant_view_version"):
                    add(_instant_view(td, throttle, db, message, built.get("url") or asked, url, "instant_view"))
                preview = preview or built
        for rule, mirror in _mirrors(db, url, rules):  # a t.co link's target's too, its preview asked above
            more, built = preview_of(td, throttle, db, message, mirror, "mirror_preview", url, note=rule.name)
            add(more)
            if built and built.get("instant_view_version"):
                add(
                    _instant_view(
                        td, throttle, db, message, built.get("url") or mirror, url, "mirror_preview.instant_view"
                    )
                )
            if rule.refresh_original and can_have_preview and preview is not None and preview is not built:
                # Telegram's preview as it is now: it may have gained a video since the message was sent
                for asked in both:
                    more, _ = preview_of(td, throttle, db, message, asked, "link_preview", url, note="refreshed")
                    add(more)
        from kept.core import registry

        for capture_link in registry.services("capture-link"):  # what the modules capture of it (D101): X's
            add(capture_link(td, db, message, url, throttle, options, transcript_sources))
    return counts


class Asked:
    """What Telegram was asked about links and settled (captured, or unavailable), read once (1.6 s over 147,733
    captures, 2026-12-28): which messages still have a link to ask about, as `capture` asks. A pass over many chats
    reads it once and counts every chat by it, so a chat's share and the pass's whole are the same measure (the user:
    "total couls will alwasy be greater or equal to specific chat counts")."""

    def __init__(self, db: sqlite3.Connection, settings: Settings) -> None:
        self.settled: set[tuple[str, str]] = set()
        self.gone: set[tuple[str, str]] = set()
        for url, kind, status, detail in db.execute(
            "SELECT DISTINCT url, kind, status, detail FROM link_captures WHERE status IN ('ok', 'unavailable')"
        ):
            self.settled.add((url, kind))
            if status == "unavailable" and not captures.skipped(detail):
                self.gone.add((url, kind))
        self.sites = settings.links.articles
        self.articles = (
            {
                (c, m, u)
                for c, m, u in db.execute(  # each message its own copy of an article (D117)
                    "SELECT chat_id, message_id, url FROM link_captures WHERE kind = 'instant_view' AND "
                    "status IN ('ok', 'unavailable')"
                )
            }
            if self.sites
            else set()
        )
        self.rules = settings.links.mirrors
        self.hidden_previews = settings.links.hidden_previews
        self.follow = settings.links.follow

    def needs(self, db: sqlite3.Connection, message: dict[str, Any]) -> bool:
        """Whether the message has a link Telegram was never asked about: each link its preview (Q93) unless the
        message shows that one already, a Telegram post its post, a post on X its mirror; not a link to a post known
        to be deleted."""
        content = message.get("content") or {}
        own = (content.get("link_preview") or {}).get("url")
        ask_preview = self.hidden_previews or (
            content.get("@type") == "messageText" and not (content.get("link_preview_options") or {}).get("is_disabled")
        )
        wanted = []
        missing_article = False
        for written in followed(message, self.follow):
            url = clean_url(written)
            if is_message_link(url):
                wanted.append([(url, "message_link")])
                continue
            if (
                is_article(url, self.sites)
                and (message.get("chat_id"), message.get("id"), url) not in self.articles
                and (url, "instant_view") not in self.gone
            ):
                missing_article = True
            mirrors = [(mirror, "mirror_preview") for _, mirror in _mirrors(db, url, self.rules)]
            if any(m in self.gone for m in mirrors if tells_deleted(m[0])) or (
                on_previewer(url) and (url, "link_preview") in self.gone
            ):
                continue  # a deleted post: never asked again
            if ask_preview and url != (clean_url(own) if own else ""):
                wanted.append([(url, "link_preview"), (written, "link_preview")])  # either spelling settles it
            wanted += [[m] for m in mirrors]
        return missing_article or any(not any(asked in self.settled for asked in either) for either in wanted)


def never_asked(
    db: sqlite3.Connection, settings: Settings, left_out: set[int], asked: Asked | None = None
) -> dict[int, int]:
    """Messages with a link Telegram was never asked about, by chat (Asked.needs). For the Doctor, and each chat's
    share of the background run's links pass."""
    from collections import Counter

    asked = asked or Asked(db, settings)
    chats: Counter[int] = Counter()
    for chat, raw in db.execute(
        "SELECT f.chat_id, v.raw FROM message_facts f JOIN message_versions v ON v.chat_id = f.chat_id AND "
        "v.message_id = f.message_id AND v.version_no = f.version_no WHERE f.sites LIKE '%,link,%'"
        + items.telegram_only("f.chat_id")
    ):
        if chat not in left_out and asked.needs(db, json.loads(raw)):
            chats[chat] += 1
    return dict(chats)
