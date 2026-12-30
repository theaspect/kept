"""X posts translated by X's own translation (Q161, D141), a producer of translations like this PC's models (45-TRANSLATION,
step 4, D246): every post and liked post not in a language of Settings > Links > Translation tabs, once per text and
language. FxEmbed's API translates a post when asked with `?lang=` (`GET api.fxtwitter.com/2/status/{id}?lang=ru`:
X's own translation when X has one, else FxEmbed's translation service): `{translation: {text, source_lang,
source_lang_en, target_lang, provider}}`.

A liked post not yet previewed gets its translation in the same request as its preview (previews.PreviewStep asks
with the first language); `TranslationStep` asks for the others: your own posts and the likes already previewed.
Which posts: X's language for the post (the export's `lang`, or FxEmbed's), else, for Russian, its text does not read
as Russian. Each answer is a projection of the post's text (store/projections.py) by the producer `grok`, the
strongest: a translation, or none (`unavailable`: the post is in that language already, deleted, private), never
asked again; an error is, a day later. The card's tab ("🇷🇺 Russian · Grok") and the word index's `translation`
column are the Translation module's, for every producer."""

import json
import logging
import sqlite3
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from kept.core.settings import Translation
from kept.sources.x import previews
from kept.sources.x.translations import NO_LANGUAGE, reads_as_russian
from kept.store import items, projections
from kept.store.projections import TEXT

if TYPE_CHECKING:
    from kept.steps.pipeline import Work

log = logging.getLogger("kept.x.translations")

PROVIDERS = {"grok": "X (Grok)", "google": "Google"}  # who translated, as FxEmbed names them
# the projections' kind of a translation (the Translation module's, 45-TRANSLATION): the strongest producer of it
PRODUCER = projections.Producer(
    "translation", "grok", 3, "1", (TEXT,), "X's own translation (Grok), through FxEmbed", "Grok"
)
REFRESH_SECONDS = 600.0  # the list of posts to translate is looked for again this often
PART = 500  # messages read at once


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


def outcome(post: dict[str, Any], language: str, label: str) -> tuple[str, str, str | None]:
    """(status, detail, translation) of FxEmbed's answer for one language: "ok" with the translation and from what
    and by whom (the tab's tip), or "unavailable" (none: the post is in that language already, or FxEmbed gave
    none)."""
    found = post.get("translation") or {}
    source = _base(found.get("source_lang") or post.get("lang"))
    if not (found.get("text") or "").strip():
        return "unavailable", f"no translation into {label}" + (f" (the post is in {source})" if source else ""), None
    if source == language:
        return "unavailable", f"the post is in {label} already", None
    return "ok", said_how(found.get("source_lang_en") or found.get("source_lang"), found.get("provider")), found["text"]


def said_how(source: str | None, provider: str | None) -> str:
    """A Grok translation's detail, the tab's tip: "from English by X (Grok), through FxEmbed"."""
    by = f" by {PROVIDERS.get(provider.lower(), provider)}" if provider else ""
    return f"from {source or 'its language'}{by}, through FxEmbed"


