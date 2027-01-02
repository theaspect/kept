"""Jobs (D065): every long-running command, the same from the command line and from the web page.

The registry declares each job once: its command, its parameters, and the exclusive resources it holds, named like
the runner's (D061): a source's session (`source:telegram`, later `source:mail:<account>`...), so two runs of one
source never share its session, while runs on different sources or offline steps go together. The command line runs
it in place; the web page starts the very same command as a child process (`python -m kept <job> ...`), so both
behave alike and the viewer stays responsive. Every run, from either side, is recorded in `job_runs` with how it was
started, when it ended and its exit code; a run started from the page keeps its output in logs/jobs/<id>.log. Stop is
Ctrl+C for the run (CTRL_BREAK on Windows, SIGINT elsewhere): it ends within seconds, its model servers with it
(D089); what it kept stays, and it continues where it stopped when run again.
"""

import json
import logging
import os
import re
import signal
import sqlite3
import subprocess
import sys
import types
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Never

from kept.core import config, events, limits, registry, units
from kept.core.shapes import CHATS, Job, Param  # noqa: F401  (the shapes live beside the registry: lean core item 16)
from kept.steps import models

if TYPE_CHECKING:  # the views dict's own methods return, named in its stubs
    from _collections_abc import dict_items, dict_keys, dict_values

log = logging.getLogger("kept.jobs")
JOB_RUN_ENV = limits.RUN_ENV  # set by the page for its child: the run's row id, so the child records into it


# its point (D218): each module's jobs, started from the Jobs page as the core's
JOBS_POINT = registry.declare(registry.Point("kept.jobs", object))


class _Jobs(dict[str, Job]):
    """The core's jobs, and every module's (its manifest's `jobs`, D116), added the first time any is asked for: the
    registry loads the modules, which import this file."""

    def _with_modules(self) -> "_Jobs":
        if not getattr(self, "_filled", False):
            self._filled = True
            from kept.core import registry

            for job in registry.contributions(JOBS_POINT):
                self.setdefault(job.name, job)
            self.setdefault("models", _models_job())  # its choices are the modules' models (lean core item 15)
        return self

    def get(self, key: object, default: Any = None) -> Any:  # JOBS is typed as a dict: callers see dict.get
        return dict.get(self._with_modules(), key, default)

    def __getitem__(self, key: str) -> Job:
        return dict.__getitem__(self._with_modules(), key)

    def __contains__(self, key: object) -> bool:
        return dict.__contains__(self._with_modules(), key)

    def __iter__(self) -> Iterator[str]:
        return dict.__iter__(self._with_modules())

    def __len__(self) -> int:
        return dict.__len__(self._with_modules())

    def values(self) -> "dict_values[str, Job]":
        return dict.values(self._with_modules())

    def items(self) -> "dict_items[str, Job]":
        return dict.items(self._with_modules())

    def keys(self) -> "dict_keys[str, Job]":
        return dict.keys(self._with_modules())


