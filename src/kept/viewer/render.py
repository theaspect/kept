"""TDLib messages to HTML (PLAN phase 5). Pure functions over stored JSON; every string is escaped.

Formatted text: entity offsets and lengths are in UTF-16 code units (checked against TDLib, research note), so the
text is sliced as UTF-16. Entities nest; an improperly overlapping one is closed and reopened around the other.
"""

import contextvars
import html
import json
import re
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote

from kept.core import units

MediaUrl = Callable[[str], str | None]  # file unique_id -> URL of the stored media, or None if not stored

SAFE_SCHEMES = ("http://", "https://", "tg://", "mailto:", "tel:")


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+\-]*:")


def safe_url(url: str) -> str | None:
    """http(s), tg, mailto and tel links only; a bare "example.com/x" becomes https. Anything else (javascript:,
    data:, file:) is not a link."""
    url = url.strip()
    if not url:
        return None
    if url.lower().startswith(SAFE_SCHEMES):
        return url
    if _SCHEME.match(url):
        return None
    return "https://" + url


def _tags(entity: dict[str, Any], segment: str) -> tuple[str, str]:
    """Opening and closing HTML for one entity; `segment` is the text it covers (for URLs and mentions)."""
    kind = entity.get("type", {})
    name = kind.get("@type", "")
    simple = {
        "textEntityTypeBold": ("<strong>", "</strong>"),
        "textEntityTypeItalic": ("<em>", "</em>"),
        "textEntityTypeUnderline": ("<u>", "</u>"),
        "textEntityTypeStrikethrough": ("<s>", "</s>"),
        "textEntityTypeSpoiler": ('<span class="spoiler" title="spoiler: click to show">', "</span>"),
        "textEntityTypeCode": ("<code>", "</code>"),
        "textEntityTypePre": ("<pre>", "</pre>"),
        "textEntityTypeBlockQuote": ("<blockquote>", "</blockquote>"),
        "textEntityTypeExpandableBlockQuote": ('<blockquote class="expandable">', "</blockquote>"),
        "textEntityTypeCashtag": ('<span class="tag">', "</span>"),
        "textEntityTypeBotCommand": ('<span class="tag">', "</span>"),
        "textEntityTypeMentionName": ('<span class="mention">', "</span>"),
    }
    if name in simple:
        return simple[name]
    if name == "textEntityTypePreCode":
        return f'<pre><code class="language-{esc(kind.get("language", ""))}">', "</code></pre>"
    link = None
    if name == "textEntityTypeTextUrl":
        link = safe_url(kind.get("url", ""))
    elif name == "textEntityTypeUrl":
        link = safe_url(segment)
    elif name == "textEntityTypeEmailAddress":
        link = "mailto:" + segment
    elif name == "textEntityTypePhoneNumber":
        link = "tel:" + segment
    elif name == "textEntityTypeMention" and segment.startswith("@"):
        link = "https://t.me/" + quote(segment[1:])
    elif name == "textEntityTypeHashtag":  # a filter in the archive, not a link out
        href = HASHTAG_LINK.get()(segment.lstrip("#").lower())
        return f'<a class="hashtag" href="{esc(href)}" title="show the messages with this hashtag">', "</a>"
    if link:
        return f'<a href="{esc(link)}" target="_blank" rel="noopener noreferrer">', "</a>"
    return "", ""  # custom emoji (its text is the fallback emoji), timestamps, card numbers: plain text


# An http(s) address in plain text, without the punctuation that usually ends a sentence after it.
BARE_URL = re.compile(r"https?://[^\s<>\"'«»]+[^\s<>\"'«».,;:!?)\]]")
LINK_ENTITIES = {"textEntityTypeUrl", "textEntityTypeTextUrl", "textEntityTypeEmailAddress", "textEntityTypeMention",
                 "textEntityTypeMentionName", "textEntityTypeCode", "textEntityTypePre", "textEntityTypePreCode"}


