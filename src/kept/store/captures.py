"""The capture log (`link_captures`): every attempt to capture more about a link or a message (a preview, an Instant
View, a thread, captions, a story, a transcript), whatever module made it: ok, unavailable (the source has nothing)
or error (asked again next run). A capture settled (ok, or unavailable) is not asked again. An error on TRIES
different days settles it too: unavailable, its detail "skipped after 3 tries: <the last error>" (`skipped`), which
says nothing about the post itself (not deleted, not a broken link).

The answers of the kinds in PAGE_KINDS are the page's projections (D252: its cleaned URL, `page`), once per page
however many messages link it; the log keeps the attempt (`raw` empty) and `answers` gives the rows their answer back.
A message linking a page it never captured itself gets the page's rows too (`for_messages`)."""

import functools
import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from kept.core import render
from kept.core.urls import clean_url, on_previewer
from kept.store import projections
from kept.store.projections import PAGE

TRIES = 3  # days a capture or a download fails on before it is skipped (the user: "should also be limited, after few
# retries mark as skipped and go on"); counted by day, so several syncs on one day are one try
SKIPPED = "skipped after "  # how a skipped one's detail (a file's error) starts
NOT_SKIPPED = f"coalesce(detail, '') NOT LIKE '{SKIPPED}%'"  # for SQL: a capture unavailable at its source


def skipped(detail: str | None) -> bool:
    return (detail or "").startswith(SKIPPED)


def skipped_after(error: str) -> str:
    return f"{SKIPPED}{TRIES} tries: {error}"


SKIPPED_FILES = f"status = 'gone' AND error LIKE '{SKIPPED}%'"  # message_files skipped after TRIES failures


def retry_skipped(
    db: sqlite3.Connection, chat: int | None = None, files: list[tuple[int, int, str]] | None = None
) -> tuple[int, list[int]]:
    """Downloads skipped after TRIES failures, asked for again by hand (the user: "for download you still should be
    able to manually retry"): pending again, their tries from zero. `files`: (chat, message, unique id); `chat`: that
    chat's; neither: every skipped one. (how many, the chats they are in). The caller commits."""
    where, args = SKIPPED_FILES, []
    if chat is not None:
        where += " AND chat_id = ?"
        args.append(chat)
    if files is not None:
        where += (
            " AND (chat_id, message_id, unique_id) IN (SELECT json_extract(value, '$[0]'), "
            "json_extract(value, '$[1]'), json_extract(value, '$[2]') FROM json_each(?))"
        )
        args.append(json.dumps([list(f) for f in files]))
    chats = [r[0] for r in db.execute(f"SELECT DISTINCT chat_id FROM message_files WHERE {where}", args)]
    done = db.execute(
        f"UPDATE message_files SET status = 'pending', error = NULL, updated_at = ? WHERE {where}",
        [datetime.now(UTC).isoformat(timespec="seconds"), *args],
    ).rowcount
    return done, sorted(chats)


Capture = Mapping[str, Any]  # a capture as the cards read it: a log row as a dict, a page kind's answer in `raw`
TELEGRAM_PREVIEW = projections.Producer("preview", "telegram", 2, "1", (PAGE,), "Telegram's preview", "Telegram")
TELEGRAM_ARTICLE = projections.Producer(
    "article", "telegram", 2, "1", (PAGE,), "Telegram's Instant View", "Instant View"
)
FXEMBED_THREAD = projections.Producer("thread", "fxembed", 2, "1", (PAGE,), "FxEmbed's thread", "thread")
X_CAPTIONS = projections.Producer("captions", "x", 2, "1", (PAGE,), "a video's captions", "captions")
TUBE_VIDEO = projections.Producer("video", "yt-dlp", 2, "1", (PAGE,), "the video, downloaded", "video")
FXEMBED_POST = projections.Producer("x-post", "fxembed", 2, "1", (PAGE,), "FxEmbed's record of the post", "post")
TELEGRAM_LINKED = projections.Producer(
    "linked-message", "telegram", 2, "1", (PAGE,), "the Telegram post linked", "post"
)
TELEGRAM_STORY = projections.Producer("story", "telegram", 2, "1", (PAGE,), "the story", "story")


