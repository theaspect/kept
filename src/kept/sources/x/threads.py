"""X threads through FxEmbed's API (Q40): a post whose author continues it in replies to themselves.

Telegram's preview (and FixupX's) shows one post only. `GET https://api.fxtwitter.com/2/thread/{id}` returns the
post with its ancestors and the author's own chain. This is the one place this machine talks to an outside site
directly (the user's yes, 2026-12-14: "respect API load and throttle"):
- once per post, ever: an answer (a thread, no thread, or gone) is never asked again; errors are retried next run;
- `throttle.before_web` spaces calls to the host (`web_min_delay_seconds`; no cap per run: the user, 2026-12-14);
- "too many requests" (429): one wait if the server names a short one, else no more calls this run; 5xx too;
- a generic User-Agent: nothing about the user.
Only the text comes from the API; each thread post's media comes through Telegram, from its FixupX preview (kind
`thread_post`), so nothing is downloaded from X itself. Recorded in `link_captures` as kind `thread`.
"""

import json
import logging
import re
import sqlite3
import time
import urllib.error
from typing import Any
from urllib.parse import urlsplit

from kept.core import registry, web
from kept.core.settings import LinkSettings
from kept.core.throttle import Client, Throttle
from kept.core.urls import SITES
from kept.store import captures

log = logging.getLogger("kept.threads")

API = "https://api.fxtwitter.com/2/thread/{id}"
HOST = "api.fxtwitter.com"
USER_AGENT = "kept archiver"  # generic: no name, address or account of the user
STATUS = re.compile(r"/status(?:es)?/(\d{2,20})")
MAX_RETRY_AFTER = 60  # seconds: a longer wait asked by the server ends this run's calls instead


THREAD_READER = re.compile(r"^/thread/(\d{2,20})(?:\.html)?/?$")


def post_id(url: str) -> str | None:
    """The X post id of a link to a post on x.com or one of its mirrors, or of a Thread Reader page (it unrolls the
    thread of that post: Telegram's preview of it holds only the start of the first post), else None."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.").removeprefix("mobile.")
    if host == "threadreaderapp.com":
        found = THREAD_READER.search(urlsplit(url).path)
        return found.group(1) if found else None
    found = STATUS.search(urlsplit(url).path)
    return found.group(1) if host in SITES["twitter"] and found else None


def _get_json(url: str) -> Any:
    return json.loads(web.get(url, {"User-Agent": USER_AGENT, "Accept": "application/json"}, "FxEmbed"))


def fetch(url: str, throttle: Throttle) -> tuple[str, str, Any]:
    """(status, detail, answer) of one API call, paced; a refusal for load ends this run's calls."""
    for attempt in (1, 2):
        throttle.before_web(url)
        throttle.web_calls[HOST] += 1
        try:
            return "ok", "", _get_json(url)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "unavailable", "404: FxEmbed has no such post (deleted, private or suspended)", None
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            if e.code == 429 and attempt == 1 and wait.isdigit() and int(wait) <= MAX_RETRY_AFTER:
                log.info("FxEmbed asks to wait %s s", wait)
                time.sleep(int(wait))
                continue
            if e.code == 429 or e.code >= 500:  # the service is loaded: leave it alone for the rest of the run
                throttle.web_blocked.add(HOST)
                log.warning("FxEmbed answered %d: no more thread requests this run", e.code)
            return "error", f"{e.code} {e.reason}", None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            return "error", str(e)[:200], None
    return "error", "429 Too Many Requests", None


def _slim(post: dict[str, Any]) -> dict[str, Any]:
    """What the archive keeps of one post: who, when, the text, its media's addresses."""
    author = post.get("author") or {}
    media = post.get("media") or {}
    return {
        "id": str(post.get("id", "")),
        "url": post.get("url", ""),
        "text": post.get("text", ""),
        "lang": post.get("lang"),  # X's detection: "ru", "en"; "zxx" no text, "und" undetermined
        "created_timestamp": post.get("created_timestamp", 0),
        "author": {"name": author.get("name", ""), "screen_name": author.get("screen_name", "")},
        "replying_to": (post.get("replying_to") or {}).get("status"),
        "media": {"photos": len(media.get("photos") or []), "videos": len(media.get("videos") or [])},
    }