JOBS: dict[str, Job] = _Jobs(
    {
        job.name: job
        for job in (
            Job(
                "x-import",
                "Import an X export",
                "Your X (Twitter) data export into the archive: posts, replies and reposts, "
                "likes, direct messages, with their pictures and videos. Several exports merge; nothing an older one had "
                "is dropped (D115).",
                ("x", "import"),
                (
                    Param("path", "Export", "path", "the export's .zip file"),
                    Param(
                        "no_media", "Without pictures and videos", "flag", "the text now, the files with a later run"
                    ),
                ),
                holds=("x-import",),
                power="low+high",
            ),
            Job(
                "sync",
                "Sync",
                "Read new and changed messages from Telegram, download their files, capture their links, "
                "then read and transcribe what arrived.",
                ("telegram", "sync"),
                (
                    Param("chats", "Chats", "chats", "the chats to sync, or all archived chats"),
                    Param("from", "From", "date", "the first day (empty: the chat's start)"),
                    Param("to", "To", "date", "the last day (empty: now)"),
                    Param(
                        "full",
                        "Full: the whole history",
                        "flag",
                        "read every message again, not only the new ones and "
                        "the last days (Settings, Sync); finds deletions anywhere",
                    ),
                    Param("no-media", "No downloads", "flag"),
                    Param("no-links", "No link captures", "flag"),
                ),
                holds=("source:telegram",),
                chats_required=True,
                power="low+high",
            ),
            Job(
                "download",
                "Download files",
                "Download the files asked for on a card now (download on demand): ahead of the jobs waiting, whatever "
                "the chat's Files setting holds back.",
                ("telegram", "download"),
                (Param("files", "Files", "files", "each chat:message:file, as a card asks"),),
                holds=("source:telegram",),
                first=True,
            ),
            Job(
                "links",
                "Capture links",
                "Ask Telegram about the links of archived messages not captured yet, without "
                "reading the history again.",
                ("telegram", "capture-links"),
                (
                    Param("chats", "Chats", "chats", "the chats, or all archived chats"),
                    Param("no-media", "No downloads", "flag"),
                ),
                holds=("source:telegram",),
                chats_required=True,
            ),
            Job(
                "work",
                "Offline steps",
                "Text in pictures and videos, speech, the search index: every offline step at once, "
                "each within its limits. No Telegram.",
                ("steps", "run"),
                (CHATS,),
                power="high",
            ),
            Job(
                "verify",
                "Verify files",
                "Check stored files against Telegram's sizes and their roles.",
                ("telegram", "verify-files"),
                (
                    Param("deep", "Hash every file again", "flag"),
                    Param("repair", "Queue suspicious files again", "flag"),
                ),
            ),
            Job(
                "doctor",
                "Doctor",
                "Count what is missing in the archive, by kind and by chat: text not read in pictures, "
                "transcripts, the search indexes, files not downloaded, history not read, links never asked about. Fix makes "
                "the quick things at once and queues the jobs for the rest.",
                ("doctor",),
                (
                    Param("fix", "Fix: make what is quick, queue the Offline steps", "flag"),
                    Param("telegram", "With Telegram: also queue syncs and link captures (needs Fix)", "flag"),
                ),
                holds=("doctor",),
                extra={"fix": "fix"},
                fallback=("check",),
            ),
            Job(
                "mend",
                "Mend the archive",
                "What kept does by itself while nothing else runs, or beside another job when chats are due for their "
                "new messages (Settings, In the background): the files and history still missing, links never asked "
                "about, the offline steps, then a quick sync of each chat not checked for a while. Low priority; a job "
                "you start that reads Telegram makes it stop.",
                ("doctor", "mend"),
                holds=("source:telegram",),
                yields=True,
                power="low+high",
            ),
            Job(
                "rebalance",
                "Rebalance media",
                "Move media between the database and files as the settings say.",
                ("media", "rebalance"),
            ),
            *(
                Job(
                    f"media-{way}",
                    title,
                    f"Move files of one kind (an extension) {where}; recorded as your own choice, "
                    "which Rebalance never undoes.",
                    ("media", way),
                    (
                        Param("ext", "Extension", "text", "the kind of file: .pdf, .mp4, .jpg"),
                        Param("min-mb", "Smallest", "int", "only files of at least this many MB"),
                    ),
                    holds=("media",),
                )
                for way, title, where in (
                    ("move-out", "Move files out of the database", "into files beside the database"),
                    ("move-in", "Move files into the database", "into the database"),
                )
            ),
            Job(
                "models-check",
                "Check the models",
                "Hash every downloaded model file against its pinned SHA-256: a damaged one is named.",
                ("models", "check"),
                holds=("models",),
            ),
            Job(
                "delete-chat",
                "Delete a chat's data",
                "Delete the data of a chat removed from kept: its messages, tags, search entries and the files no other "
                "chat holds (to the Recycle Bin). The archive is copied first. A chat still in kept is refused.",
                ("chats", "delete"),
                (Param("chat", "Chat", "chats", "the chat removed from kept"),),
                holds=("media",),
                chats_required=True,
            ),
            Job(
                "chats",
                "Refresh the chat list",
                "Ask Telegram for the list of chats and folders again.",
                ("telegram", "chats"),
                (Param("refresh", "Refresh", "flag"),),
                holds=("source:telegram",),
                extra={"refresh": "--refresh"},
            ),
        )
    }
)


