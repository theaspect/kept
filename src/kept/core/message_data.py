"""A message as data (D100): the conventions of the body its card draws in the browser (<kept-message>) and `kept
messages get` prints, one format for the page and the command line. A file is its address in the
viewer (/media/<sha256>), or why it is not there (`where`). The body itself is the source's to read from its own
messages (Telegram's: sources/telegram/card.py, asked through store/items.py): text as {text, entities} (offsets and
lengths in UTF-16 code units, as JavaScript counts), its file, a link preview."""

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

FAILED, GONE = "failed:", "gone:"  # a file's "address" when its download failed, or Telegram no longer has it
AWAY = "away:"  # ... when it is stored on another disk that does not answer now (D256), followed by that folder

MediaUrl = Callable[[str], str | None]  # a file's unique id -> its address, FAILED/GONE + why, AWAY + where, or None


@dataclass(frozen=True)
class CardContext:
    """What a module's card part (D101: its `card-parts` service) is given besides its capture: the message's other
    captures, the address of a file by its unique id, Instant Views archived by address, the files shown already."""

    caps: Sequence[Any]
    media_url: MediaUrl
    iv_by_url: dict[str, str]
    shown: set[str]


def stored_url(sha256: str, place: str) -> str:
    """A stored file's address (/media/<sha256>), or AWAY and its folder while the other disk holding it does not
    answer (D256: the card says so rather than drawing a broken picture, and offers no download)."""
    if place:
        from kept.store import otherdisk

        if not otherdisk.reachable(place):
            return AWAY + place
    return f"/media/{sha256}"


def file_urls(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
    """(message id, file unique id) -> its address when stored, else FAILED or GONE and the error."""
    if not message_ids:
        return {}
    marks = ",".join("?" * len(message_ids))
    found: dict[tuple[int, str], str] = {}
    for message_id, unique_id, sha, status, error, place in db.execute(
        f"SELECT f.message_id, f.unique_id, f.sha256, f.status, f.error, coalesce(m.place, '') FROM message_files f "
        f"LEFT JOIN media m ON m.sha256 = f.sha256 AND f.status = 'stored' WHERE f.chat_id = ? AND "
        f"f.message_id IN ({marks}) AND f.status IN ('stored', 'failed', 'gone')",
        (chat_id, *message_ids),
    ):
        if status == "stored":
            found[(message_id, unique_id)] = stored_url(sha, place)
        else:
            found.setdefault(
                (message_id, unique_id),
                (GONE if status == "gone" else FAILED) + (error or "unknown error").removeprefix("TDLib error "),
            )
    return found


def where(url: str | None) -> dict[str, str]:
    """A file's place: {"url"}, {"failed": why} (retried by the next sync), {"gone": why}, {"away": the other disk's
    folder} (stored there, not reachable now), or {} (not downloaded)."""
    if not url:
        return {}
    if url.startswith(AWAY):
        return {"away": url[len(AWAY) :]}
    if url.startswith(GONE):
        return {"gone": url[len(GONE) :]}
    if url.startswith(FAILED):
        return {"failed": url[len(FAILED) :]}
    return {"url": url}
