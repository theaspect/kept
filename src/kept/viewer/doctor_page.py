"""The Doctor page (D083): the last check's report, by kind and by chat, and the buttons that start the doctor job
(Check; Fix; Fix with Telegram). The page is one component (web/components/doctor.js): it reads `state_json`
(/api/doctor), again every two seconds while a doctor run is under way, and starts runs through /api/jobs/start."""

import sqlite3
from typing import Any

from kept.runs import doctor, jobs


def state_json(db: sqlite3.Connection) -> dict[str, Any]:
    """The last report, the doctor run under way (its id) or queued, and the jobs a fix queued that still wait."""
    running = next((row["id"] for row in jobs.running(db) if row["job"] == "doctor"), None)
    waiting = [
        {"id": row["id"], "job": row["job"], "title": jobs.JOBS[row["job"]].title}
        for row in jobs.queued(db)
        if row["job"] in jobs.JOBS and row["how"] == "doctor"
    ]
    queued_doctor = any(row["job"] == "doctor" for row in jobs.queued(db))
    return {"report": doctor.load(), "run": running, "queued": queued_doctor, "waiting": waiting}


def page_html() -> str:
    return (
        '<h1>Doctor</h1><kept-doctor></kept-doctor><script type="module" src="/static/components/doctor.js"></script>'
    )