def bare_url_entities(text: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """URL entities for http(s) addresses Telegram left unmarked (some forwards have none), in UTF-16 offsets;
    none inside an existing link, mention or code."""
    taken = [(int(e.get("offset", 0)), int(e.get("offset", 0)) + int(e.get("length", 0)))
             for e in entities if (e.get("type") or {}).get("@type") in LINK_ENTITIES]
    found = []
    for match in BARE_URL.finditer(text):
        start = len(text[:match.start()].encode("utf-16-le")) // 2
        length = len(match.group().encode("utf-16-le")) // 2
        if not any(start < end and start + length > begin for begin, end in taken):
            found.append({"@type": "textEntity", "offset": start, "length": length,
                          "type": {"@type": "textEntityTypeUrl"}})
    return found


def formatted(text_obj: dict[str, Any] | None) -> str:
    """A TDLib formattedText as HTML. Newlines stay as characters (CSS keeps them: white-space: pre-wrap)."""
    if not text_obj:
        return ""
    text = text_obj.get("text") or ""
    units = text.encode("utf-16-le")
    length = len(units) // 2

    def piece(start: int, end: int) -> str:
        return units[2 * start:2 * end].decode("utf-16-le", errors="replace")

    entities = []
    marked = list(text_obj.get("entities") or [])
    for e in marked + bare_url_entities(text, marked):
        start = max(0, min(int(e.get("offset", 0)), length))
        end = max(start, min(start + int(e.get("length", 0)), length))
        if end > start:
            opening, closing = _tags(e, piece(start, end))
            if opening:
                entities.append((start, end, opening, closing))
    if not entities:
        return esc(text)

    points = sorted({0, length, *(s for s, _, _, _ in entities), *(e for _, e, _, _ in entities)})
    out: list[str] = []
    stack: list[tuple[int, int, str, str]] = []
    for i, point in enumerate(points):
        # close what ends here; anything opened later that is still running is closed and reopened
        ending = [ent for ent in stack if ent[1] == point]
        if ending:
            reopen = []
            while any(ent[1] == point for ent in stack):
                ent = stack.pop()
                out.append(ent[3])
                if ent[1] != point:
                    reopen.append(ent)
            for ent in reversed(reopen):
                out.append(ent[2])
                stack.append(ent)
        for ent in sorted((e for e in entities if e[0] == point), key=lambda e: -e[1]):  # outer (longer) first
            out.append(ent[2])
            stack.append(ent)
        if i + 1 < len(points):
            out.append(esc(piece(point, points[i + 1])))
    while stack:
        out.append(stack.pop()[3])
    return "".join(out)


def when(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M") if unix else ""


MAX_MEDIA_HEIGHT = 520  # px; the same cap as .media in the viewer's CSS

# Set per request by the viewer: media URL -> "H.264 · 720×1280 · 2:10 · 11.8 MB" (or "").
MEDIA_CAPTION: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar("media_caption",
                                                                                    default=lambda url: "")


# Set by the chat page: hashtag -> the link that filters this chat by it. Elsewhere: a search for it.
HASHTAG_LINK: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar(
    "hashtag_link", default=lambda tag: "/search?q=" + quote("#" + tag))


# Set by the chat page for each card: a file's URL -> the text read in it, drawn under the file wherever it shows
# (the message's own picture, a preview's, a mirror's, a translation's: each in its tab, D094).
MEDIA_TEXT: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar("media_text",
                                                                                 default=lambda url: "")


def _meta(url: str) -> str:
    text = MEDIA_CAPTION.get()(url)
    return (f'<div class="media-meta">{esc(text)}</div>' if text else "") + MEDIA_TEXT.get()(url)


def _size(width: int | None, height: int | None) -> str:
    """Size from Telegram's dimensions: the exact aspect ratio, and a width that keeps the height within
    MAX_MEDIA_HEIGHT, so a portrait video is narrow instead of letterboxed, and the space is reserved before the
    media arrives (no jumping). Without dimensions the browser sizes it from the file."""
    if not (width and height):
        return ""
    w, h = int(width), int(height)
    fit = round(MAX_MEDIA_HEIGHT * w / h)
    return f' width="{w}" height="{h}" style="aspect-ratio:{w}/{h};width:min(100%,{fit}px);height:auto"'


FAILED = "failed:"  # a media URL starting with this carries a download error instead of an address
GONE = "gone:"  # ... or why Telegram no longer has the file (for good: not retried)


def _failure(url: str | None, what: str) -> str | None:
    """The in-place note for a file whose download failed or that is gone, or None."""
    if url and url.startswith(GONE):
        return f'<div class="missing gone">🚫 {esc(what)} gone: {esc(url[len(GONE):])}</div>'
    if not (url and url.startswith(FAILED)):
        return None
    return (f'<div class="missing failed">⚠ {esc(what)} download failed: {esc(url[len(FAILED):])} · retried on the '
            f'next sync</div>')


def _image(url: str | None, alt: str = "", cls: str = "media", width: int | None = None,
           height: int | None = None) -> str:
    if (note := _failure(url, alt or "image")):
        return note
    if not url:
        return f'<div class="missing">{esc(alt or "image")} not downloaded</div>'
    return (f'<a class="zoom" href="{esc(url)}" target="_blank"><img class="{cls}" src="{esc(url)}" alt="{esc(alt)}"'
            f'{_size(width, height)} loading="lazy"></a>{_meta(url) if cls == "media" else ""}')


def _video(url: str | None, loop: bool = False, cls: str = "media", width: int | None = None,
           height: int | None = None) -> str:
    if (note := _failure(url, "video")):
        return note
    if not url:
        return '<div class="missing">video not downloaded</div>'
    extra = " autoplay muted loop playsinline" if loop else " controls preload=\"metadata\""
    return f'<video class="{cls}" src="{esc(url)}"{_size(width, height)}{extra}></video>{_meta(url)}'


def _largest_size(photo: dict[str, Any] | None) -> tuple[int | None, int | None]:
    sizes = (photo or {}).get("sizes") or []
    best = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0), default=None)
    return (best.get("width"), best.get("height")) if best else (None, None)


