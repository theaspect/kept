"""X (Twitter) as a module (D101): its engines among the transcript sources (FxEmbed's captions, X's own), what it
captures of a linked post (the author's thread through FxEmbed, the captions of its video, FxEmbed's translations) and the card parts that
show them. The core asks it through the registry: `capture-link` for every link of a message, `card-parts` for the
captures it made."""

import json
import sqlite3
from typing import Any

from kept.core import registry
from kept.core.message_data import CardContext
from kept.core.settings import LinkSettings
from kept.core.throttle import Client, Throttle
from kept.sources.x import imports_page, post_translations, posts, previews, threads
from kept.steps.modules import Limit, Module, web_check
from kept.store import projections

LIMITS = {"net:api.fxtwitter.com": Limit(1, 1.0), "net:video.twimg.com": Limit(1, 1.0)}
CAPTION_SOURCES = ("fxembed", "x")  # its transcript sources, in the order the user put them (Q65)


def _probe_post(live: bool) -> dict[str, Any]:
    # a long-public post (X's first): a neutral address, nothing of the archive in it
    return web_check("https://api.fxtwitter.com/2/status/20?captions=1", "FxEmbed", live)


ENGINES = (
    Module("transcripts.sources", "fxembed", "FxEmbed captions", lambda s, live: _probe_post(live), LIMITS),
    Module(
        "transcripts.sources",
        "x",
        "X captions",
        lambda s, live: web_check("https://video.twimg.com/", "X's video server", live),
        LIMITS,
    ),
)


def capture_link(
    td: Client,
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    throttle: Throttle,
    options: LinkSettings,
    transcript_sources: tuple[str, ...],
) -> dict[str, int]:
    """A link of a message, after Telegram's previews of it: for an X post, the author's thread, the captions of its
    video as the transcript sources ask, and FxEmbed's translations; nothing for any other link. Counters for
    progress."""
    from kept.sources.x import threads, translations, xcaptions

    order = tuple(s for s in transcript_sources if s in CAPTION_SOURCES)
    more, answer = threads.capture(td, db, message, url, throttle, options, with_captions="fxembed" in order)
    counts = dict(more)
    if order and threads.post_id(url):
        for key, value in xcaptions.capture(db, message, url, throttle, answer, order=order).items():
            counts[key] = counts.get(key, 0) + value
    for key, value in translations.capture(td, db, message, url, throttle, options).items():  # one tab per language
        counts[key] = counts.get(key, 0) + value
    return counts


def thread_part(capture: dict[str, Any], card: CardContext) -> dict[str, Any] | None:
    """An X thread under the post: the author's other posts in order, each as Telegram's preview of it (with its
    media) when one was captured, else its text from FxEmbed; the linked post itself only marked."""
    from kept.core import render
    from kept.sources.x import threads
    from kept.store import items

    posts = render.raw_json(capture["raw"]).get("posts") or []
    if len(posts) < 2:
        return None
    focal = threads.post_id(capture["source_url"])
    once = f"x-thread:{focal or posts[0]['id']}"  # the post linked twice (x.com and a mirror): its thread shown once
    if once in card.shown:
        return None
    card.shown.add(once)
    elsewhere = capture.get("elsewhere") or {}  # a post's page -> where it is archived apart (Q298)
    previews = {c["url"]: c for c in card.caps if c["kind"] == "thread_post" and c["status"] == "ok"}
    shown = []
    for post in posts:
        mirror = f"https://fixupx.com/{post['author']['screen_name']}/status/{post['id']}"
        item: dict[str, Any] = {
            "when": render.when(int(post.get("created_timestamp") or 0)),
            "url": post.get("url") or mirror,
        }
        page = threads.posts_of(json.dumps({"posts": [post]}))[0][0] if post["author"]["screen_name"] else ""
        if page in elsewhere:  # archived apart too: it stays in its place here, linked (Q298: the thread first)
            item["elsewhere"] = elsewhere[page]
        if post["id"] == focal:
            item["this"] = True
        elif preview := previews.get(mirror):
            found = items.preview(render.raw_json(preview["raw"]), card.media_url, card.shown, post=True) or {}
            item["preview"] = {**found, "iv_href": card.iv_by_url[mirror]} if mirror in card.iv_by_url else found
        else:
            item["text"] = post.get("text", "")
        shown.append(item)
    return {"type": "capture:thread", "who": posts[0]["author"]["screen_name"], "posts": shown}


