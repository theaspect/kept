"""A message as the core reads it (D101 step 4): what only its source knows how to find in it, asked of the source
module's services. The core (the viewer, duplicates, the command line) calls these, never the source's code: Telegram
publishes them today (sources/telegram/module.py); a second source (D060) publishes its own."""

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from kept.core import registry
from kept.core.message_data import MediaUrl


@dataclass(frozen=True)
class Reply:
    """The message an item answers: its chat (another chat's, for a comment) and id, and the part it quotes (rich
    text: {text, entities})."""

    chat: int
    id: int
    quote: dict | None = None


@dataclass(frozen=True)
class Forward:
    """Where a forwarded item came from. `key` is the same for every item from that chat or person (a run of them
    says it once); `original` is (chat, id) of the post, when the source names it."""

    key: str
    kind: str  # chat, user, hidden (a person who hides their account), unknown
    chat: int = 0
    user: int = 0
    name: str = ""  # a hidden person's name
    signature: str = ""  # the author's signature in a channel
    time: int = 0  # when it was first posted there (Unix time; 0 unknown)
    original: tuple[int, int] | None = None


@dataclass(frozen=True)
class Item:
    """A message (D060's item) as the core reads it, whatever its source: its place, times, kind, text (or
    caption), the title of the link preview it shows (`previewed`), its album (`group`, 0 none), what it answers,
    where it was forwarded from, who sent it (`sender`: "user:ID" or "chat:ID", "" unknown)."""

    chat: int
    id: int
    time: int  # sent (Unix time; 0 unknown)
    edited: int  # last edited (0 never)
    kind: str  # text, photo, video, animation, round, audio, voice, document, sticker,
    text: str  # self-destructing, or the source's own (poll, contact...)
    title: str = ""
    previewed: bool = False
    group: int = 0
    reply: Reply | None = None
    forward: Forward | None = None
    hashtags: tuple[str, ...] = ()  # marked by the source in its own text, lowercase, without '#'
    transcribed: bool = False  # the source gave its own transcript of it (Telegram's of a voice message)
    sender: str = ""  # "user:ID" (a person) or "chat:ID" (a channel or group posting as itself)
    tags: tuple[str, ...] = ()  # tags it came with from its source, "kind:value": "folder:Trips/2019/Italy" (D231)


TELEGRAM = "telegram"


def source_of(message: Any) -> str:
    """The module that keeps this raw message: its `@source` (D115: an X export's posts say "x"), else Telegram, whose
    raw messages are TDLib's own JSON."""
    return (message.get("@source") if isinstance(message, dict) else None) or TELEGRAM


# its point (D217, D218): how each source's chats behave, one ChatSource a source
CHATS = registry.declare(registry.Point("kept.chats", registry.ChatSource))


_sources: tuple[int, dict[str, registry.ChatSource]] | None = None  # (the registry's generation, name -> its chats)


def chat_sources() -> dict[str, registry.ChatSource]:
    """Every source's chats, by its module's name, in the build's order: asked for each chat a page lists, so made once
    per set of modules (25 ms for the All chats page's thousand chats otherwise, 87-SLOW-PLACES)."""
    global _sources
    if _sources is None or _sources[0] != registry.REGISTRY.generation:
        _sources = (registry.REGISTRY.generation, {m.name: source for m, source in registry.contributors(CHATS)})
    return _sources[1]


def chat_source(chat_id: int) -> tuple[str, registry.ChatSource]:
    """The source a chat belongs to (by its id: its band, else the source with none) and how its chats behave."""
    sources = chat_sources()
    for name, source in sources.items():
        if source.band is not None and source.band[0] <= chat_id <= source.band[1]:
            return name, source
    return next(((n, s) for n, s in sources.items() if s.band is None), ("", registry.ChatSource()))


def source_of_chat(chat_id: int) -> str:
    """The source a chat belongs to, from its id alone: each source other than Telegram keeps its chats in a band of
    ids Telegram never gives (D115), declared by its module (D217)."""
    return chat_source(chat_id)[0] or TELEGRAM


def chat_bands() -> dict[str, tuple[int, int]]:
    """source -> (lowest, highest) chat id of its chats, for the sources with a band of their own (X's exports)."""
    return {name: s.band for name, s in chat_sources().items() if s.band is not None}


def synced(chat_id: int) -> bool:
    """Is the chat's history read by syncs (Telegram's: coverage tracked, failures retried by a sync), not an
    import's (an X export holds what it holds)? Its source says (D217)."""
    return chat_source(chat_id)[1].synced


def telegram_only(column: str = "chat_id") -> str:
    """A query's condition keeping Telegram's chats only: a sync, a link capture or the doctor's history never
    takes another source's chat to Telegram (an X export's chats have no history there, D115)."""
    return "".join(f" AND {column} NOT BETWEEN {low} AND {high}" for low, high in chat_bands().values())


def _of(name: str, message: Any) -> Callable:
    return registry.service(name, source_of(message))


def item(message: dict[str, Any]) -> Item:
    """The message as an Item, read by its source."""
    return _of("item-of-message", message)(message)


def body(message: dict[str, Any], media_url: MediaUrl) -> dict[str, Any]:
    """What the message holds, as its card draws it and `kept messages get` prints it (message_data's format): its
    kind, text with its formatting, its file, the source's transcript, its link preview."""
    return _of("card-body", message)(message, media_url)


