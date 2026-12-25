"""`kept jobs`: the Jobs page in a terminal (D089, D093). What runs, what waits in the queue, which steps hold or wait
for their turn (and a graphics card); start a job (now, or queued behind the run holding what it needs) or cancel a
queued one; Stop by run number; the end of a run's log; the schedules."""

import json
import os
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from kept.core import units

if TYPE_CHECKING:  # loaded when a command runs, as before
    from kept.core.shapes import Job

USAGE = (
    "usage: kept jobs [list]          what runs, what is queued, which steps hold or wait for a graphics card\n"
    "       kept jobs stop RUN [RUN...]  stop runs (as Stop on the Jobs page: within seconds; what they kept stays)\n"
    "       kept jobs log RUN [LINES]    the end of a run's log (200 lines)\n"
    "       kept jobs wait [RUN...] [--timeout MINUTES]  return when these runs end (none: when nothing runs or waits)\n"
    "       kept jobs start [NAME [options]]  start a job now, or queue it (no NAME: the jobs and their options)\n"
    "       kept jobs cancel N           take a job out of the queue\n"
    "       kept jobs schedules | schedule NAME --every MINUTES [options] | unschedule|enable|disable N"
)
ACTIONS = ("list", "start", "cancel", "stop", "log", "wait", "schedules", "schedule", "unschedule", "enable", "disable")


