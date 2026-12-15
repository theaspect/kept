"""The scheduler (D069): jobs that run by themselves, every so often, while `tg-sync serve` runs.

A schedule names a job of the registry (jobs.py), its parameters and how often (every N minutes); it is kept in the
archive (`job_schedules`) and managed on the Jobs page. Every TICK seconds the scheduler starts each enabled schedule
whose time has come, exactly as the page's Run button does (a child process, recorded as "schedule"). A run missed
while the machine was off runs once at the next start, then the schedule counts on from then. A job that cannot start
now (its source's session is held by another run) is tried again at the next tick, not skipped.

A Telegram job opens the session, so on Windows each scheduled run asks for the fingerprint (Windows Hello) until
`serve` can hand the unlocked keys to its children (planned: D063, 50-DEPLOYMENT).
"""

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from . import archive, jobs

log = logging.getLogger(__name__)
TICK = 30.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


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
    row = db.execute("INSERT INTO job_schedules (job, params, every_minutes, enabled, next_run_at, created_at) "
                     "VALUES (?, ?, ?, 1, ?, ?)", (job, json.dumps(values), every_minutes, _iso(_now()),
                                                   _iso(_now()))).lastrowid
    db.commit()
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
    return db.execute("SELECT * FROM job_schedules WHERE enabled = 1 AND next_run_at <= ? ORDER BY next_run_at",
                      (moment,)).fetchall()


def tick(db: sqlite3.Connection, now: datetime | None = None, start=None) -> list[int]:
    """Start every schedule whose time has come; returns the run ids started. `start` is jobs.start (tests replace
    it)."""
    start = start or jobs.start
    moment = now or _now()
    started = []
    for row in due(db, moment):
        try:
            run = start(db, row["job"], json.loads(row["params"]), how="schedule")
        except ValueError as e:  # its source's session is held, say: the next tick tries again
            log.info("scheduler: %s not started now: %s", row["job"], e)
            continue
        db.execute("UPDATE job_schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
                   (_iso(moment), _iso(moment + timedelta(minutes=row["every_minutes"])), row["id"]))
        db.commit()
        log.info("scheduler: started %s (run %d); next in %d min", row["job"], run, row["every_minutes"])
        started.append(run)
    return started


class Scheduler(threading.Thread):
    """The background loop of `serve`: one tick every TICK seconds until stopped."""

    def __init__(self):
        super().__init__(name="scheduler", daemon=True)
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        log.info("scheduler: started (every %.0f s)", TICK)
        while not self._stop_event.is_set():
            try:
                db = archive.connect()
                try:
                    tick(db)
                finally:
                    db.close()
            except Exception:  # a bad tick must not end the scheduler
                log.exception("scheduler: tick failed")
            self._stop_event.wait(TICK)