def _models_job() -> Job:
    """Download a model: one of the installed modules' models (gathered with their jobs, so the modules are loaded)."""
    return Job(
        "models",
        "Download a model",
        "Fetch a model into the data folder (downloadable/models), checked by its SHA-256; a partial download resumes.",
        ("models", "download"),
        (
            Param(
                "model",
                "Model",
                "choice",
                "the model to fetch",
                options=tuple(
                    (key, f"{model.title} · {units.size(model.size())}") for key, model in models.MODELS.items()
                ),
            ),
        ),
        holds=("models",),
    )


def describe(resource: str, title_of: Callable[[int], str | None] = lambda chat_id: None) -> str:
    """'source:telegram' -> "Telegram's session", 'chat:-100...' -> "the chat Some title", for messages and the
    page."""
    kind, _, rest = resource.partition(":")
    if kind == "source":
        return f"{rest.split(':')[0].capitalize()}'s session" + (f" ({rest.split(':', 1)[1]})" if ":" in rest else "")
    if kind == "chat" and rest.lstrip("-").isdigit():
        return f"the chat {title_of(int(rest)) or rest}"
    return {"doctor": "the doctor's check", "index": "the search index"}.get(resource, resource)


def turns(title_of: Callable[[int], str | None] = lambda chat_id: None) -> list[dict[str, Any]]:
    """Who holds what now, and who waits (D164), for the Jobs page and `kept jobs list`: each named lock (Telegram's
    session, a chat, the search index), read or written (D150), then each step's turn on a graphics card. Holders
    first, then those waiting, oldest first."""
    from kept.steps import gpu

    found = []
    for e in sorted(limits.users(), key=lambda e: (e["name"], e["state"] != "holds", e["since"])):
        found.append(
            {
                "kind": "limit",
                "state": e["state"],
                "name": describe(e["name"], title_of),
                "mode": "reads" if e.get("mode") == limits.READ else "writes",
                "what": e["what"],
                "run": e.get("run"),
                "pid": e["pid"],
                "card": "",
            }
        )
    cards = None
    for e in sorted(gpu.users(), key=lambda e: (e["state"] != "holds", e["since"])):
        card = ""
        if e.get("device") is not None:
            cards = gpu.devices() if cards is None else cards
            name = cards[e["device"]]["name"] if 0 <= e["device"] < len(cards) else f"card {e['device']}"
            card = f"{units.size(e['bytes'])} on {name}" if e.get("bytes") else name
        found.append(
            {
                "kind": "step",
                "state": e["state"],
                "name": e["what"],
                "mode": "",
                "what": "",
                "run": e.get("run"),
                "pid": e["pid"],
                "card": card,
            }
        )
    return found


def job_of(argv: list[str]) -> Job | None:
    """The registered job a command line runs, or None (login, view... are not jobs)."""
    words = [a for a in argv[1:] if not a.startswith("--")]
    for job in JOBS.values():
        if words[: len(job.command)] == list(job.command):
            return job
    return None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def logs_dir() -> Path:
    return config.logs_dir() / "jobs"


# ---------------------------------------------------------------- the run history


def record_start(db: sqlite3.Connection, job: Job, argv: list[str], how: str, pid: int | None = None) -> int:
    run = db.execute(
        "INSERT INTO job_runs (job, argv, how, pid, started_at) VALUES (?, ?, ?, ?, ?)",
        (job.name, json.dumps(argv), how, pid, _now()),
    ).lastrowid
    db.commit()
    if run is None:  # an INSERT always gives its row's id
        raise sqlite3.DatabaseError("job_runs: the new run has no id")
    events.post("kept/run/started", run=run, job=job.name)
    return run


def record_finish(db: sqlite3.Connection, run: int, exit_code: int) -> None:
    db.execute(
        "UPDATE job_runs SET finished_at = ?, exit_code = ? WHERE id = ? AND finished_at IS NULL",
        (_now(), exit_code, run),
    )
    db.commit()
    events.post("kept/run/ended", run=run, exit_code=exit_code)


def alive(pid: int | None, started_at: str | None = None) -> bool:
    """Is a job's process still running (core/processes.py); with its run's start, the process that started it (a
    number Windows gave again is not it)."""
    from kept.core import processes

    if not pid:
        return False
    since = None
    if started_at:
        try:
            since = datetime.fromisoformat(started_at).timestamp()
        except ValueError:
            since = None
    return processes.running(pid, since)


