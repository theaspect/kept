"""Smart search (Q28): words and filters in one query, across every chat.

    cats has:video site:twitter -is:deleted from:"News" in:"Saved Messages" after:2026-01-01

- Words are searched in texts, captions and link previews (full text); the last word may be a prefix.
- `#hashtag`: messages Telegram marked with that hashtag (in their own text, not in a preview).
- `tag:<name>`: messages carrying one of your own tags (added in the viewer).
- `folder:<path>`: pictures imported from that folder or one under it (`folder:Trips`, `folder:"Trips/2019"`, D231).
- Filters: `has:video|photo|voice|audio|document|file|link|preview|iv`, `type:pdf` (a file's type or extension, in
  the message or its previews), `site:twitter|x|youtube|yt`,
  `is:edited|deleted|failed|pending|broken|direct|forwarded|imported|translated`, `is:mine|editable` (yours; yours Telegram would let you
  edit, D228), `from:<name or id>` (a forward's origin, or
  `from:direct`), `in:<chat name or id>`, `source:telegram|x` (whose archive the chat is in, D227), `after:<date>`,
  `before:<date>`: a date YYYY-MM-DD, or a relative time
  as in Grafana, `now` and the minus optional: `after:1M` (= now-1M), `after:7d/d`, last month `after:1M/M
  before:1M/M` (core/dates.py, D226).
- `seen:text|ocr|transcript|captions` (with words): where the words were found: the message's own text (caption, link
  preview), text read in its pictures, what is said in its videos and voice messages (`seen:speech` too), a linked
  post's captions; `-seen:ocr` leaves that kind out (D105).
- `-` in front of a word or a filter excludes it; quotes keep spaces. Everything must match.
- An unknown `key:value` is searched as a word (so a URL like https://x.com still works).
"""

import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from kept.core import dates
from kept.store import tags

log = logging.getLogger("kept.search")

TAG_TERMS: dict[tuple[str, str], str] = {
    ("has", "video"): "video",
    ("has", "photo"): "photo",
    ("has", "voice"): "voice",
    ("has", "link"): "link",
    ("has", "preview"): "preview",
    ("has", "document"): "document",
    ("has", "audio"): "audio",
    ("has", "file"): "file",
    ("has", "iv"): "iv",
    ("site", "twitter"): "twitter",
    ("site", "x"): "twitter",
    ("site", "youtube"): "youtube",
    ("site", "yt"): "youtube",
    ("is", "edited"): "edited",
    ("is", "deleted"): "deleted",
    ("is", "failed"): "failed",
    ("is", "gone"): "gone",
    ("is", "pending"): "pending",
    ("is", "broken"): "broken",
    ("is", "direct"): "direct",
    ("is", "imported"): "imported",
    ("is", "translated"): "translated",
}
# The term the sidebar's tag stands for, shown in the search box.
TERM_OF_TAG = {
    key: f"{kind}:{value}"
    for (kind, value), key in TAG_TERMS.items()
    if (kind, value) not in (("site", "x"), ("site", "yt"))
}

# A file's type by its extension, where the type's own name says otherwise (Telegram gives every file a MIME type;
# only stored ones have an extension). Any other: the MIME type ends in it, or holds it ("zip": x-zip-compressed).
MIME_OF = {
    "mp3": "audio/mpeg",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "txt": "text/plain",
    "doc": "/msword",
    "docx": "wordprocessingml",
    "xls": "ms-excel",
    "xlsx": "spreadsheetml",
    "ppt": "ms-powerpoint",
    "pptx": "presentationml",
    "mkv": "matroska",
    "mov": "quicktime",
    "m4a": "audio/mp4",
    "apk": "android.package",
    "7z": "7z-compressed",
    "gz": "gzip",
    "tgs": "x-tgsticker",
    "webm": "/webm",
    "ogg": "/ogg",
}

TOKEN = re.compile(r'(-?)(?:([A-Za-z]+):)?(?:"([^"]*)"?|(\S+))')


