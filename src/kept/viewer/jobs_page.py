"""The Jobs page (D065): start any job as on the command line, follow and stop the runs, read their logs.

The page is one component (web/components/jobs.js, 60-FRONTEND step 2): it reads the jobs and their parameters from
`catalog_json` (/api/jobs) and the runs and schedules from `state_json` (/api/jobs/state), again every two seconds
while a run is under way, and starts, stops and schedules through the same endpoints as before. A run's log stays a
plain page (`log_html`)."""

import json
import sqlite3
import time
from datetime import datetime
from typing import Any

from kept.core.render import esc
from kept.runs import jobs

CSS = """
.live-state { color:var(--ok, #2e7d32); }
pre.job-log { background:var(--card); padding:12px; border-radius:8px; overflow-x:auto; font-size:12px;
              white-space:pre-wrap; overflow-wrap:anywhere; }
"""


def _chats(db: sqlite3.Connection) -> list[tuple[int, str]]:
    return [
        (r[0], r[1] or str(r[0]))
        for r in db.execute(
            "SELECT m.chat_id, c.title FROM messages m LEFT JOIN chats c USING (chat_id) GROUP BY m.chat_id "
            "ORDER BY count(*) DESC"
        )
    ]


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso


def _took(row: sqlite3.Row) -> str:
    try:
        start = datetime.fromisoformat(row["started_at"])
        end = datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else datetime.now(start.tzinfo)
    except (TypeError, ValueError):
        return ""
    seconds = int((end - start).total_seconds())
    return (
        f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
        if seconds >= 3600
        else f"{seconds // 60}:{seconds % 60:02d}"
    )


