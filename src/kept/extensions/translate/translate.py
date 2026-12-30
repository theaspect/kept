"""Translation on this PC (D237, 10-product/45-TRANSLATION): every message's text not in a language of *Translation
tabs* translated by a Qwen model through the shared llama-server (steps/llama.py), kept as a projection of the text
(store/projections.py, D236), so a text met in five chats is translated once.

- **Which texts:** the suppliers' (the service `translatable`): this module supplies every source's message text (its
  Item's), worth it when it has three words or more beside its links, hashtags and names, and, for Russian, does not
  read as Russian already.
- **Who:** `qwen-4b` (strength 2, the default) or `qwen-0.8b` (strength 1); a text with a translation at least as
  strong is left alone (X's Grok, strength 3: until it is a producer too, a post with Grok's translation counts).
- **How:** a request per chunk of about CHUNK characters (paragraphs kept whole when they fit), the model asked for
  the translation alone; thinking off. The same model the pictures are read with, in the same process: one copy on the
  card.
"""

import hashlib
import json
import logging
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from kept.core import config, registry, render
from kept.steps import llama
from kept.store import items, projections
from kept.store.projections import ERROR, OK, TEXT, Producer

if TYPE_CHECKING:
    from kept.core.settings import Translation
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.translate")

KIND = "translation"
SUPPLIER = "translatable"  # a source's texts: (db, languages) -> [(chat, message, text)], maybe worth translating
# its properties: "asked" (supplied only when Settings say all: articles, Q291), "searchable" (False: not in the word
# index, so its translation is not either)
Supply = tuple[Callable[..., Iterable[tuple[int, int, str]]], Mapping[str, Any]]
CHUNK = 1500  # characters one request translates at most
ANSWER_TOKENS = 2048  # a chunk's translation at most
REFRESH_SECONDS = 3600.0  # the texts left are looked for again this often (15 s on the user's archive)
LANGUAGES = {"ru": "Russian", "en": "English", "uk": "Ukrainian", "de": "German", "fr": "French", "es": "Spanish",
             "it": "Italian", "pt": "Portuguese", "pl": "Polish", "ja": "Japanese", "zh": "Chinese", "ko": "Korean",
             "tr": "Turkish", "ar": "Arabic", "he": "Hebrew", "nl": "Dutch"}  # fmt: skip