@dataclass
class Query:
    words: list[str] = field(default_factory=list)
    not_words: list[str] = field(default_factory=list)
    tags: list[tuple[str, bool]] = field(default_factory=list)  # (tag key, excluded)
    sources: list[tuple[str, bool]] = field(default_factory=list)  # from: name or id
    chats: list[tuple[str, bool]] = field(default_factory=list)  # in: name or id
    origins: list[tuple[str, bool]] = field(default_factory=list)  # source: telegram, x (the module's name)
    own: list[tuple[str, bool]] = field(default_factory=list)  # is:mine, is:editable (D228)
    hosts: list[tuple[str, bool]] = field(default_factory=list)  # site: any other site, part of its host name
    types: list[tuple[str, bool]] = field(default_factory=list)  # type: a file's extension ("pdf")
    seen: list[tuple[str, bool]] = field(default_factory=list)  # seen: where the words are (an index column)
    exact: set[str] = field(default_factory=set)  # words the user put in quotes: found as written, no other forms
    after: str | None = None
    before: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def filtered(self) -> bool:
        return bool(
            self.tags
            or self.sources
            or self.chats
            or self.origins
            or self.own
            or self.hosts
            or self.types
            or self.after
            or self.before
            or self.not_words
        )

    @property
    def empty(self) -> bool:
        return not (self.words or self.filtered)


def parse(text: str) -> Query:
    q = Query()
    for match in TOKEN.finditer(text or ""):
        minus, key, quoted, bare = match.groups()
        value = quoted if quoted is not None else (bare or "")
        excluded = minus == "-"
        kind = (key or "").lower()
        if not kind:
            if re.fullmatch(r"#\w+", value):  # a hashtag: only messages Telegram marked with it
                q.tags.append((f"hashtag:{value[1:].lower()}", excluded))
            elif value:
                (q.not_words if excluded else q.words).append(value)
                if quoted is not None:
                    q.exact.add(value)
            continue
        low = value.lower()
        if kind == "is" and low == "forwarded":
            q.tags.append(("direct", not excluded))
        elif kind == "is" and low in ("mine", "editable"):  # yours; yours Telegram still lets you edit (D228)
            q.own.append((low, excluded))
        elif (kind, low) in TAG_TERMS:
            q.tags.append((TAG_TERMS[(kind, low)], excluded))
        elif kind == "tag" and tags.normalize(value):
            q.tags.append((f"tag:{tags.normalize(value)}", excluded))
        elif kind == "folder" and tags.folder_of(value):
            q.tags.append((f"folder:{tags.folder_of(value)}", excluded))
        elif kind == "from" and low == "direct":
            q.tags.append(("direct", excluded))
        elif kind == "from" and value:
            q.sources.append((value, excluded))
        elif kind == "in" and value:
            q.chats.append((value, excluded))
        elif kind == "source":
            names = source_names()
            if low in names:
                q.origins.append((low, excluded))
            else:
                q.problems.append(f"source:{value}: one of {', '.join(sorted(names))}")
        elif kind in ("after", "before"):
            if dates.valid_moment(value):  # as typed: a relative time stays relative in the address (D226)
                setattr(q, kind, value)
            else:
                q.problems.append(f"{kind}:{value} is not a date (YYYY-MM-DD) nor a time like 1M, 7d/d or now-2h")
        elif kind == "site" and re.fullmatch(r"[a-z0-9][a-z0-9.-]*", low):  # any site, by part of its address
            q.hosts.append((low, excluded))
        elif kind == "type" and re.fullmatch(r"\.?[a-z0-9]+", low):  # a file's type: its extension
            q.types.append((low.lstrip("."), excluded))
        elif kind == "type":
            q.problems.append(f"type:{value} is not a file extension (pdf, zip, mp3...)")
        elif kind == "seen":
            where = SEEN_ALIASES.get(low, low)
            if where in _columns():
                q.seen.append((where, excluded))
            else:
                q.problems.append(f"seen:{value}: one of {', '.join(_columns())}")
        elif kind in ("has", "site", "is"):
            q.problems.append(f"unknown filter {kind}:{value}")
        else:  # not a filter: a word that happens to contain a colon, like a URL
            (q.not_words if excluded else q.words).append(f"{key}:{value}")
    if q.seen and not q.words:
        q.problems.append("seen: says where to look for words: add the words")
        q.seen = []
    return q


