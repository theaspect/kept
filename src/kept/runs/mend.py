"""The archive mends itself (D106): what kept does by itself while `serve` runs and nothing else does.

One run of the `mend` job, at low priority (the process's own, and the GPU's last place): the Doctor's findings,
then, as the [background] settings allow:

1. the quick things, made here (the word index, facts, fingerprints, file headers);
2. Telegram, only while the secret store is open in serve's key agent (never a prompt): an incremental sync of each
   chat with files to download or history to read (its files download while it reads, D103; its offline steps run
   beside), the links never asked about, then an incremental sync of each chat not checked for `sync_every_hours`;
3. the offline steps left (text in pictures, transcripts, the search index).

The scheduler starts it once no job has run for `after_idle_minutes`; a job the user starts that needs Telegram's
session asks it to stop (it gives way: jobs.Job.yields), and it comes back later. What it did stays; the next run
goes on from there.
"""

import ctypes
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Callable

from kept.core import units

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
    before = ((now or datetime.now(timezone.utc)) - timedelta(hours=hours)).isoformat(timespec="seconds")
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


def plan(db: sqlite3.Connection, settings, found: list, say: Callable[[str], None]) -> dict[str, list[int]]:
    """What this run does with Telegram, by chat: {"sync": [...], "links": [...], "check": [...]}, each in the main
    page's order (D130: the ★ chats from the top, then the hidden ones; the user: "higher priority chats will receive
    updates first"), then the chats with the most to do."""
    from kept.store.chat_settings import home_rank, loaded_chats
    rank = home_rank(db)
    last = len(rank)
    by_key = {f.key: f for f in found}
    b = settings.background
    work: dict[str, list[int]] = {"sync": [], "links": [], "check": []}
    if b.downloads:  # the chats with the most to do first
        wanted: dict[int, int] = {}
        for key in ("files_wrong", "downloads", "history"):
            for chat, n in by_key[key].chats.items():
                wanted[chat] = wanted.get(chat, 0) + n
        work["sync"] = sorted(wanted, key=lambda chat: (rank.get(chat, last), -wanted[chat]))
    if b.links:
        work["links"] = [c for c in sorted(by_key["links"].chats,
                                           key=lambda c: (rank.get(c, last), -by_key["links"].chats[c]))
                         if c not in work["sync"]]  # a sync captures its links too
    due = due_chats(db, b.sync_every_hours, loaded_chats(db))
    work["check"] = [c for c in sorted(due, key=lambda c: rank.get(c, last)) if c not in work["sync"]]
    for name, words in (("sync", "to sync (files, history)"), ("links", "with links to capture"),
                        ("check", f"not checked for {units.count(b.sync_every_hours, 'hour')}")):
        if work[name]:
            say(f"{units.count(len(work[name]), 'chat')} {words}")
    return work


def run(settings, say: Callable[[str], None] = print) -> int:
    """One background run; 0 when it did all it could (or there was nothing to do)."""
    from kept.runs import doctor
    from kept.store import archive
    b = settings.background
    lower_priority()
    started = time.monotonic()
    db = archive.connect()
    note = None
    try:
        found = doctor.check(db, settings, say=lambda line: log.debug("mend: %s", line))
        made = doctor.make_quick(db, found, say)
        work = plan(db, settings, found, say)
        telegram = any(work.values())
        if telegram and not telegram_open():
            say("Telegram's part waits: the secret store is locked (unlock it once; nothing here asks for it)")
            telegram = False
            note = _waiting_note("the secret store is locked: unlock it once in kept, and the files and history "
                                 "waiting here are fetched")
        if telegram:
            _telegram(db, settings, work, say)
        offline = b.offline and any(f.fix == doctor.WORK and f.total for f in doctor.check(db, settings, say=lambda _: None))
        if offline:
            _offline(settings, say)
        if not (made or telegram or offline):
            say("nothing to mend")
        log.info("mend: done in %.0f s", time.monotonic() - started)
        return 0
    finally:
        if note is not None:
            note()
        db.close()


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


def _telegram(db: sqlite3.Connection, settings, work: dict[str, list[int]], say: Callable[[str], None]) -> None:
    """The source's part: an incremental sync of each chat to sync or to check, then the links of the others."""
    from kept.core import limits, registry
    try:
        registry.service("sync-and-capture")(db, settings, [*work["sync"], *work["check"]], work["links"], say)
    except limits.Busy as e:  # Telegram's session stayed taken (D118): the offline part still runs
        say(f"Telegram's part skipped: {e}")


def _offline(settings, say: Callable[[str], None]) -> None:
    from kept.core import registry
    from kept.steps import pipeline
    from kept.store import archive
    steps = registry.steps(settings)  # every module's that can run here (D101)
    if not steps:
        return
    report = pipeline.Runner(archive.connect, label="background").run(steps)
    for name, why in report.errors.items():
        say(f"the {name} step stopped: {why}")


def switch(db: sqlite3.Connection, level: str, how: str = "tray") -> None:
    """The background work's level (D132): "off", "low" or "full", kept as the settings page keeps a change
    (background.enabled, background.power); off also asks a background run going now to stop (what it did stays).
    The scheduler pauses what the level holds within seconds."""
    from kept.core import power
    from kept.runs import jobs
    from kept.viewer import settings_page
    if level not in power.LEVELS:
        raise ValueError(f"no level {level!r}: off, low or full")
    settings_page.change(db, "background.enabled", level != "off", how=how)
    if level != "off":
        settings_page.change(db, "background.power", level, how=how)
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
