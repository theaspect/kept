"""What Telegram captured about a message's links, as its card shows it (D100, D101): the tabs of a link's
renderings (Telegram's preview, a mirror's, a translation, a preview built later) with the best one open, a row of
tabs per further link, and the notes (a story shared, a linked post, a caption's link, what had nothing). Captures of
other modules are drawn by their own `card-parts`. Published as `capture-parts` (store/items.capture_parts)."""

from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit

from kept.core import message_data, registry, render
from kept.core.message_data import MediaUrl
from kept.core.urls import clean_url, mirror_of
from kept.sources.telegram import raw_messages
from kept.store import items
from kept.store.captures import Capture, dead_posts

Score = Callable[[dict[str, Any], MediaUrl], tuple[int, int]]  # how good a preview looks: the best tab opens first
Archived = Callable[[int, int], int | None]  # (chat, message number) -> its chat's container id when archived
Tab = tuple[str, dict[str, Any], str]  # (name, preview, tip)


def capture_parts(
    message: dict[str, Any],
    caps: Sequence[Capture],
    media_url: MediaUrl,
    score: Score | None = None,
    archived: Archived | None = None,
) -> tuple[str | None, list[Tab], list[dict[str, Any]], int, list[dict[str, Any]]]:
    """(link to the archived Instant View of the message's own preview, preview variants for tabs, notes, index of
    the best tab: a playable video beats a photo, more pixels beat fewer, the newest capture wins a tie)."""
    content = message.get("content") or {}
    own = content.get("link_preview") or {}
    text_message = content.get("@type") == "messageText"  # media captions never show previews
    dead = dead_posts(caps)  # marked in the header instead of a note
    # Telegram's preview is asked for the clean link and the link as shared: one "no preview" note per link, none
    # when either had a preview; an identical second preview is not shown twice
    previewed = {clean_url(c["url"]) for c in caps if c["kind"] == "link_preview" and c["status"] == "ok"}
    noted: set[str] = set()
    seen = {_preview_key(own)} if own else set()
    translated: set[int] = set()  # indexes of translation tabs: never opened first on a tie
    iv_by_url = {c["url"]: f"/iv/{c['id']}" for c in caps if c["kind"] == "instant_view" and c["status"] == "ok"}
    posts = {c["url"] for c in caps if c["kind"] == "message_link"}  # loaded as posts: no "no preview" note
    # the message's own files (not its preview's): a capture carrying one of them says so instead of showing it again
    itself = {k: v for k, v in content.items() if k != "link_preview"}
    shown = {url for ref in items.files_in(itself) if (url := media_url(ref.unique_id))}

    def card_of(preview: dict[str, Any], iv: str | None = None, post: bool = False) -> dict[str, Any]:  # a tab's
        found = items.preview(preview, media_url, shown, post) or {}
        return {**found, "iv_href": iv} if iv else found

    variants: list[Tab] = []
    scores = [score(own, media_url) if score and own else (0, 0)] if own else []
    notes: list[dict[str, Any]] = []  # typed parts (D101), drawn by the browser
    # card-parts services are dicts of kind -> part maker
    makers = registry.services("card-parts")
    parts = {kind: make for made in makers for kind, make in made.items()}
    context = message_data.CardContext(caps, media_url, iv_by_url, shown)
    # The tabs under the text are of the post's main link: the one Telegram shows a preview of, else the first one
    # captured. Every other link (Q93) gets its own row of tabs below, under its address.
    main = (
        clean_url(own["url"])
        if own.get("url")
        else next(
            (
                clean_url(c["source_url"])
                for c in caps
                if c["kind"] in ("link_preview", "mirror_preview") and c["status"] == "ok"
            ),
            "",
        )
    )
    others: dict[str, list[Tab]] = {}
    main_mirror = mirror_of(main) if main else None  # older captures name the mirror as their link

    def other(c: Capture) -> bool:
        source = clean_url(c["source_url"])
        return (
            c["kind"] in ("link_preview", "mirror_preview", "translation")
            and bool(main)
            and source != main
            and source != main_mirror
        )

    for c in caps:
        if other(c) and c["status"] == "ok" and (text_message or c["kind"] != "link_preview"):
            if c["kind"] == "translation" and _says_nothing_new(render.raw_json(c["raw"]), own, caps):
                continue
            preview = render.raw_json(c["raw"])
            if c["kind"] == "link_preview":
                if _preview_key(preview) in seen:
                    continue  # the clean link and the link as shared: one preview
                seen.add(_preview_key(preview))
            name = {"link_preview": "Telegram", "translation": c["detail"] or "translation"}.get(
                c["kind"], c["detail"] or urlsplit(c["url"]).hostname or "mirror"
            )
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]), post=c["kind"] != "link_preview")
            others.setdefault(clean_url(c["source_url"]), []).append(
                (name, card, f"{c['url']} · captured {render.local(c['captured_at'], day=True)}")
            )
            continue
        day = render.local(c["captured_at"], day=True)
        ok, gone = c["status"] == "ok", c["status"] == "unavailable"
        if c["kind"] == "mirror_preview" and ok:
            preview = render.raw_json(c["raw"])
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]), post=True)
            name = c["detail"] or urlsplit(c["url"]).hostname or "mirror"  # rule name; older captures: the host
            variants.append((name, card, f"{c['url']} · captured {render.local(c['captured_at'], day=True)}"))
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "mirror_preview" and gone and clean_url(c["source_url"]) in dead:
            continue
        elif c["kind"] == "mirror_preview" and gone:
            notes.append({"type": "capture:none", "what": "mirror preview", "url": c["url"], "day": day})
        elif c["kind"] == "translation" and ok and _says_nothing_new(render.raw_json(c["raw"]), own, caps):
            continue  # FxEmbed added no translation (the post is in that language already)
        elif c["kind"] == "translation" and ok:
            preview = render.raw_json(c["raw"])
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]), post=True)  # a post translated
            translated.add(len(scores))
            variants.append(
                (
                    c["detail"] or "translation",
                    card,
                    f"translated by FxEmbed: {c['url']} · captured {render.local(c['captured_at'], day=True)}",
                )
            )
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "translation":
            continue  # none: the tabs without it say enough
        elif c["kind"] in parts:  # a module's capture (D101): its part, by its card-parts service
            if ok and (part := parts[c["kind"]](c, context)):
                notes.append(part)
        elif c["kind"] == "story" and ok:
            notes.append(story_part(render.raw_json(c["raw"]), media_url, c["captured_at"]))
        elif c["kind"] == "story" and gone:
            notes.append({"type": "capture:story-gone", "day": day})
        elif c["kind"] == "link_preview" and not text_message and ok:  # a caption's link: Telegram shows none
            preview = render.raw_json(c["raw"])
            if _preview_key(preview) in seen:
                continue  # the same preview from the clean link and the link as shared
            seen.add(_preview_key(preview))
            notes.append(
                {
                    "type": "capture:caption-preview",
                    "day": day,
                    "preview": card_of(preview, iv_by_url.get(preview.get("url") or c["url"])),
                }
            )
        elif c["kind"] == "link_preview" and not text_message:
            continue
        elif c["kind"] == "link_preview" and ok:
            preview = render.raw_json(c["raw"])
            own_files = {f.unique_id for f in items.files_in(own)}
            if own and not any(f.unique_id not in own_files for f in items.files_in(preview)):
                continue  # Telegram now: only when it brings new media
            if _preview_key(preview) in seen:
                continue  # the same preview from the clean link and the link as shared
            seen.add(_preview_key(preview))
            shared = " · as shared" if c["url"] != clean_url(c["url"]) else ""
            name, tip = ("Telegram now", "Telegram's preview as of") if own else ("Built later", "preview built on")
            card = card_of(preview, iv_by_url.get(preview.get("url") or c["url"]))
            variants.append((name + shared, card, f"{tip} {c['captured_at'][:10]} for {c['url']}"))
            scores.append(score(preview, media_url) if score else (0, 0))
        elif c["kind"] == "message_link" and ok:
            notes.append(linked_part(render.raw_json(c["raw"]), c["url"], media_url, c["captured_at"], archived))
        elif c["kind"] == "message_link" and gone:
            notes.append(
                {
                    "type": "capture:none",
                    "what": "linked post",
                    "why": c["detail"] or "Telegram has nothing",
                    "day": day,
                }
            )
        elif (
            c["kind"] == "link_preview"
            and not own
            and gone
            and (c["url"] in posts or clean_url(c["url"]) in dead.keys() | previewed | noted)
        ):
            continue
        elif c["kind"] == "link_preview" and not own and gone:
            noted.add(clean_url(c["url"]))
            notes.append({"type": "capture:none", "what": "preview", "url": c["url"] if main else None, "day": day})
        elif c["kind"] == "instant_view" and gone and own.get("url") == c["url"]:
            notes.append({"type": "capture:iv-gone", "day": day})
    more = [
        {"link": link, "tabs": [{"name": n, "preview": p, "tip": t} for n, p, t in items]}  # each further link:
        for link, items in others.items()
    ]  # its address, its tabs
    best = (
        max(range(len(scores)), key=lambda i: (scores[i], i not in translated, i))  # ties: the later capture,
        if scores
        else 0
    )  # never a translation
    return iv_by_url.get(own.get("url", "")), variants, notes, best, more