SEEN_ALIASES = {
    "speech": "transcript",
    "said": "transcript",
    "transcripts": "transcript",
    "picture": "ocr",
    "pictures": "ocr",
    "caption": "captions",
    "own": "text",
}
SEEN_LABELS = {
    "text": "its text",
    "ocr": "text in a picture",
    "transcript": "what is said",
    "captions": "a post's captions",
}


def _columns() -> list[str]:
    from kept.store import archive

    return archive.search_columns()


NEAR_WORDS = 2  # words at most between the searched ones for a result to count as having them together (D188)


def matching(q: Query, near: bool = False) -> str:
    """The FTS query of the words, within the columns `seen:` asks for (all when it asks for none); `near`: only where
    they stand together, at most NEAR_WORDS words apart (D188)."""
    columns = _columns()
    wanted = [c for c, excluded in q.seen if not excluded] or columns
    left = [c for c in wanted if c not in {c for c, excluded in q.seen if excluded}]
    words = fts(q.words, exact=q.exact)
    if near:
        words = f"NEAR({words}, {NEAR_WORDS})"
    if left == columns:
        return words
    if not left:  # every kind left out: nothing can match
        q.problems.append("seen: leaves out every kind of text")
        return f"{{text}} : ({words}) NOT ({words})"
    return f"{{{' '.join(left)}}} : ({words})"


# Endings a Russian word changes by (cases, numbers, adjectives' agreement), the longest first: "проекта", "проекты",
# "проектов" all come back to "проект" (D184; the user: Telegram found "прожект-дизайну" for "дизайн"). A light
# cut, not a full stemmer: the stem is then matched by its beginning, which finds the forms the list leaves out.
RU_ENDINGS = tuple(sorted((
    "иями", "ями", "ами", "иях", "ях", "ах", "ого", "его", "ому", "ему", "ыми", "ими", "ая", "яя", "ое", "ее", "ые",
    "ие", "ую", "юю", "ой", "ей", "ий", "ый", "ом", "ем", "ам", "ям", "ов", "ев", "ью", "ия", "ть", "а", "я", "о", "е",
    "ы", "и", "у", "ю", "ь", "й",
), key=len, reverse=True))  # fmt: skip
STEM_AT_LEAST = 4  # letters left after the cut; a shorter word is kept whole, and found by its beginning only if last


def stem(word: str) -> str:
    """The part of a word its other forms share: a Russian ending cut (keeping STEM_AT_LEAST letters), an English
    plural's "s"; lower case."""
    low = word.lower()
    if re.search(r"[а-яё]", low):
        for ending in RU_ENDINGS:
            if low.endswith(ending) and len(low) - len(ending) >= STEM_AT_LEAST:
                return low[: -len(ending)]
        return low
    if low.endswith("s") and not low.endswith("ss") and len(low) > STEM_AT_LEAST:
        return low[:-1]
    return low


def term(word: str, exact: bool = False, last: bool = False) -> str:
    """One word as FTS5 reads it, safely quoted: as written when quoted by the user (or a phrase), else its stem,
    found by its beginning when long enough to mean something (or when it is the last word, still being typed)."""
    if exact or " " in word.strip():
        return f'"{word.replace(chr(34), chr(34) * 2)}"'
    base = stem(word)
    found_by_start = len(base) >= STEM_AT_LEAST or last
    return f'"{base.replace(chr(34), chr(34) * 2)}"' + ("*" if found_by_start else "")


