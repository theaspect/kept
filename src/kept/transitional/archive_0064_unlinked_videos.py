"""Archive schema 63 -> 64: the YouTube videos fetched for a message that did not link them are removed (D255, Q305:
"a"). Tube found YouTube's video ids anywhere in a message's stored JSON, so the links in Telegram's preview of a
video (its description, listing other channels' full videos) were fetched as the message's: 181 videos, 64.5 GB, on
64 messages of the user's archive, none linked by any message. For each such message its captures of the video (the
failed tries too) and its file of it go; then the video itself (its media row, its file on disk, what was made of it:
a transcript, text read in it) once no message has it any more, and the video's page answer once nothing links that
page. A message's own videos stay. The files are removed as the step ends: a failure after that leaves rows whose
file is gone, which the Doctor finds and downloads again.

- From: schema 63. To: schema 64 (no table changes: rows of `message_files`, `link_captures`, `media`,
  `projections` removed; files under media/files removed).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import re
import sqlite3

from kept.transitional import ARCHIVE

ID = re.compile(  # as Tube reads a YouTube link (extensions/tube/tube.py ID, 1.3.0)
    r"(?:youtube\.com/(?:watch\?(?:[^\s\"'<>]*?&)?v=|shorts/|live/|embed/|v/)|youtu\.be/|youtube-nocookie\.com/embed/)"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)


def _own_videos(db: sqlite3.Connection, chat: int, message: int, seen: dict) -> set[str]:
    """The YouTube videos a message's own links name (items.links_of: never its preview's description)."""
    from kept.store import items

    if (chat, message) not in seen:
        found = db.execute(
            "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
        ).fetchone()
        links = items.links_of(json.loads(found[0])) if found else []
        seen[(chat, message)] = {m.group(1) for link in links for m in ID.finditer(link)}
    return seen[(chat, message)]


def _video(text: str) -> str:
    found = ID.search(text)
    return found.group(1) if found else ""


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.store import captures, media

    seen: dict = {}
    pages: set[str] = set()
    for row_id, chat, message, url in db.execute(
        "SELECT id, chat_id, message_id, url FROM link_captures WHERE kind = 'youtube'"
    ).fetchall():
        video = _video(url)
        if video and video not in _own_videos(db, chat, message, seen):
            db.execute("DELETE FROM link_captures WHERE id = ?", (row_id,))
            pages.add(url)
    shas: set[str] = set()
    for chat, message, unique_id, sha256 in db.execute(
        "SELECT chat_id, message_id, unique_id, sha256 FROM message_files WHERE role = 'youtube.video'"
    ).fetchall():
        if unique_id.removeprefix("youtube:") not in _own_videos(db, chat, message, seen):
            db.execute(
                "DELETE FROM message_files WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (chat, message, unique_id),
            )
            if sha256:
                shas.add(sha256)
    for url in pages:  # its answer, once nothing links the page
        if not db.execute("SELECT 1 FROM link_captures WHERE kind = 'youtube' AND url = ?", (url,)).fetchone():
            db.execute(
                "DELETE FROM projections WHERE resource_kind = 'page' AND resource_key = ? AND kind = 'video'",
                (captures.page_of(url),),
            )
    gone: list[tuple[str, str]] = []
    for sha256 in shas:  # the video itself, once no message has it
        if db.execute("SELECT 1 FROM message_files WHERE sha256 = ?", (sha256,)).fetchone():
            continue
        stored = db.execute("SELECT extension, storage FROM media WHERE sha256 = ?", (sha256,)).fetchone()
        db.execute("DELETE FROM media WHERE sha256 = ?", (sha256,))
        db.execute("DELETE FROM projections WHERE resource_kind = 'file' AND resource_key = ?", (sha256,))
        if stored and stored[1] == "file":
            gone.append((sha256, stored[0]))
    for sha256, extension in gone:
        media.external_path(sha256, extension).unlink(missing_ok=True)


ARCHIVE[64] = _upgrade
