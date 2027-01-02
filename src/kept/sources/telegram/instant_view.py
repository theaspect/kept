"""An archived Instant View page (Telegram's webPageInstantView) as HTML, for the viewer's /iv/ page: text,
headings, media, quotes, lists, tables, embeds, related articles. Every string is escaped. Published as
`instant-view-html` (store/items.instant_view_html); with its translation (45-TRANSLATION, step 3c), each text the
page shows (`page_texts`: a paragraph, a heading, a caption, a cell) in its translated words."""

from typing import Any, Protocol

from kept.core.message_data import AWAY, FAILED, GONE, MediaUrl
from kept.core.render import MEDIA_CAPTION, esc, safe_url, when

MAX_MEDIA_HEIGHT = 520  # px; the same cap as .media in the viewer's CSS
# the header of the author's card that ends a thread reader's article (2,271 of the user's 5,445 articles, its last 7
# or 8 blocks: a big photo, the name, the bio, the counts): folded, as it says little and takes a screen (the user:
# "annoying, irrelevant mostly and eats up space")
ABOUT_AUTHOR = "About author"


class Said(Protocol):
    """A text the page shows -> its translation (a dict), or None."""

    def get(self, text: str, /) -> str | None: ...


def page_html(found: dict[str, Any], media_url: MediaUrl, said: Said | None = None) -> str:
    """The archived capture's page (its `blocks`) as HTML; with `said`, each text it shows translated where `said`
    has it (its links and bold lost: a translation is plain text)."""
    return page_blocks(found.get("blocks"), media_url, said)


class _Asked:
    """A `said` that translates nothing and notes each text it is asked for: the page's texts in their order."""

    def __init__(self) -> None:
        self.texts: dict[str, None] = {}

    def get(self, text: str, /) -> str | None:
        self.texts.setdefault(text)
        return None


def page_texts(found: dict[str, Any]) -> list[str]:
    """The texts the page shows, once each, in its order: what is translated of it (code and links are not)."""
    asked = _Asked()
    page_blocks(found.get("blocks"), lambda _: None, asked)
    return list(asked.texts)


def plain(rt: dict[str, Any] | None) -> str:
    """A TDLib RichText tree's words (rich_text without its marks)."""
    if not rt:
        return ""
    kind = rt.get("@type", "")
    if kind == "richTextPlain":
        return rt.get("text", "")
    if kind == "richTexts":
        return "".join(plain(t) for t in rt.get("texts") or [])
    if kind == "richTextMathematicalExpression":
        return rt.get("expression", "")
    return plain(rt["text"]) if isinstance(rt.get("text"), dict) else ""


def _say(rt: dict[str, Any] | None, said: Said | None) -> str:
    """A text of the page as HTML: its translation when `said` has one, else as it is."""
    if said is not None and (text := plain(rt).strip()) and (translated := said.get(text)):
        return esc(translated)
    return rich_text(rt)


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


def _failure(url: str | None, what: str) -> str | None:
    """The in-place note for a file whose download failed, that is gone, or on another disk not answering, or None."""
    if url and url.startswith(AWAY):
        return f'<div class="missing away">{esc(what)} on {esc(url[len(AWAY) :])}, not reachable now</div>'
    if url and url.startswith(GONE):
        return f'<div class="missing gone">🚫 {esc(what)} gone: {esc(url[len(GONE) :])}</div>'
    if not (url and url.startswith(FAILED)):
        return None
    return (
        f'<div class="missing failed">⚠ {esc(what)} download failed: {esc(url[len(FAILED) :])} · retried on the '
        f"next sync</div>"
    )


def _image(
    url: str | None, alt: str = "", cls: str = "media", width: int | None = None, height: int | None = None
) -> str:
    if note := _failure(url, alt or "image"):
        return note
    if not url:
        return f'<div class="missing">{esc(alt or "image")} not downloaded</div>'
    return (
        f'<a class="zoom" href="{esc(url)}" target="_blank"><img class="{cls}" src="{esc(url)}" alt="{esc(alt)}"'
        f'{_size(width, height)} loading="lazy"></a>{_meta(url) if cls == "media" else ""}'
    )


