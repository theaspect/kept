"""The archive mends itself (D106): what kept does by itself while `serve` runs and nothing else does.

One run of the `mend` job, at low priority (the process's own, and the GPU's last place): the Doctor's findings,
then, as the [background] settings allow:

1. the quick things, made here (the word index, facts, fingerprints, file headers);
2. Telegram, only while the secret store is open in serve's key agent (never a prompt): an incremental sync of each
   chat with files to download or history to read (its files download while it reads, D103; its offline steps run
   beside), the links never asked about, then an incremental sync of each chat not checked for `sync_every_hours`;
3. the offline steps left (text in pictures, transcripts, the search index), in rounds (D194): each step works its
   turn at most ([background] card_turn_minutes), then the chats due for their new messages are read, then the
   next round, while there is work. The user: "mend reads messages every hour, then ocr works for 1 hour, then
   indexing, also 1 hour".

The scheduler starts it once no job has run for `after_idle_minutes`, or beside another job when chats are due for
their new messages and Telegram's session is free (D193); a job the user starts that needs Telegram's session asks it
to stop (it gives way: jobs.Job.yields), and it comes back later. What it did stays; the next run goes on from there.
"""

import ctypes
import logging
import os
import sqlite3
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from kept.core import dataflow, progress, units

if TYPE_CHECKING:  # loaded where used, as before
    from kept.core.settings import Settings

log = logging.getLogger("kept.mend")


def lower_priority() -> None:
    """This process below the user's own work: Windows' BELOW_NORMAL priority class, or nice 10 elsewhere."""
    try:
        if sys.platform == "win32":
            kernel = ctypes.windll.kernel32
            kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except (OSError, AttributeError) as e:
        log.debug("mend: priority unchanged: %s", e)


def due_chats(db: sqlite3.Connection, hours: int, chats: list[int], now: datetime | None = None) -> list[int]:
    """The chats (of `chats`, in their order) no sync has checked for `hours`: their newest sync began before."""
    if hours <= 0:
        return []
    before = ((now or datetime.now(UTC)) - timedelta(hours=hours)).isoformat(timespec="seconds")
    last = dict(db.execute("SELECT chat_id, max(started_at) FROM sync_coverage GROUP BY chat_id").fetchall())
    return [chat for chat in chats if (last.get(chat) or "") < before]


def telegram_open() -> bool:
    """Telegram's keys are at hand without asking anyone: serve's agent holds the secret store open."""
    from kept.keys import agent

    found = agent.client("background")
    try:
        return found is not None and found.is_open()
    except Exception:  # noqa: BLE001 (the agent went away: as closed)
        return False


TELEGRAM_STAGES = ("reading messages", "checking links", "downloading files")  # progress.STAGES of PHASES
PHASES = ("messages", "links", "downloads")  # the user: "messages > links > downloads", each over every chat
DUE = "due"  # asked between two chats of the later passes: the chats whose new messages are due meanwhile


def plan(db: sqlite3.Connection, settings: "Settings", found: list, say: Callable[[str], None]) -> dict[str, list[int]]:
    """What this run does with Telegram, in three passes over every chat (the user: "all chats download messages,
    then check links from all chats and only then downloads"): {"messages": chats with history to read or not checked
    for a while, "links": chats with links never asked about, "downloads": chats with files to fetch}. Each in the
    main page's order (D130: the ★ chats from the top, then the hidden ones: "order inside each subgroup should be the
    same as on the main screen"), then the chats with the most to do."""
    from kept.store.chat_settings import home_rank, loaded_chats

    rank = home_rank(db)
    last = len(rank)
    by_key = {f.key: f for f in found}
    b = settings.background

    from kept.store.items import synced

    def ordered(counts: dict[int, int]) -> list[int]:  # the synced chats only: an export's files come otherwise
        return sorted(
            (c for c in counts if synced(c)),
            key=lambda chat: (rank.get(chat, last), -counts[chat]),
        )

    due = due_chats(db, b.sync_every_hours, loaded_chats(db))
    messages = {**{c: 0 for c in due}, **(dict(by_key["history"].chats) if b.downloads else {})}
    downloads: dict[int, int] = {}
    if b.downloads:
        for key in ("files_wrong", "downloads"):
            for chat, n in by_key[key].chats.items():
                downloads[chat] = downloads.get(chat, 0) + n
    work = {
        "messages": ordered(messages),
        "links": ordered(dict(by_key["links"].chats)) if b.links else [],
        "downloads": ordered(downloads),
    }
    for name, words in (
        ("messages", "to read (new history, or not checked for a while)"),
        ("links", "with links to capture"),
        ("downloads", "with files to download"),
    ):
        if work[name]:
            say(f"{units.count(len(work[name]), 'chat')} {words}")
    return work