def _unique_id(file_obj: dict[str, Any] | None) -> str:
    return ((file_obj or {}).get("remote") or {}).get("unique_id", "")


def _largest_photo(photo: dict[str, Any] | None) -> dict[str, Any] | None:
    sizes = (photo or {}).get("sizes") or []
    best = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0), default=None)
    return best.get("photo") if best else None


def link_preview(preview: dict[str, Any] | None, media_url: MediaUrl, iv_href: str | None = None,
                 shown: frozenset[str] | set[str] = frozenset()) -> str:
    """The short preview card, with its layout flags. `shown`: the files the message shows itself (their URLs): a
    preview carrying the same one says so instead of showing it twice (a video reposted with a link to its source)."""
    if not preview:
        return ""
    kind = preview.get("type") or {}
    media = ""
    photo = _largest_photo(kind.get("photo")) if kind.get("photo") else None
    video = kind.get("video") or kind.get("animation")
    same = "<div class=\"lp-same\">▲ the same {} as the message's own, shown above</div>"
    if video:
        file_obj = video.get("video") or video.get("animation")
        src = media_url(_unique_id(file_obj))
        media = same.format("video") if src and src in shown else _video(
            src, loop="animation" in kind, width=video.get("width"), height=video.get("height"))
    elif ((document := kind.get("document")) and document.get("document")
          and str(document.get("mime_type") or "").startswith("image/")):  # a picture sent as a file (InstaFix)
        src = media_url(_unique_id(document.get("document")))
        media = same.format("picture") if src and src in shown else _image(src, preview.get("title", ""))
    elif (document := kind.get("document")) and document.get("document"):  # a link to a file: Telegram kept the file
        src = media_url(_unique_id(document.get("document")))
        name = document.get("file_name") or "document"
        size = int((document.get("document") or {}).get("size") or 0)
        said = f"📄 {name}" + (f" · {units.size(size)}" if size else "")
        media = (f'<a class="document" href="{esc(src)}" target="_blank" rel="noopener" title="open the file as '
                 f'archived">{esc(said)}</a>' if src else f'<div class="missing">{esc(said)} · not downloaded</div>')
    elif photo:
        src = media_url(_unique_id(photo))
        media = same.format("picture") if src and src in shown else _image(
            src, preview.get("title", ""), width=_largest_size(kind.get("photo"))[0],
            height=_largest_size(kind.get("photo"))[1])
    large = preview.get("show_large_media") or not preview.get("has_large_media")
    media_html = f'<div class="lp-media {"large" if large else "small"}">{media}</div>' if media else ""
    url = safe_url(preview.get("url", ""))
    parts = [f'<div class="lp-site">{esc(preview.get("site_name", ""))}</div>' if preview.get("site_name") else ""]
    if preview.get("title"):
        title = esc(preview["title"])
        parts.append(f'<a class="lp-title" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a>'
                     if url else f'<div class="lp-title">{title}</div>')
    if preview.get("author"):
        parts.append(f'<div class="lp-author">{esc(preview["author"])}</div>')
    description = formatted(preview.get("description"))
    if description:
        parts.append(f'<div class="lp-desc text">{description}</div>')
    if preview.get("instant_view_version") and iv_href:
        parts.append(f'<a class="lp-iv" href="{esc(iv_href)}">📖 Instant View archived · read</a>')
    elif preview.get("instant_view_version"):
        parts.append('<div class="lp-iv" title="Telegram has a full-article version of this page (the INSTANT VIEW '
                     'button in Telegram). Archiving it comes with the page-capture step.">'
                     'Instant View exists in Telegram · not archived yet</div>')
    body = "".join(parts)
    inner = (media_html + body) if preview.get("show_media_above_description") else (body + media_html)
    if kind.get("@type") in COMPACT:  # a channel's or a person's card: one line, its picture small; opens in full
        src = media_url(_unique_id(photo)) if photo else None
        face = f'<img class="lp-face" src="{esc(src)}" alt="" loading="lazy">' if src else ""
        name = esc(preview.get("title") or preview.get("site_name") or preview.get("url", ""))
        what = {"linkPreviewTypeUser": "person", "linkPreviewTypeChat": "channel or group"}.get(kind["@type"], "boost")
        return (f'<details class="link-preview lp-compact" data-type="{esc(kind["@type"])}"><summary '
                f'title="a Telegram {what}: open for its card">{face}<span class="lp-name">{name}</span>'
                f'<span class="lp-kind">{what}</span></summary>{inner}</details>')
    return f'<div class="link-preview" data-type="{esc(kind.get("@type", ""))}">{inner}</div>'