def _live_view(pid: int | None) -> dict[str, Any] | None:
    """What a run is doing now, as a bar's view ({percent, text}, viewer.progress_view): its earliest step, with the
    steps running beside it in the sentence (D052, D061); None when it has published nothing."""
    from kept.core.progress import live_dir
    from kept.viewer.viewer import progress_view

    if not pid or not live_dir().is_dir():
        return None
    states = []
    for path in live_dir().glob(f"{pid}-*.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if time.time() - state.get("updated", 0) < 6 * 3600:
            states.append(state)
    if not states:
        return None
    states.sort(key=lambda s: (s.get("step") or 99, -s.get("updated", 0)))
    return progress_view({**states[0], "others": states[1:]})


def _state(row: sqlite3.Row, live: bool) -> str:
    if live:
        return "stopping" if row["stop_requested"] else "running"
    code = row["exit_code"]
    return "done" if code == 0 else "stopped" if code == 130 else "ended" if code in (None, -1) else "failed"


def catalog_json(db: sqlite3.Connection) -> dict[str, Any]:
    """Every job the page can start: its parameters (a chat list for the chats ones), what it holds, its power (D132),
    its command; and the background work's level in force."""
    from kept.core import power

    return {
        "level": power.LEVELS[power.level()],
        "jobs": [
            {
                "name": job.name,
                "title": job.title,
                "help": job.help,
                "command": " ".join(job.command),
                "power": job.power,
                "power_mark": power.mark(job.power),
                "holds": [jobs.describe(r) for r in job.holds],
                "chats_required": job.chats_required,
                "params": [
                    {
                        "name": p.name,
                        "label": p.label,
                        "kind": p.kind,
                        "help": p.help,
                        "options": [list(o) for o in p.options],
                    }
                    for p in job.params
                ],
            }
            for job in jobs.JOBS.values()
        ],
        "chats": [[chat_id, title] for chat_id, title in _chats(db)],
    }


def _named(db: sqlite3.Connection, words: list[str], titles: dict[int, str]) -> list[dict[str, str]]:
    """The chats a run's command names (--chat ID), by their names, each a link: its page when kept holds it, else
    All chats filtered to it (the user, on the queue's bare ids: "isn't clear which job")."""
    from urllib.parse import quote

    from kept.core import render, units
    from kept.store import ids, status
    from kept.viewer import viewer

    counts = status.held_counts(db)
    found = []
    for i, word in enumerate(words[:-1]):
        if word != "--chat" or not words[i + 1].lstrip("-").isdigit():
            continue
        chat = int(words[i + 1])
        title = titles.get(chat) or str(chat)
        box = ids.container_of(db, chat)
        held = counts.get(chat, (0, 0))  # what kept holds of it (the user: "also give more information in jobs page")
        row = db.execute(
            "SELECT kind, lists, coalesce(json_extract(raw, '$.last_message.id'), 0), "
            "coalesce(json_extract(raw, '$.last_message.date'), 0) FROM chats WHERE chat_id = ?",
            (chat,),
        ).fetchone()
        kind, lists, last_id, last_date = row if row else ("", "[]", 0, 0)
        about = []
        if held[0]:
            about.append(f"{units.short(held[0])} messages in kept")
        elif kind in ("channel", "supergroup") and last_id:
            about.append(f"~{units.short(last_id >> 20)} messages")  # its last message's number: about all ever posted
        if last_date:
            about.append(f"last {render.when(last_date)[:10]}")
        place = viewer.telegram_place(chat, kind, json.loads(lists or "[]"), bool(held[0]), titles.get(chat) or "")
        about.append({"active": "", "archived": "Telegram's Archived", "deleted": "deleted in Telegram",
                      "none": "not in your Telegram", "gone": "account deleted"}.get(place, ""))  # fmt: skip
        found.append(
            {
                "title": title,
                "href": f"/chat/{box}" if held[0] and box is not None else f"/chats?q={quote(title.lower())}",
                "about": " · ".join(a for a in about if a),
            }
        )
    return found


def state_json(db: sqlite3.Connection) -> dict[str, Any]:
    """The runs (running first in the list's own order: newest first, the last 30) and the schedules."""
    from kept.runs import scheduler

    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    runs = []
    for row in db.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 30").fetchall():
        live = row["finished_at"] is None and jobs.alive(row["pid"], row["started_at"])
        job = jobs.JOBS.get(row["job"])
        runs.append(
            {
                "id": row["id"],
                "job": row["job"],
                "title": job.title if job else row["job"],
                "argv": " ".join(json.loads(row["argv"])[1:]) if row["argv"] else "",
                "chats": _named(db, json.loads(row["argv"] or "[]"), titles),
                "how": row["how"],
                "started": _when(row["started_at"]),
                "took": _took(row),
                "state": _state(row, live),
                "code": row["exit_code"],
                "progress": _live_view(row["pid"]) if live else None,
                "log": bool(row["log"]),
            }
        )
    schedules = []
    try:
        rows = scheduler.listed(db)
    except sqlite3.Error:
        rows = []
    for row in rows:
        job = jobs.JOBS.get(row["job"])
        every = row["every_minutes"]
        try:
            argv = " ".join(job.argv(json.loads(row["params"] or "{}"))) if job else row["job"]
        except ValueError:
            argv = row["job"]
        schedules.append(
            {
                "id": row["id"],
                "title": job.title if job else row["job"],
                "argv": argv,
                "every": (
                    f"every {every // 60} h" + (f" {every % 60} min" if every % 60 else "")
                    if every >= 60
                    else f"every {every} min"
                ),
                "last": _when(row["last_run_at"]) or "never",
                "next": _when(row["next_run_at"]) if row["enabled"] else "off",
                "enabled": bool(row["enabled"]),
            }
        )
    queue = []
    for position, row in enumerate(jobs.queued(db), 1):  # waiting for a resource another run holds (D081)
        job = jobs.JOBS.get(row["job"])
        try:
            argv = " ".join(job.argv(json.loads(row["params"]))) if job else row["job"]
        except ValueError:
            argv = row["job"]
        queue.append(
            {
                "id": row["id"],
                "position": position,
                "title": job.title if job else row["job"],
                "argv": argv,
                "chats": _named(db, argv.split(), titles),
                "how": row["how"],
                "queued": _when(row["queued_at"]),
                "waits_for": (jobs.held(job, row["how"]) or ", ".join(jobs.describe(h) for h in job.holds))
                if job
                else "",
            }
        )
    return {
        "runs": runs,
        "schedules": schedules,
        "queue": queue,
        "paused": jobs.paused(),
        "turns": jobs.turns(titles.get),  # who holds Telegram's session, a chat, the index, a card (D164)
        "running": bool(queue) or any(r["state"] in ("running", "stopping") for r in runs),
    }


def page_html(db: sqlite3.Connection) -> str:
    """The page: the component; it reads /api/jobs and /api/jobs/state."""
    return (
        "<style>body:has(kept-jobs) main { max-width:1140px; }</style>"
        '<h1>Jobs</h1><p class="muted">Every job here runs the same command as the command line, and every run '
        "from either shows in Runs and queue.</p><kept-jobs></kept-jobs>"
        '<script type="module" src="/static/components/jobs.js"></script>'
    )


def log_html(db: sqlite3.Connection, run: int) -> str | None:
    row = db.execute("SELECT * FROM job_runs WHERE id = ?", (run,)).fetchone()
    if row is None:
        return None
    view = {"text": jobs.tail(row["log"]) if row["log"] else "", "running": not row["finished_at"]}
    # while the run goes on, the page follows its log (<kept-run-log>: every 3 s, at its end when the reader was)
    return (
        f'<style>{CSS}</style><a class="back" href="/jobs">← Jobs</a><h1>Run {run}: {esc(row["job"])}</h1>'
        f'<kept-run-log run="{run}" started="{esc(_when(row["started_at"]))}" '
        f'data-view="{esc(json.dumps(view, ensure_ascii=False))}"></kept-run-log>'
        f'<script type="module" src="/static/components/run-log.js"></script>'
    )


def log_json(db: sqlite3.Connection, run: int) -> dict[str, Any] | None:
    """The log page's refresh: the end of the log, and whether the run goes on."""
    row = db.execute("SELECT log, finished_at, pid, started_at FROM job_runs WHERE id = ?", (run,)).fetchone()
    if row is None:
        return None
    return {
        "text": jobs.tail(row["log"]) if row["log"] else "",
        "running": not row["finished_at"] and jobs.alive(row["pid"], row["started_at"]),
    }


def start_request(values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The job and values of a start request, checked."""
    name = str(values.get("job") or "")
    given = values.get("values") or {}
    if not isinstance(given, dict):
        raise ValueError("values must be an object")
    return name, given