def running(db: sqlite3.Connection) -> list[sqlite3.Row]:
    """Runs not finished whose process is alive; a run whose process died without recording its end is closed."""
    found = []
    for row in db.execute("SELECT * FROM job_runs WHERE finished_at IS NULL ORDER BY id").fetchall():
        if alive(row["pid"], row["started_at"]):
            found.append(row)
        else:
            db.execute(
                "UPDATE job_runs SET finished_at = ?, exit_code = coalesce(exit_code, -1) WHERE id = ?",
                (_now(), row["id"]),
            )
            db.commit()
            events.post("kept/run/ended", run=row["id"], job=row["job"], exit_code=row["exit_code"])
            if row["exit_code"] is None:
                _ended_silently(row)
    return found


def crash_trace(pid: int) -> str:
    """What faulthandler left in logs/crashes.log for this process when it died (the stacks of its threads), or ""."""
    from kept.core import log as logfile

    try:
        text = (logfile.LOG_DIR / logfile.CRASH_FILE_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    sections = re.split(r"^--- ", text, flags=re.M)  # "--- <date> <time> process <pid>: <command>" opens each
    mine = [part for part in sections if re.match(rf"\S+ \S+ process {pid}:", part)]
    if not mine:
        return ""
    return mine[-1].split("\n", 1)[1].strip() if "\n" in mine[-1] else ""


def _ended_silently(row: sqlite3.Row) -> None:
    """Into the run's own log: its process ended without recording how (killed, or a crash in native code), and the
    crash's trace when there is one, so its Log link says why (a TDLib abort said nothing, 2026-12-17)."""
    if not row["log"]:
        return
    trace = crash_trace(int(row["pid"] or 0))
    note = f"\n{_now()} the process ended without recording how: it was killed, or crashed. " + (
        f"Its crash trace (logs/crashes.log):\n{trace}\n" if trace else "No crash trace was left.\n"
    )
    try:
        with open(row["log"], "a", encoding="utf-8") as out:
            out.write(note)
    except OSError as e:
        log.warning("jobs: run %d: its log not written: %s", row["id"], e)


# ---------------------------------------------------------------- starting and stopping from the page


def start(db: sqlite3.Connection, name: str, values: dict[str, Any], how: str = "web page") -> int:
    """Start a job as a child process (the same command as the command line); returns its run id."""
    job = JOBS.get(name)
    if job is None:
        raise ValueError(f"no job {name!r}")
    argv = job.argv(values)
    if why := _busy(db, job):
        raise ValueError(f"{why}: wait for it, or stop it")
    run = record_start(db, job, ["kept", *argv], how)
    folder = logs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{run}.log"
    # unbuffered: a run's own lines ("Telegram's part waits: the secret store is locked") reach its log when said,
    # not hours later, nor never when it dies (2026-12-17)
    environment = {
        **os.environ,
        JOB_RUN_ENV: str(run),
        "PYTHONPATH": str(config.PACKAGE_PARENT),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    }
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)  # its own group: Stop reaches it alone
    with open(out, "wb") as sink:
        child = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "kept", *argv],
            cwd=str(config.ROOT),
            env=environment,
            stdout=sink,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )
    db.execute("UPDATE job_runs SET pid = ?, log = ? WHERE id = ?", (child.pid, str(out), run))
    db.commit()
    started_here.add(run)
    started_with[run] = (name, dict(values), how.removesuffix(", queued"))
    log.info("jobs: %s started from the %s (run %d, process %d): %s", job.name, how, run, child.pid, " ".join(argv))
    return run


started_here: set[int] = set()  # the runs this process started (serve: the page, the schedules, the background run)
started_with: dict[int, tuple[str, dict[str, Any], str]] = {}  # run -> (job, values, how): a paused run is queued again


def paused() -> bool:
    """Everything is paused while the background work is off (Q151: unticking it pauses every job, ticking it again
    resumes them): the queue and the schedules hold, and a job started from a page joins the queue."""
    from kept.core import settings

    return not settings.load().background.enabled


