"""The Jobs page (D065): start any job as on the command line, follow and stop the runs, read their logs."""

import json
import sqlite3
import time
from datetime import datetime
from typing import Any

from . import jobs, units
from .render import esc

CSS = """
.jobs-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(320px, 1fr)); gap:10px; margin:10px 0 24px; }
.job-card { background:var(--card); border-radius:10px; padding:12px 14px; display:flex; flex-direction:column; gap:8px; }
.job-card h3 { margin:0; font-size:15px; }
.job-card .help { color:var(--muted); font-size:13px; }
.job-card .tg { font-size:11px; color:var(--warn); border:1px solid var(--warn); border-radius:8px; padding:0 6px;
                margin-left:6px; font-weight:400; }
.job-card label { font-size:13px; display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
.job-card select[multiple] { width:100%; min-height:5.5em; }
.job-card button[type=submit] { align-self:flex-start; }
.job-error { color:var(--danger); font-size:13px; }
.runs { width:100%; border-collapse:collapse; font-size:13px; }
.runs td, .runs th { text-align:left; padding:4px 8px; border-bottom:1px solid var(--line); vertical-align:top; }
.runs .live { color:var(--text); }
.run-ok { color:var(--ok); } .run-stopped { color:var(--warn); } .run-failed { color:var(--danger); }
.schedule-row { display:flex; gap:6px; align-items:center; font-size:13px; flex-wrap:wrap; }
.schedule-row input { width:5em; }
pre.job-log { background:var(--card); padding:12px; border-radius:8px; overflow-x:auto; font-size:12px;
              white-space:pre-wrap; overflow-wrap:anywhere; }
"""

SCRIPT = """
// Jobs (D065): a form starts the same command as the command line; Stop asks a run to stop like Ctrl+C.
(() => {
  const token = (document.querySelector('meta[name="tg-token"]') || {}).content || '';
  const post = async (path, body) => {
    const response = await fetch(path, {method: 'POST', body: JSON.stringify(body),
                                        headers: {'Content-Type': 'application/json', 'X-Token': token}});
    const data = await response.json().catch(() => ({}));
    return response.ok ? data : {error: data.error || String(response.status)};
  };
  const refresh = async () => {
    const box = document.getElementById('job-runs');
    if (!box) return;
    try { box.innerHTML = await (await fetch('/jobs?part=runs')).text(); } catch (e) { return; }
    if (box.querySelector('[data-running]')) setTimeout(refresh, 2000);
  };
  const valuesOf = form => {
    const values = {};
    for (const field of form.elements) {
      if (!field.name || field.name === 'every_hours') continue;
      if (field.type === 'checkbox') values[field.name] = field.checked;
      else if (field.multiple) values[field.name] = [...field.selectedOptions].map(o => o.value);
      else values[field.name] = field.value;
    }
    if (values.all_chats) values.chats = 'loaded';
    delete values.all_chats;
    return values;
  };
  document.addEventListener('click', async e => {
    const add = e.target.closest('.schedule-add');
    const toggle = e.target.closest('.schedule-toggle');
    const remove = e.target.closest('.schedule-remove');
    if (!add && !toggle && !remove) return;
    e.preventDefault();
    let data;
    if (add) {
      const form = add.closest('form.job-card');
      const hours = parseFloat(form.querySelector('[name=every_hours]').value);
      data = await post('/api/schedules/add', {job: form.dataset.job, values: valuesOf(form),
                                               every_minutes: Math.round(hours * 60)});
      form.querySelector('.job-error').textContent = data.error ? '\u26a0 ' + data.error : '';
    } else {
      const button = toggle || remove;
      data = await post('/api/schedules/' + (toggle ? 'toggle' : 'remove'), {id: +button.dataset.id});
    }
    if (!data.error) location.reload();
  });
  document.addEventListener('submit', async e => {
    const form = e.target.closest('form.job-card');
    if (!form) return;
    e.preventDefault();
    const values = valuesOf(form);
    const error = form.querySelector('.job-error');
    const data = await post('/api/jobs/start', {job: form.dataset.job, values});
    error.textContent = data.error ? '\\u26a0 ' + data.error : '';
    if (!data.error) refresh();
  });
  document.addEventListener('click', async e => {
    const button = e.target.closest('.run-stop');
    if (!button) return;
    const data = await post('/api/jobs/stop', {run: +button.dataset.run});
    button.textContent = data.error ? '\\u26a0 ' + data.error : (data.message || 'stopping');
    button.disabled = true;
  });
  if (document.querySelector('#job-runs [data-running]')) setTimeout(refresh, 2000);
})();
"""