@dataclass(frozen=True)
class PageKind:
    """How a kind of capture is a page's projection (D252): its projection's kind, whether the page is the row's
    `source_url` (a mirror's preview of the post linked, a thread of it) or its `url`, and who made it. A thread's
    other posts are rows of their own (`thread_post`): each post's page is its x.com address (`_post_page`)."""

    projection: str
    by_source: bool
    producer: Callable[[Capture], projections.Producer]
    # whether a message's links find it by the row's source_url, when that is not its page: a video's page is its
    # canonical address, the link as written in the message its source_url (None: as its page)
    found_by_source: bool | None = None


def _mirror(row: Capture) -> projections.Producer:
    """A mirror's preview of the page (FixupX's of an x.com post): a producer per mirror site, under Telegram's."""
    host = (urlsplit(row["url"]).hostname or "mirror").lower().removeprefix("www.")
    return projections.Producer("preview", f"mirror:{host}", 1, "1", (PAGE,), f"{host}'s preview", host)


def _fxembed_translation(row: Capture) -> projections.Producer:
    """FxEmbed's translation of the post linked into a language (Telegram's preview of `<post>/<language>`, D040): a
    producer per language."""
    language = urlsplit(row["url"]).path.rstrip("/").rsplit("/", 1)[-1].lower() or "translation"
    return projections.Producer(
        "translation", f"fxembed:{language}", 3, "1", (PAGE,), f"FxEmbed's translation ({language})", language
    )


# the kinds whose answers are the page's projections (D252): one kind a commit (45-TRANSLATION 5c)
PAGE_KINDS: dict[str, PageKind] = {
    "link_preview": PageKind("preview", False, lambda row: TELEGRAM_PREVIEW),
    "mirror_preview": PageKind("preview", True, _mirror),
    "instant_view": PageKind("article", False, lambda row: TELEGRAM_ARTICLE),
    # FxEmbed's thread of the post linked (logged by FxEmbed's address): the post's page, and each of its posts' (Q298)
    "thread": PageKind("thread", True, lambda row: FXEMBED_THREAD),
    # a thread's other post, as FixupX shows it through Telegram: that post's page, as a separate link to it is
    "thread_post": PageKind("preview", False, _mirror),
    # a linked post's video captions (FxEmbed's or X's own: the log's detail says which), logged by its source's address
    "captions": PageKind("captions", True, lambda row: X_CAPTIONS),
    # a linked video downloaded: its facts, its file found by its id (D252); YouTube's by its canonical address (a
    # module's `page-of-link` gives a message's link its page), another site's by the link as written
    "youtube": PageKind("video", False, lambda row: TUBE_VIDEO),
    # FxEmbed's translation of the post linked, a language each: the post's page (its address the row's source_url)
    "translation": PageKind("translation", True, _fxembed_translation),
    # FxEmbed's record of an X post you liked (its text, author, files): the post's page (x.com/i/web/status/<id>)
    "x_post": PageKind("x-post", True, lambda row: FXEMBED_POST),
    # a Telegram post a message links (by its address), and a story (story:<chat>/<id>), as Telegram gave them
    "message_link": PageKind("linked-message", False, lambda row: TELEGRAM_LINKED),
    "story": PageKind("story", False, lambda row: TELEGRAM_STORY),
    "tube": PageKind("video", False, lambda row: TUBE_VIDEO, found_by_source=True),
}
POST_HOSTS = ("fixupx.com", "fxtwitter.com", "vxtwitter.com", "twitter.com", "mobile.twitter.com")


@functools.lru_cache(maxsize=1 << 16)
def page_of(url: str) -> str:
    """A page's key: its cleaned URL, the address Telegram is asked about (kept: a page of cards cleans the same links
    thousands of times, 110 ms of 3,341 calls, 2026-12-30)."""
    return clean_url(url)


