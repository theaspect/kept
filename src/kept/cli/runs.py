"""`kept jobs`: the Jobs page in a terminal (D089). What runs, what waits in the queue, which steps hold or wait for
their turn (and a graphics card); Stop by run number; the end of a run's log."""

import json
import os
from datetime import datetime, timezone

from kept.core import units

USAGE = ("usage: kept jobs [list]          what runs, what is queued, which steps hold or wait for a graphics card\n"
         "       kept jobs stop RUN [RUN...]  stop runs (as Stop on the Jobs page: within seconds; what they kept stays)\n"
         "       kept jobs log RUN [LINES]    the end of a run's log (200 lines)")


def _when(utc: str | None) -> str:
    """A run's UTC time as this PC's local time: "09:15" today, "2026-12-15 09:15" before."""
    if not utc:
        return ""
    moment = datetime.fromisoformat(utc.replace("Z", "+00:00"))
    moment = (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone()
    return moment.strftime("%H:%M" if moment.date() == datetime.now().date() else "%Y-%m-%d %H:%M")


def jobs(argv: list[str]) -> int:
    from kept.store import archive
    action = argv[0] if argv else "list"
    if action not in ("list", "stop", "log"):
        print(USAGE)
        return 2
    db = archive.connect()
    try:
        if action == "stop":
            return _stop(db, argv[1:])
        if action == "log":
            return _log(db, argv[1:])
        return _list(db)
    finally:
        db.close()


def _list(db) -> int:
    from kept.runs import jobs
    from kept.steps import gpu
    running = jobs.running(db)  # closes runs whose process is gone
    db.commit()
    print("Running:" if running else "Running: nothing")
    for row in running:
        job = jobs.JOBS.get(row["job"])
        command = " ".join(json.loads(row["argv"] or "[]")[1:])
        print(f"  run {row['id']}  {job.title if job else row['job']}  since {_when(row['started_at'])}  "
              f"({row['how']}, process {row['pid']}){'  stopping' if row['stop_requested'] else ''}")
        print(f"      kept {command}")
    waiting = jobs.queued(db)
    print("Queued:" if waiting else "Queued: nothing")
    for row in waiting:
        job = jobs.JOBS.get(row["job"])
        why = jobs._busy(db, job) if job else ""
        print(f"  {row['id']}. {job.title if job else row['job']}  since {_when(row['queued_at'])}  ({row['how']})"
              + (f"  waits: {why}" if why else "  starts when serve runs (its scheduler starts the queue)"))
    turns = gpu.users()
    if turns:
        print("Steps:")
        for e in sorted(turns, key=lambda e: (e["state"] != "holds", e["since"])):
            card = ""
            if e.get("device") is not None:
                names = gpu.devices()
                name = names[e["device"]]["name"] if 0 <= e["device"] < len(names) else f"card {e['device']}"
                card = f", {units.size(e['bytes'])} on {name}"
            run = f"run {e['run']}" if e.get("run") else f"process {e['pid']}"
            print(f"  {'holds' if e['state'] == 'holds' else 'waits'}  {e['what']}  ({run}{card})")
    return 0


def _stop(db, given: list[str]) -> int:
    from kept.runs import jobs
    if not given or not all(g.isdigit() for g in given):
        print("Which runs? kept jobs stop RUN [RUN...] (the numbers kept jobs lists)")
        return 2
    for run in map(int, given):
        print(f"run {run}: {jobs.stop(db, run)}")
    return 0


def _log(db, given: list[str]) -> int:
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