def _chats(db: sqlite3.Connection) -> list[tuple[int, str]]:
    return [(r[0], r[1] or str(r[0])) for r in db.execute(
        "SELECT m.chat_id, c.title FROM messages m LEFT JOIN chats c USING (chat_id) GROUP BY m.chat_id "
        "ORDER BY count(*) DESC")]


def _field(job: jobs.Job, param: jobs.Param, chats: list[tuple[int, str]]) -> str:
    tip = f' title="{esc(param.help)}"' if param.help else ""
    if param.kind == "chats":
        options = "".join(f'<option value="{chat_id}">{esc(title)}</option>' for chat_id, title in chats)
        every = ('<label><input type="checkbox" name="all_chats"> all archived chats</label>'
                 if job.chats_required else "")
        return (f'<label{tip}>{esc(param.label)}<select name="chats" multiple size="4">{options}</select></label>'
                f'{every}')
    if param.kind == "date":
        return f'<label{tip}>{esc(param.label)} <input type="date" name="{esc(param.name)}"></label>'
    if param.kind == "int":
        return f'<label{tip}>{esc(param.label)} <input type="number" min="0" name="{esc(param.name)}"></label>'
    if param.kind == "choice":
        options = "".join(f'<option value="{esc(value)}">{esc(label)}</option>' for value, label in param.options)
        return f'<label{tip}>{esc(param.label)} <select name="{esc(param.name)}">{options}</select></label>'
    return f'<label{tip}><input type="checkbox" name="{esc(param.name)}"> {esc(param.label)}</label>'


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
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else \
        f"{seconds // 60}:{seconds % 60:02d}"


def _live_text(pid: int | None) -> str:
    """What a run is doing now: its live progress lines (one per step, D052/D061)."""
    from .progress import live_dir
    from .viewer import progress_view
    if not pid or not live_dir().is_dir():
        return ""
    found = []
    for path in sorted(live_dir().glob(f"{pid}-*.json")):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if time.time() - state.get("updated", 0) < 6 * 3600 and (view := progress_view(state)):
            found.append(view["text"])
    return " · ".join(found)


def runs_html(db: sqlite3.Connection) -> str:
    """The runs: those running first (with what they do and a Stop button), then the last 30."""
    rows = db.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 30").fetchall()
    if not rows:
        return "<p class=muted>No runs yet.</p>"
    lines = []
    for row in rows:
        live = row["finished_at"] is None and jobs.alive(row["pid"])
        job = jobs.JOBS.get(row["job"])
        argv = " ".join(json.loads(row["argv"])[1:]) if row["argv"] else ""
        if live:
            state = (f'<span class="live">running{" · stopping" if row["stop_requested"] else ""}</span>'
                     f'<div class="muted">{esc(_live_text(row["pid"]))}</div>')
            action = ('' if row["stop_requested"] else
                      f'<button type="button" class="run-stop" data-run="{row["id"]}" title="stop after the current '
                      f'step, as Ctrl+C: safe to run again">Stop</button>')
        else:
            code = row["exit_code"]
            state = ('<span class="run-ok">done</span>' if code == 0 else
                     '<span class="run-stopped">stopped</span>' if code == 130 else
                     '<span class="run-failed">ended without saying</span>' if code in (None, -1) else
                     f'<span class="run-failed">failed ({code})</span>')
            action = ""
        log_link = f'<a href="/jobs/{row["id"]}/log">log</a>' if row["log"] else '<span class="muted">kept.log</span>'
        lines.append(f'<tr{" data-running" if live else ""}><td>{esc(job.title if job else row["job"])}'
                     f'<div class="muted">{esc(argv)}</div></td><td>{esc(row["how"])}</td>'
                     f'<td>{esc(_when(row["started_at"]))}</td><td>{esc(_took(row))}</td><td>{state}</td>'
                     f'<td>{log_link} {action}</td></tr>')
    return ('<table class="runs"><tr><th>job</th><th>started from</th><th>started</th><th>took</th><th>state</th>'
            f'<th></th></tr>{"".join(lines)}</table>')


