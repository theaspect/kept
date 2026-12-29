"""X posts translated (Q161, D141): every post and liked post not in a language of Settings > Links > Translation
tabs gets one tab per such language, beside its text. FxEmbed's API translates a post when asked with `?lang=`
(`GET api.fxtwitter.com/2/status/{id}?lang=ru`: X's own translation when X has one, else FxEmbed's translation
service): `{translation: {text, source_lang, source_lang_en, target_lang, provider}}`.

A liked post not yet previewed gets its translation in the same request as its preview (previews.PreviewStep asks
with the first language); `TranslationStep` asks for the others: your own posts and the likes already previewed,
once per post and language. Which posts: X's language for the post (the export's `lang`, or FxEmbed's), else, for
Russian, its text does not read as Russian. Each answer is a link capture (kind `x_translation`): a translation, or
none (the post is in that language already, deleted, private), never asked again; an error is, a day later."""

import json
import logging
import sqlite3
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from kept.core import render
from kept.core.message_data import MediaUrl
from kept.core.settings import Translation
from kept.sources.x import previews
from kept.sources.x.translations import NO_LANGUAGE, reads_as_russian

if TYPE_CHECKING:
    from kept.steps.pipeline import Work

log = logging.getLogger("kept.x.translations")

CAPTURE = "x_translation"
PROVIDERS = {"grok": "X (Grok)", "google": "Google"}  # who translated, as FxEmbed names them
SHORT = {"grok": "Grok", "google": "Google"}  # the tab's name: "🇷🇺 Russian · Grok"
REFRESH_SECONDS = 600.0  # the list of posts to translate is looked for again this often (1.5 s on 133,000 items)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def url_of(x_id: str, language: str) -> str:
    return previews.API.format(id=x_id) + f"?lang={language}"


def _base(language: str | None) -> str:
    return (language or "").lower().split("-")[0]


def needs(said: str | None, text: str, language: str) -> bool:
    """Whether a post is worth translating into `language`: X's language for it when known, else, for Russian, its
    text does not read as Russian (any other language: asked)."""
    if said:
        return _base(said) != language and said.lower() not in NO_LANGUAGE
    if not text.strip():
        return False
    return language != "ru" or not reads_as_russian(text)


def outcome(post: dict[str, Any], language: str, label: str) -> tuple[str, str, dict[str, Any] | None]:
    """(status, detail, what is kept) of FxEmbed's answer for one language: "ok" with the translation, or
    "unavailable" (none: the post is in that language already, or FxEmbed gave none)."""
    found = post.get("translation") or {}
    source = _base(found.get("source_lang") or post.get("lang"))
    if not (found.get("text") or "").strip():
        return "unavailable", f"no translation into {label}" + (f" (the post is in {source})" if source else ""), None
    if source == language:
        return "unavailable", f"the post is in {label} already", None
    kept = {k: found.get(k) or "" for k in ("text", "source_lang", "source_lang_en", "target_lang", "provider")}
    return "ok", "", {"language": language, "label": label, "translation": kept}


def keep(
    db: sqlite3.Connection,
    chat: int,
    message: int,
    x_id: str,
    language: str,
    label: str,
    status: str,
    detail: str,
    kept: dict[str, Any] | None,
) -> None:
    """One answer kept as a capture; a translation joins the post's search text. The caller commits."""
    from kept.store import versions

    db.execute(
        "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            chat,
            message,
            url_of(x_id, language),
            CAPTURE,
            f"https://x.com/i/web/status/{x_id}",
            _now(),
            status,
            detail or "",
            json.dumps(kept, ensure_ascii=False) if kept else None,
        ),
    )
    if status == "ok":
        versions.reindex(db, chat, message)


def keep_with_preview(
    db: sqlite3.Connection, chat: int, message: int, x_id: str, post: dict[str, Any], language: Translation
) -> None:
    """A liked post's translation, from the answer that previewed it (asked with `?lang=`)."""
    status, detail, kept = outcome(post, language.language, language.label)
    keep(db, chat, message, x_id, language.language, language.label, status, detail, kept)


CANDIDATES = (
    "SELECT l.chat_id, l.message_id, json_extract(l.raw, '$.x_id'), "
    "coalesce(json_extract(l.raw, '$.record.lang'), json_extract(l.raw, '$.preview.lang')), "
    "json_extract(l.raw, '$.preview.text') FROM latest_versions l WHERE l.source IN ('x export', 'FxEmbed') "
    "AND json_extract(l.raw, '$.x_id') IS NOT NULL "
    # a like not previewed yet is translated with its preview (one request)
    "AND (json_extract(l.raw, '$.kind') = 'post' OR (json_extract(l.raw, '$.kind') = 'like' "
    "AND json_extract(l.raw, '$.preview') IS NOT NULL)) "
    "AND NOT EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = l.chat_id AND c.message_id = l.message_id "
    "AND c.kind = 'x_translation' AND c.url = ? || json_extract(l.raw, '$.x_id') || ? "
    f"AND (c.status IN ('ok', 'unavailable') OR julianday(c.captured_at) > julianday('now', '{previews.RETRY_AFTER}')))"
)