def fts(
    words: list[str], prefix_last: bool = True, joiner: str = " ", exact: set[str] | None = None, forms: bool = True
) -> str:
    """Words to a safe FTS5 query: all must appear (or any, with joiner ' OR '). With `forms` each is found in its other
    forms (D184) unless in `exact`; without, each as written, the last by its beginning when `prefix_last`."""
    kept = [w for w in words if w.strip()]
    if not forms:
        quoted = [term(w, exact=True) for w in kept]
        if quoted and prefix_last:
            quoted[-1] += "*"
        return joiner.join(quoted)
    return joiner.join(
        term(w, w in (exact or set()), last=prefix_last and i == len(kept) - 1) for i, w in enumerate(kept)
    )


# Words that say nothing alone: never marked unless the query is only them. The user searched "woman post this shit and
# wonder dawn of civilization" (a paraphrase, found by meaning) and every "this" and "and" was marked: "it highlights
# irrelevant parts of the text" (2026-12-22).
FUNCTION_WORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "nor",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "from",
        "with",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "am",
        "do",
        "does",
        "did",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "i",
        "me",
        "my",
        "we",
        "our",
        "you",
        "your",
        "he",
        "him",
        "his",
        "she",
        "her",
        "they",
        "them",
        "their",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "not",
        "no",
        "so",
        "if",
        "then",
        "than",
        "too",
        "very",
        "can",
        "will",
        "just",
        "there",
        "here",
        "about",
        "into",
        "over",
        "out",
        "up",
        "down",
        "и",
        "а",
        "но",
        "или",
        "да",
        "не",
        "ни",
        "в",
        "во",
        "на",
        "по",
        "к",
        "ко",
        "с",
        "со",
        "у",
        "о",
        "об",
        "от",
        "до",
        "из",
        "за",
        "для",
        "при",
        "про",
        "без",
        "над",
        "под",
        "это",
        "этот",
        "эта",
        "эти",
        "то",
        "тот",
        "та",
        "те",
        "что",
        "как",
        "так",
        "же",
        "ли",
        "бы",
        "вот",
        "уже",
        "еще",
        "ещё",
        "он",
        "она",
        "оно",
        "они",
        "я",
        "мы",
        "ты",
        "вы",
        "его",
        "ее",
        "её",
        "их",
        "мне",
        "меня",
        "нас",
        "вас",
        "был",
        "была",
        "было",
        "были",
        "быть",
        "есть",
    ]
)


class Marks(NamedTuple):
    """What the cards mark (D184): `starts`, each the start of a word, marked to the word's end (the stems searched
    for, found by their beginning); `words`, marked only whole (quoted, or too short to be found by their beginning)."""

    starts: list[str]
    words: list[str]


def highlights(q: Query) -> Marks:
    """The query's words as the search found them, function words left out unless there is nothing else."""
    kept = [w for w in q.words if w.strip()]
    meaningful = [w for w in kept if w.lower() not in FUNCTION_WORDS] or kept
    marks = Marks([], [])
    for i, word in enumerate(kept):
        if word not in meaningful:
            continue
        if word in q.exact or " " in word.strip():
            marks.words.append(word)
            continue
        base = stem(word)
        by_start = len(base) >= STEM_AT_LEAST or i == len(kept) - 1  # as `term` searches it
        (marks.starts if by_start else marks.words).append(base)
    return marks


def mark_pattern(marks: Marks) -> "re.Pattern[str] | None":
    """The marks as one pattern: a start and the rest of its word, or a word whole."""
    starts = [re.escape(m) for m in marks.starts if m]
    words = [re.escape(m) for m in marks.words if m]
    if not (starts or words):
        return None
    either = [f"(?:{'|'.join(starts)})\\w*"] if starts else []
    either += [f"(?:{'|'.join(words)})(?!\\w)"] if words else []
    return re.compile(r"(?<!\w)(?:" + "|".join(either) + ")", re.IGNORECASE)


