"""TDLib messages to HTML (PLAN phase 5). Pure functions over stored JSON; every string is escaped.

Formatted text: entity offsets and lengths are in UTF-16 code units (checked against TDLib, research note), so the
text is sliced as UTF-16. Entities nest; an improperly overlapping one is closed and reopened around the other.
"""

import html
import json
import re
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote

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
        "textEntityTypeHashtag": ('<span class="tag">', "</span>"),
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
    if link:
        return f'<a href="{esc(link)}" target="_blank" rel="noopener noreferrer">', "</a>"
    return "", ""  # custom emoji (its text is the fallback emoji), timestamps, card numbers: plain text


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
    for e in text_obj.get("entities") or []:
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


def _size(width: int | None, height: int | None) -> str:
    """Size from Telegram's dimensions: the exact aspect ratio, and a width that keeps the height within
    MAX_MEDIA_HEIGHT, so a portrait video is narrow instead of letterboxed, and the space is reserved before the
    media arrives (no jumping). Without dimensions the browser sizes it from the file."""
    if not (width and height):
        return ""
    w, h = int(width), int(height)
    fit = round(MAX_MEDIA_HEIGHT * w / h)
    return f' width="{w}" height="{h}" style="aspect-ratio:{w}/{h};width:min(100%,{fit}px);height:auto"'


def _image(url: str | None, alt: str = "", cls: str = "media", width: int | None = None,
           height: int | None = None) -> str:
    if not url:
        return f'<div class="missing">{esc(alt or "image")} not downloaded</div>'
    return (f'<a href="{esc(url)}" target="_blank"><img class="{cls}" src="{esc(url)}" alt="{esc(alt)}"'
            f'{_size(width, height)} loading="lazy"></a>')


def _video(url: str | None, loop: bool = False, cls: str = "media", width: int | None = None,
           height: int | None = None) -> str:
    if not url:
        return '<div class="missing">video not downloaded</div>'
    extra = " autoplay muted loop playsinline" if loop else " controls preload=\"metadata\""
    return f'<video class="{cls}" src="{esc(url)}"{_size(width, height)}{extra}></video>'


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


def link_preview(preview: dict[str, Any] | None, media_url: MediaUrl) -> str:
    """The short preview card, with its layout flags."""
    if not preview:
        return ""
    kind = preview.get("type") or {}
    media = ""
    photo = _largest_photo(kind.get("photo")) if kind.get("photo") else None
    video = kind.get("video") or kind.get("animation")
    if video:
        file_obj = video.get("video") or video.get("animation")
        media = _video(media_url(_unique_id(file_obj)), loop="animation" in kind,
                       width=video.get("width"), height=video.get("height"))
    elif photo:
        media = _image(media_url(_unique_id(photo)), preview.get("title", ""),
                       width=_largest_size(kind.get("photo"))[0], height=_largest_size(kind.get("photo"))[1])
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
    if preview.get("instant_view_version"):
        parts.append('<div class="lp-iv" title="Telegram has a full-article version of this page (the INSTANT VIEW '
                     'button in Telegram). Archiving it comes with the page-capture step.">'
                     'Instant View exists in Telegram · not archived yet</div>')
    body = "".join(parts)
    inner = (media_html + body) if preview.get("show_media_above_description") else (body + media_html)
    return f'<div class="link-preview" data-type="{esc(kind.get("@type", ""))}">{inner}</div>'


def content(message: dict[str, Any], media_url: MediaUrl) -> str:
    """The body of a message."""
    c = message.get("content") or {}
    kind = c.get("@type", "")
    caption = formatted(c.get("caption"))
    caption_html = f'<div class="text">{caption}</div>' if caption else ""
    if kind == "messageText":
        text = f'<div class="text">{formatted(c.get("text"))}</div>'
        preview = link_preview(c.get("link_preview"), media_url)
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
    elif kind in ("messageAudio", "messageVoiceNote"):
        holder = c.get("audio") or c.get("voice_note") or {}
        url = media_url(_unique_id(holder.get("audio") or holder.get("voice")))
        title = holder.get("title") or holder.get("file_name") or ("voice message" if kind == "messageVoiceNote" else "audio")
        body = (f'<div class="file-name">{esc(title)}</div><audio controls preload="none" src="{esc(url)}"></audio>'
                if url else f'<div class="missing">{esc(title)} not downloaded</div>')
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


def forward_header(message: dict[str, Any], chat_title: Callable[[int], str | None],
                   user_name: Callable[[int], str | None] = lambda _: None) -> str:
    info = message.get("forward_info")
    if not info:
        return ""
    origin = info.get("origin") or {}
    kind = origin.get("@type", "")
    if kind in ("messageOriginChannel", "messageOriginChat"):
        chat_id = origin.get("chat_id") or origin.get("sender_chat_id")
        name = chat_title(chat_id) or f"chat {chat_id}"
        signature = origin.get("author_signature")
        name = f"{name} ({signature})" if signature else name
    elif kind == "messageOriginHiddenUser":
        name = origin.get("sender_name") or "hidden user"
    elif kind == "messageOriginUser":
        name = user_name(origin.get("sender_user_id")) or f"user {origin.get('sender_user_id')}"
    else:
        name = "unknown"
    return f'<div class="forward">Forwarded from <b>{esc(name)}</b> · {esc(when(info.get("date", 0)))}</div>'


def raw_json(text: str) -> dict[str, Any]:
    return json.loads(text)
