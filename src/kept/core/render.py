"""Small helpers for the pages and the card parts the modules draw (in the core: lean core item 10): escaping, safe
links, dates, durations, a message's numbers in words. The message card is drawn in the browser from its data (D100: web/components/message.js, message-body.js);
an archived Instant View page is its source's to draw (Telegram's instant_view.py)."""

import contextvars
import html
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any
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


def when(unix: int) -> str:
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M") if unix else ""


def local(stamp: str | None, day: bool = False) -> str:
    """A stored time (ISO, UTC) as this PC's clock shows it: '2026-12-24 11:35', or its day alone. Every date and
    time shown is local (the user, 2026-12-24: "always show date local everywhere"); one that cannot be read is
    shown as it is."""
    if not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return stamp[:10] if day else stamp
    if moment.tzinfo is None:  # kept stores UTC; one written without its zone is UTC too
        from datetime import UTC

        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone().strftime("%Y-%m-%d" if day else "%Y-%m-%d %H:%M")


# Set per request by the viewer: media URL -> "H.264 · 720×1280 · 2:10 · 11.8 MB" (or "").
MEDIA_CAPTION: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar(
    "media_caption", default=lambda url: ""
)


# Set by the chat page: hashtag -> the link that filters this chat by it. Elsewhere: a search for it.
HASHTAG_LINK: contextvars.ContextVar[Callable[[str], str]] = contextvars.ContextVar(
    "hashtag_link", default=lambda tag: "/search?q=" + quote("#" + tag)
)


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


def stats_parts(numbers: dict[str, Any] | None) -> list[str]:
    """['👁 3', '↪ 1', '💬 2', '👍 5', ...] from a message's numbers (store/items.numbers); empty when all are zero."""
    numbers = numbers or {}
    parts = [
        f"{mark} {compact(numbers[key])}"
        for key, mark in (("views", "👁"), ("forwards", "↪"), ("replies", "💬"))
        if numbers.get(key)
    ]
    return parts + [f"{label} {compact(count)}" for label, count in numbers.get("reactions") or [] if count]


def raw_json(text: str) -> dict[str, Any]:
    return json.loads(text)