def _named(column_sql: str, name: str) -> tuple[str, list[Any]]:
    """A chat or user id column compared with an id, or with chats and people whose name contains the text."""
    if name.lstrip("-").isdigit():
        return f"{column_sql} = ?", [int(name)]
    like = f"%{name}%"
    return (
        f"({column_sql} IN (SELECT chat_id FROM chats WHERE title LIKE ?) OR {column_sql} IN (SELECT user_id "
        f"FROM users WHERE trim(first_name || ' ' || last_name) LIKE ? OR username LIKE ?))"
    ), [like, like, like]


def _sender(name: str) -> tuple[str, list[Any]]:
    """The message's sender is a chat or person by id, or one whose name contains the text: a channel's own posts
    come from the channel, a group's messages from their people (`messages.sender_id`, "chat:<id>" or "user:<id>").
    The user searched `from:"lampwick"` for lampwick's own post, and from: had meant forwarded from it alone (D186)."""
    if name.lstrip("-").isdigit():
        return "m.sender_id IN (?, ?)", [f"chat:{int(name)}", f"user:{int(name)}"]
    like = f"%{name}%"
    return (
        "(m.sender_id IN (SELECT 'chat:' || chat_id FROM chats WHERE title LIKE ?) OR m.sender_id IN (SELECT 'user:' "
        "|| user_id FROM users WHERE trim(first_name || ' ' || last_name) LIKE ? OR username LIKE ?))"
    ), [like, like, like]


def source_names() -> dict[str, tuple[int, int] | None]:
    """The sources `source:` takes, by their module's name, with their band of chat ids (None: the source with no
    band, Telegram, whose chats are all the others)."""
    from kept.store import items

    return {name: chats.band for name, chats in items.chat_sources().items()}


def _source_sql(name: str) -> tuple[str, list[Any]]:
    """A condition on `m` for the chats of one source: in its band, or, for the one with none, outside every band."""
    bands = source_names()
    band = bands.get(name)
    if band is not None:
        return "(m.chat_id BETWEEN ? AND ?)", [*band]
    others = [b for b in bands.values() if b is not None]
    if not others:
        return "1", []
    return "(" + " AND ".join(["m.chat_id NOT BETWEEN ? AND ?"] * len(others)) + ")", [n for b in others for n in b]


# TDLib's can_edit_message (v1.8.71, MessagesManager.cpp; 10-TELEGRAM-API §Editing): the kinds of message it edits, and
# its default edit_time_limit (the server's config may set another; Telegram asks again before each edit)
EDITABLE_KINDS = ("text", "animatedemoji", "photo", "video", "animation", "document", "audio", "voice", "paidmedia")
EDITABLE_KINDS += ("game", "richmessage", "todolist")
EDIT_TIME_LIMIT = 2 * 86400


def _own_sql(name: str) -> tuple[str, list[Any]]:
    """is:mine: sent from your account (forwards and X archives' own posts too). is:editable: what Telegram would let
    you edit, as far as the archive knows (D228): yours, not a forward, not deleted in Telegram, a kind with text or a
    caption, and in Saved Messages, a channel (as its admin: kept does not store your rights there), a supergroup whose members may pin, or
    else sent within the edit time limit."""
    if name == "mine":
        return "m.is_outgoing = 1", []
    marks = ", ".join("?" * len(EDITABLE_KINDS))
    # correlated EXISTS, by each table's key: `-is:editable` over IN lists ran for minutes (NOT of an OR of IN lists);
    # this way 0.7 s either way over every message of the archive (2026-12-26)
    return (
        "(m.is_outgoing = 1 AND EXISTS (SELECT 1 FROM message_facts f WHERE f.chat_id = m.chat_id AND f.message_id = "
        f"m.message_id AND coalesce(f.forwarded, 0) = 0 AND f.kind IN ({marks})) AND NOT EXISTS (SELECT 1 FROM "
        "message_events e WHERE e.chat_id = m.chat_id AND e.message_id = m.message_id AND e.event IN ('deleted', "
        "'deleted_by_cleanup')) AND EXISTS (SELECT 1 FROM chats c "
        "WHERE c.chat_id = m.chat_id AND (c.kind IN ('saved', 'channel') OR (c.kind = 'supergroup' AND "
        "json_extract(c.raw, '$.permissions.can_pin_messages') = 1) OR (c.kind IN ('private', 'group', 'supergroup') "
        "AND m.date >= ?))))"
    ), [*EDITABLE_KINDS, int(time.time()) - EDIT_TIME_LIMIT]