def _post_page(url: str) -> str:
    """An X post's page by its x.com address, whichever mirror the link names (FixupX's, as a thread's posts are)."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower().removeprefix("www.") in POST_HOSTS:
        url = parts._replace(netloc="x.com").geturl()
    return page_of(url)


def _page(row: Capture) -> str:
    if row["kind"] == "thread_post":
        return _post_page(row["url"])
    return page_of(row["source_url"] if PAGE_KINDS[row["kind"]].by_source else row["url"])


def _canonical(urls: list[str]) -> list[str]:
    """Links and the canonical pages modules give them (`page-of-link`: youtu.be/X -> its watch address)."""
    from kept.core import registry

    found = list(urls)
    for page_of_link in registry.services("page-of-link"):
        found += [page for u in urls if (page := page_of_link(u))]
    return found


def _found_by_source(kind: str) -> bool:
    how = PAGE_KINDS[kind]
    return how.by_source if how.found_by_source is None else how.found_by_source


def _found_at(row: Capture) -> str:
    """The page of a message's link by which this row is found (`for_messages`)."""
    return page_of(row["source_url"] if _found_by_source(row["kind"]) else row["url"])


def _answer_wanted(row: Capture) -> bool:
    return row["kind"] in PAGE_KINDS and row.get("raw") is None and row["status"] == "ok"


def answers(db: sqlite3.Connection, rows: Any) -> list[dict[str, Any]]:
    """Log rows as dicts, each answer of a page kind given back from the page's projection (its `raw` empty in the
    log); the others as they are. Each row's producer and page worked out once (a page of cards has hundreds)."""
    found = [dict(r) for r in rows]
    asked: list[tuple[dict[str, Any], tuple[str, str, str]]] = []  # (row, (projection kind, producer, page))
    wanted: dict[tuple[str, str], set[str]] = {}
    for c in found:
        if _answer_wanted(c):
            made = PAGE_KINDS[c["kind"]].producer(c)
            key = (made.kind, made.name, _page(c))
            asked.append((c, key))
            wanted.setdefault(key[:2], set()).add(key[2])
    said: dict[tuple[str, str, str], str] = {}
    for (kind, name), pages in wanted.items():
        keys = sorted(pages)
        for start in range(0, len(keys), 500):
            part = keys[start : start + 500]
            for key, value in db.execute(
                "SELECT resource_key, value FROM projections WHERE resource_kind = 'page' AND kind = ? AND producer = ? "
                f"AND status = 'ok' AND resource_key IN ({','.join('?' * len(part))})",
                (kind, name, *part),
            ):
                said[(kind, name, key)] = value
    for c, key in asked:
        c["raw"] = said.get(key)
    return found


def for_messages(
    db: sqlite3.Connection, chat_id: int, links: dict[int, list[str]], rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The page rows of the messages' links that they never captured themselves (`links`: message id -> its links),
    from the newest attempt of any message: the page is the same, its answer too (D252). As the message's own."""
    had = {(c["message_id"], c["kind"], _page(c)) for c in rows if c["kind"] in PAGE_KINDS}
    links = {m: _canonical(urls) for m, urls in links.items()}  # a link's canonical pages too (a YouTube video's)
    pages = sorted({page_of(u) for found in links.values() for u in found})
    if not pages:
        return []
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for by_source in (False, True):
        kinds = [k for k in PAGE_KINDS if _found_by_source(k) == by_source and k != "thread_post"]
        column = "source_url" if by_source else "url"
        for start in range(0, len(pages), 400):
            part = pages[start : start + 400]
            for c in db.execute(
                f"SELECT * FROM link_captures WHERE kind IN ({','.join('?' * len(kinds))}) AND {column} IN "
                f"({','.join('?' * len(part))}) ORDER BY id",
                (*kinds, *part),
            ):
                newest[(c["kind"], _page(c))] = dict(c)
    at: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}  # a link's page -> the rows found by it, once
    for (kind, key), c in newest.items():
        at.setdefault(_found_at(c), []).append((kind, key, c))
    found = []
    for message_id, urls in links.items():
        for page in {page_of(u) for u in urls}:
            for kind, key, c in at.get(page, []):
                if (message_id, kind, key) not in had:
                    found.append({**c, "chat_id": chat_id, "message_id": message_id})
    found += _threads(db, chat_id, links, rows + found, had)
    return found