def _video(
    url: str | None, loop: bool = False, cls: str = "media", width: int | None = None, height: int | None = None
) -> str:
    if note := _failure(url, "video"):
        return note
    if not url:
        return '<div class="missing">video not downloaded</div>'
    extra = " autoplay muted loop playsinline" if loop else ' controls preload="metadata"'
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
    wrap = {
        "richTextBold": "strong",
        "richTextItalic": "em",
        "richTextUnderline": "u",
        "richTextStrikethrough": "s",
        "richTextFixed": "code",
        "richTextSubscript": "sub",
        "richTextSuperscript": "sup",
        "richTextMarked": "mark",
    }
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


def _caption(caption: dict[str, Any] | None, said: Said | None = None) -> str:
    if not caption:
        return ""
    text, credit = _say(caption.get("text"), said), _say(caption.get("credit"), said)
    if not (text or credit):
        return ""
    return f"<figcaption>{text}{' · ' + credit if credit else ''}</figcaption>"


def _block_media(b: dict[str, Any], media_url: MediaUrl, said: Said | None) -> str:
    kind = b.get("@type", "")
    if kind == "pageBlockPhoto":
        width, height = _largest_size(b.get("photo"))
        url = media_url(_unique_id(_largest_photo(b.get("photo"))))
        return f"<figure>{_image(url, 'photo', width=width, height=height)}{_caption(b.get('caption'), said)}</figure>"
    holder = b.get("video") or b.get("animation") or {}
    file_obj = holder.get("video") or holder.get("animation")
    loop = kind == "pageBlockAnimation" or bool(b.get("is_looped"))
    video = _video(media_url(_unique_id(file_obj)), loop=loop, width=holder.get("width"), height=holder.get("height"))
    return f"<figure>{video}{_caption(b.get('caption'), said)}</figure>"