def run(settings: "Settings", say: Callable[[str], None] = print) -> int:
    """One background run; 0 when it did all it could (or there was nothing to do)."""
    from kept.runs import doctor
    from kept.store import archive

    b = settings.background
    lower_priority()
    started = time.monotonic()
    db = archive.connect()
    note = None
    strip = False
    try:
        found = doctor.check(db, settings, say=lambda line: log.debug("mend: %s", line))
        made = doctor.make_quick(db, found, say)
        work = plan(db, settings, found, say)
        telegram = any(work.values())
        offline = b.offline and any(f.fix == doctor.WORK and f.total for f in found)
        strip = _strip(settings, telegram, offline)
        beside = _Beside(settings, say) if offline else None  # the graphics card's work, beside Telegram's (D135)
        if telegram and not telegram_open():
            for stage in TELEGRAM_STAGES:
                # `why`, which every later state of the stage replaces: as `detail` it stayed beside "counting" once
                # the store was open (the user: "don't lie to user about what is going on", 2026-12-22)
                progress.track(stage, mode="held", why="the secret store is locked: unlock it once")
            say("Telegram's part waits: the secret store is locked (unlock it once; nothing here asks for it)")
            note = _waiting_note(
                "the secret store is locked: unlock it once in kept, and the files and history waiting here are fetched"
            )
            telegram = beside is not None and _unlocked_meanwhile(beside)  # D180: not only at the run's start
            if telegram:
                note()
                note = None
                say("the secret store was unlocked: Telegram's part starts")
                for stage in TELEGRAM_STAGES:  # at once, not when each track begins
                    progress.track(stage, mode="running", why="starting", left="")
        if telegram:  # Stop ends the run here: the steps' thread ends with the process, no last round
            _telegram(db, settings, work, say, lambda own: doctor.check(own, settings, say=lambda _: None))
        if beside is not None:
            beside.finish()
            _rounds(db, settings, say)
        if not (made or telegram or offline):
            say("nothing to mend")
        log.info("mend: done in %.0f s", time.monotonic() - started)
        return 0
    finally:
        if strip:
            progress.unpin()
        if note is not None:
            note()
        try:  # SQLite's statistics after what this run wrote, where stale (D167); never a reason to fail the run
            archive.optimize(db)
        except sqlite3.Error as e:
            log.info("mend: the statistics were not gathered: %s", e)
        db.close()


UNLOCK_LOOK_SECONDS = 15.0  # while Telegram's part waits for the lock: how often the run looks again


def _unlocked_meanwhile(beside: "_Beside", look: float = UNLOCK_LOOK_SECONDS) -> bool:
    """Whether the secret store is unlocked while the offline steps still have work (D180: the run checked once, at
    its start, and showed "Telegram waits" for its whole length, 28 minutes after the user had unlocked it)."""
    while not beside.idle:
        if telegram_open():
            return True
        beside.done.wait(look)
    return telegram_open()