def captions_part(capture: sqlite3.Row, card: CardContext | None = None) -> dict[str, Any] | None:
    """X's captions of the linked post's video: what is said in it, searchable (folded on the card)."""
    from kept.core import render

    captured = render.raw_json(capture["raw"])
    tracks = [
        {"label": track.get("label") or track.get("language") or "captions", "text": track["text"]}
        for video in captured.get("videos") or []
        for track in video.get("tracks") or []
        if (track.get("text") or "").strip()
    ]
    return {"type": "capture:captions", "tracks": tracks} if tracks else None


def texts_of_message(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """The captions of the linked posts' videos (a service: the word index's `captions`), each track once (an X
    post's translations are the Translation module's column, D246)."""
    import json

    from kept.store import captures

    found: list[str] = []
    rows = db.execute(
        "SELECT * FROM link_captures WHERE chat_id = ? AND message_id = ? AND kind = 'captions' AND status = 'ok'",
        (chat_id, message_id),
    )
    for raw in (c["raw"] for c in captures.answers(db, rows) if c["raw"]):  # the post page's captions (D252)
        for video in json.loads(raw).get("videos") or []:
            found += [t["text"] for t in video.get("tracks") or [] if (t.get("text") or "").strip()]
    return found


# its mark on a chat's picture (Archive.avatar_marked, D217)
X_MARK = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M15.9 5.5h2.2l-4.8 5.5 5.6 7.5h-4.4l-3.5-4.5-4 '
    '4.5H4.8l5.2-5.9-5.4-7.1h4.5l3.1 4.1zm-.8 11.7h1.2L8.5 6.7H7.2z"/></svg>'
)


registry.register(
    registry.Plugin(
        name="x",
        title="X (Twitter)",
        resources="web",
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.chats": (
                registry.ChatSource(  # its exports' chats: imported, never synced (D115, D217)
                    band=posts.BAND,
                    live="importing now",
                    mark=("source-x", "X (Twitter): an import of your data export", X_MARK),
                ),
            ),
            "kept.text-words": ("a linked post's captions",),
            # X's own translations, through FxEmbed: a circle of its own beside this PC's (Q285: "a"), waiting for no
            # graphics card, only its turn after messages and files (D176) and FxEmbed's pace
            "kept.stages": (registry.Stage("translating X posts", "𝕏", "Grok", 85, "X's own translations (Grok)"),),
            "kept.commands": (imports_page.GROUPS,),
            "kept.routes": (imports_page.ROUTES,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=("link:",),
                    produces=("capture:thread", "capture:captions", "text:captions"),
                    consumes=("net:api.fxtwitter.com", "net:video.twimg.com"),
                ),
            ),
            "kept.steps": (previews.steps,),
            "kept.engines": ENGINES,
        },
        # liked posts' previews and their files (D138), posts' translations (D141), in the background
        services={
            "capture-link": registry.Service(capture_link),
            # a thread's posts, by their pages (Q298): the cards show it for a message linking any of them
            "thread-posts": registry.Service(threads.posts_of),
            "posts-archived": registry.Service(posts.archived),
            "texts-of-message": registry.Service(texts_of_message),
            # its captures, as card parts (the browser draws each type); a thread's posts show inside the thread
            "card-parts": registry.Service(
                {"thread": thread_part, "captions": captions_part, "thread_post": lambda c, card: None}
            ),
            # its own items, from its exports (D115): what the core asks of a message whose @source is "x"
            "item-of-message": registry.Service(posts.item_of),
            "card-body": registry.Service(posts.body),
            "links-of-message": registry.Service(posts.links_of),
            "index-text": registry.Service(posts.index_text),
            "version-change": registry.Service(posts.version_change),
            "state-numbers": registry.Service(posts.numbers),
            "web-link": registry.Service(posts.web_link),
            "message-link": registry.Service(posts.message_link),
            "file-role": registry.Service(posts.file_role),
            "files-of-message": registry.Service(posts.files_of),
            "capture-parts": registry.Service(posts.capture_parts),
            # X's own translations (Grok, through FxEmbed): the strongest producer of translations (D246)
            projections.SERVICE: (projections.service(post_translations.PRODUCER),),
        },
    )
)