def text_of(db: sqlite3.Connection, chat: int, message: int) -> str:
    """The post's text as the card shows it (its Item's): the resource its translations are kept of."""
    row = db.execute("SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)).fetchone()
    return (items.item(json.loads(row[0])).text or "").strip() if row else ""


def keep(
    db: sqlite3.Connection, chat: int, message: int, language: str, status: str, detail: str, said: str | None
) -> None:
    """One answer kept as a projection of the post's text; a translation joins the word index of the post (and of
    every message with that text, when it is indexed again). The caller commits."""
    from kept.store import versions

    text = text_of(db, chat, message)
    if not text:
        return
    projections.remember_text(db, text)
    projections.keep(db, PRODUCER, TEXT, projections.text_key(text), status, said, detail, language=language)
    if status == projections.OK:
        versions.reindex(db, chat, message)


def keep_with_preview(
    db: sqlite3.Connection, chat: int, message: int, x_id: str, post: dict[str, Any], language: Translation
) -> None:
    """A liked post's translation, from the answer that previewed it (asked with `?lang=`)."""
    status, detail, said = outcome(post, language.language, language.label)
    keep(db, chat, message, language.language, status, detail, said)


CANDIDATES = (
    "SELECT l.chat_id, l.message_id, json_extract(l.raw, '$.x_id'), "
    "coalesce(json_extract(l.raw, '$.record.lang'), json_extract(l.raw, '$.preview.lang')), "
    "json_extract(l.raw, '$.preview.text') FROM latest_versions l WHERE l.source IN ('x export', 'FxEmbed') "
    "AND json_extract(l.raw, '$.x_id') IS NOT NULL "
    # a like not previewed yet is translated with its preview (one request)
    "AND (json_extract(l.raw, '$.kind') = 'post' OR (json_extract(l.raw, '$.kind') = 'like' "
    "AND json_extract(l.raw, '$.preview') IS NOT NULL))"
)


class TranslationStep:
    """Each X post and previewed like not in a language of the settings, translated into it once (D141)."""

    name, phase, unit, batch = "x-translations", "translating X posts", "posts", 1
    uses = ("net:api.fxtwitter.com",)
    power = "low"
    rank = 2  # last (D176): the user, "if there are messages not loaded or files not downloaded, they come first"
    after_sources = True  # and in the background run, only once its Telegram passes are over (runs/mend.py)
    doctor = "X posts and liked posts not translated yet"
    accepts, produces = (), ("projection:translation",)  # its text indexed as it is kept: no step waits

    def __init__(self, languages: Iterable[Translation], chat_id: int | None = None) -> None:
        self.languages, self.chat_id, self.errors = tuple(languages), chat_id, 0
        self._found: list | None = None
        self._at = 0.0
        self._kept: set[str] = set()

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return previews._key_chat

    def _look(self, db: sqlite3.Connection) -> list:
        """Each post's text that Grok has left to translate into each language (D236's rule: never again once it
        answered), the first post holding it; a post whose language says it needs none is not read."""
        from kept.steps.pipeline import Work

        chat = " AND l.chat_id = ?" if self.chat_id is not None else ""
        rows = db.execute(CANDIDATES + chat, (self.chat_id,) if self.chat_id is not None else ()).fetchall()
        found = []
        for language in self.languages:
            maybe = {(c, m): str(x_id) for c, m, x_id, said, text in rows if needs(said, text or "", language.language)}
            keys = _text_keys(db, list(maybe))
            first: dict[str, tuple[int, int]] = {}
            for at, key in keys.items():
                first.setdefault(key, at)
            for key in projections.left(db, PRODUCER, TEXT, list(first), language.language):
                c, m = first[key]
                found.append(Work(f"xtr|{c}:{m}|{language.language}", (c, m, maybe[(c, m)], language)))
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
            said = None
            if status == "ok" and post is not None:  # "ok" comes with the post
                status, detail, said = outcome(post, language.language, language.label)
            found.append(Done(work.key, (chat, message, language.language, status, detail, said)))
        return found

    def keep(self, db: sqlite3.Connection, done: list) -> None:
        for d in done:
            keep(db, *d.result)
            self._kept.add(d.key)
        db.commit()


def _text_keys(db: sqlite3.Connection, messages: list[tuple[int, int]]) -> dict[tuple[int, int], str]:
    """(chat, message) -> its text's key (the post's text as the card shows it), for posts with a text."""
    by_chat: dict[int, list[int]] = {}
    for chat, message in messages:
        by_chat.setdefault(chat, []).append(message)
    found = {}
    for chat, numbers in by_chat.items():
        for i in range(0, len(numbers), PART):
            part = numbers[i : i + PART]
            for message, raw in db.execute(
                f"SELECT message_id, raw FROM latest_versions WHERE chat_id = ? AND message_id IN "
                f"({','.join('?' * len(part))})",
                (chat, *part),
            ):
                if text := (items.item(json.loads(raw)).text or "").strip():
                    found[(chat, message)] = projections.text_key(text)
    return found