def _waiting_note(why: str) -> Callable[[], None]:
    """Why Telegram's part of this run waits, as a live state the page shows beside the steps that work ("also
    Telegram waits: the secret store is locked"); kept fresh while the run lasts. Returns what takes it down. The
    reason was only in the run's log, and the page showed thousands of files pending with nothing at work on them
    (2026-12-17)."""
    import threading

    from kept.core.progress import Progress

    note = Progress("background", unit="", phase="Telegram waits")
    note.activity = why
    note.publish()  # at once: doing() writes at most every few seconds, and the note never changes
    over = threading.Event()

    def keep_fresh() -> None:  # an unchanged live state counts for 6 hours at most; this run may last longer
        while not over.wait(600):
            note.publish()

    threading.Thread(target=keep_fresh, name="mend-note", daemon=True).start()

    def done() -> None:
        over.set()
        note.unpublish()

    return done


def _telegram(
    db: sqlite3.Connection,
    settings: "Settings",
    first: dict[str, list[int]],
    say: Callable[[str], None],
    check: Callable[[sqlite3.Connection], list],
) -> None:
    """The source's part, over every chat (PHASES): the messages, the links, the files, at once or one after another
    (D195). The messages' chats are the plan's; the links' and the files' are asked again when their pass starts (new
    messages bring new links and files)."""
    from kept.core import limits, registry
    from kept.store import archive

    def chats_for(phase: str) -> list[int]:
        if phase == PHASES[0]:
            return first[phase]
        own = archive.connect()  # asked from the tracks' threads too (D195): a connection stays in its thread
        try:
            if phase == DUE:  # the chats an hour has passed for since their messages were read (D194)
                return _due(own, settings)
            return plan(own, settings, check(own), lambda _: None)[phase]
        finally:
            own.close()

    try:
        registry.service("sync-and-capture")(db, settings, chats_for, say)
    except limits.Busy as e:  # Telegram's session stayed taken (D118): the offline part still runs
        say(f"Telegram's part skipped: {e}")


def _strip(settings: "Settings", telegram: bool, offline: bool) -> bool:
    """The page's strip for the whole run (D197, the user: 'why no circle for search index?'): Telegram's three
    stages and the offline steps that can run here, each with how much is left. True when this run pinned it."""

    if progress.pinned():
        return False
    stages = list(TELEGRAM_STAGES) if telegram else []
    off: dict[str, str] = {}
    held: dict[str, str] = {}
    if offline:
        phases = [getattr(step, "phase", "") for step in dataflow.steps(settings)]
        stages += [s for s in progress.stages() if s not in TELEGRAM_STAGES and any(p.startswith(s) for p in phases)]
    for stage in progress.every_stage():
        if stage.held is not None and (why := stage.held(settings, None)):  # held, not by the user: drawn apart
            held[stage.name] = why
            log.warning("%s waits: %s", stage.short, why)  # once a run (each chat's sync says it quietly)
        elif offline and stage.off is not None and stage.name not in stages and (why := stage.off(settings, None)):
            off[stage.name] = why  # a module's stage that cannot run: crossed out, with why (D212)
    if not stages and not held:
        return False
    progress.pin(stages, off, held)
    return True


def _due(db: sqlite3.Connection, settings: "Settings") -> list[int]:
    from kept.store.chat_settings import loaded_chats

    return due_chats(db, settings.background.sync_every_hours, loaded_chats(db))


def _rounds(db: sqlite3.Connection, settings: "Settings", say: Callable[[str], None]) -> None:
    """After Telegram's passes, while the offline steps keep finding work (D194): the chats due for their new
    messages, then one round of the steps, each its turn at most. A run of hours read no chat again: the user's
    "mend reads messages every hour". Ends when a round keeps nothing and no chat was read."""
    from kept.core import registry
    from kept.steps import gpu

    turn = gpu.turn_seconds()
    while True:
        due = _due(db, settings) if telegram_open() else []
        if due:
            say(f"{units.count(len(due), 'chat')} due for new messages")
            registry.service("sync-and-capture")(
                db, settings, lambda phase, due=due: due if phase == PHASES[0] else [], say
            )
        kept = _offline(settings, say, limit=turn)
        if not kept and not due:
            return