def _when(utc: str | None) -> str:
    """A run's UTC time as this PC's local time: "09:15" today, "2026-12-15 09:15" before."""
    if not utc:
        return ""
    moment = datetime.fromisoformat(utc.replace("Z", "+00:00"))
    moment = (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone()
    return moment.strftime("%H:%M" if moment.date() == datetime.now().date() else "%Y-%m-%d %H:%M")


def jobs(argv: list[str]) -> int:
    from kept.store import archive

    action = argv[0] if argv else "list"
    if action not in ACTIONS:
        print(USAGE)
        return 2
    db = archive.connect()
    try:
        if action == "stop":
            return _stop(db, argv[1:])
        if action == "log":
            return _log(db, argv[1:])
        if action == "wait":
            return _wait(db, argv[1:])
        if action in ("start", "schedule"):
            return _start(db, argv[1:], schedule=action == "schedule")
        if action in ("cancel", "unschedule", "enable", "disable"):
            return _one(db, action, argv[1:])
        if action == "schedules":
            return _schedules(db)
        return _list(db)
    finally:
        db.close()


def _options(job: "Job") -> str:
    """A job's options on the command line, from its parameters."""
    words = []
    for p in job.params:
        if p.kind == "chats":
            words.append("--chat ID [--chat ID ...] | --loaded")
        elif p.kind == "flag":
            words.append(f"[--{p.name}]")
        elif p.kind == "choice":
            words.append(f"--{p.name} {'|'.join(v for v, _ in p.options)}")
        else:
            words.append(f"[--{p.name} {'YYYY-MM-DD' if p.kind == 'date' else 'N'}]")
    return " ".join(words)


def values_of(job: "Job", words: list[str]) -> dict:
    """A job's parameter values from the command line (the same values the Jobs page sends)."""
    from kept.cli import options

    found: dict = {}
    names = {f"--{p.name}" for p in job.params} | {"--chat", "--loaded", "--every", "--values"}
    unknown = [w for w in words if w.startswith("--") and w not in names]
    if unknown:
        raise ValueError(f"no option {unknown[0]} for {job.name} (its options: {_options(job) or 'none'})")
    for p in job.params:
        if p.kind == "chats":
            found[p.name] = "loaded" if "--loaded" in words else options.options(words, "--chat")
        elif p.kind == "flag":
            found[p.name] = f"--{p.name}" in words
        elif (value := options.option(words, f"--{p.name}")) is not None:
            found[p.name] = int(value) if p.kind == "int" and value.isdigit() else value
    if given := options.option(words, "--values"):
        found.update(json.loads(given))
    return {k: v for k, v in found.items() if v not in (None, False, [], "")}


def _start(db: sqlite3.Connection, words: list[str], schedule: bool) -> int:
    from kept.cli import options
    from kept.runs import jobs, scheduler

    if not words or words[0].startswith("-"):
        print("The jobs (kept jobs start NAME [options]):")
        for job in jobs.JOBS.values():
            print(f"  {job.name:<11} {_options(job)}")
            print(f"              {job.title}: {job.help}")
        return 0 if not words else 2
    job = jobs.JOBS.get(words[0])
    if job is None:
        print(f"No job {words[0]!r}: {', '.join(jobs.JOBS)}")
        return 2
    try:
        values = values_of(job, words[1:])
        if schedule:
            every = options.option(words, "--every")
            if not every or not every.isdigit():
                print("How often? --every MINUTES (5 at the least)")
                return 2
            entry = scheduler.add(db, job.name, values, int(every))
            print(f"schedule {entry}: {job.title} every {units.count(int(every), 'minute')} (while kept serve runs)")
            return 0
        found = jobs.submit(db, job.name, values, how="command line")
    except (ValueError, TypeError) as e:
        print(f"{job.name}: {e}")
        return 2
    if found.get("run"):
        print(f"run {found['run']}: {job.title} started (kept jobs log {found['run']})")
    else:
        print(f"queued as {found['queued']} ({found['position']} in line): {found['why']}")
    return 0


def _one(db: sqlite3.Connection, action: str, words: list[str]) -> int:
    from kept.runs import jobs, scheduler

    if not words or not words[0].isdigit():
        where = "list" if action == "cancel" else "schedules"
        print(f"Which one? kept jobs {action} N (the numbers kept jobs {where} shows)")
        return 2
    entry = int(words[0])
    if action == "cancel":
        if not jobs.cancel(db, entry):
            print(f"{entry} is no longer queued: it started or was cancelled")
            return 1
        print(f"{entry}: taken out of the queue")
        return 0
    if db.execute("SELECT 1 FROM job_schedules WHERE id = ?", (entry,)).fetchone() is None:
        print(f"no schedule {entry} (kept jobs schedules)")
        return 1
    if action == "unschedule":
        scheduler.remove(db, entry)
    else:
        scheduler.set_enabled(db, entry, action == "enable")
    print(f"schedule {entry}: {'removed' if action == 'unschedule' else action + 'd'}")
    return 0


def _schedules(db: sqlite3.Connection) -> int:
    from kept.runs import jobs, scheduler

    rows = scheduler.listed(db)
    if not rows:
        print("No schedules (kept jobs schedule NAME --every MINUTES ...)")
        return 0
    for row in rows:
        job = jobs.JOBS.get(row["job"])
        params = json.loads(row["params"] or "{}")
        print(
            f"  {row['id']}. {job.title if job else row['job']}  every {units.count(row['every_minutes'], 'minute')}"
            f"  {'on' if row['enabled'] else 'off'}  next {_when(row['next_run_at'])}"
            + (f"  {json.dumps(params, ensure_ascii=False)}" if params else "")
        )
    return 0


def _list(db: sqlite3.Connection) -> int:
    from kept.runs import jobs

    running = jobs.running(db)  # closes runs whose process is gone
    db.commit()
    print("Running:" if running else "Running: nothing")
    for row in running:
        job = jobs.JOBS.get(row["job"])
        command = " ".join(json.loads(row["argv"] or "[]")[1:])
        print(
            f"  run {row['id']}  {job.title if job else row['job']}  since {_when(row['started_at'])}  "
            f"({row['how']}, process {row['pid']}){'  stopping' if row['stop_requested'] else ''}"
        )
        print(f"      kept {command}")
    waiting = jobs.queued(db)
    print("Queued:" if waiting else "Queued: nothing")
    for row in waiting:
        job = jobs.JOBS.get(row["job"])
        why = jobs._busy(db, job) if job else ""
        print(
            f"  {row['id']}. {job.title if job else row['job']}  since {_when(row['queued_at'])}  ({row['how']})"
            + (
                f"  {jobs.held(job, row['how'])}"
                if job and jobs.held(job, row["how"])
                else f"  waits: {why}"
                if why
                else "  starts when serve runs (its scheduler starts the queue)"
            )
        )
    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    for kind, heading in (("limit", "Limits:"), ("step", "Steps:")):  # the Jobs page's Who holds what (D164)
        rows = [t for t in jobs.turns(titles.get) if t["kind"] == kind]
        if rows:
            print(heading)
        for t in rows:
            who = ", ".join(filter(None, [f"run {t['run']}" if t["run"] else f"process {t['pid']}", t["card"]]))
            mode = f" ({'reading' if t['mode'] == 'reads' else 'writing'})" if t["mode"] else ""
            print("  " + "  ".join(filter(None, [t["state"], t["name"] + mode, t["what"], f"({who})"])))
    return 0


def _stop(db: sqlite3.Connection, given: list[str]) -> int:
    from kept.runs import jobs

    if not given or not all(g.isdigit() for g in given):
        print("Which runs? kept jobs stop RUN [RUN...] (the numbers kept jobs lists)")
        return 2
    for run in map(int, given):
        print(f"run {run}: {jobs.stop(db, run)}")
    return 0


WAIT_LOOK = 5.0  # seconds between two looks at the runs, jittered
WAIT_MINUTES = 12 * 60  # its end when none is given (85-BUG-PATTERNS 2: every wait has one)
WAITED, FAILED, TIMED_OUT = 0, 3, 1  # its exit codes (2: what it was given made no sense)


def _wait(
    db: sqlite3.Connection,
    given: list[str],
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> int:
    """`kept jobs wait [RUN...] [--timeout MINUTES]`: return when the runs named have ended, a line for each saying
    how; with none named, when nothing runs nor waits in the queue (the user, 2026-12-23: "some kind of webhook or
    callback so you can easily wait without checking"; "a timeout and a specific job id ... as optional params"; "it
    should return clearly if already completed"). For a terminal or a script to wait on, started in the background.
    A run over already says so at once. Exit: 0 every run ended well, 3 one failed or is not known, 1 the timeout
    came first (12 hours unless given), 2 the words made no sense."""
    import time

    from kept.cli import options
    from kept.core import waiting
    from kept.runs import jobs

    clock, sleep = clock or time.monotonic, sleep or time.sleep
    minutes = options.option(given, "--timeout") or str(WAIT_MINUTES)
    words = [w for i, w in enumerate(given) if w != "--timeout" and (i == 0 or given[i - 1] != "--timeout")]
    if not all(w.isdigit() for w in words) or not minutes.replace(".", "", 1).isdigit():
        print("usage: kept jobs wait [RUN...] [--timeout MINUTES] (the run numbers kept jobs lists)")
        return 2
    wanted = list(dict.fromkeys(int(w) for w in words))
    until = clock() + float(minutes) * 60
    said: dict[int, bool] = {}  # each run that ended -> whether it ended well
    first = True
    while True:
        db.commit()  # each look sees what the runs wrote since
        open_runs = {row["id"] for row in jobs.running(db)}  # closes runs whose process is gone
        for run in [w for w in wanted if w not in open_runs and w not in said]:
            line, well = _ended(db, run, already=first)
            said[run] = well
            print(line, flush=True)
        first = False
        if wanted and len(said) == len(wanted):
            return WAITED if all(said.values()) else FAILED
        if not wanted and not open_runs and not jobs.queued(db):
            print("nothing runs, nothing waits", flush=True)
            return WAITED
        if clock() >= until:
            left = sorted(open_runs & set(wanted)) if wanted else sorted(open_runs)
            print(f"timed out after {minutes} minutes, still running: "
                  f"{', '.join(f'run {r}' for r in left) or 'the queue'}", flush=True)  # fmt: skip
            return TIMED_OUT
        sleep(waiting.jittered(WAIT_LOOK))


def _ended(db: sqlite3.Connection, run: int, already: bool = False) -> tuple[str, bool]:
    """('run 109 (Sync) ended at 12:58: done', True); 'already ended' when it was over before the wait began;
    'stopped' when asked to (Stop, `kept jobs stop`: an end as asked, not a failure, though it exits with 130);
    failed (exit 1), or no such run: False."""
    from kept.runs import jobs

    row = db.execute("SELECT job, finished_at, exit_code, stop_requested FROM job_runs WHERE id = ?", (run,)).fetchone()
    if row is None:
        return f"run {run}: no such run", False
    job = jobs.JOBS.get(row["job"])
    code = row["exit_code"]
    stopped = bool(row["stop_requested"]) and code != 0
    if code == 0:
        how = "done"
    elif stopped:
        how = "stopped, as asked"
    elif code in (None, -1):
        how = "ended without saying how (its process is gone)"
    else:
        how = f"failed (exit {code})"
    when = "already ended" if already else "ended"
    return (
        f"run {run} ({job.title if job else row['job']}) {when} at {_when(row['finished_at'])}: {how}",
        code == 0 or stopped,
    )


def _log(db: sqlite3.Connection, given: list[str]) -> int:
    from kept.runs import jobs

    if not given or not given[0].isdigit():
        print("Which run? kept jobs log RUN [LINES]")
        return 2
    row = db.execute("SELECT log FROM job_runs WHERE id = ?", (int(given[0]),)).fetchone()
    if row is None or not row["log"]:
        print(f"run {given[0]}: no log (started from the command line, its output went to that terminal)")
        return 1
    lines = int(given[1]) if len(given) > 1 and given[1].isdigit() else 200
    print(jobs.tail(row["log"], lines))
    return 0 if os.path.exists(row["log"]) else 1
