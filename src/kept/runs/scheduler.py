"""The scheduler (D069): jobs that run by themselves, every so often, while `kept serve` runs.

A schedule names a job of the registry (jobs.py), its parameters and how often (every N minutes); it is kept in the
archive (`job_schedules`) and managed on the Jobs page. Every TICK seconds the scheduler starts each enabled schedule
whose time has come, exactly as the page's Run button does (a child process, recorded as "schedule"). A run missed
while the machine was off runs once at the next start, then the schedule counts on from then. A job that cannot start
now (its source's session is held by another run) joins the queue (D081); the same loop starts queued jobs, every
QUEUE_TICK seconds, as their resources free up.

A Telegram job opens the session, so on Windows each scheduled run asks for the fingerprint (Windows Hello) until
`serve` can hand the unlocked keys to its children (planned: D063, 50-DEPLOYMENT).
"""

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from kept.core import units
from kept.runs import jobs
from kept.store import archive

if TYPE_CHECKING:  # loaded where used, as before
    from kept.core.settings import BackgroundSettings, Settings

log = logging.getLogger("kept.scheduler")
TICK = 30.0  # schedules: seconds between looks
QUEUE_TICK = 2.0  # the queue: a finished run's successor starts within this


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def add(db: sqlite3.Connection, job: str, values: dict[str, Any], every_minutes: int) -> int:
    """A new schedule; its first run is due at once. Refuses an unknown job or malformed parameters."""
    found = jobs.JOBS.get(job)
    if found is None:
        raise ValueError(f"no job {job!r}")
    found.argv(values)  # the same checks as a run
    if not 5 <= every_minutes <= 60 * 24 * 31:
        raise ValueError("every 5 minutes at the least, every 31 days at the most")
    row = db.execute(
        "INSERT INTO job_schedules (job, params, every_minutes, enabled, next_run_at, created_at) "
        "VALUES (?, ?, ?, 1, ?, ?)",
        (job, json.dumps(values), every_minutes, _iso(_now()), _iso(_now())),
    ).lastrowid
    db.commit()
    if row is None:  # an INSERT always gives its row's id
        raise sqlite3.DatabaseError("job_schedules: the new schedule has no id")
    return row


def set_enabled(db: sqlite3.Connection, schedule: int, enabled: bool) -> None:
    db.execute("UPDATE job_schedules SET enabled = ? WHERE id = ?", (int(enabled), schedule))
    db.commit()


def remove(db: sqlite3.Connection, schedule: int) -> None:
    db.execute("DELETE FROM job_schedules WHERE id = ?", (schedule,))
    db.commit()