def page_html(db: sqlite3.Connection) -> str:
    chats = _chats(db)
    cards = []
    for job in jobs.JOBS.values():
        fields = "".join(_field(job, p, chats) for p in job.params)
        badge = "".join(f'<span class="tg" title="holds {esc(jobs.describe(r))}: one run at a time holds it (a '
                        f'source\'s session may ask to unlock its secrets)">{esc(jobs.describe(r))}</span>'
                        for r in job.holds)
        cards.append(f'<form class="job-card" data-job="{esc(job.name)}"><h3>{esc(job.title)}{badge}</h3>'
                     f'<div class="help">{esc(job.help)}</div>{fields}'
                     f'<div class="muted">same as <code>kept {esc(" ".join(job.command))} …</code></div>'
                     f'<button type="submit">Run</button>'
                     f'<div class="schedule-row">or every <input type="number" name="every_hours" min="0.1" step="0.5" '
                     f'value="6"> hours <button type="button" class="schedule-add" title="run it by itself while '
                     f'kept serve runs (missed runs catch up at the next start)">Schedule</button></div>'
                     f'<div class="job-error"></div></form>')
    return (f'<style>{CSS}</style><h1>Jobs</h1><p class="muted">Every job here runs the same command as the command '
            f'line, and every run from either shows below.</p><div class="jobs-grid">{"".join(cards)}</div>'
            f'<h2>Schedules</h2>{schedules_html(db)}'
            f'<h2>Runs</h2><div id="job-runs">{runs_html(db)}</div><script>{SCRIPT}</script>')


def schedules_html(db: sqlite3.Connection) -> str:
    """The schedules: what, how often, last and next run, on or off. They run only while `kept serve` runs."""
    from . import scheduler
    try:
        rows = scheduler.listed(db)
    except sqlite3.Error:  # an archive from before migration 31
        return "<p class=muted>No schedules yet.</p>"
    if not rows:
        return ("<p class=muted>No schedules yet: give a job an interval above and press Schedule. Scheduled jobs run "
                "while <code>kept serve</code> runs.</p>")
    lines = []
    for row in rows:
        job = jobs.JOBS.get(row["job"])
        every = row["every_minutes"]
        how_often = f"every {every // 60} h" + (f" {every % 60} min" if every % 60 else "") if every >= 60 else f"every {every} min"
        params = json.loads(row["params"] or "{}")
        try:
            argv = " ".join(job.argv(params)) if job else row["job"]
        except ValueError:
            argv = row["job"]
        lines.append(f'<tr><td>{esc(job.title if job else row["job"])}<div class="muted">{esc(argv)}</div></td>'
                     f'<td>{esc(how_often)}</td><td>{esc(_when(row["last_run_at"])) or "never"}</td>'
                     f'<td>{esc(_when(row["next_run_at"])) if row["enabled"] else "off"}</td>'
                     f'<td><button type="button" class="schedule-toggle" data-id="{row["id"]}">'
                     f'{"Turn off" if row["enabled"] else "Turn on"}</button> <button type="button" '
                     f'class="schedule-remove" data-id="{row["id"]}">Remove</button></td></tr>')
    return ('<p class=muted>They run while <code>kept serve</code> runs; a run missed while it was off '
            'runs at the next start.</p><table class="runs"><tr><th>job</th><th>how often</th><th>last run</th>'
            f'<th>next run</th><th></th></tr>{"".join(lines)}</table>')


def log_html(db: sqlite3.Connection, run: int) -> str | None:
    row = db.execute("SELECT * FROM job_runs WHERE id = ?", (run,)).fetchone()
    if row is None:
        return None
    text = jobs.tail(row["log"]) if row["log"] else ""
    size = units.size(len(text.encode("utf-8")))
    return (f'<style>{CSS}</style><a class="back" href="/jobs">← Jobs</a><h1>Run {run}: {esc(row["job"])}</h1>'
            f'<p class="muted">{esc(_when(row["started_at"]))} · the last 200 lines ({size})</p>'
            f'<pre class="job-log">{esc(text) or "(empty)"}</pre>')


def start_request(values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The job and values of a start request, checked."""
    name = str(values.get("job") or "")
    given = values.get("values") or {}
    if not isinstance(given, dict):
        raise ValueError("values must be an object")
    return name, given
