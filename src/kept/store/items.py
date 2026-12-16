"""A message as the core reads it (D101 step 4): what only its source knows how to find in it, asked of the source
module's services. The core (the viewer, duplicates, the assistants) calls these, never the source's code: Telegram
publishes them today (sources/telegram/module.py); a second source (D060) publishes its own."""

from typing import Any

from kept.core import registry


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