def _threads(
    db: sqlite3.Connection, chat_id: int, links: dict[int, list[str]], rows: list[dict[str, Any]], had: set
) -> list[dict[str, Any]]:
    """A thread for each message linking any of its posts (Q298: its pages are each post's, so a message linking a
    middle post shows the whole thread, its own post marked), and each post's preview where its page has one, as rows
    of the message. A thread's posts are named by its source's `thread-posts` service."""
    from kept.core import registry

    posts_of = next(iter(registry.services("thread-posts")), None)
    if posts_of is None:
        return []
    made = []
    pages = sorted({_post_page(u) for found in links.values() for u in found})
    threads: dict[str, tuple[str, str]] = {}  # a post's page -> (the thread, when it was made)
    for start in range(0, len(pages), 400):
        part = pages[start : start + 400]
        for key, value, at in db.execute(
            "SELECT resource_key, value, made_at FROM projections WHERE resource_kind = 'page' AND kind = 'thread' "
            f"AND producer = 'fxembed' AND status = 'ok' AND resource_key IN ({','.join('?' * len(part))})",
            part,
        ):
            threads[key] = (value, at)
    for message_id, urls in links.items():
        own = {_page(c) for c in rows if c["message_id"] == message_id and c["kind"] == "thread"}
        for page in {_post_page(u) for u in urls}:
            if page in threads and page not in own and (message_id, "thread", page) not in had:
                value, at = threads[page]
                made.append({"id": 0, "chat_id": chat_id, "message_id": message_id, "url": page, "kind": "thread",
                             "source_url": page, "status": "ok", "detail": "", "raw": value, "captured_at": at})  # fmt: skip
                own.add(page)
    # each post of every thread a message shows, as FixupX's preview of it, where its page has one: one query
    threads_shown = [c for c in [*rows, *made] if c["kind"] == "thread" and c["status"] == "ok" and c.get("raw")]
    posts = {id(c): posts_of(c["raw"]) for c in threads_shown}
    wanted = sorted({page for found in posts.values() for page, _ in found})
    previews: dict[str, tuple[str, str]] = {}
    for start in range(0, len(wanted), 400):
        part = wanted[start : start + 400]
        for key, value, at in db.execute(
            "SELECT resource_key, value, made_at FROM projections WHERE resource_kind = 'page' AND kind = 'preview' AND "
            f"producer = 'mirror:fixupx.com' AND status = 'ok' AND resource_key IN ({','.join('?' * len(part))})",
            part,
        ):
            previews[key] = (value, at)
    for c in threads_shown:
        shown = {_page(r) for r in [*rows, *made] if r["message_id"] == c["message_id"] and r["kind"] == "thread_post"}
        for post_page, mirror in posts[id(c)]:
            if post_page in shown:
                continue
            said = previews.get(post_page)
            if said is not None:
                made.append({"id": 0, "chat_id": chat_id, "message_id": c["message_id"], "url": mirror,
                             "kind": "thread_post", "source_url": c["source_url"], "status": "ok", "detail": "",
                             "raw": said[0], "captured_at": said[1]})  # fmt: skip
                shown.add(post_page)
    return made


def _answered(db: sqlite3.Connection, row: Capture) -> bool:
    made = PAGE_KINDS[row["kind"]].producer(row)
    return (
        db.execute(
            "SELECT 1 FROM projections WHERE resource_kind = 'page' AND resource_key = ? AND kind = ? AND producer = ? "
            "AND status = 'ok'",
            (_page(row), made.kind, made.name),
        ).fetchone()
        is not None
    )


