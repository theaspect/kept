"""What Telegram does for the background run (D106): the chats synced and the links captured, in one session
opened without asking anyone. Published by Telegram's manifest as `sync-and-capture` (runs/mend.py calls it)."""

import sqlite3
import time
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
    Between two chats of the later passes, the chats `chats_for("due")` gives (an hour passed since their messages were
    read, D194) get their messages read first: a downloads pass lasts hours. One chat failing does not stop the
    others."""
    from kept.core import units
    from kept.core.throttle import Throttle
    from kept.sources.telegram import session, sync
    from kept.sources.telegram.tdjson import TdError

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    td = session.open_session(interactive=False)
    throttle = Throttle(settings.throttle)

    def one(phase: str, chat: int) -> None:
        title = titles.get(chat) or str(chat)
        try:
            if phase == "links":
                sync.capture_links(td, db, chat, title, settings, throttle, with_media=False)
                say(f"{title}: links captured")
                return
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
            return
        except TdError as e:  # one chat failing does not stop the others
            say(f"{title}: failed: {e}")
            return
        say(
            f"{title}: {units.count(result.messages, 'message')} read"
            if phase == "messages"
            else f"{title}: {units.count(result.files_stored, 'file')} stored"
        )

    again: dict[int, float] = {}  # when each chat was read again in this session: once a period, even if it failed
    period = settings.background.sync_every_hours * 3600.0
    try:
        for phase in ("messages", "links", "downloads"):
            for chat in chats_for(phase):
                if phase != "messages":
                    for due in chats_for("due"):
                        if time.monotonic() - again.get(due, -period) >= period:
                            again[due] = time.monotonic()
                            one("messages", due)
                one(phase, chat)
    finally:
        session.close(td)
