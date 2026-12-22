"""What Telegram does for the background run (D106): the chats synced and the links captured, in one session
opened without asking anyone. Published by Telegram's manifest as `sync-and-capture` (runs/mend.py calls it)."""

import sqlite3
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from kept.core import waiting
from kept.core.settings import Settings

if TYPE_CHECKING:
    from kept.core.throttle import Throttle
    from kept.sources.telegram.tdjson import TdClient

PHASES = ("messages", "links", "downloads")
DUE = "due"  # the chats an hour has passed for since their messages were read (D194)
STAGES = {"messages": "reading messages", "links": "checking links", "downloads": "downloading files"}
DUE_LOOK = 60.0  # seconds between two looks of the messages track for chats due, while the others go on
FILES_LATER = "the files pass downloads them"


def sync_and_capture(
    db: sqlite3.Connection,
    settings: Settings,
    chats_for: Callable[[str], list[int]],
    say: Callable[[str], None] = print,
) -> None:
    """The background run's Telegram part (D106), published as `sync-and-capture`: in one session opened without
    asking (the secret store is open already), the chats `chats_for(phase)` gives (it may be asked from any thread):
    - "messages": an incremental sync of each chat without its files and links;
    - "links": the links never asked about, without their files;
    - "downloads": an incremental sync of each chat with its files.
    [background] tracks_together (D195, the user: "let's run together", "messages could also run as a third track",
    "so they won't lock each other"): the three at once, each in its own thread; else one after another (D133: "messages
    > links > downloads"). Either way the chats due meanwhile (`chats_for("due")`) get their messages read again, each
    once a period. One chat failing does not stop the others."""
    from kept.core.throttle import Throttle
    from kept.sources.telegram import session

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    td = session.open_session(interactive=False)
    passes = _Passes(td, settings, Throttle(settings.throttle), titles, chats_for, say)
    try:
        if settings.background.tracks_together:
            passes.together()
        else:
            passes.one_after_another(db)
    finally:
        session.close(td)


class _Passes:
    def __init__(
        self,
        td: "TdClient",
        settings: Settings,
        throttle: "Throttle",
        titles: dict[int, str],
        chats_for: Callable[[str], list[int]],
        say: Callable[[str], None],
    ) -> None:
        self.td, self.settings, self.throttle, self.titles = td, settings, throttle, titles
        self.chats_for, self.say = chats_for, say
        self.period = settings.background.sync_every_hours * 3600.0
        self.again: dict[int, float] = {}  # when each chat was read again: once a period, even if it failed
        self.busy: set[int] = set()  # the chats a track works on now: another track leaves them for later
        self.guard = threading.Lock()

    # ---- one chat

    def one(self, db: sqlite3.Connection, phase: str, chat: int) -> bool:
        """The chat's pass, unless another track works on it now (then False: it comes back to it later)."""
        from kept.core import units
        from kept.sources.telegram import sync
        from kept.sources.telegram.tdjson import TdError

        with self.guard:
            if chat in self.busy:
                return False
            self.busy.add(chat)
        title = self.titles.get(chat) or str(chat)
        try:
            if phase == "links":
                sync.capture_links(
                    self.td, db, chat, title, self.settings, self.throttle, with_media=False, no_files=FILES_LATER
                )
                self.say(f"{title}: links captured")
                return True
            result = sync.sync_chat(
                self.td,
                db,
                chat,
                title,
                None,
                None,
                self.settings,
                self.throttle,
                with_media=phase == "downloads",
                with_links=False,
                with_steps=False,
            )
            self.say(
                f"{title}: {units.count(result.messages, 'message')} read"
                if phase == "messages"
                else f"{title}: {units.count(result.files_stored, 'file')} stored"
            )
        except sync.TimedChat as e:
            self.say(f"{title}: skipped: {e}")
        except TdError as e:  # one chat failing does not stop the others
            self.say(f"{title}: failed: {e}")
        finally:
            with self.guard:
                self.busy.discard(chat)
        return True

    def each(
        self, db: sqlite3.Connection, phase: str, chats: list[int], between: Callable[[], None] = lambda: None
    ) -> None:
        """Every chat of the pass; one another track works on waits at the end of the line, never for that track."""
        line = list(chats)
        while line:
            between()
            chat = line.pop(0)
            if not self.one(db, phase, chat):
                line.append(chat)
                if all(c in self.busy for c in line):  # every one left is another track's now: a moment for them
                    time.sleep(waiting.jittered(1.0))

    def due_again(self, db: sqlite3.Connection) -> None:
        """The chats due for their new messages, each once a period."""
        for chat in self.chats_for(DUE):
            if time.monotonic() - self.again.get(chat, -self.period) < self.period:
                continue
            if self.one(db, "messages", chat):  # another track's now: asked again at the next look
                self.again[chat] = time.monotonic()

    # ---- one after another (D133)

    def one_after_another(self, db: sqlite3.Connection) -> None:
        for phase in PHASES:
            between = (lambda: None) if phase == "messages" else (lambda: self.due_again(db))
            self.each(db, phase, self.chats_for(phase), between)

    # ---- three tracks at once (D195)

    def together(self) -> None:
        from kept.core import progress
        from kept.steps import pipeline

        read_once, later_done, failed = threading.Event(), threading.Event(), []

        def messages(db: sqlite3.Connection) -> None:
            self.each(db, "messages", self.chats_for("messages"))
            read_once.set()
            progress.mark_done(STAGES["messages"], pinned=True)
            while not later_done.wait(DUE_LOOK):  # while links and files go on: the chats due, hour after hour
                self.due_again(db)

        def later(phase: str) -> Callable[[sqlite3.Connection], None]:
            def track(db: sqlite3.Connection) -> None:
                self.each(db, phase, self.chats_for(phase))
                read_once.wait()
                self.each(db, phase, self.chats_for(phase))  # what the messages read meanwhile brought
                progress.mark_done(STAGES[phase], pinned=True)

            return track

        def run(body: Callable[[sqlite3.Connection], None]) -> None:
            from kept.store import archive

            own = archive.connect()  # SQLite connections stay in their thread
            try:
                body(own)
            except BaseException as e:  # noqa: BLE001 (handed to the run's thread, which raises it)
                failed.append(e)
                read_once.set()  # the other tracks do not wait for a track that failed
            finally:
                own.close()

        progress.pin(list(STAGES.values()))  # one strip for the three: each chat's own would redraw it
        try:
            first = threading.Thread(target=run, args=(messages,), name="messages", daemon=True)
            others = [
                threading.Thread(target=run, args=(later(phase),), name=phase, daemon=True)
                for phase in ("links", "downloads")
            ]
            for thread in (first, *others):
                thread.start()
            for thread in others:
                pipeline.join(thread)  # in short waits: Stop reaches the run's thread (D089)
            later_done.set()
            pipeline.join(first)
        finally:
            progress.unpin()
        if failed:
            raise failed[0]
