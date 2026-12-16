"""What the server still draws itself: an archived Instant View page (page_blocks, rich_text), and the helpers the
viewer's data uses (dates, durations, a message's numbers, safe links, bare addresses in a text). The message card
is drawn in the browser from its data (D100: web/components/message.js, message-body.js). Every string is escaped.
"""

import contextvars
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


def when(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M") if unix else ""


MAX_MEDIA_HEIGHT = 520  # px; the same cap as .media in the viewer's CSS

# Set per request by the viewer: media URL -> "H.264 · 720×1280 · 2:10 · 11.8 MB" (or "").
MEDIA_CAPTION: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar("media_caption",
                                                                                    default=lambda url: "")


# Set by the chat page: hashtag -> the link that filters this chat by it. Elsewhere: a search for it.
HASHTAG_LINK: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar(
    "hashtag_link", default=lambda tag: "/search?q=" + quote("#" + tag))


def _meta(url: str) -> str:
    text = MEDIA_CAPTION.get()(url)
    return f'<div class="media-meta">{esc(text)}</div>' if text else ""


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


# Previews of a Telegram channel, group, person or boost link: a big square avatar says little; folded to one line
Variant = tuple[str, str, str]  # (tab label, html, tooltip)


def duration(seconds: int) -> str:
    """'7 days', '1 day', '12 hours', '30 minutes': a timer's length in words."""
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size and seconds % size == 0 or seconds >= size * 2:
            count = round(seconds / size)
            return f"{count} {unit}{'s' if count != 1 else ''}"
    return f"{seconds} seconds"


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


def channel_post_link(chat_id: int, message_id: int) -> str | None:
    """t.me link of a message in a channel or supergroup, from ids alone (works for members of private ones).
    TDLib message ids are the server's id shifted by 20 bits; supergroup chat ids are -100 followed by their id."""
    if chat_id > -1000000000000:
        return None
    return f"https://t.me/c/{-chat_id - 1000000000000}/{message_id >> 20}"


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
