"""FxEmbed's translations of an X post (D040: one tab per language the user asked for): Telegram's preview of
the post's FxEmbed address with the language appended, asked only when the post is not in that language already."""

import json
import re
import sqlite3
from typing import Any

from kept.core import registry, urls
from kept.core.settings import LinkSettings, MirrorRule
from kept.core.throttle import Client, Throttle
from kept.sources.x import threads
from kept.store import items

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
    said = threads.language_of(db, url)
    if said:
        return said.lower().split("-")[0] != language and said.lower() not in NO_LANGUAGE
    if language != "ru":
        return True  # no way to tell without X's answer: ask
    texts = [
        items.body(message, lambda unique_id: None).get("preview") or {}
    ]  # Telegram's previews, as the card has them
    from kept.store import captures

    rows = db.execute(
        "SELECT * FROM link_captures WHERE source_url = ? AND kind = 'mirror_preview' AND status = 'ok'", (url,)
    )
    texts += [  # a mirror's answer from the page (D252)
        items.preview(json.loads(c["raw"]), lambda unique_id: None) or {}
        for c in captures.answers(db, rows)
        if c["raw"]
    ]
    words = " ".join(f"{p.get('title') or ''} {(p.get('description') or {}).get('text') or ''}" for p in texts)
    return not reads_as_russian(words)


def fx_urls(url: str, rules: tuple[MirrorRule, ...]) -> list[str]:
    """The post on FxEmbed's hosts: its mirrors there, or the link itself when it is one already."""
    found = [mirror for _, mirror in urls.mirrors_of(url, rules) if urls.on_previewer(mirror)]
    return found + ([url.rstrip("/")] if urls.on_previewer(url) and "/status/" in url else [])


def capture(
    td: Client, db: sqlite3.Connection, message: dict[str, Any], url: str, throttle: Throttle, options: LinkSettings
) -> dict[str, int]:
    """The translation tabs of a linked post: one preview per language of the settings (kind translation)."""
    counts: dict[str, int] = {}
    for post in fx_urls(url, options.mirrors):
        for language in options.translations:
            if not needs_translation(db, message, url, language.language):
                continue
            more, _ = registry.service("link-preview")(
                td, throttle, db, message, f"{post}/{language.language}", "translation", url, note=language.label
            )
            for key, value in more.items():
                counts[key] = counts.get(key, 0) + value
    return counts