# Previews of a Telegram channel, group, person or boost link: a big square avatar says little; folded to one line
COMPACT = ("linkPreviewTypeChat", "linkPreviewTypeUser", "linkPreviewTypeChannelBoost", "linkPreviewTypeSupergroupBoost")


def tabs(items: list[tuple[str, str]], active: int = 0, cls: str = "", titles: list[str] | None = None) -> str:
    """A tab bar over panels: [(label, html)]. A single item is shown plainly, without a bar."""
    if len(items) == 1:
        return items[0][1]
    active = max(0, min(active, len(items) - 1))
    buttons, panels = [], []
    for i, (label, body) in enumerate(items):
        on = " active" if i == active else ""
        title = f' title="{esc(titles[i])}"' if titles and titles[i] else ""
        buttons.append(f'<button type="button" class="tab-button{on}"{title}>{esc(label)}</button>')
        panels.append(f'<div class="tab-panel{on}">{body}</div>')
    return f'<div class="tabs {cls}"><div class="tab-bar">{"".join(buttons)}</div>{"".join(panels)}</div>'


Variant = tuple[str, str, str]  # (tab label, html, tooltip)


def duration(seconds: int) -> str:
    """'7 days', '1 day', '12 hours', '30 minutes': a timer's length in words."""
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size and seconds % size == 0 or seconds >= size * 2:
            count = round(seconds / size)
            return f"{count} {unit}{'s' if count != 1 else ''}"
    return f"{seconds} seconds"


