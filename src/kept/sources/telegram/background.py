"""What Telegram does for the background run (D106): the chats synced and the links captured, in one session
opened without asking anyone. Published by Telegram's manifest as `sync-and-capture` (runs/mend.py calls it)."""

import sqlite3
from collections.abc import Callable

from kept.core.settings import Settings


def sync_and_capture(
    db: sqlite3.Connection,
    settings: Settings,
    chats_for: Callable[[str], list[int]],
    say: Callable[[str], None] = print,
) -> None:
    """The background run's Telegram part (D106), published as `sync-and-capture`: in one session opened without
    asking (the secret store is open already), three passes over the chats `chats_for(phase)` gives, asked just before
    each (the user: messages, then links, then downloads, every chat in each before the next):
    - "messages": an incremental sync of each chat without its files and links;
    - "links": the links never asked about, without their files;
    - "downloads": an incremental sync of each chat with its files (nothing new to read by then).
    One chat failing does not stop the others."""
    from kept.core import units
    from kept.core.throttle import Throttle
    from kept.sources.telegram import session, sync
    from kept.sources.telegram.tdjson import TdError

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    td = session.open_session(interactive=False)
    try:
        throttle = Throttle(settings.throttle)
        for phase in ("messages", "links", "downloads"):
            for chat in chats_for(phase):
                title = titles.get(chat) or str(chat)
                try:
                    if phase == "links":
                        result = sync.capture_links(td, db, chat, title, settings, throttle, with_media=False)
                        say(f"{title}: links captured")
                        continue
                    result = sync.sync_chat(
                        td,
                        db,
                        chat,
                        title,
                        None,
                        None,
                        settings,
                        throttle,
                        with_media=phase == "downloads",
                        with_links=False,
                        with_steps=False,
                    )
                except sync.TimedChat as e:
                    say(f"{title}: skipped: {e}")
                    continue
                except TdError as e:  # one chat failing does not stop the others
                    say(f"{title}: failed: {e}")
                    continue
                say(
                    f"{title}: {units.count(result.messages, 'message')} read"
                    if phase == "messages"
                    else f"{title}: {units.count(result.files_stored, 'file')} stored"
                )
    finally:
        session.close(td)
