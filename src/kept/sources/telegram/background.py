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
    from kept.sources.telegram import links
    from kept.sources.telegram.tdjson import TdClient

PHASES = ("messages", "links", "downloads")
DUE = "due"  # the chats an hour has passed for since their messages were read (D194)
STAGES = {"messages": "reading messages", "links": "checking links", "downloads": "downloading files"}
DUE_LOOK = 60.0  # seconds between two looks of the messages track for chats due, while the others go on
FILES_LATER = "the files pass downloads them"
FIGURES_EVERY = 30.0  # seconds between two counts of the files left, for the strip (D197)


class _Pace:
    """A track's pace since it began, for its time left (D197: "how much time left estimated")."""

    def __init__(self, done: float = 0.0) -> None:
        self.started, self.first = time.monotonic(), done

    def left(self, done: float, total: float) -> float | None:
        gained, elapsed = done - self.first, time.monotonic() - self.started
        if gained <= 0 or elapsed <= 0:
            return None
        return max(0.0, (total - done) * elapsed / gained)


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
    counting = threading.Event()
    files = threading.Thread(target=passes.files_figures, args=(counting,), name="files-figures", daemon=True)
    files.start()
    try:
        if settings.background.tracks_together:
            passes.together()
        else:
            passes.one_after_another(db)
    finally:
        counting.set()
        files.join(30)  # it closes its connection as it ends (a count takes a moment at most)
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
        self.asked: links.Asked | None = None  # the links pass's snapshot of what was asked (weights reads it)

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
                    self.td,
                    db,
                    chat,
                    title,
                    self.settings,
                    self.throttle,
                    with_media=False,
                    no_files=FILES_LATER,
                    asked=self.asked,  # what the pass's shares were counted by: each chat's figure is its share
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
        """Every chat of the pass; one another track works on waits at the end of the line, never for that track.
        Its stage's figures said as it goes (D197)."""
        line = list(chats)
        weights = self.weights(db, phase, line)
        total, done, pace = sum(weights.values()), 0, _Pace()
        self.figure(phase, "running", done, total, pace)
        while line:
            between()
            chat = line.pop(0)
            self.in_line(phase, line, weights)  # the one it takes now shows its own sync's figures
            if not self.one(db, phase, chat):
                line.append(chat)
                if all(c in self.busy for c in line):  # every one left is another track's now: a moment for them
                    self.figure(phase, "blocked", done, total, pace, "its chats are with another track now")
                    time.sleep(waiting.jittered(1.0))
                continue
            done += weights.get(chat, 0)
            self.figure(phase, "running", done, total, pace)
        self.in_line(phase, [], weights)

    @staticmethod
    def in_line(phase: str, line: list[int], weights: dict[int, int]) -> None:
        """The chats the pass still has to do, each with its share (its messages to check, for the links), for each
        chat's card (D201: the run's strip said "2.7k left" under every chat). The files' come from the archive's
        counts."""
        from kept.core import progress

        if phase != "downloads":
            progress.track(STAGES[phase], chats={str(chat): weights[chat] for chat in line if weights.get(chat)})

    def chats(self, phase: str) -> list[int]:
        """The pass's chats; its circle says it counts meanwhile (a minute for the links: Links was blank, D197)."""
        from kept.core import progress

        progress.track(STAGES[phase], mode="running", left="counting", why="counting what is left")
        return self.chats_for(phase)

    def weights(self, db: sqlite3.Connection, phase: str, chats: list[int]) -> dict[int, int]:
        """Each chat's share of the pass: a chat for the messages, its messages to check for the links."""
        if phase != "links" or not chats:
            return dict.fromkeys(chats, 1)
        from kept.sources.telegram import links

        self.asked = links.Asked(db, self.settings)  # read once for the pass: its chats' captures count by it too
        counted = links.never_asked(db, self.settings, set(), self.asked)
        return {chat: counted.get(chat, 0) for chat in chats}

    def figure(self, phase: str, mode: str, done: int, total: int, pace: _Pace, detail: str = "") -> None:
        """The stage's own figures (D197): the messages in chats, the links in messages; the files count their own."""
        from kept.core import progress, units

        if phase == "downloads":  # files_figures counts them
            progress.track(STAGES[phase], mode=mode, why=detail)
            return
        left = total - done
        progress.track(
            STAGES[phase],
            mode=mode,
            done=done,
            total=total,
            unit="chats" if phase == "messages" else "messages",
            left=f"{units.short(left)} left" if left > 0 else "done",
            seconds_left=pace.left(done, total),
            why=detail,
        )

    def files_figures(self, stop: threading.Event) -> None:
        """The files of the whole archive, counted every FIGURES_EVERY seconds while the passes go on: stored of all,
        failed, and the size left with its time at this run's pace (D197)."""
        from kept.core import progress, units
        from kept.store import archive

        own = archive.connect()  # a connection stays in its thread
        pace = None
        try:
            while True:
                stored, total, failed, pending, left, got = own.execute(
                    "SELECT coalesce(sum(status = 'stored'), 0), count(*), coalesce(sum(status = 'failed'), 0), "
                    "coalesce(sum(status = 'pending'), 0), "
                    "coalesce(sum(CASE WHEN status = 'pending' THEN size END), 0), "
                    "coalesce(sum(CASE WHEN status = 'stored' THEN size END), 0) FROM message_files"
                ).fetchone()
                pace = pace or _Pace(got)
                progress.track(
                    STAGES["downloads"],
                    done=stored,
                    total=total,
                    failed=failed,
                    unit="files",
                    left=f"{units.size(left)} left" if left else "done",
                    seconds_left=pace.left(got, got + left),
                    detail=f"{units.count(pending, 'file')} ({units.size(left)}) to download",
                )
                if stop.wait(FIGURES_EVERY):
                    return
        except sqlite3.Error as e:  # the figures are a nicety: the passes go on
            self.say(f"the files' figures stopped: {e}")
        finally:
            own.close()

    def due_again(self, db: sqlite3.Connection) -> None:
        """The chats due for their new messages, each once a period."""
        due = [c for c in self.chats_for(DUE) if time.monotonic() - self.again.get(c, -self.period) >= self.period]
        if due:
            self.figure("messages", "running", 0, len(due), _Pace())
        for chat in due:
            if self.one(db, "messages", chat):  # another track's now: asked again at the next look
                self.again[chat] = time.monotonic()
        if due:
            self.sleeps()

    def sleeps(self) -> None:
        """The messages track between two hourly looks (D197): done for now, as any stage with nothing left (it showed
        grey as sleeping beside a done one with its tick: "why done are different?"); it wakes for the chats due."""
        from kept.core import progress

        progress.track(
            STAGES["messages"], mode="done", left="done", seconds_left=None, why="reads the chats due every hour"
        )

    # ---- one after another (D133)

    def one_after_another(self, db: sqlite3.Connection) -> None:
        from kept.core import progress

        for phase in PHASES:
            between = (lambda: None) if phase == "messages" else (lambda: self.due_again(db))
            self.each(db, phase, self.chats(phase), between)
            progress.track(STAGES[phase], mode="done", why="")
            progress.mark_done(STAGES[phase], pinned=True)

    # ---- three tracks at once (D195)

    def together(self) -> None:
        from kept.core import progress
        from kept.steps import pipeline

        read_once, later_done, failed = threading.Event(), threading.Event(), []

        def messages(db: sqlite3.Connection) -> None:
            self.each(db, "messages", self.chats("messages"))
            read_once.set()
            self.sleeps()
            while not later_done.wait(DUE_LOOK):  # while links and files go on: the chats due, hour after hour
                self.due_again(db)

        def later(phase: str) -> Callable[[sqlite3.Connection], None]:
            def track(db: sqlite3.Connection) -> None:
                self.each(db, phase, self.chats(phase))
                read_once.wait()
                self.each(db, phase, self.chats(phase))  # what the messages read meanwhile brought
                progress.track(STAGES[phase], mode="done", why="")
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

        own_strip = not progress.pinned()  # the background run pins its whole strip itself (D197)
        if own_strip:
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
            if own_strip:
                progress.unpin()
        if failed:
            raise failed[0]