def held(job: "Job", how: str) -> str:
    """Why a job started `how` may not run now ("" when it may): everything while the background work is off (D131);
    a job that is only high power while the level is Low (D132), unless the user started it and Settings lets their
    own jobs run at full power. A job with a low part runs it; its high part waits inside the run (the runner)."""
    from kept.core import power, settings

    found = settings.load()
    if power.level(found) == "off":
        return "paused: the background work is off (the tray, or Settings); it starts when it is on"
    if job.power == "high" and not power.high_allowed(how, found):
        return power.WAITS
    return ""


def pause(db: sqlite3.Connection) -> list[int]:
    """The background work was turned off, or to Low power (D132): each running job this serve started that may not
    run now stops as Stop would, saving what it did, and goes back to the front of the queue with the same values, to
    continue first when it may (the background run itself is not queued: it starts again by itself). Returns the
    runs paused."""
    asked = []
    for row in reversed(running(db)):  # the newest first, each put in front: the queue keeps their order
        if row["id"] not in started_here or row["stop_requested"]:
            continue
        name, values, how = started_with.get(row["id"], (row["job"], None, "web page"))
        job = JOBS.get(name)
        if job is None or not held(job, how):  # Low power holds only the jobs that are high power and nothing else
            continue
        stop(db, row["id"], STOP_PAUSED)
        asked.append(row["id"])
        if values is None or how == "background":
            continue
        first = db.execute("SELECT coalesce(min(place), 1) FROM job_queue").fetchone()[0]
        db.execute(  # first in line; its number the next, as any
            "INSERT INTO job_queue (place, job, params, how, queued_at) VALUES (?, ?, ?, ?, ?)",
            (first - 1, name, json.dumps(values, sort_keys=True), how, _now()),
        )
        db.commit()
        log.info("jobs: run %d (%s) paused: queued first, to continue when the background work is on", row["id"], name)
    return list(reversed(asked))


GRACE_SECONDS = 30.0  # serve stopping: how long its jobs get to save what they did before they are ended


def stop_with_serve(
    db: sqlite3.Connection,
    wait: float = GRACE_SECONDS,
    sleep: Callable[[float], None] | None = None,
    kill: Callable[[int], None] | None = None,
) -> list[int]:
    """Serve is stopping (Q136: "why don't you stop it when I clicked Stop serve?", "b with some graceful period"):
    each run it started is asked to stop as Stop on the Jobs page would, saving what it did, and given `wait` seconds to
    end; one still running then is ended by force, with what it started (llama.cpp, Whisper), so nothing is left over.
    A run typed in a terminal is left alone (serve did not start it); queued jobs stay queued and start when kept
    starts again. Returns the runs asked."""
    import time

    sleep = sleep or time.sleep
    asked = [row["id"] for row in running(db) if row["id"] in started_here]
    for run in asked:
        stop(db, run, STOP_SERVE)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and any(row["id"] in asked for row in running(db)):
        sleep(0.5)
    for row in [row for row in running(db) if row["id"] in asked]:
        log.warning(
            "jobs: run %d (%s) did not end within %g s of the stop: ended by force", row["id"], row["job"], wait
        )
        (kill or _kill_tree)(row["pid"])
        record_finish(db, row["id"], EXIT_FORCED)
    return asked


EXIT_FORCED = -9  # a run ended by force when serve stopped and it did not end in its grace period