def _transcript(holder: dict[str, Any] | None) -> str:
    """Telegram's transcript under a voice or round-video message: the text, or that it is on its way."""
    result = (holder or {}).get("speech_recognition_result") or {}
    kind = result.get("@type")
    if kind == "speechRecognitionResultText":
        return f'<div class="transcript" title="Telegram\'s transcript">📝 {esc(result.get("text", ""))}</div>'
    if kind == "speechRecognitionResultPending" and result.get("partial_text"):
        return f'<div class="transcript pending">📝 {esc(result["partial_text"])}…</div>'
    return ""


def content(message: dict[str, Any], media_url: MediaUrl, iv_href: str | None = None,
            variants: list[Variant] | None = None, best: int = 0) -> str:
    """The body of a message."""
    c = message.get("content") or {}
    kind = c.get("@type", "")
    if kind == "tgsyncSelfDestructing":
        was = c.get("was", "").removeprefix("message").lower() or "message"
        return (f'<div class="text self-destructing">⏱ Self-destructing {esc(was)}: its content is not archived '
                f'(Telegram\'s API terms).</div>')
    caption = formatted(c.get("caption"))
    caption_html = f'<div class="text">{caption}</div>' if caption else ""
    if kind == "messageText":
        text = f'<div class="text">{formatted(c.get("text"))}</div>'
        preview = link_preview(c.get("link_preview"), media_url, iv_href)
        if variants:  # other renderings of the link as tabs on the same card
            items = ([("Telegram", preview, "the preview as the message was sent")] if preview else []) + variants
            preview = tabs([(label, body) for label, body, _ in items], cls="preview-tabs", active=best,
                           titles=[tip for _, _, tip in items])
        above = (c.get("link_preview_options") or {}).get("show_above_text") or \
            (c.get("link_preview") or {}).get("show_above_text")
        return preview + text if above else text + preview
    if kind == "messagePhoto":
        width, height = _largest_size(c.get("photo"))
        body = _image(media_url(_unique_id(_largest_photo(c.get("photo")))), "photo", width=width, height=height)
    elif kind == "messageVideo":
        video = c.get("video") or {}
        body = _video(media_url(_unique_id(video.get("video"))), width=video.get("width"), height=video.get("height"))
    elif kind == "messageAnimation":
        animation = c.get("animation") or {}
        body = _video(media_url(_unique_id(animation.get("animation"))), loop=True, width=animation.get("width"),
                      height=animation.get("height"))
    elif kind == "messageVideoNote":
        body = _video(media_url(_unique_id((c.get("video_note") or {}).get("video"))), cls="media round")
        body += _transcript(c.get("video_note"))
    elif kind in ("messageAudio", "messageVoiceNote"):
        holder = c.get("audio") or c.get("voice_note") or {}
        url = media_url(_unique_id(holder.get("audio") or holder.get("voice")))
        title = holder.get("title") or holder.get("file_name") or ("voice message" if kind == "messageVoiceNote" else "audio")
        body = (f'<div class="file-name">{esc(title)}</div><audio controls preload="none" src="{esc(url)}"></audio>'
                if url else f'<div class="missing">{esc(title)} not downloaded</div>') + _transcript(c.get("voice_note"))
    elif kind == "messageStory":
        body = '<div class="story-ref">📖 A story shared into the chat</div>'
    elif kind == "messageDocument":
        document = c.get("document") or {}
        name = document.get("file_name") or "document"
        url = media_url(_unique_id(document.get("document")))
        body = (f'<a class="document" href="{esc(url)}" download="{esc(name)}">📄 {esc(name)}</a>' if url
                else f'<div class="missing">📄 {esc(name)} not downloaded</div>')
    elif kind == "messageSticker":
        sticker = c.get("sticker") or {}
        url = media_url(_unique_id(sticker.get("sticker")))
        fmt = (sticker.get("format") or {}).get("@type", "")
        if url and fmt == "stickerFormatWebm":
            body = _video(url, loop=True, cls="sticker")
        elif url and fmt == "stickerFormatWebp":
            body = _image(url, sticker.get("emoji", "sticker"), cls="sticker")
        else:
            body = f'<div class="sticker-emoji">{esc(sticker.get("emoji", "🙂"))}</div>'
    else:
        body = f'<div class="unsupported">[{esc(kind.removeprefix("message"))}]</div>'
    if c.get("show_caption_above_media"):
        return caption_html + body
    return body + caption_html