def conditions(q: Query) -> tuple[str, list[Any]]:
    """SQL conditions on `m` (messages) for every filter of the query (not the words), and their parameters."""
    sql, args = "", []
    pair = "(m.chat_id, m.message_id)"
    for key, excluded in q.tags:
        sql += f" AND {pair} {'NOT ' if excluded else ''}IN ({tags.every_chat_sql(key)})"
    for name, excluded in q.sources:  # who it is from: its sender, or the original's when forwarded (D186)
        chat_cond, chat_args = _named("origin_chat", name)
        user_cond, user_args = _named("origin_user", name)
        sender_cond, sender_args = _sender(name)
        sql += (
            f" AND {'NOT ' if excluded else ''}({sender_cond} OR {pair} IN (SELECT chat_id, message_id FROM "
            f"message_facts WHERE forwarded = 1 AND ({chat_cond} OR {user_cond} OR origin_name LIKE ?)))"
        )
        args += [*sender_args, *chat_args, *user_args, f"%{name}%"]
    for name, excluded in q.own:
        cond, cond_args = _own_sql(name)
        sql += f" AND {'NOT ' if excluded else ''}{cond}"
        args += cond_args
    for name, excluded in q.origins:  # source: by the chat's id: each other source's band (D115, D227)
        cond, cond_args = _source_sql(name)
        sql += f" AND {'NOT ' if excluded else ''}{cond}"
        args += cond_args
    for name, excluded in q.chats:
        if name.lstrip("-").isdigit():
            sql += f" AND m.chat_id {'!=' if excluded else '='} ?"
            args.append(int(name))
        else:
            sql += f" AND m.chat_id {'NOT ' if excluded else ''}IN (SELECT chat_id FROM chats WHERE title LIKE ?)"
            args.append(f"%{name}%")
    for part, excluded in q.hosts:
        sql += (
            f" AND {pair} {'NOT ' if excluded else ''}IN (SELECT chat_id, message_id FROM message_facts WHERE "
            f"link_site(links, ?) = 1)"
        )
        args.append(f"host:{part}")
    for extension, excluded in q.types:
        sql += (
            f" AND {pair} {'NOT ' if excluded else ''}IN (SELECT f.chat_id, f.message_id FROM message_files f "
            "LEFT JOIN media x ON x.sha256 = f.sha256 WHERE x.extension = ? OR instr(lower(f.mime), ?) > 0)"
        )
        args += [f".{extension}", MIME_OF.get(extension, extension)]
    if q.after:  # by place: the dates the pages show (a forward at its original's time, D165, Q177)
        sql += " AND m.place >= ?"
        args.append(dates.moment(q.after))
    if q.before:
        sql += " AND m.place < ?"
        args.append(dates.moment(q.before, end=True))
    if q.not_words:
        sql += " AND m.rowid NOT IN (SELECT rowid FROM message_search WHERE message_search MATCH ?)"
        args.append(fts(q.not_words, prefix_last=False, joiner=" OR ", forms=False))  # left out: only as written
    return sql, args


MARK_START, MARK_END = "\x01", "\x02"  # around the matched words in a snippet