def _kill_tree(pid: int) -> None:
    """End a process and every process it started (Windows: taskkill /T; elsewhere its process group)."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30)
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("jobs: process %d could not be ended: %s", pid, e)


# ---------------------------------------------------------------- the queue (D081)


def _busy(db: sqlite3.Connection, job: Job) -> str:
    """Why the job cannot start now (a name it holds is taken as many times as its limit allows: by running jobs, or
    by whatever took it, D118), or ""."""
    running(db)  # a run whose process died is closed first: it holds nothing
    db.commit()
    for resource in job.holds:
        held = limits.holders(resource)
        if len(held) >= limits.slots(resource):
            return f"{held[0]['what']} holds {describe(resource)}"
    return ""


def why_not_now(db: sqlite3.Connection, name: str) -> str:
    """Why the job would not start this moment (what it needs is held, or jobs queued before it need it), or ""."""
    job = JOBS[name]
    return _busy(db, job) or ("jobs queued before it" if _ahead(db, job) else "")


def _holding(name: str) -> list[dict[str, Any]]:
    """For the limits (D118): the running jobs that declare `name`, read without writing."""
    import sqlite3 as sqlite

    from kept.store import archive

    try:
        db = archive.connect_readonly()
    except (sqlite.Error, OSError, archive.ArchiveError):
        return []
    try:
        rows = db.execute("SELECT id, job, pid FROM job_runs WHERE finished_at IS NULL").fetchall()
    except sqlite.Error:
        return []
    finally:
        db.close()
    return [
        {"run": run, "pid": pid, "what": f"run {run} ({job.title})"}
        for run, name_of, pid in rows
        if (job := JOBS.get(name_of)) and name in job.holds and alive(pid)
    ]


limits.held_elsewhere(_holding)


def queued(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute("SELECT * FROM job_queue ORDER BY place, id").fetchall()


TWIN_SECONDS = 30


def _just_started(db: sqlite3.Connection, name: str, words: list[str]) -> int | None:
    """A run of this job with these same words started less than TWIN_SECONDS ago and still running: a second
    start is a double click (2026-12-27: a Run clicked twice could queue the job behind itself)."""
    since = (datetime.now(UTC) - timedelta(seconds=TWIN_SECONDS)).isoformat(timespec="seconds")
    argv = json.dumps(["kept", *words])
    found = db.execute(
        "SELECT id, pid FROM job_runs WHERE job = ? AND argv = ? AND finished_at IS NULL AND started_at >= ? "
        "ORDER BY id DESC LIMIT 1",
        (name, argv, since),
    ).fetchone()
    return found[0] if found and alive(found[1]) else None


def submit(db: sqlite3.Connection, name: str, values: dict[str, Any], how: str = "web page") -> dict[str, Any]:
    """Start a job now, or queue it behind the runs holding what it needs: {"run": id} or {"queued": id,
    "position": n, "why": ...}. The same job with the same values already queued is not queued twice. A job with
    jobs queued before it for the same resource waits behind them, even if the resource is free this moment."""
    job = JOBS.get(name)
    if job is None:
        raise ValueError(f"no job {name!r}")
    words = job.argv(values)  # malformed values are refused now, not when their turn comes
    if twin := _just_started(db, name, words):  # a double click, or a second tab: the run already under way
        return {"run": twin, "why": "just started"}
    if why_held := held(job, how):
        answer = enqueue(db, name, values, how)
        return {**answer, "why": why_held}
    make_way(db, job)  # a background run holding what it needs stops; this one starts as soon as it has
    if not _busy(db, job) and (job.first or not _ahead(db, job)):  # asked for on a page: ahead of those queued
        return {"run": start(db, name, values, how)}
    return enqueue(db, name, values, how)


def make_way(db: sqlite3.Connection, job: Job) -> list[int]:
    """Ask the background runs (Job.yields) holding a resource this job needs to stop; returns their run ids. A
    background job makes way for no one."""
    if job.yields:
        return []
    asked = []
    for row in running(db):
        other = JOBS.get(row["job"])
        if other and other.yields and set(job.holds) & set(other.holds) and not row["stop_requested"]:
            stop(db, row["id"])
            log.info("jobs: background run %d makes way for %s", row["id"], job.name)
            asked.append(row["id"])
    return asked


def wait_for_way(
    db: sqlite3.Connection,
    job: Job,
    timeout: float = 120.0,
    sleep: Callable[[float], None] | None = None,
    say: Callable[[str], None] = print,
) -> None:
    """A job run from the command line: the background runs holding what it needs are asked to stop, and it waits
    for them to end (they end within seconds; TDLib's database cannot be opened twice)."""
    import time

    asked = make_way(db, job)
    if not asked:
        return
    say("Waiting for the background run to stop (it gives way to this one)...")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and {r["id"] for r in running(db)} & set(asked):
        from kept.core import waiting

        (sleep or time.sleep)(waiting.jittered(1.0))


def _ahead(db: sqlite3.Connection, job: Job) -> list[sqlite3.Row]:
    """The queued jobs that need a resource this one holds (it waits behind them)."""
    return [row for row in queued(db) if set(job.holds) & set(getattr(JOBS.get(row["job"]), "holds", ()))]


def _same(rows: list[sqlite3.Row], name: str, values: dict[str, Any]) -> sqlite3.Row | None:
    params = json.dumps(values, sort_keys=True)
    return next((row for row in rows if row["job"] == name and row["params"] == params), None)


def enqueue(db: sqlite3.Connection, name: str, values: dict[str, Any], how: str) -> dict[str, Any]:
    """Queue a job without starting it (a job asking for others, as the doctor does: serve's dispatch starts it
    within seconds when its resources are free). {"queued": id, "position": n, "why": ...}; the same job with the
    same values already queued is not queued twice."""
    job = JOBS.get(name)
    if job is None:
        raise ValueError(f"no job {name!r}")
    job.argv(values)
    ahead = _ahead(db, job)  # a job holding nothing waits for no one
    same = _same(queued(db), name, values)
    if same is not None:
        position = next((i + 1 for i, row in enumerate(ahead) if row["id"] == same["id"]), 1)
        return {"queued": same["id"], "position": position, "why": "already queued"}
    why = _busy(db, job) or (
        "jobs queued before it" if ahead and not job.first else "starts within seconds while kept runs"
    )
    entry = db.execute(  # at the end of the line; a job asked for on a page at its front (Job.first)
        "INSERT INTO job_queue (place, job, params, how, queued_at) VALUES "
        f"((SELECT coalesce({'min(place) - 1' if job.first else 'max(place) + 1'}, 0) FROM job_queue), ?, ?, ?, ?)",
        (name, json.dumps(values, sort_keys=True), how, _now()),
    ).lastrowid
    db.commit()
    log.info("jobs: %s queued (%s): %s", name, how, why)
    return {"queued": entry, "position": 1 if job.first else len(ahead) + 1, "why": why}


def _names_chat(words: list[str], chat: int) -> bool:
    return any(w == "--chat" and words[i + 1] == str(chat) for i, w in enumerate(words[:-1]))


def remove_chat(db: sqlite3.Connection, chat: int, how: str = "viewer") -> dict[str, Any]:
    """Remove a chat from kept (Q217: hidden, nothing deleted; the user: "should also stop any jobs related to that
    chat"): off the main page, the Timeline and search, no more work for it; its queued jobs cancelled and its runs
    stopped. What was stopped and cancelled, for the page to say."""
    from kept.store import chat_settings

    chat_settings.change(db, chat, "kept", False, how)
    chat_settings.change(db, chat, "favourite", False, how)
    db.commit()
    events.post("kept/chat/changed", chat=chat, what="removed from kept")
    cancelled = 0
    for row in queued(db):
        job = JOBS.get(row["job"])
        try:
            words = job.argv(json.loads(row["params"] or "{}")) if job else []
        except ValueError:
            continue
        if _names_chat(words, chat):
            cancelled += cancel(db, row["id"])
    stopped = []
    for run, argv in db.execute("SELECT id, argv FROM job_runs WHERE finished_at IS NULL").fetchall():
        if _names_chat(json.loads(argv or "[]"), chat) and stop(db, run) != "not running":
            stopped.append(run)
    log.info(
        "jobs: chat %s removed from kept (%s): %d queued cancelled, runs stopped: %s", chat, how, cancelled, stopped
    )
    return {"cancelled": cancelled, "stopped": stopped}


def keep_chat(db: sqlite3.Connection, chat: int, how: str = "viewer") -> None:
    """A chat removed from kept brought back (Keep, or ★ on): shown and worked on again. The caller commits."""
    from kept.store import chat_settings

    if chat in chat_settings.removed(db):
        chat_settings.change(db, chat, "kept", True, how)


def cancel(db: sqlite3.Connection, entry: int) -> bool:
    """Take a job out of the queue (one already started is stopped with Stop)."""
    gone = db.execute("DELETE FROM job_queue WHERE id = ?", (entry,)).rowcount
    db.commit()
    return bool(gone)


def dispatch(
    db: sqlite3.Connection, start_job: Callable[[sqlite3.Connection, str, dict[str, Any], str], int] | None = None
) -> list[int]:
    """Start the queued jobs whose resources are free, oldest first; one waiting for a resource keeps the ones
    behind it (for that resource) waiting. Returns the run ids started. Called by serve every few seconds."""
    start_job = start_job or start
    started, waiting = [], set()
    for row in queued(db):
        job = JOBS.get(row["job"])
        if job is None:  # a job this kept no longer has
            cancel(db, row["id"])
            continue
        if held(job, row["how"]):  # Off, or Low power for a job that is only high: it stays queued
            continue
        if set(job.holds) & waiting or _busy(db, job):
            make_way(db, job)
            waiting |= set(job.holds)
            continue
        db.execute("DELETE FROM job_queue WHERE id = ?", (row["id"],))
        db.commit()
        try:
            started.append(start_job(db, row["job"], json.loads(row["params"]), f"{row['how']}, queued"))
        except (ValueError, OSError) as e:
            log.warning("jobs: queued %s could not start: %s", row["job"], e)
    return started


def stop(db: sqlite3.Connection, run: int, why: int = 1) -> str:
    """Ask a run to stop as Ctrl+C would: it ends within seconds; what it kept stays (D089). `why` is what its log
    says (STOP_REASONS): the Jobs page or `kept jobs stop`, or serve stopping."""
    row = db.execute("SELECT * FROM job_runs WHERE id = ?", (run,)).fetchone()
    if row is None or row["finished_at"] or not alive(row["pid"], row["started_at"]):
        return "not running"
    # the flag reaches it always (the run watches it: watch_stop); the signal is quicker, but on Windows only a
    # process of the same console gets it: not a run started before serve was restarted
    db.execute("UPDATE job_runs SET stop_requested = ? WHERE id = ?", (why, run))
    db.commit()
    try:
        if sys.platform == "win32":
            os.kill(row["pid"], signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(row["pid"], signal.SIGINT)
    except OSError as e:
        log.info("jobs: run %d: no signal (%s); it sees the stop flag within %g s", run, e, STOP_POLL)
    log.info("jobs: run %d (%s) asked to stop", run, row["job"])
    return "asked to stop: it ends within seconds; what it kept stays"


STOP_POLL = 2.0  # seconds between a run's looks at its stop flag
STOP_ASKED = "asked to stop (the Jobs page or kept jobs stop)"
STOP_SERVE = 2  # stop_requested when serve stops: its jobs stop with it (Q136)
STOP_PAUSED = 3  # stop_requested when the background work is turned off: paused, queued again (Q151)
STOP_REASONS = {
    1: STOP_ASKED,
    STOP_SERVE: "kept was stopped, and its jobs with it; it continues when kept starts again",
    STOP_PAUSED: "paused (the background work was turned off, or to Low power); it continues when it may",
}
stopped_by = ""  # in a job's process: why it was interrupted, when it was asked to stop rather than Ctrl+C


def watch_stop(run: int) -> None:
    """In a job's process: Stop on the page, seen in the run's row, acts as Ctrl+C (the main thread gets
    KeyboardInterrupt), however the viewer that asked was started."""
    import _thread
    import threading
    import time

    from kept.store import archive

    def watch() -> None:
        while True:
            time.sleep(STOP_POLL)
            try:
                db = sqlite3.connect(f"file:{archive.path().as_posix()}?mode=ro", uri=True, timeout=1)
                try:
                    row = db.execute("SELECT stop_requested FROM job_runs WHERE id = ?", (run,)).fetchone()
                finally:
                    db.close()
            except sqlite3.Error:
                continue  # busy or moved: look again
            if row and row[0]:
                global stopped_by
                stopped_by = STOP_REASONS.get(row[0], STOP_ASKED)
                log.info("jobs: run %d: %s", run, stopped_by)
                _thread.interrupt_main()
                return

    threading.Thread(target=watch, name="stop-watch", daemon=True).start()


def tail(path: str, lines: int = 200) -> str:
    """The end of a run's log."""
    try:
        text = Path(path).read_bytes()[-200_000:].decode("utf-8", "replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def ctrl_break_as_interrupt() -> None:
    """In a job's process: CTRL_BREAK (Stop on the page, Windows) acts as Ctrl+C."""
    if hasattr(signal, "SIGBREAK"):

        def interrupt(signum: int, frame: types.FrameType | None) -> Never:
            global stopped_by
            stopped_by = STOP_ASKED
            raise KeyboardInterrupt

        signal.signal(signal.SIGBREAK, interrupt)