def chain(answer: Any, focal_id: str) -> list[dict[str, Any]]:
    """The author's own posts of the thread around the focal post, oldest first (others' replies dropped)."""
    if not isinstance(answer, dict) or not isinstance(answer.get("status"), dict):
        return []
    focal = answer["status"]
    author = ((focal.get("author") or {}).get("screen_name") or "").lower()
    posts = {
        str(p.get("id")): p
        for p in [*(answer.get("thread") or []), focal]
        if isinstance(p, dict) and ((p.get("author") or {}).get("screen_name") or "").lower() == author
    }
    return [_slim(p) for p in sorted(posts.values(), key=lambda p: p.get("created_timestamp") or 0)]


def language_of(db: sqlite3.Connection, url: str) -> str | None:
    """X's language of the linked post, from FxEmbed's answer kept by the thread question, else None."""
    found = post_id(url)
    if not found:
        return None
    rows = db.execute(
        "SELECT * FROM link_captures WHERE url = ? AND kind = 'thread' AND status = 'ok' ORDER BY id DESC LIMIT 1",
        (API.format(id=found),),
    )
    said = [c["raw"] for c in captures.answers(db, rows) if c["raw"]]  # the post page's thread (D252)
    posts = json.loads(said[0]).get("posts") or [] if said else []
    return next((p.get("lang") for p in posts if p.get("id") == found and p.get("lang")), None)


def posts_of(raw: str) -> list[tuple[str, str]]:
    """The `thread-posts` service: a thread's posts as (the post's page, FixupX's address of it), in order."""
    from kept.store import captures

    found = []
    for post in (json.loads(raw) or {}).get("posts") or []:
        name, number = (post.get("author") or {}).get("screen_name"), post.get("id")
        if name and number:
            found.append(
                (
                    captures.page_of(f"https://x.com/{name}/status/{number}"),
                    f"https://fixupx.com/{name}/status/{number}",
                )
            )
    return found


def keep_on_each_post(db: sqlite3.Connection, posts: list[dict[str, Any]], at: str | None = None) -> None:
    """The thread kept on each of its posts' pages too (Q298): a message linking any of them shows it."""
    from kept.store import projections

    value = json.dumps({"posts": posts}, ensure_ascii=False)
    for page, _ in posts_of(value):
        projections.keep(db, captures.FXEMBED_THREAD, projections.PAGE, page, "ok", value, at=at)


def capture(
    td: Client,
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    throttle: Throttle,
    options: LinkSettings,
    with_captions: bool = False,
) -> tuple[dict[str, int], Any]:
    """The thread of an X post linked in the message, once; then each other post's preview through Telegram.
    Returns the counts and FxEmbed's answer (None when nothing was asked), which the captions reuse.
    `with_captions`: ask with `?captions=1`, so the answer also lists the videos' caption tracks (FxEmbed#2858)."""
    found = post_id(url)
    if not options.x_threads or found is None:
        return {}, None
    key = API.format(id=found)
    if captures.settled(db, key, "thread"):
        return {}, None
    if HOST in throttle.web_blocked:  # it asked us to back off: not again this run
        return {}, None
    status, detail, answer = fetch(key + ("?captions=1" if with_captions else ""), throttle)
    posts = chain(answer, found) if status == "ok" else []
    captures.record(
        db,
        message,
        key,
        "thread",
        url,
        status,
        detail or f"{len(posts)} posts by the author",
        {"posts": posts} if status == "ok" else None,
    )
    if status == "ok" and len(posts) > 1:
        keep_on_each_post(db, posts)
    db.commit()
    counts = {f"thread_{status}": 1}
    if len(posts) > 1:  # a thread: each other post's media through Telegram (FixupX's preview of it)
        for post in posts:
            if post["id"] == found or not post["author"]["screen_name"]:
                continue
            mirror = f"https://fixupx.com/{post['author']['screen_name']}/status/{post['id']}"
            more, _ = registry.service("link-preview")(td, throttle, db, message, mirror, "thread_post", url)
            for name, value in more.items():
                counts[name] = counts.get(name, 0) + value
    return counts, (answer if status == "ok" else None)