class TranslationStep:
    """Each X post and previewed like not in a language of the settings, translated into it once (D141)."""

    name, phase, unit, batch = "x-translations", "translating X posts", "posts", 1
    uses = ("net:api.fxtwitter.com",)
    power = "low"
    rank = 2  # last (D176): the user, "if there are messages not loaded or files not downloaded, they come first"
    after_sources = True  # and in the background run, only once its Telegram passes are over (runs/mend.py)
    doctor = "X posts and liked posts not translated yet"
    accepts, produces = (), ("capture:x_translation",)  # its text indexed as it is kept: no step waits

    def __init__(self, languages: Iterable[Translation], chat_id: int | None = None) -> None:
        self.languages, self.chat_id, self.errors = tuple(languages), chat_id, 0
        self._found: list | None = None
        self._at = 0.0
        self._kept: set[str] = set()

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return previews._key_chat

    def _look(self, db: sqlite3.Connection) -> list:
        from kept.steps.pipeline import Work

        chat = " AND l.chat_id = ?" if self.chat_id is not None else ""
        found = []
        for language in self.languages:
            prefix, suffix = previews.API.format(id=""), f"?lang={language.language}"
            for c, m, x_id, said, text in db.execute(
                CANDIDATES + chat, (prefix, suffix, *([self.chat_id] if self.chat_id is not None else []))
            ):
                if needs(said, text or "", language.language):
                    found.append(Work(f"xtr|{c}:{m}|{language.language}", (c, m, str(x_id), language)))
        return found

    def pending(self, db: sqlite3.Connection) -> list:
        # the pipeline asks after every post: the list is looked for once, then again after REFRESH_SECONDS
        if self._found is None or time.monotonic() - self._at > REFRESH_SECONDS:
            self._found, self._at, self._kept = self._look(db), time.monotonic(), set()
        return [w for w in self._found if w.key not in self._kept]

    def process(self, db: sqlite3.Connection, batch: list) -> list:
        from kept.steps.pipeline import Done

        if self.errors >= previews.IN_A_ROW:
            raise RuntimeError(f"FxEmbed did not answer {previews.IN_A_ROW} times in a row: asked again on a later run")
        found = []
        for work in batch:
            chat, message, x_id, language = work.payload
            status, detail, post = previews.ask(x_id, language.language)
            self.errors = self.errors + 1 if status == "error" else 0
            if status == "ok" and post is not None:  # "ok" comes with the post
                status, detail, kept = outcome(post, language.language, language.label)
            else:
                kept = None
            found.append(Done(work.key, (chat, message, x_id, language.language, language.label, status, detail, kept)))
        return found

    def keep(self, db: sqlite3.Connection, done: list) -> None:
        for d in done:
            keep(db, *d.result)
            self._kept.add(d.key)
        db.commit()


def capture_parts(
    message: dict[str, Any],
    caps: list[sqlite3.Row],
    media_url: MediaUrl,
    score: Callable[[dict[str, Any], MediaUrl], tuple[int, int]] | None = None,
    archived: Callable[[int, int], int | None] | None = None,
) -> tuple[None, list[Any], list[dict[str, Any]], int, list[Any]]:
    """An X item's captures as its card shows them: its translations, as tabs beside its text (the viewer puts the
    `capture:translation` parts there), one per language, the newest of each."""
    newest: dict[str, dict[str, Any]] = {}
    for c in caps:
        if c["kind"] != CAPTURE or c["status"] != "ok" or not c["raw"]:
            continue
        kept = json.loads(c["raw"])
        said = kept.get("translation") or {}
        source = said.get("source_lang_en") or said.get("source_lang") or "its language"
        provider = said.get("provider") or ""
        by = f" by {PROVIDERS.get(provider.lower(), provider)}" if provider else ""
        newest[kept.get("language") or ""] = {
            "type": "capture:translation",
            # beside this PC's own (Q278: "b", two tabs): "🇷🇺 Russian · Grok"
            "name": f"{kept.get('label') or kept.get('language') or 'translation'} · {SHORT.get(provider.lower(), 'X')}",
            "text": said.get("text") or "",
            "tip": f"translated from {source}{by}, through FxEmbed · {render.local(c['captured_at'], day=True)}",
        }
    return None, [], list(newest.values()), 0, []


def texts_of(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """The post's translations, for the word index: a search in Russian finds a German post."""
    found = []
    for (raw,) in db.execute(
        "SELECT raw FROM link_captures WHERE chat_id = ? AND message_id = ? AND kind = ? AND "
        "status = 'ok' AND raw IS NOT NULL",
        (chat_id, message_id, CAPTURE),
    ):
        text = ((json.loads(raw).get("translation") or {}).get("text") or "").strip()
        if text and text not in found:
            found.append(text)
    return found