OFFLINE_LOOK_SECONDS = 60.0  # beside Telegram's passes: how often the offline steps look again (new files, the level)


class _Beside:
    """The offline steps (text in pictures, transcripts, the search index) beside Telegram's passes (D135): they share
    nothing with Telegram, so the graphics card works while the files download. A round runs every step on what is
    there (a high step only while the power level allows it, D132); then, while Telegram's part goes on, it looks
    again every OFFLINE_LOOK_SECONDS: new files, or Full power chosen meanwhile. `finish` waits for a last round."""

    def __init__(self, settings: "Settings", say: Callable[[str], None]) -> None:
        import threading

        from kept.steps import gpu

        self.settings, self.say = settings, say
        self.turn = gpu.turn_seconds()
        self.done = threading.Event()
        self.idle = False  # a round found nothing to do: a run waiting for the lock need not wait longer (D180)
        self.thread = threading.Thread(target=self._run, name="offline-beside", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while True:
            last = self.done.is_set()  # Telegram's part had ended before this round: nothing new comes after it
            self.idle = not _offline(self.settings, self.say, sources_done=last, limit=self.turn)
            if last:
                return
            self.done.wait(OFFLINE_LOOK_SECONDS)

    def finish(self) -> None:
        """Telegram's part is over: one more round on what it brought, then the run may end."""
        from kept.steps import pipeline

        self.done.set()
        pipeline.join(self.thread)  # in short waits: Stop reaches this thread (D089)


def _offline(
    settings: "Settings", say: Callable[[str], None], sources_done: bool = True, limit: float | None = None
) -> int:
    """One round of the offline steps, each working `limit` seconds at most (D194); returns the items kept. While
    Telegram's passes still go on (`sources_done` False), the steps that yield to the messages and files waiting
    there (`after_sources`: X's translations, D176) wait for a later round."""
    from kept.steps import pipeline
    from kept.store import archive

    steps = dataflow.steps(settings)  # every module's that can run here (D101)
    for step in steps:
        if getattr(step, "after_sources", False):  # its circle says why it has not started (it said only that)
            why = "" if sources_done else "waits for Telegram's part (messages, links, files), which goes first"
            progress.track(step.phase, mode="waiting" if why else None, why=why)
    if not sources_done:
        steps = [s for s in steps if not getattr(s, "after_sources", False)]
    if not steps:
        return 0
    report = pipeline.Runner(archive.connect, label="background", step_limit=limit).run(steps)
    for name, why in report.errors.items():
        say(f"the {name} step stopped: {why}")
    return sum(report.kept.values())  # a picture failing again each round is no reason for another


def switch(db: sqlite3.Connection, level: str, how: str = "tray") -> None:
    """The background work's level (D132): "off", "low" or "full", kept as the settings page keeps a change
    (background.enabled, background.power); off also asks a background run going now to stop (what it did stays).
    The scheduler pauses what the level holds within seconds."""
    from kept.core import catalog, power
    from kept.runs import jobs

    if level not in power.LEVELS:
        raise ValueError(f"no level {level!r}: off, low or full")
    catalog.change(db, "background.enabled", level != "off", how=how)
    if level != "off":
        catalog.change(db, "background.power", level, how=how)
    db.commit()
    log.info("mend: the background work set to %s (%s)", power.LEVELS[level], how)
    if level != "off":
        return
    for row in jobs.running(db):
        if row["job"] == "mend" and not row["stop_requested"]:
            jobs.stop(db, row["id"])


def cli() -> int:
    """`kept doctor mend`: one background run now (the scheduler starts it by itself while serve runs)."""
    from kept.core import settings

    return run(settings.load())
