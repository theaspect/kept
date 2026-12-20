"""The archive read for one request or one command (lean core item 17b, D162): a read-only connection with the
databases beside it, and what every reader asks of it (a chat's container id and title, a person's name). The
viewer's Archive draws on it; `kept status` and `kept errors list` read through it."""

import sqlite3
from pathlib import Path

from kept.store import archive, ids, items, tags


class Reader:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row
        archive._attach(self.db, readonly=True)  # media.sqlite and derived.sqlite beside it (D066)
        tags.install(self.db)
        self._titles: dict[int, str] | None = None
        self._boxes: dict[int, int] | None = None

    def box(self, chat_id: int | None) -> int | None:
        """The chat's container id (D111)."""
        if self._boxes is None:
            self._boxes = ids.containers(self.db)
        return self._boxes.get(chat_id) if chat_id is not None else None

    def item_id(self, chat_id: int, message_id: int) -> int | None:
        """The message's item id (D111): its page is /message/<it>."""
        box = self.box(chat_id)
        return ids.known(self.db, box, [message_id]).get(message_id) if box is not None else None

    def close(self) -> None:
        self.db.close()

    def chat_title(self, chat_id: int | None) -> str | None:
        if self._titles is None:
            self._titles = {r["chat_id"]: r["title"] for r in self.db.execute("SELECT chat_id, title FROM chats")}
        return self._titles.get(chat_id) if chat_id is not None else None

    def user_name(self, user_id: int | None) -> str | None:
        row = self.db.execute("SELECT first_name, last_name, username FROM users WHERE user_id = ?",
                              (user_id,)).fetchone()
        return items.person_name(row["first_name"], row["last_name"], row["username"]) if row else None