def compact(n: int | None) -> str:
    """1234 -> 1.2K, 1234567 -> 1.2M."""
    n = int(n or 0)
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= size:
            value = n / size
            return f"{value:.1f}".rstrip("0").rstrip(".") + suffix if value < 100 else f"{value:.0f}{suffix}"
    return str(n)


def _reaction_label(reaction_type: dict[str, Any]) -> str:
    kind = reaction_type.get("@type", "")
    if kind == "reactionTypeEmoji":
        return reaction_type.get("emoji", "?")
    return "⭐" if kind == "reactionTypePaid" else "✨"  # paid stars, or a custom emoji (its picture is not kept)


def stats_parts(state: dict[str, Any] | None) -> list[str]:
    """['👁 3', '↪ 1', '💬 2', '👍 5', ...] from a message state; empty when everything is zero."""
    info = (state or {}).get("interaction_info") or {}
    parts = []
    if info.get("view_count"):
        parts.append(f"👁 {compact(info['view_count'])}")
    if info.get("forward_count"):
        parts.append(f"↪ {compact(info['forward_count'])}")
    if (info.get("reply_info") or {}).get("reply_count"):
        parts.append(f"💬 {compact(info['reply_info']['reply_count'])}")
    for reaction in (info.get("reactions") or {}).get("reactions") or []:
        if reaction.get("total_count"):
            parts.append(f"{_reaction_label(reaction.get('type') or {})} {compact(reaction['total_count'])}")
    return parts


def stats_line(state: dict[str, Any] | None, captured_at: str = "") -> str:
    parts = stats_parts(state)
    if not parts:
        return ""
    title = f' title="as of {esc(captured_at[:16].replace("T", " "))}"' if captured_at else ""
    return f'<div class="stats"{title}>{" · ".join(esc(p) for p in parts)}</div>'


def telegram_link(href: str, title: str = "open in Telegram") -> str:
    return (f'<a class="tg-link" href="{esc(href)}" target="_blank" rel="noopener noreferrer" '
            f'title="{esc(title)}">↗ Telegram</a>')


def channel_post_link(chat_id: int, message_id: int) -> str | None:
    """t.me link of a message in a channel or supergroup, from ids alone (works for members of private ones).
    TDLib message ids are the server's id shifted by 20 bits; supergroup chat ids are -100 followed by their id."""
    if chat_id > -1000000000000:
        return None
    return f"https://t.me/c/{-chat_id - 1000000000000}/{message_id >> 20}"


def forward_header(message: dict[str, Any], chat_title: Callable[[int], str | None],
                   user_name: Callable[[int], str | None] = lambda _: None,
                   avatar: Callable[[str, int], str] = lambda kind, owner: "",
                   original: Callable[[dict[str, Any]], tuple[str, str, str]] = lambda m: ("", "", "")) -> str:
    """'Forwarded from' line. `original` gives (archive link, Telegram link, note such as a deleted mark): the name
    opens the archive's copy if there is one, else Telegram's; a separate "↗ Telegram" link when both exist."""
    info = message.get("forward_info")
    if not info:
        return ""
    origin = info.get("origin") or {}
    kind = origin.get("@type", "")
    picture = ""
    if kind in ("messageOriginChannel", "messageOriginChat"):
        chat_id = origin.get("chat_id") or origin.get("sender_chat_id")
        name = chat_title(chat_id) or f"chat {chat_id}"
        picture = avatar("chat", chat_id)
        signature = origin.get("author_signature")
        name = f"{name} ({signature})" if signature else name
    elif kind == "messageOriginHiddenUser":
        name = origin.get("sender_name") or "hidden user"
    elif kind == "messageOriginUser":
        name = user_name(origin.get("sender_user_id")) or f"user {origin.get('sender_user_id')}"
        picture = avatar("user", origin.get("sender_user_id"))
    else:
        name = "unknown"
    local, telegram, note = original(message)
    label = f"<b>{esc(name)}</b> · {esc(when(info.get('date', 0)))}"
    extra = ""
    if local:
        label = f'<a class="forward-link" href="{esc(local)}" title="open the original in the archive">{label}</a>'
        if telegram:
            extra = f" {telegram_link(telegram, 'open the original in Telegram')}"
    elif telegram:
        label = (f'<a class="forward-link" href="{esc(telegram)}" target="_blank" rel="noopener noreferrer" '
                 f'title="open the original in Telegram">{label}</a>')
    return f'<div class="forward">Forwarded from {picture}{label}{extra}{note}</div>'


