"""A message as the core reads it (D101 step 4): what only its source knows how to find in it, asked of the source
module's services. The core (the viewer, duplicates, the command line) calls these, never the source's code: Telegram
publishes them today (sources/telegram/module.py); a second source (D060) publishes its own."""

from dataclasses import dataclass
from typing import Any

from kept.core import registry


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
    kind: str               # chat, user, hidden (a person who hides their account), unknown
    chat: int = 0
    user: int = 0
    name: str = ""          # a hidden person's name
    signature: str = ""     # the author's signature in a channel
    time: int = 0           # when it was first posted there (Unix time; 0 unknown)
    original: tuple[int, int] | None = None


@dataclass(frozen=True)
class Item:
    """A message (D060's item) as the core reads it, whatever its source: its place, times, kind, text (or
    caption), the title of the link preview it shows (`previewed`), its album (`group`, 0 none), what it answers,
    where it was forwarded from."""
    chat: int
    id: int
    time: int               # sent (Unix time; 0 unknown)
    edited: int             # last edited (0 never)
    kind: str               # text, photo, video, animation, round, audio, voice, document, sticker,
    text: str               # self-destructing, or the source's own (poll, contact...)
    title: str = ""
    previewed: bool = False
    group: int = 0
    reply: Reply | None = None
    forward: Forward | None = None
    hashtags: tuple[str, ...] = ()   # marked by the source in its own text, lowercase, without '#'
    transcribed: bool = False        # the source gave its own transcript of it (Telegram's of a voice message)


def item(message: dict[str, Any]) -> Item:
    """The message as an Item, read by its source."""
    return registry.service("item-of-message")(message)


def body(message: dict[str, Any], media_url) -> dict[str, Any]:
    """What the message holds, as its card draws it and `kept messages get` prints it (message_data's format): its
    kind, text with its formatting, its file, the source's transcript, its link preview."""
    return registry.service("card-body")(message, media_url)


def preview(found: dict[str, Any] | None, media_url, shown: set[str] | frozenset[str] = frozenset()
            ) -> dict[str, Any] | None:
    """A link preview, as its source built it, in the card's format (`shown`: the files the message shows itself)."""
    return registry.service("card-preview")(found, media_url, shown)


def change(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    """How a version of a message came about, from the one before it ("edited by the sender"...)."""
    return registry.service("version-change")(this, before)


def files_in(value: Any, role_prefix: str = "") -> list:
    """Every file anywhere in a part of a message (a link preview, an Instant View page), once each: FileRefs (role,
    unique id, size, MIME type...)."""
    return registry.service("files-in")(value, role_prefix)


def files_of(message: dict[str, Any]) -> list:
    """Every file of the message's own content, once each."""
    return registry.service("files-of-message")(message)


def file_role(role: str, mirror_name: str = "") -> str:
    """A file's role in its message in words: 'preview photo', 'Instant View video', 'FixupX video'..."""
    return registry.service("file-role")(role, mirror_name)


def links_of(message: dict[str, Any]) -> list[str]:
    """The links in the message: its preview's, then those in its text, in order, once each."""
    return registry.service("links-of-message")(message)


def origin_of(message: dict[str, Any]) -> tuple[int, int] | None:
    """(chat, message) of the original a forwarded message points to, when it names one."""
    return registry.service("origin-of-message")(message)


def person_name(first: str, last: str, username: str) -> str:
    """A person as the source shows them: 'Someone Else (@someone)'."""
    return registry.service("person-name")(first, last, username)


def numbers(state: dict[str, Any] | None) -> dict[str, Any]:
    """A message's numbers from a state its source recorded: views, forwards, replies, reactions [(label, count)],
    pinned (render.stats_parts says them in words)."""
    return registry.service("state-numbers")(state)


def web_link(chat: int, message: int) -> str | None:
    """The message's address on its source's web, when it has one from its ids alone."""
    return registry.service("web-link")(chat, message)


def instant_view_html(found: dict[str, Any], media_url) -> str:
    """An archived Instant View capture's page as HTML."""
    return registry.service("instant-view-html")(found, media_url)


def capture_parts(message: dict[str, Any], caps: list, media_url, score=None, archived=None) -> tuple:
    """What was captured about the message's links, as its card shows it: (its own preview's archived Instant View,
    the tabs of its main link, the notes, the tab open first, each further link with its tabs)."""
    return registry.service("capture-parts")(message, caps, media_url, score, archived)


def picture_preview(message: dict[str, Any]) -> tuple[bytes, float] | None:
    """(a small JPEG of the picture standing for the message, its width/height): its photo's, its video's, or its
    link preview's, as its source keeps it; None when it has none."""
    return registry.service("picture-preview")(message)


def search_text(message: dict[str, Any]) -> tuple[str, str]:
    """(the message's own searchable text, its source's transcript of it) for the word index (D112)."""
    return registry.service("index-text")(message)