def page_blocks(blocks: list[dict[str, Any]] | None, media_url: MediaUrl, said: Said | None = None) -> str:
    """Instant View blocks as HTML: text, headings, media, quotes, lists, tables, embeds, related articles; with
    `said`, translated (page_html). From an "About author" header on, folded (ABOUT_AUTHOR)."""
    out = []
    for i, b in enumerate(blocks or []):
        kind = b.get("@type", "")
        heading = b.get("header") or b.get("subheader")
        if kind in ("pageBlockHeader", "pageBlockSubheader") and plain(heading).strip() == ABOUT_AUTHOR:
            if out and out[-1] == "<hr>":  # its divider: the folded line stands apart already
                out.pop()
            rest = page_blocks((blocks or [])[i + 1 :], media_url, said)
            out.append(f'<details class="iv-about"><summary>{_say(heading, said)}</summary>{rest}</details>')
            break
        if kind == "pageBlockTitle":
            out.append(f"<h1>{_say(b.get('title'), said)}</h1>")
        elif kind == "pageBlockSubtitle":
            out.append(f'<p class="iv-subtitle">{_say(b.get("subtitle"), said)}</p>')
        elif kind == "pageBlockAuthorDate":
            date = when(b.get("publish_date", 0))[:10]
            out.append(f'<p class="muted">{_say(b.get("author"), said)}{" · " + date if date else ""}</p>')
        elif kind in ("pageBlockHeader", "pageBlockSectionHeading"):
            out.append(f"<h2>{_say(b.get('header') or b.get('text'), said)}</h2>")
        elif kind == "pageBlockSubheader":
            out.append(f"<h3>{_say(b.get('subheader'), said)}</h3>")
        elif kind == "pageBlockKicker":
            out.append(f'<p class="muted">{_say(b.get("kicker"), said)}</p>')
        elif kind in ("pageBlockParagraph", "pageBlockFooter", "pageBlockThinking"):
            out.append(f"<p>{_say(b.get('text') or b.get('footer'), said)}</p>")
        elif kind == "pageBlockPreformatted":
            out.append(f"<pre>{rich_text(b.get('text'))}</pre>")
        elif kind == "pageBlockDivider":
            out.append("<hr>")
        elif kind == "pageBlockList":
            items = "".join(f"<li>{page_blocks(i.get('blocks'), media_url, said)}</li>" for i in b.get("items") or [])
            out.append(f"<ul>{items}</ul>")
        elif kind in ("pageBlockBlockQuote", "pageBlockExpandableBlockQuote"):
            credit = _say(b.get("credit"), said)
            footer = f"<footer>{credit}</footer>" if credit else ""
            out.append(f"<blockquote>{page_blocks(b.get('blocks'), media_url, said)}{footer}</blockquote>")
        elif kind == "pageBlockPullQuote":
            out.append(f'<blockquote class="pull">{_say(b.get("text"), said)}</blockquote>')
        elif kind in ("pageBlockPhoto", "pageBlockVideo", "pageBlockAnimation"):
            out.append(_block_media(b, media_url, said))
        elif kind == "pageBlockAudio":
            url = media_url(_unique_id((b.get("audio") or {}).get("audio")))
            out.append(
                f'<figure><audio controls src="{esc(url)}"></audio>{_caption(b.get("caption"), said)}</figure>'
                if url
                else '<div class="missing">audio not downloaded</div>'
            )
        elif kind in ("pageBlockCollage", "pageBlockSlideshow"):
            out.append(
                f'<div class="iv-gallery">{page_blocks(b.get("blocks"), media_url, said)}</div>{_caption(b.get("caption"), said)}'
            )
        elif kind == "pageBlockCover":
            out.append(page_blocks([b["cover"]], media_url, said))  # TDLib: a cover block always has its block
        elif kind in ("pageBlockEmbedded", "pageBlockEmbeddedPost"):
            url = safe_url(b.get("url", ""))
            label = esc(b.get("author") or url or "embedded content")
            link = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{label}</a>' if url else label
            inner = page_blocks(b.get("blocks"), media_url, said) if b.get("blocks") else ""
            out.append(f'<div class="iv-embed">Embedded: {link}{inner}{_caption(b.get("caption"), said)}</div>')
        elif kind == "pageBlockTable":
            rows = []
            for row in b.get("cells") or []:
                cells = []
                for c in row:
                    tag = "th" if c.get("is_header") else "td"
                    cells.append(f"<{tag}>{_say(c.get('text'), said)}</{tag}>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            out.append(
                f'<table class="iv-table"><caption>{_say(b.get("caption"), said)}</caption>{"".join(rows)}</table>'
            )
        elif kind == "pageBlockDetails":
            opened = " open" if b.get("is_open") else ""
            out.append(
                f"<details{opened}><summary>{_say(b.get('header'), said)}</summary>"
                f"{page_blocks(b.get('blocks'), media_url, said)}</details>"
            )
        elif kind == "pageBlockRelatedArticles":
            items = []
            for article in b.get("articles") or []:
                url = safe_url(article.get("url", "")) or ""
                title = esc(article.get("title") or article.get("url", ""))
                items.append(f'<li><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a></li>')
            out.append(f"<h3>{_say(b.get('header'), said)}</h3><ul>{''.join(items)}</ul>")
        elif kind == "pageBlockMathematicalExpression":
            out.append(f"<pre>{esc(b.get('expression', ''))}</pre>")
        elif kind in ("pageBlockAnchor", "pageBlockChatLink", "pageBlockMap", "pageBlockButtonRow"):
            continue
        else:
            out.append(f'<div class="unsupported">[{esc(kind.removeprefix("pageBlock"))}]</div>')
    return "".join(out)