def raw_json(text: str) -> dict[str, Any]:
    return json.loads(text)


# ---- Instant View pages (webPageInstantView.blocks) ----

def rich_text(rt: dict[str, Any] | None) -> str:
    """A TDLib RichText tree as HTML."""
    if not rt:
        return ""
    kind = rt.get("@type", "")
    inner = rich_text(rt.get("text")) if isinstance(rt.get("text"), dict) else ""
    if kind == "richTextPlain":
        return esc(rt.get("text", ""))
    if kind == "richTexts":
        return "".join(rich_text(t) for t in rt.get("texts") or [])
    wrap = {"richTextBold": "strong", "richTextItalic": "em", "richTextUnderline": "u", "richTextStrikethrough": "s",
            "richTextFixed": "code", "richTextSubscript": "sub", "richTextSuperscript": "sup", "richTextMarked": "mark"}
    if kind in wrap:
        return f"<{wrap[kind]}>{inner}</{wrap[kind]}>"
    if kind in ("richTextUrl", "richTextReferenceLink", "richTextAnchorLink"):
        url = safe_url(rt.get("url", ""))
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{inner}</a>' if url else inner
    if kind == "richTextEmailAddress":
        return f'<a href="mailto:{esc(rt.get("email_address", ""))}">{inner}</a>'
    if kind == "richTextSpoiler":
        return f'<span class="spoiler">{inner}</span>'
    if kind == "richTextMathematicalExpression":
        return f"<code>{esc(rt.get('expression', ''))}</code>"
    return inner  # mentions, hashtags, dates, icons, anchors: their text


def _caption(caption: dict[str, Any] | None) -> str:
    if not caption:
        return ""
    text, credit = rich_text(caption.get("text")), rich_text(caption.get("credit"))
    if not (text or credit):
        return ""
    return f'<figcaption>{text}{" · " + credit if credit else ""}</figcaption>'


def _block_media(b: dict[str, Any], media_url: MediaUrl) -> str:
    kind = b.get("@type", "")
    if kind == "pageBlockPhoto":
        width, height = _largest_size(b.get("photo"))
        url = media_url(_unique_id(_largest_photo(b.get("photo"))))
        return f"<figure>{_image(url, 'photo', width=width, height=height)}{_caption(b.get('caption'))}</figure>"
    holder = b.get("video") or b.get("animation") or {}
    file_obj = holder.get("video") or holder.get("animation")
    loop = kind == "pageBlockAnimation" or bool(b.get("is_looped"))
    video = _video(media_url(_unique_id(file_obj)), loop=loop, width=holder.get("width"), height=holder.get("height"))
    return f"<figure>{video}{_caption(b.get('caption'))}</figure>"