PROMPT = (
    "Translate the user's text into {language}. Keep line breaks, links, @names, #hashtags and emoji as they are. "
    "Answer with the translation alone, nothing before or after it."
)
VERSION = "1:" + hashlib.sha256(PROMPT.encode()).hexdigest()[:8]  # a new wording: texts translated again
MODELS = {  # the setting's choice -> (producer, for people, strength, the vision model whose files it uses)
    "4b": ("qwen-4b", "Qwen3.5-4B on this PC", 2, "vision-4b"),
    "0.8b": ("qwen-0.8b", "Qwen3.5-0.8B on this PC", 1, "vision-0.8b"),
}
_LINK = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*|[@#]\w+", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{2,}")


def producer(size: str) -> Producer:
    name, title, strength, _ = MODELS[size]
    return Producer(KIND, name, strength, VERSION, (TEXT,), title, "this PC")


PRODUCERS = tuple(producer(size) for size in MODELS)


def spec(size: str) -> llama.Spec:
    """The model as the pictures' reader runs it (steps/ocr/vision.py): the same Spec, so the same process serves
    both."""
    from kept.steps.ocr import vision

    _, _, _, key = MODELS[size]
    title, weights, projector = vision.MODELS[key]
    models = config.models_dir()
    return llama.Spec(title, models / weights, models / projector, vision.CONTEXT, vision.IMAGE_TOKENS)


def missing(size: str) -> str:
    """Why the model cannot run here, or ""."""
    if size not in MODELS:
        return "no model chosen (Settings, Translation)"
    if not llama.SERVER.exists():
        return f"{llama.SERVER.name} is missing (scripts\\build.cmd builds it)"
    wanted = spec(size)
    for path in (wanted.weights, wanted.projector):
        if path is not None and not path.exists():
            return f"{wanted.title} is not downloaded (Settings, Data and models)"
    return ""


# ---------------------------------------------------------------- which texts


def text_of(message: dict[str, Any]) -> str:
    """The text a message is translated by: its Item's (any source's), trimmed."""
    return (items.item(message).text or "").strip()


def worth(text: str, language: str) -> bool:
    """Whether a text is worth translating into `language`: three words beside its links, hashtags and names, and, for
    Russian, it does not read as Russian already (X's check, x/translations.reads_as_russian)."""
    from kept.sources.x.translations import reads_as_russian

    if len(_WORD.findall(_LINK.sub(" ", text))) < 3:
        return False
    return language != "ru" or not reads_as_russian(text)


_NOT_LATIN = bytes(b for b in range(256) if not (65 <= b <= 90 or 97 <= b <= 122))


def russian_at_a_glance(text: str) -> bool:
    """x/translations.reads_as_russian's rule (ten Cyrillic letters at least, more than twice the Latin ones, none only
    Ukrainian or Belarusian have) counted on the UTF-8 bytes, at C's speed: its regular expressions took 12 s of the
    supply's 35 over 283,000 texts. Cyrillic letters from U+0400 to U+047F lead with the bytes D0 and D1."""
    from kept.sources.x.translations import NOT_RUSSIAN

    raw = text.encode("utf-8")
    cyrillic = raw.count(0xD0) + raw.count(0xD1)
    latin = len(raw.translate(None, _NOT_LATIN))
    return cyrillic >= 10 and cyrillic > 2 * latin and not NOT_RUSSIAN.search(text)


def messages(db: sqlite3.Connection, languages: Iterable[str] = ()) -> Iterator[tuple[int, int, str]]:
    """This module's supply (`translatable`): every message's text, any source's, that may be worth translating into
    one of `languages`. A first look at the facts' own text (no links, hashtags or names: three words, and not read as
    Russian when Russian is the only language) leaves out most messages before their stored JSON is read: 78 s for
    the user's 418,000 messages without it (2026-12-29). A post X's Grok translated is left out by the projections'
    rule (Grok the stronger, D246)."""
    russian_only = list(languages) == ["ru"]
    by_chat: dict[int, list[int]] = {}
    for chat, message, own in db.execute(
        "SELECT chat_id, message_id, own_text FROM message_facts WHERE length(own_text) >= 12"
    ):
        if own.count(" ") < 2 or (russian_only and russian_at_a_glance(own)):
            continue
        by_chat.setdefault(chat, []).append(message)
    for chat, numbers in by_chat.items():
        for i in range(0, len(numbers), 500):
            part = numbers[i : i + 500]
            for message, raw in db.execute(
                f"SELECT message_id, raw FROM latest_versions WHERE chat_id = ? AND message_id IN ({','.join('?' * len(part))})",
                (chat, *part),
            ):
                text = text_of(json.loads(raw))
                if text:
                    yield chat, message, text


@dataclass
class Wanted:
    """One text to translate into one language, and the messages holding it."""

    key: str
    text: str
    language: str
    subjects: list[tuple[int, int]] = field(default_factory=list)
    last: bool = False  # only an asked-for supply's (articles): a pass of its own after every other text (Q291)
    searchable: bool = True  # a supply's in the word index (a message's text, its preview): reindexed when kept


def supplies(articles: bool = False) -> list[Supply]:
    """Every supplier's texts (`translatable`) and its properties; the ones given only when asked for (articles) when
    `articles` (Settings > Translation > Articles: all)."""
    return [
        (r.value, r.service.properties)
        for r in registry.REGISTRY.references(SUPPLIER)
        if articles or not r.service.properties.get("asked")
    ]


def wanted(
    db: sqlite3.Connection, made_by: Producer, languages: Iterable[str], given: list[Supply] | None = None
) -> list[Wanted]:
    """Each text the suppliers give (`given`, else every supplier but the asked-for ones), worth translating, that this
    producer has left to translate (D236's rule), into each language. A text also given by a supply not asked for is
    not in the last pass."""
    texts: dict[str, Wanted] = {}
    languages = list(languages)
    for supply, properties in supplies() if given is None else given:
        last, searchable = bool(properties.get("asked")), properties.get("searchable", True) is not False
        for chat, message, text in supply(db, languages):
            w = texts.setdefault(projections.text_key(text), Wanted("", text, "", [], last, searchable))
            w.subjects.append((chat, message))
            w.last, w.searchable = w.last and last, w.searchable or searchable
    found = []
    for language in languages:
        worth_it = [k for k, w in texts.items() if worth(w.text, language)]
        for key in projections.left(db, made_by, TEXT, worth_it, language):
            w = texts[key]
            found.append(Wanted(key, w.text, language, w.subjects, w.last, w.searchable))
    return found


# ---------------------------------------------------------------- the engine


def chunks(text: str, size: int | None = None) -> list[str]:
    """A text cut into chunks of `size` (CHUNK) characters at most: whole paragraphs where they fit, else sentences,
    else hard."""
    size = size or CHUNK
    found, current = [], ""
    for paragraph in re.split(r"(\n\s*\n)", text):
        if len(current) + len(paragraph) <= size:
            current += paragraph
            continue
        if current.strip():
            found.append(current)
        current = ""
        while len(paragraph) > size:
            cut = max(paragraph.rfind(". ", 0, size), paragraph.rfind("\n", 0, size))
            cut = cut + 1 if cut > size // 3 else size
            found.append(paragraph[:cut])
            paragraph = paragraph[cut:]
        current = paragraph
    if current.strip():
        found.append(current)
    return [p.strip() for p in found if p.strip()]


class Engine:
    """A Qwen model translating through the shared server: started on first use, let go by `close`."""

    uses_gpu = True

    def __init__(self, size: str) -> None:
        self.size = size
        self.producer = producer(size)
        self.name = self.producer.name
        self.title = self.producer.title
        self.spec = spec(size)
        self.weights, self.projector = self.spec.weights, self.spec.projector  # the card's lease sizes it by these
        self.server_model = self.spec.model  # loaded once with the pictures' reader (steps/gpu.py)
        self._server: llama.Server | None = None

    def translate(self, text: str, language: str) -> str:
        if self._server is None:
            self._server = llama.acquire(self.spec)
        name = LANGUAGES.get(language, language)
        said = []
        for chunk in chunks(text):
            answer = self._server.chat(
                [{"role": "system", "content": PROMPT.format(language=name)}, {"role": "user", "content": chunk}],
                ANSWER_TOKENS,
            )
            said.append(answer.strip())
        return "\n\n".join(s for s in said if s)

    def close(self) -> None:
        if self._server is not None:
            llama.release(self._server)
        self._server = None


# ---------------------------------------------------------------- the step


class TranslateStep:
    """Every text left to translate on this PC (D237): after Telegram's passes (D176), taking turns on the card with
    text in pictures, of the same rank (D241)."""

    name, phase, unit, batch = "translate", "translating on this PC", "texts", 4
    rank = 1
    after_sources = True
    power = "high"
    uses = ("gpu",)
    asked = False  # True for one article's Translate button: first on the card (Q292)
    doctor = "Texts not translated yet"
    # nothing the runner orders by: the search index accepts any text and would wait for hours of translation (D176:
    # it goes first); the module's Dataflow says `text:translation`, the word index's column
    accepts, produces = (), ()

    def __init__(
        self,
        engine: Engine,
        languages: tuple["Translation", ...],
        chat_id: int | None = None,
        given: list[Supply] | None = None,
    ) -> None:
        self.engine, self.languages, self.chat_id = engine, languages, chat_id
        self.given = supplies() if given is None else given  # what it translates: the suppliers' texts, or one article
        self._found: list[Wanted] | None = None
        self._at = 0.0

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return lambda work: work.payload.subjects[0][0]

    def pass_of(self, work: "Work") -> int:
        """The articles after every message and preview, whichever chat (Q291: "a" when Settings say all)."""
        return int(work.payload.last)

    def pending(self, db: sqlite3.Connection) -> list["Work"]:
        from kept.steps.pipeline import Work

        if self._found is None or time.monotonic() - self._at > REFRESH_SECONDS:
            self._found = wanted(db, self.engine.producer, [t.language for t in self.languages], self.given)
            self._at = time.monotonic()
        found = self._found
        if self.chat_id is not None:
            found = [w for w in found if any(c == self.chat_id for c, _ in w.subjects)]
        done = {
            (key, language)
            for key, language in db.execute(
                "SELECT resource_key, language FROM projections WHERE kind = ? AND producer = ? AND resource_kind = ?",
                (KIND, self.engine.producer.name, TEXT),
            )
        } if found else set()  # fmt: skip
        return [
            Work(f"tr|{w.subjects[0][0]}:{w.subjects[0][1]}|{w.language}|{w.key[:16]}", w)
            for w in found
            if (w.key, w.language) not in done
        ]

    def process(self, db: sqlite3.Connection, batch: list["Work"]) -> list["Done"]:
        from kept.steps.pipeline import Done

        found = []
        for work in batch:
            w: Wanted = work.payload
            try:
                found.append(Done(work.key, (w, OK, self.engine.translate(w.text, w.language), "")))
            except (OSError, RuntimeError, ValueError) as e:  # the server stopped, an answer not read: a day later
                found.append(Done(work.key, (w, ERROR, None, str(e)[:300])))
        return found

    def keep(self, db: sqlite3.Connection, done: list["Done"]) -> None:
        from kept.store import versions

        for d in done:
            w, status, value, detail = d.result
            projections.remember_text(db, w.text)
            projections.keep(db, self.engine.producer, TEXT, w.key, status, value, detail, language=w.language)
            if status == OK and w.searchable:
                for chat, message in w.subjects:  # its translation joins the word index (`seen:translation`)
                    versions.reindex(db, chat, message)
        db.commit()

    def close(self) -> None:
        self.engine.close()


# ---------------------------------------------------------------- on the card and in the search


def _labels() -> dict[str, str]:
    from kept.core import settings

    return {t.language: t.label for t in settings.load().links.translations}


def translations_by_message(db: sqlite3.Connection, messages: dict[Any, dict[str, Any]]) -> dict[Any, list[dict]]:
    """Each message's translations on this PC as tabs (the `translations-of-messages` service, for a page of cards in
    one query): its key ((chat, message) on a page) -> one tab per language and producer, the strongest first
    ("🇷🇺 Russian · this PC"): beside its text ({name, text, tip}), and beside its link preview ({name, preview, said,
    tip}: the preview its source shows first, with its texts translated, through `previews-of-messages`)."""
    keys = {m: projections.text_key(text) for m, message in messages.items() if (text := text_of(message))}
    shown: dict[Any, tuple] = {}
    for of_page in registry.services("previews-of-messages"):
        shown.update(of_page(db, messages))
    parts = {m: {projections.text_key(t): t for t in texts} for m, (texts, _) in shown.items()}
    wanted = set(keys.values()) | {k for found in parts.values() for k in found}
    if not wanted:
        return {}
    made = projections.made_of(db, TEXT, sorted(wanted), KIND)
    labels, found = _labels(), {}
    every = projections.producers(KIND)  # this PC's models and the others' (Grok: D246), the strongest first
    names, tabs_of = {p.name for p in every}, {p.name: p.tab or p.title for p in every}
    tip = _tip

    for m in keys.keys() | shown.keys():
        tabs: list[dict[str, Any]] = [
            {"name": f"{label} · {tabs_of[t['producer']]}", "text": t["value"] or "", "tip": tip(t)}
            for language, label in labels.items()
            for t in made.get(keys.get(m, ""), [])
            if t["language"] == language and t["producer"] in names
        ]
        for language, label in labels.items():
            for name in (p.name for p in every):  # the strongest first
                said = {
                    text: t
                    for key, text in parts.get(m, {}).items()
                    for t in made.get(key, [])
                    if t["language"] == language and t["producer"] == name and t["value"]
                }
                if said:
                    values = {text: t["value"] for text, t in said.items()}
                    tabs.append(
                        {
                            "name": f"{label} · {tabs_of[name]}",
                            "preview": shown[m][1](values),
                            "said": list(values.values()),
                            "tip": tip(next(iter(said.values()))),
                        }
                    )
        if tabs:
            found[m] = tabs
    return found


def _tip(t: dict[str, Any]) -> str:
    """A tab's tip: from what and by whom (a producer that says it: Grok's "from English by X (Grok), through
    FxEmbed"), when."""
    when = render.local(t["made_at"], day=True)
    if t.get("detail"):
        return f"translated {t['detail']} · {when}"
    names = {p.name: p.title for p in projections.producers(KIND)}
    return f"translated by {names.get(t['producer'], t['producer'])} · {when}"


def translations_of_texts(db: sqlite3.Connection, texts: list[str]) -> list[dict[str, Any]]:
    """`translations-of-texts`: the translations on this PC of a page's texts (an article's, 45-TRANSLATION step 3c),
    a tab per language and producer, the strongest first: {name, said: {text: translation}, worth: how many of the
    texts are worth translating into its language, tip}."""
    keys = {projections.text_key(t): t for t in texts}
    made = projections.made_of(db, TEXT, sorted(keys), KIND) if keys else {}
    tabs = []
    for language, label in _labels().items():
        for p in projections.producers(KIND):  # the strongest first
            said = {
                keys[key]: t
                for key, found in made.items()
                for t in found
                if t["language"] == language and t["producer"] == p.name and t["value"]
            }
            if said:
                tabs.append(
                    {
                        "name": f"{label} · {p.tab or p.title}",
                        "said": {text: t["value"] for text, t in said.items()},
                        "worth": sum(worth(text, language) for text in texts),
                        "tip": _tip(next(iter(said.values()))),
                    }
                )
    return tabs


def untranslated(db: sqlite3.Connection, texts: list[str]) -> int:
    """`untranslated-texts`: how many of a page's texts, worth translating into a language of the tabs, have no
    translation into it on this PC yet (its Translate button shows while some have not)."""
    keys = {projections.text_key(t): t for t in texts}
    made = projections.made_of(db, TEXT, sorted(keys), KIND) if keys else {}
    return sum(
        1
        for language in _labels()
        for key, text in keys.items()
        if worth(text, language) and not any(t["language"] == language and t["value"] for t in made.get(key, []))
    )


def translations_of(db: sqlite3.Connection, message: dict[str, Any]) -> list[dict[str, Any]]:
    """One message's tabs (translations_by_message)."""
    return translations_by_message(db, {0: message}).get(0, [])


def texts_of_message(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """Its translations for the word index (the `texts-of-message` service: the column `translation`): its text's,
    and its preview's title and description."""
    row = db.execute(
        "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    ).fetchone()
    if row is None:
        return []
    tabs = translations_of(db, json.loads(row[0]))
    return [t["text"] for t in tabs if t.get("text")] + [x for t in tabs for x in t.get("said", [])]


def holds_texts(db: sqlite3.Connection) -> bool:
    """Whether any translation is kept (the `holds-message-texts` service: none, the word index's column is added
    empty)."""
    names = [p.name for p in projections.producers(KIND)]
    return (
        db.execute(
            f"SELECT 1 FROM projections WHERE kind = ? AND producer IN ({', '.join('?' * len(names))}) LIMIT 1",
            (KIND, *names),
        ).fetchone()
        is not None
    )
