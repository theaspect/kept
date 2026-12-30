"""Telegram's link previews as texts to translate (45-TRANSLATION, step 3b): the preview a text message's card shows
first, its title and description each a text of its own, supplied to the translation (`translatable`) and given back
to it for a page of cards (`previews-of-messages`) with the copy that puts their translations in place: the card draws
that copy as a tab beside the preview, the same way as the preview itself. And the Instant View articles (step 3c):
each text an article's page shows, supplied only when asked for (Q291: the setting says all, or an article's
Translate button: `article-texts`)."""

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from kept.core import render
from kept.sources.telegram import instant_view

PREVIEWS = ("link_preview", "mirror_preview")  # captures holding a preview in Telegram's form


def preview_texts(preview: dict[str, Any] | None) -> list[str]:
    """What of a link preview is translated: its title and its description."""
    if not preview:
        return []
    said = [preview.get("title") or "", (preview.get("description") or {}).get("text") or ""]
    return [t.strip() for t in said if t.strip()]


def shown_preview(message: dict[str, Any], caps: Iterable[Any]) -> dict[str, Any] | None:
    """The preview a text message's card shows first (captured.capture_parts): Telegram's own, else the first captured
    (a preview built later, a mirror's); None for a caption (its links' previews are notes, not tabs) and for a link
    FxEmbed translated already (its tab says it, as Grok's posts are left out: 45-TRANSLATION, step 4)."""
    content = message.get("content") or {}
    if content.get("@type") != "messageText":
        return None
    caps = [c for c in caps if c["status"] == "ok"]
    if any(c["kind"] == "translation" for c in caps):
        return None
    if own := content.get("link_preview"):
        return own
    captured = sorted((c for c in caps if c["kind"] in PREVIEWS and c["raw"]), key=lambda c: c["id"])
    return render.raw_json(captured[0]["raw"]) if captured else None


def with_translations(preview: dict[str, Any], said: dict[str, str]) -> dict[str, Any]:
    """A copy of the preview with its title and description replaced by their translations (original -> translated)."""
    copy = dict(preview)
    title = (preview.get("title") or "").strip()
    description = ((preview.get("description") or {}).get("text") or "").strip()
    if title in said:
        copy["title"] = said[title]
    if description in said:
        copy["description"] = {"@type": "formattedText", "text": said[description], "entities": []}
    return copy


def _captures(db: sqlite3.Connection, where: str = "", args: tuple = ()) -> dict[tuple[int, int], list[dict[str, Any]]]:
    from kept.store import captures

    found: dict[tuple[int, int], list[dict[str, Any]]] = {}
    rows = db.execute(
        "SELECT * FROM link_captures WHERE status = 'ok' "  # whole rows: a page kind's page may be its source_url
        f"AND kind IN ('link_preview', 'mirror_preview', 'translation'){where}",
        args,
    )
    for c in captures.answers(db, rows):  # a page kind's answer from the page (D252)
        found.setdefault((c["chat_id"], c["message_id"]), []).append(
            {"id": c["id"], "kind": c["kind"], "status": c["status"], "raw": c["raw"]}
        )
    return found


def previews(db: sqlite3.Connection, languages: Iterable[str] = ()) -> Iterator[tuple[int, int, str]]:
    """The supply (`translatable`): the title and description of each text message's preview as its card shows it.
    Telegram's own previews read straight from the stored JSON (4.5 s with the captured ones for the user's 17,000
    texts, 2026-12-30); a message with only a captured one is read with its captures."""
    caps = _captures(db)
    translated = {m for m, found in caps.items() if any(c["kind"] == "translation" for c in found)}
    own = set()
    for chat, message, title, description in db.execute(
        "SELECT chat_id, message_id, json_extract(raw, '$.content.link_preview.title'), "
        "json_extract(raw, '$.content.link_preview.description.text') FROM latest_versions "
        "WHERE json_extract(raw, '$.content.link_preview') IS NOT NULL "
        "AND json_extract(raw, '$.content.@type') = 'messageText'"
    ):
        own.add((chat, message))
        if (chat, message) not in translated:
            for text in preview_texts({"title": title, "description": {"text": description}}):
                yield chat, message, text
    by_chat: dict[int, list[int]] = {}
    for chat, message in caps.keys() - own - translated:
        by_chat.setdefault(chat, []).append(message)
    for chat, numbers in by_chat.items():
        for i in range(0, len(numbers), 500):
            part = numbers[i : i + 500]
            for message, raw in db.execute(
                f"SELECT message_id, raw FROM latest_versions WHERE chat_id = ? AND message_id IN ({','.join('?' * len(part))})",
                (chat, *part),
            ):
                for text in preview_texts(shown_preview(json.loads(raw), caps[(chat, message)])):
                    yield chat, message, text


def previews_of_messages(
    db: sqlite3.Connection, messages: dict[Any, dict[str, Any]]
) -> dict[Any, tuple[list[str], Callable[[dict[str, str]], dict[str, Any]]]]:
    """`previews-of-messages`: for a page of cards (key -> message), each text message's preview texts and the copy
    with their translations (with_translations); its captures in a query per chat."""
    by_chat: dict[int, dict[int, Any]] = {}
    for key, message in messages.items():
        chat, number = message.get("chat_id"), message.get("id")
        if (message.get("content") or {}).get("@type") == "messageText" and isinstance(chat, int) and isinstance(number, int):  # fmt: skip
            by_chat.setdefault(chat, {})[number] = key
    caps: dict[Any, list[dict[str, Any]]] = {}
    for chat, keys in by_chat.items():
        numbers = list(keys)
        found = _captures(db, f" AND chat_id = ? AND message_id IN ({','.join('?' * len(numbers))})", (chat, *numbers))
        caps.update({keys[number]: rows for (_, number), rows in found.items()})
    shown: dict[Any, tuple[list[str], Callable[[dict[str, str]], dict[str, Any]]]] = {}
    for key, message in messages.items():
        if (preview := shown_preview(message, caps.get(key, []))) and (texts := preview_texts(preview)):
            shown[key] = (texts, lambda said, preview=preview: with_translations(preview, said))
    return shown


def articles(db: sqlite3.Connection, languages: Iterable[str] = ()) -> Iterator[tuple[int, int, str]]:
    """The articles' supply (`translatable`, asked for: Q291): each article's newest version, the texts its page shows
    (instant_view.page_texts), under the message that linked it. 51,700 texts worth translating into Russian of the
    user's 5,020 articles, 10.2 million characters, read in 9 s (2026-12-30)."""
    from kept.store import captures

    rows = db.execute(
        "SELECT * FROM link_captures WHERE id IN (SELECT max(id) FROM link_captures WHERE kind = 'instant_view' AND "
        "status = 'ok' GROUP BY url)"
    )
    for c in captures.answers(db, rows):  # its newest version: the page's article (D252)
        for text in instant_view.page_texts(render.raw_json(c["raw"]) if c["raw"] else {}):
            yield c["chat_id"], c["message_id"], text


def article_texts(db: sqlite3.Connection, capture: int) -> list[tuple[int, int, str]]:
    """`article-texts`: one archived article's texts (its page /iv/N), under the message that linked it; none when no
    such article was archived."""
    from kept.store import captures

    found = captures.article(db, capture)  # the article as this capture had it (D252)
    if found is None or not found["raw"]:
        return []
    return [
        (found["chat_id"], found["message_id"], text) for text in instant_view.page_texts(render.raw_json(found["raw"]))
    ]