def page_blocks(blocks: list[dict[str, Any]] | None, media_url: MediaUrl) -> str:
    """Instant View blocks as HTML: text, headings, media, quotes, lists, tables, embeds, related articles."""
    out = []
    for b in blocks or []:
        kind = b.get("@type", "")
        if kind == "pageBlockTitle":
            out.append(f"<h1>{rich_text(b.get('title'))}</h1>")
        elif kind == "pageBlockSubtitle":
            out.append(f'<p class="iv-subtitle">{rich_text(b.get("subtitle"))}</p>')
        elif kind == "pageBlockAuthorDate":
            date = when(b.get("publish_date", 0))[:10]
            out.append(f'<p class="muted">{rich_text(b.get("author"))}{" · " + date if date else ""}</p>')
        elif kind in ("pageBlockHeader", "pageBlockSectionHeading"):
            out.append(f"<h2>{rich_text(b.get('header') or b.get('text'))}</h2>")
        elif kind == "pageBlockSubheader":
            out.append(f"<h3>{rich_text(b.get('subheader'))}</h3>")
        elif kind == "pageBlockKicker":
            out.append(f'<p class="muted">{rich_text(b.get("kicker"))}</p>')
        elif kind in ("pageBlockParagraph", "pageBlockFooter", "pageBlockThinking"):
            out.append(f"<p>{rich_text(b.get('text') or b.get('footer'))}</p>")
        elif kind == "pageBlockPreformatted":
            out.append(f"<pre>{rich_text(b.get('text'))}</pre>")
        elif kind == "pageBlockDivider":
            out.append("<hr>")
        elif kind == "pageBlockList":
            items = "".join(f"<li>{page_blocks(i.get('blocks'), media_url)}</li>" for i in b.get("items") or [])
            out.append(f"<ul>{items}</ul>")
        elif kind in ("pageBlockBlockQuote", "pageBlockExpandableBlockQuote"):
            credit = rich_text(b.get("credit"))
            footer = f"<footer>{credit}</footer>" if credit else ""
            out.append(f"<blockquote>{page_blocks(b.get('blocks'), media_url)}{footer}</blockquote>")
        elif kind == "pageBlockPullQuote":
            out.append(f'<blockquote class="pull">{rich_text(b.get("text"))}</blockquote>')
        elif kind in ("pageBlockPhoto", "pageBlockVideo", "pageBlockAnimation"):
            out.append(_block_media(b, media_url))
        elif kind == "pageBlockAudio":
            url = media_url(_unique_id((b.get("audio") or {}).get("audio")))
            out.append(f'<figure><audio controls src="{esc(url)}"></audio>{_caption(b.get("caption"))}</figure>'
                       if url else '<div class="missing">audio not downloaded</div>')
        elif kind in ("pageBlockCollage", "pageBlockSlideshow"):
            out.append(f'<div class="iv-gallery">{page_blocks(b.get("blocks"), media_url)}</div>'
                       f'{_caption(b.get("caption"))}')
        elif kind == "pageBlockCover":
            out.append(page_blocks([b.get("cover")], media_url))
        elif kind in ("pageBlockEmbedded", "pageBlockEmbeddedPost"):
            url = safe_url(b.get("url", ""))
            label = esc(b.get("author") or url or "embedded content")
            link = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{label}</a>' if url else label
            inner = page_blocks(b.get("blocks"), media_url) if b.get("blocks") else ""
            out.append(f'<div class="iv-embed">Embedded: {link}{inner}{_caption(b.get("caption"))}</div>')
        elif kind == "pageBlockTable":
            rows = []
            for row in b.get("cells") or []:
                cells = []
                for c in row:
                    tag = "th" if c.get("is_header") else "td"
                    cells.append(f"<{tag}>{rich_text(c.get('text'))}</{tag}>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            out.append(f'<table class="iv-table"><caption>{rich_text(b.get("caption"))}</caption>{"".join(rows)}</table>')
        elif kind == "pageBlockDetails":
            opened = " open" if b.get("is_open") else ""
            out.append(f"<details{opened}><summary>{rich_text(b.get('header'))}</summary>"
                       f"{page_blocks(b.get('blocks'), media_url)}</details>")
        elif kind == "pageBlockRelatedArticles":
            items = []
            for article in b.get("articles") or []:
                url = safe_url(article.get("url", "")) or ""
                title = esc(article.get("title") or article.get("url", ""))
                items.append(f'<li><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a></li>')
            out.append(f"<h3>{rich_text(b.get('header'))}</h3><ul>{''.join(items)}</ul>")
        elif kind == "pageBlockMathematicalExpression":
            out.append(f"<pre>{esc(b.get('expression', ''))}</pre>")
        elif kind in ("pageBlockAnchor", "pageBlockChatLink", "pageBlockMap", "pageBlockButtonRow"):
            continue
        else:
            out.append(f'<div class="unsupported">[{esc(kind.removeprefix("pageBlock"))}]</div>')
    return "".join(out)