def _says_nothing_new(translated: dict[str, Any], own: dict[str, Any], caps: Sequence[Capture]) -> bool:
    """A translation preview whose description is the original's: FxEmbed had nothing to translate."""
    said = ((translated.get("description") or {}).get("text") or "").strip()
    originals = [own] + [
        render.raw_json(c["raw"]) for c in caps if c["kind"] == "mirror_preview" and c["status"] == "ok" and c["raw"]
    ]
    return bool(said) and any(said == ((p.get("description") or {}).get("text") or "").strip() for p in originals)


def _preview_key(preview: dict[str, Any]) -> tuple[str, frozenset[str]]:
    """What makes two previews the same to look at: the title and the files."""
    return preview.get("title") or "", frozenset(f.unique_id for f in items.files_in(preview))


def story_part(story: dict[str, Any], media_url: MediaUrl, captured_at: str) -> dict[str, Any]:
    """A story shared into the chat, as loaded: whose, when, its picture or video and caption."""
    content = story.get("content") or {}
    if content.get("@type") == "storyContentPhoto":
        shaped = {"@type": "messagePhoto", "photo": content.get("photo"), "caption": story.get("caption")}
    elif content.get("@type") == "storyContentVideo":
        shaped = {"@type": "messageVideo", "video": content.get("video"), "caption": story.get("caption")}
    else:
        shaped = {"@type": "messageText", "text": story.get("caption") or {"text": "(a story of a kind not shown)"}}
    return {
        "type": "capture:story",
        "where": story.get("tgsync_chat_title") or "a chat",
        "when": render.when(story.get("date", 0)),
        "day": render.local(captured_at, day=True),
        "body": items.body({"content": shaped}, media_url),
    }


def _jump(chat: int, number: int, archived: Archived | None) -> dict[str, Any] | None:
    """Where the linked post is in the archive: `archived(chat, number)` answers with its chat's container id."""
    box = archived(chat, number) if archived and chat and number else None
    return {"chat": chat, "id": number, "container": box} if box else None


def linked_part(
    info: dict[str, Any], url: str, media_url: MediaUrl, captured_at: str, archived: Archived | None = None
) -> dict[str, Any]:
    """The Telegram post a message links to: where it is from, when, its first words (the folded line) and its
    content; `jump` when the archive has that post too."""
    post = info.get("message") or {}
    chat, number = int(post.get("chat_id") or info.get("chat_id") or 0), int(post.get("id") or 0)
    words = " ".join(raw_messages.plain_text(post).split())
    return {
        "type": "capture:post",
        "url": url,
        "where": info.get("tgsync_chat_title") or "Telegram",
        "when": render.when(post.get("date", 0)),
        "day": render.local(captured_at, day=True),
        "words": words if len(words) <= 90 else words[:89] + "…",
        "jump": _jump(chat, number, archived),
        "body": items.body(post, media_url),
    }