def preview(
    found: dict[str, Any] | None,
    media_url: MediaUrl,
    shown: set[str] | frozenset[str] = frozenset(),
    post: bool = False,
) -> dict[str, Any] | None:
    """A link preview, as its source built it, in the card's format (`shown`: the files the message shows itself;
    `post`: a post's preview, a mirror's, whose picture is the post's own and stays as large as its source asks)."""
    return registry.service("card-preview")(found, media_url, shown, post)


def change(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    """How a version of a message came about, from the one before it ("edited by the sender"...)."""
    return _of("version-change", this)(this, before)


def files_in(value: Any, role_prefix: str = "") -> list:
    """Every file anywhere in a part of a message (a link preview, an Instant View page), once each: FileRefs (role,
    unique id, size, MIME type...)."""
    return registry.service("files-in")(value, role_prefix)


def files_of(message: dict[str, Any]) -> list:
    """Every file of the message's own content, once each."""
    return _of("files-of-message", message)(message)


def file_role(role: str, mirror_name: str = "") -> str:
    """A file's role in its message in words: 'preview photo', 'Instant View video', 'FixupX video'... A role
    "<module>.<kind>" ("x.photo", "pictures.video") is its module's to say; any other, Telegram's."""
    prefix = role.split(".", 1)[0] if "." in role else ""
    try:
        return registry.service("file-role", prefix or TELEGRAM)(role, mirror_name)
    except registry.Unavailable:  # Telegram's own roles have dots too: "video.video", "link_preview.photo"
        return registry.service("file-role", TELEGRAM)(role, mirror_name)


def links_of(message: dict[str, Any]) -> list[str]:
    """The links in the message: its preview's, then those in its text, in order, once each."""
    return _of("links-of-message", message)(message)


def followed_links(message: dict[str, Any], follow: str = "message") -> list[str]:
    """The links kept fetches for the message (D255): its own (links_of), and with follow "previews" those in its link
    previews too, when its source has them; never deeper."""
    if follow == "message":
        return links_of(message)
    try:
        return _of("followed-links", message)(message, follow)
    except registry.Unavailable:  # a source without link previews: its own links
        return links_of(message)


def origin_of(message: dict[str, Any]) -> tuple[int, int] | None:
    """(chat, message) of the original a forwarded message points to, when it names one."""
    try:
        return _of("origin-of-message", message)(message)
    except registry.Unavailable:  # a source without forwards that point to their original
        return None


def person_name(first: str, last: str, username: str) -> str:
    """A person as the source shows them: 'Someone Else (@someone)'."""
    return registry.service("person-name")(first, last, username)


def numbers(state: dict[str, Any] | None) -> dict[str, Any]:
    """A message's numbers from a state its source recorded: views, forwards, replies, reactions [(label, count)],
    pinned (render.stats_parts says them in words)."""
    return _of("state-numbers", state)(state)


def web_link(chat: int, message: int) -> str | None:
    """The message's address on its source's web, when it has one from its ids alone."""
    return registry.service("web-link", source_of_chat(chat))(chat, message)


def chat_link(db: sqlite3.Connection, chat: int) -> str:
    """Where the chat's own app opens it (D173), '' when its source gives none."""
    try:
        return registry.service("chat-link", source_of_chat(chat))(db, chat)
    except registry.Unavailable:
        return ""


def public_link(username: str, chat: int, message: int) -> str:
    """The message's public address on its source's web, which opens for anyone (D200: a public channel's post),
    from its chat's public username (`chat_usernames`); '' when it has none."""
    if not username:
        return ""
    try:
        return registry.service("public-link", source_of_chat(chat))(username, message)
    except registry.Unavailable:
        return ""


def message_link(message: dict[str, Any]) -> dict[str, str] | None:
    """The message's link target, as its source gives it: {number (the source's own, "" for none), href (its address
    on the source's web, "" for none), site (its name)}; None when the source publishes none."""
    try:
        return registry.service("message-link", source_of(message))(message)
    except registry.Unavailable:
        return None


def instant_view_html(found: dict[str, Any], media_url: MediaUrl, said: dict[str, str] | None = None) -> str:
    """An archived Instant View capture's page as HTML; with `said` (a text it shows -> its translation), translated."""
    return registry.service("instant-view-html")(found, media_url, said)


def capture_parts(
    message: dict[str, Any],
    caps: Sequence[Any],
    media_url: MediaUrl,
    score: Callable[[dict[str, Any], MediaUrl], tuple[int, int]] | None = None,
    archived: Callable[[int, int], int | None] | None = None,
) -> tuple:
    """What was captured about the message's links, as its card shows it: (its own preview's archived Instant View,
    the tabs of its main link, the notes, the tab open first, each further link with its tabs)."""
    try:
        return _of("capture-parts", message)(message, caps, media_url, score, archived)
    except registry.Unavailable:  # a source whose links nothing was captured about yet
        return None, [], [], 0, []


def picture_preview(message: dict[str, Any]) -> tuple[bytes, float] | None:
    """(a small JPEG of the picture standing for the message, its width/height): its photo's, its video's, or its
    link preview's, as its source keeps it; None when it has none."""
    try:
        return _of("picture-preview", message)(message)
    except registry.Unavailable:
        return None


def search_text(message: dict[str, Any]) -> tuple[str, str]:
    """(the message's own searchable text, its source's transcript of it) for the word index (D112)."""
    return _of("index-text", message)(message)
