"""What Telegram does for the background run (D106): the chats synced and the links captured, in one session
opened without asking anyone. Published by Telegram's manifest as `sync-and-capture` (runs/mend.py calls it)."""

import sqlite3
from typing import Callable


def sync_and_capture(db: sqlite3.Connection, settings, chats: list[int], link_chats: list[int],
                     say: Callable[[str], None] = print) -> None:
    """The background run's Telegram part (D106), published as `sync-and-capture`: in one session opened without
    asking (the secret store is open already), an incremental sync of each of `chats` (its files download while it
    reads), then the links of `link_chats` captured. One chat failing does not stop the others."""
    from kept.core import units
    from kept.core.throttle import Throttle
    from kept.sources.telegram import session, sync
    from kept.sources.telegram.tdjson import TdError
    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    td = session.open_session(interactive=False)
    try:
        throttle = Throttle(settings.throttle)
        for chat in chats:
            title = titles.get(chat) or str(chat)
            try:
                result = sync.sync_chat(td, db, chat, title, None, None, settings, throttle)
            except sync.TimedChat as e:
                say(f"{title}: skipped: {e}")
                continue
            except TdError as e:  # one chat failing does not stop the others
                say(f"{title}: failed: {e}")
                continue
            say(f"{title}: {units.count(result.messages, 'message')} read, "
                f"{units.count(result.files_stored, 'file')} stored")
        for chat in link_chats:
            title = titles.get(chat) or str(chat)
            result = sync.capture_links(td, db, chat, title, settings, throttle)
            say(f"{title}: links captured, {units.count(result.files_stored, 'file')} stored")
    finally:
        session.close(td)