def article(db: sqlite3.Connection, capture_id: int) -> dict[str, Any] | None:
    """An Instant View capture (its page /iv/N) as a dict: its `raw` the article as it was at that capture (the
    version made at or before it: the page's history and its current answer, D252), and `versions` [(capture id,
    captured at)] of each version the page has had, oldest first, each by the capture that brought it. None when no
    such capture is ok."""
    row = db.execute(
        "SELECT * FROM link_captures WHERE id = ? AND kind = 'instant_view' AND status = 'ok'", (capture_id,)
    ).fetchone()
    if row is None:
        return None
    found = dict(row)
    page = page_of(found["url"])
    logged = db.execute(
        "SELECT id, url, captured_at, raw FROM link_captures WHERE kind = 'instant_view' AND status = 'ok' AND url = ? "
        "ORDER BY id",
        (found["url"],),
    ).fetchall()
    made = [
        (h["made_at"], h["value"], h["detail"]) for h in projections.history(db, PAGE, page, "article") if h["value"]
    ] + [
        (m["made_at"], m["value"], m["detail"])
        for m in projections.made(db, PAGE, page, "article")
        if m["producer"] == "telegram"
    ]
    made.sort(key=lambda v: v[0])
    if found["raw"] is not None or not made:  # kept in the log still (an archive not upgraded): as before
        versions = [(r["id"], r["captured_at"]) for r in logged if r["raw"] is not None] or [
            (capture_id, found["captured_at"])
        ]
        found["versions"] = versions
        return found
    times = {r["id"]: r["captured_at"] for r in logged}
    brought: list[tuple[int, str, str]] = []  # (the capture that brought a version, its time, the version)
    for _, value, said in made:  # each version names the capture that brought it ("capture 12")
        number = said.removeprefix("capture ")
        if said.startswith("capture ") and number.isdigit() and int(number) in times:
            brought.append((int(number), times[int(number)], value))
    brought.sort()
    if not brought:
        found["raw"], found["versions"] = made[-1][1], [(capture_id, found["captured_at"])]
        return found
    found["raw"] = next((value for number, _, value in reversed(brought) if number <= capture_id), brought[0][2])
    found["versions"] = [(number, at) for number, at, _ in brought]
    return found


def settled(db: sqlite3.Connection, url: str, kind: str) -> bool:
    """Already captured ok, or known to be unavailable: not asked again."""
    return (
        db.execute(
            "SELECT 1 FROM link_captures WHERE url = ? AND kind = ? AND status IN ('ok', 'unavailable') LIMIT 1",
            (url, kind),
        ).fetchone()
        is not None
    )


def record(
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    kind: str,
    source_url: str,
    status: str,
    detail: str = "",
    raw: dict[str, Any] | None = None,
) -> None:
    """One attempt, for the message it was made for (TDLib's shape: chat_id, id). The caller commits. An error on the
    TRIES-th day it fails is recorded as skipped (unavailable), not asked again."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if status == "error":
        days = db.execute(
            "SELECT count(DISTINCT substr(captured_at, 1, 10)) FROM link_captures WHERE url = ? AND kind = ? AND "
            "status = 'error' AND captured_at < ?",
            (url, kind, now[:10]),
        ).fetchone()[0]
        if days + 1 >= TRIES:
            status, detail = "unavailable", skipped_after(detail)
    row = {"url": url, "kind": kind, "source_url": source_url, "detail": detail}
    answered = kind in PAGE_KINDS and status in ("ok", "unavailable") and (status == "ok" or not _answered(db, row))
    answer = raw if answered else None
    if answered:
        raw = None  # the page's answer (D252), the log keeping the attempt; a later "none" leaves one kept earlier
    found = db.execute(
        "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, "
        "raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message["chat_id"],
            message["id"],
            url,
            kind,
            source_url,
            now,
            status,
            detail,
            json.dumps(raw, ensure_ascii=False) if raw is not None else None,
        ),
    )
    if answered:
        projections.keep(
            db,
            PAGE_KINDS[kind].producer(row),
            PAGE,
            _page(row),
            status,
            json.dumps(answer, ensure_ascii=False) if answer is not None else None,
            f"capture {found.lastrowid}" if status == "ok" else detail or "",  # the version's capture (`article`)
            at=now,
        )


def dead_posts(caps: Sequence[Capture]) -> dict[str, tuple[str, str]]:
    """clean link -> (previewer asked, day) for posts gone for good: a previewer that shows any post that exists
    (a mirror, FixupX) had nothing for it, and none has had anything since. A link as shared (with a tracker) does
    not count: Telegram may answer it from an old cache."""
    dead: dict[str, tuple[str, str]] = {}
    alive: set[str] = set()
    for c in caps:
        if c["kind"] == "mirror_preview":
            post = clean_url(c["source_url"])
        elif c["kind"] == "link_preview" and on_previewer(c["url"]) and c["url"] == clean_url(c["url"]):
            post = clean_url(c["url"])
        else:
            continue
        if c["status"] == "ok":
            alive.add(post)
        elif c["status"] == "unavailable" and not skipped(c["detail"]):
            dead[post] = (urlsplit(c["url"]).hostname or "a previewer", render.local(c["captured_at"], day=True))
    return {post: why for post, why in dead.items() if post not in alive}