def listed(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute("SELECT * FROM job_schedules ORDER BY id").fetchall()


def due(db: sqlite3.Connection, now: datetime | None = None) -> list[sqlite3.Row]:
    moment = _iso(now or _now())
    return db.execute(
        "SELECT * FROM job_schedules WHERE enabled = 1 AND next_run_at <= ? ORDER BY next_run_at", (moment,)
    ).fetchall()


def tick(
    db: sqlite3.Connection, now: datetime | None = None, submit: Callable[..., dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Start (or queue, D081) every schedule whose time has come; returns jobs.submit's answers. `submit` is
    jobs.submit (tests replace it)."""
    submit = submit or jobs.submit
    moment = now or _now()
    done = []
    for row in due(db, moment):
        try:
            answer = submit(db, row["job"], json.loads(row["params"]), how="schedule")
        except ValueError as e:  # a job or parameters this kept no longer takes: the next tick says it again
            log.warning("scheduler: %s cannot run: %s", row["job"], e)
            continue
        db.execute(
            "UPDATE job_schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
            (_iso(moment), _iso(moment + timedelta(minutes=row["every_minutes"])), row["id"]),
        )
        db.commit()
        log.info(
            "scheduler: %s %s; next in %d min",
            row["job"],
            f"started (run {answer['run']})" if "run" in answer else f"queued ({answer['why']})",
            row["every_minutes"],
        )
        done.append(answer)
    return done


def idle_since(db: sqlite3.Connection) -> datetime | None:
    """When the last run ended, if nothing runs and nothing is queued now; None while something does."""
    if jobs.running(db) or jobs.queued(db):
        return None
    last = db.execute("SELECT max(finished_at) FROM job_runs").fetchone()[0]
    return datetime.fromisoformat(last) if last else datetime.min.replace(tzinfo=UTC)


_last_look: tuple | None = None  # the archive's fingerprint when the background run last started


def fingerprint(db: sqlite3.Connection, settings: "Settings | None" = None) -> tuple:
    """What decides whether a background run would find anything new, in a few quick queries (D136): the level and
    the background settings, the secret store open or not, how many chats are due for new messages, the newest
    message, the files by state, the newest link capture. The full count (doctor.check) takes seconds."""
    from kept.core import power
    from kept.core import settings as settings_file
    from kept.runs import mend
    from kept.store.chat_settings import loaded_chats

    found = settings or settings_file.load()
    b = found.background

    def one(sql: str) -> tuple:
        return tuple(db.execute(sql).fetchone())

    return (
        power.level(found),
        repr(b),
        mend.telegram_open(),
        len(mend.due_chats(db, b.sync_every_hours, loaded_chats(db))),
        one("SELECT max(rowid) FROM messages"),
        one("SELECT count(*), sum(status = 'stored'), sum(status = 'failed') FROM message_files"),
        one("SELECT max(id) FROM link_captures"),
    )


def _ended_by_itself(db: sqlite3.Connection) -> bool:
    """Whether the last background run ended by itself (not stopped, not failed): then what it left was all it could."""
    row = db.execute(
        "SELECT stop_requested, exit_code FROM job_runs WHERE job = 'mend' AND finished_at IS NOT NULL "
        "ORDER BY finished_at DESC LIMIT 1"
    ).fetchone()
    return row is not None and not row[0] and row[1] == 0


def due_beside(db: sqlite3.Connection, b: "BackgroundSettings", now: datetime | None = None) -> int:
    """How many chats wait for their new messages while another job runs (D193): the background run then starts
    beside it, once Telegram's session is free and the secret store open, so a job of hours (a chat's pictures read
    one by one) no longer holds every chat's new messages back. 0: not now. Its own offline work waits for the card
    behind the other job's, as any step does."""
    from kept.runs import mend
    from kept.store.chat_settings import loaded_chats

    if b.sync_every_hours <= 0:
        return 0
    if any(row["job"] == "mend" for row in [*jobs.running(db), *jobs.queued(db)]):
        return 0
    if jobs.why_not_now(db, "mend"):  # a sync reading Telegram, or one queued for it
        return 0
    last = db.execute("SELECT max(finished_at) FROM job_runs WHERE job = 'mend'").fetchone()[0]
    if last and (now or _now()) - datetime.fromisoformat(last) < timedelta(minutes=b.again_minutes):
        return 0
    if not mend.telegram_open():  # nothing here asks for it
        return 0
    return len(mend.due_chats(db, b.sync_every_hours, loaded_chats(db), now))


def background(
    db: sqlite3.Connection,
    now: datetime | None = None,
    submit: Callable[..., dict[str, Any]] | None = None,
    unlocked: bool = False,
) -> dict[str, Any] | None:
    """Start the background run (D106: the mend job) once nothing has run for [background] after_idle_minutes (after
    a background run that ended by itself, [background] again_minutes), or beside another job when chats are due for
    their new messages and Telegram is free (D193); `unlocked`: the secret store was just unlocked, so Telegram's
    part, which waited for it, starts now if nothing runs. Returns jobs.submit's answer, or None."""
    from kept.core import settings

    b = settings.load().background
    if not b.enabled:
        return None
    since = idle_since(db)
    due = 0 if since is not None else due_beside(db, b, now)
    if not due:
        last = db.execute(
            "SELECT job FROM job_runs WHERE finished_at IS NOT NULL ORDER BY finished_at DESC LIMIT 1"
        ).fetchone()
        pause = b.again_minutes if last and last[0] == "mend" else b.after_idle_minutes  # the user: "1 minute"
        if since is None or (not unlocked and (now or _now()) - since < timedelta(minutes=pause)):
            return None
    global _last_look
    look = fingerprint(db)
    if not unlocked and look == _last_look and _ended_by_itself(db):  # nothing new since: no full count (D136)
        return None
    _last_look = look
    answer = (submit or jobs.submit)(db, "mend", {}, how="background")
    log.info(
        "scheduler: %s: the background run started (%s)",
        f"{units.count(due, 'chat')} due for new messages, beside another job"
        if due
        else f"idle since {_iso(since or _now())}",
        f"run {answer['run']}" if "run" in answer else answer.get("why", "queued"),
    )
    return answer


class Scheduler(threading.Thread):
    """The background loop of `serve`: the queue every QUEUE_TICK seconds, the schedules every TICK, until
    stopped."""

    def __init__(self) -> None:
        super().__init__(name="scheduler", daemon=True)
        self._stop_event = threading.Event()
        self.last_tick = float("-inf")
        self.was_open = None  # the secret store's state at the last tick: an unlock starts the waiting Telegram part

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        log.info("scheduler: started (schedules every %.0f s, the queue every %.0f s)", TICK, QUEUE_TICK)
        while not self._stop_event.is_set():
            try:
                db = archive.connect()
                try:
                    self.turn(db)
                finally:
                    db.close()
            except Exception:  # a bad tick must not end the scheduler
                log.exception("scheduler: tick failed")
            # every turn ends here, whatever it did: a `continue` past this wait (background work off) spun a whole
            # core reopening the archive (2026-12-19)
            self._stop_event.wait(QUEUE_TICK)

    def turn(self, db: sqlite3.Connection) -> None:
        """One look: the power level's holds, then (unless background work is off) the schedules every TICK, the
        background run, and the queue."""
        jobs.pause(db)  # the running jobs the power level now holds (Off: all; Low: the high ones)
        if jobs.paused():  # background work off: everything holds (Q151)
            return
        if time.monotonic() - self.last_tick >= TICK:
            self.last_tick = time.monotonic()
            tick(db)
            from kept.runs import mend

            is_open = mend.telegram_open()
            background(db, unlocked=bool(is_open and self.was_open is False))
            self.was_open = is_open
        jobs.dispatch(db)
