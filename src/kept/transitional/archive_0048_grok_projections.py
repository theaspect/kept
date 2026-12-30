"""Archive schema 47 -> 48: X's own translations (Grok, through FxEmbed) become projections (45-TRANSLATION step 4,
D246): each answer kept as a capture `x_translation` (D141), a translation or none, is now a projection of the post's
text by the producer `grok` (strength 3), so the Translation module draws its tab and indexes it like this PC's, and a
post Grok answered for is never asked again. An error is not carried over: asked again. The captures stay, FxEmbed's
answers as they came, read by nothing. The word index of the posts with a translation is made again once
(archive.INDEX_TEXT 3): their translation moves from the `captions` column to `translation`. 5,162 translations and
20,810 answers of none on the user's archive.

- From: schema 47. To: schema 48 (no table changes: rows of `texts` and `projections`).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import sqlite3
import unicodedata
from urllib.parse import parse_qs, urlsplit

from kept.transitional import ARCHIVE

PROVIDERS = {"grok": "X (Grok)", "google": "Google"}  # as post_translations named them in 1.3.0


def _language(url: str, kept: dict) -> str:
    return kept.get("language") or (parse_qs(urlsplit(url).query).get("lang") or [""])[0]


def _detail(said: dict) -> str:
    """The tab's tip, as post_translations.said_how says it: "from English by X (Grok), through FxEmbed"."""
    provider = said.get("provider") or ""
    by = f" by {PROVIDERS.get(provider.lower(), provider)}" if provider else ""
    return f"from {said.get('source_lang_en') or said.get('source_lang') or 'its language'}{by}, through FxEmbed"


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.store import items, projections

    texts: dict[tuple[int, int], str] = {}
    rows = db.execute(
        "SELECT chat_id, message_id, url, status, detail, raw, captured_at FROM link_captures "
        "WHERE kind = 'x_translation' AND status IN ('ok', 'unavailable') ORDER BY id"
    ).fetchall()
    for chat, message, url, status, detail, raw, at in rows:  # the newest answer last: it stays
        if (chat, message) not in texts:
            found = db.execute(
                "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
            ).fetchone()
            texts[(chat, message)] = (items.item(json.loads(found[0])).text or "").strip() if found else ""
        text = texts[(chat, message)]
        kept = json.loads(raw) if raw else {}
        language = _language(url, kept)
        if not (text and language):
            continue
        said = kept.get("translation") or {}
        value = (said.get("text") or "").strip() if status == "ok" else None
        if status == "ok" and not value:
            continue
        key = projections.text_key(text)
        db.execute(
            "INSERT OR IGNORE INTO texts (text_hash, text, first_seen) VALUES (?, ?, ?)",
            (key, unicodedata.normalize("NFC", text), at),
        )
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('text', ?, 'translation', ?, 'grok', 3, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO UPDATE SET status = "
            "excluded.status, detail = excluded.detail, value = excluded.value, made_at = excluded.made_at "
            "WHERE projections.status != 'ok' OR excluded.status = 'ok'",  # a later "none" leaves a translation
            (key, language, status, _detail(said) if status == "ok" else detail or "", value, at),
        )


ARCHIVE[48] = _upgrade