@dataclass
class Found:
    """What a search found, best first: (chat, message) keys, the word matches' snippets (matched words between
    MARK_START and MARK_END), how each matched when meaning took part, why meaning did not, and where each one's words
    were found (D105: its text, text in a picture, a transcript, captions)."""

    keys: list[tuple[int, int]]
    snippets: dict[tuple[int, int], str]
    how: dict[tuple[int, int], str]
    meaning_note: str = ""
    seen: dict[tuple[int, int], list[str]] = field(default_factory=dict)  # where the words were found, by kind
    # what a result by meaning matched (D184): (the kind of text, "" for its own; the passage)
    passages: dict[tuple[int, int], tuple[str, str]] = field(default_factory=dict)


ORDERS = ("relevance", "newest", "oldest")  # how results come: the best match first, or by date (the user, 2026-12-17)


def find(
    db: sqlite3.Connection,
    q: Query,
    where_sql: str = "",
    args: list[Any] | tuple = (),
    limit: int = 200,
    meaning_limit: int | None = None,
    order: str = "relevance",
    exhaustive: bool = False,
) -> Found:
    """Messages matching the query within `where_sql` (more conditions on `m`, with `args`): by words, merged with
    matches by meaning (D053) and each labelled words, meaning or both. `order`: "relevance" (the best first; newest
    first without words), or "newest" / "oldest": the word matches taken by date (the newest of all of them, not of
    the best ones), the meaning matches added, the whole by date. One search for the viewer and the command line
    (D095). Raises sqlite3.OperationalError on a query FTS cannot read, ValueError on an unknown order."""
    if order not in ORDERS:
        raise ValueError(f"sort by {' or '.join(ORDERS)}, not {order!r}")
    cond, cond_args = conditions(q)
    where, every = where_sql + cond, [*args, *cond_args]
    by_date = "ASC" if order == "oldest" else "DESC"
    if not q.words:
        rows = db.execute(
            f"SELECT m.chat_id, m.message_id FROM messages m WHERE 1 = 1{where} "
            f"ORDER BY m.place {by_date}, m.chat_id {by_date}, m.message_id {by_date} LIMIT ?",
            (*every, limit),
        ).fetchall()
        return Found([(r[0], r[1]) for r in rows], {}, {})
    ranked = "rank" if order == "relevance" else f"m.place {by_date}, m.chat_id {by_date}, m.message_id {by_date}"
    rows = db.execute(
        "SELECT m.chat_id, m.message_id, snippet(message_search, -1, ?, ?, '…', 18), s.rowid FROM message_search s "
        f"JOIN messages m ON m.rowid = s.rowid WHERE message_search MATCH ?{where} ORDER BY {ranked} LIMIT ?",
        (MARK_START, MARK_END, matching(q), *every, limit),
    ).fetchall()
    together: set[int] = set()  # rowids holding the words together (D188)
    if order == "relevance" and len(q.words) > 1:  # the words together first, not each anywhere
        together = {
            r[0]
            for r in db.execute(
                "SELECT rowid FROM message_search WHERE message_search MATCH ?", (matching(q, near=True),)
            )
        }  # the user's post with "green door" was 14th of 122 under texts holding both words apart (D188)
        rows = sorted(rows, key=lambda r: r[3] not in together)  # stable: each part keeps its own order
    first = [(r[0], r[1]) for r in rows if r[3] in together]
    snippets = {(r[0], r[1]): r[2] for r in rows}
    words = list(snippets)
    seen = _seen_in(db, q, {r[3]: (r[0], r[1]) for r in rows})
    from kept.core import dataflow, registry

    rankings, found_by, notes = [words], {}, []
    passages: dict[tuple[int, int], tuple[str, str]] = {}
    for module in dataflow.publishing("search"):  # every other way to search (D101): by meaning, today
        label = next(
            (p.partition(":")[2] for p in dataflow.flow_of(module).publishes if p.startswith("search:")), module.name
        )
        try:
            search = registry.published(module, "search")
            hits = search(db, " ".join(q.words), where, every, meaning_limit or limit, exhaustive)
        except registry.Unavailable as e:
            notes.append(str(e))
            continue
        except (RuntimeError, OSError, ValueError, sqlite3.Error) as e:
            log.warning("search by %s failed: %s", label, e)
            notes.append("it failed (see the log)")
            continue
        keys = [(h[0], h[1]) for h in hits]  # a service may say why each came: (chat, message, kind, passage)
        passages.update({(h[0], h[1]): (h[2], h[3]) for h in hits if len(h) >= 4})
        rankings.append(keys)
        for key in keys:
            found_by.setdefault(key, label)
    if len(rankings) == 1:
        return Found(words, snippets, {}, "; ".join(notes), seen)
    fused = fuse(*rankings)
    if first:  # the words together, as typed, before anything found by meaning or with the words apart (D188)
        fused = first + [k for k in fused if k not in set(first)]
    if order != "relevance":  # every match, by its date
        fused = _by_date(db, fused, newest=order == "newest")
    fused = fused[:limit]
    how = {k: "both" if k in snippets and k in found_by else "words" if k in snippets else found_by[k] for k in fused}
    return Found(fused, snippets, how, "; ".join(notes), seen, passages)


PASSAGE_SHOWN = 220  # characters of a matched passage a result shows, around the searched words when they are in it


def passage_snippet(text: str, marks: Marks) -> str:
    """A passage cut to PASSAGE_SHOWN around the first of the searched words in it (its start when none is), each of
    them marked between MARK_START and MARK_END (`mark_pattern`), as a word match's snippet."""
    text = " ".join(text.split())
    if not text:
        return ""
    pattern = mark_pattern(marks)
    first = pattern.search(text) if pattern else None
    start = max(0, first.start() - PASSAGE_SHOWN // 3) if first else 0
    cut = text[start : start + PASSAGE_SHOWN]
    cut = ("…" if start else "") + cut + ("…" if start + PASSAGE_SHOWN < len(text) else "")
    return pattern.sub(lambda m: f"{MARK_START}{m.group(0)}{MARK_END}", cut) if pattern else cut


def _by_date(db: sqlite3.Connection, keys: list[tuple[int, int]], newest: bool) -> list[tuple[int, int]]:
    dates: dict[tuple[int, int], int] = {}
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        marks = ",".join("(?, ?)" for _ in chunk)
        dates.update(
            ((c, m), d)
            for c, m, d in db.execute(
                f"SELECT chat_id, message_id, place FROM messages WHERE (chat_id, message_id) IN (VALUES {marks})",
                [v for key in chunk for v in key],
            )
        )
    return sorted(keys, key=lambda k: (dates.get(k, 0), k), reverse=newest)


def _seen_in(db: sqlite3.Connection, q: Query, keys: dict[int, tuple[int, int]]) -> dict[tuple[int, int], list[str]]:
    """Where the words of each hit were found (index rowid -> key): the kinds of text whose column matches them."""
    columns = _columns()
    if not keys or len(columns) == 1:
        return {}
    found: dict[tuple[int, int], list[str]] = {}
    marks = ",".join("?" * len(keys))
    for column in columns:
        for (rowid,) in db.execute(
            f"SELECT rowid FROM message_search WHERE message_search MATCH ? AND rowid IN ({marks})",
            (f"{{{column}}} : ({fts(q.words)})", *keys),
        ):
            found.setdefault(keys[rowid], []).append(column)
    return found


def fuse(*rankings: list[tuple[int, int]], k: int = 60) -> list[tuple[int, int]]:
    """Reciprocal rank fusion: lists of (chat_id, message_id), best first, merged into one."""
    scores: dict[tuple[int, int], float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
    return [key for key, _ in sorted(scores.items(), key=lambda item: -item[1])]


def quote(value: str) -> str:
    """A value for the search box: quoted when it holds spaces (quotes inside are dropped)."""
    value = value.replace('"', "")
    return f'"{value}"' if re.search(r"\s", value) or not value else value
