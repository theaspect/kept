"""Limits (D118; the user: "some kind of semaphore registration so jobs or actions will limit themselves"): one
registry of the named resources kept's work shares, and one way to take them.

- **Declared by the modules** (D101): a manifest's `limits`, and its engines' (D068), by name: how many at once
  (`slots`), the pause between two starts (`every`), a cap no setting passes (`most`: Telegram's session is one, its
  database opens once), and the module's own setting that sizes it (Q135: `setting`, "section.field" of a whole
  number the module publishes, drawn by the settings page). A name nobody declares allows one.
- **Taken where the resource is used**, not by each caller: opening Telegram's session takes `source:telegram` for as
  long as it is open, whoever opens it (a job, a command in a terminal, the settings page's mirror Test).
- **Across processes:** who holds and who waits is a record in the data folder's rebuildable/ (`limits.json`, changed
  under a lock file; an entry whose process is gone is dropped), counted together with the running jobs that declare
  the name (`Job.holds`, given by `held_elsewhere`), each holder once. First come, first served.
- **Every wait ends** (D110, Q134): an action waits ACTION_WAIT, a job's process JOB_WAIT, then is refused (`Busy`)
  saying who holds it; the pause between two looks is varied.
- Within one process the steps' runner keeps its semaphores (pipeline.Resources), sized by `sized()`. Graphics cards
  are shared by their memory, not by a count: steps/gpu.py's leases, not here.
"""

import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from kept.core import config, filelock, waiting

log = logging.getLogger("kept.limits")

RUN_ENV = "KEPT_JOB_RUN"  # set by the jobs for their child process: its run's id (runs/jobs.py)
ACTION_WAIT = 30.0        # seconds a page action or a command waits for its turn, then is refused (Q134)
JOB_WAIT = 600.0          # a job's process: the queue started it when the name was free; a page action may hold it
POLL = 1.0                # seconds between two looks while waiting (varied)


@dataclass(frozen=True)
class Limit:
    slots: int = 1          # at once
    every: float = 0.0      # seconds between two starts
    most: int = 0           # no setting passes this (0: no cap)
    setting: str = ""       # "section.field": the module's setting giving `slots` (Q135)


class Busy(Exception):
    """The name stayed taken for the whole wait: the message says who holds it."""


# ---------------------------------------------------------------- what the modules declare

def declared() -> dict[str, Limit]:
    """Every limit the modules declare, by name: their manifests' and their engines' (the strictest when two declare
    one; a setting or a cap is kept from whichever names it)."""
    from kept.core import registry
    found: dict[str, Limit] = {}
    for module in registry.modules():
        given = [module.limits] + [getattr(engine, "limits", {}) for engine in module.engines]
        for limits_of in given:
            for name, limit in limits_of.items():
                old = found.get(name)
                found[name] = limit if old is None else Limit(
                    min(old.slots, limit.slots), max(old.every, limit.every),
                    min(m for m in (old.most, limit.most) if m) if old.most or limit.most else 0,
                    old.setting or limit.setting)
    return found


def slots(name: str, rules=None) -> int:
    """How many may hold `name` at once: the module's setting when it names one (Q135), else its declaration,
    within its cap; 1 for a name nobody declares."""
    limit = declared().get(name)
    if limit is None:
        return 1
    count = limit.slots
    if limit.setting:
        section, _, key = limit.setting.partition(".")
        try:
            if rules is None:
                from kept.core import settings
                rules = settings.load()
            count = int(getattr(getattr(rules, section), key))
        except (AttributeError, TypeError, ValueError) as e:
            log.warning("limit %s: its setting %s could not be read (%s): %d at once", name, limit.setting, e, count)
    return max(1, min(count, limit.most) if limit.most else count)


def sized(rules=None) -> dict[str, Limit]:
    """The declared limits with their slots as in force (the settings read): for the steps' semaphores."""
    return {name: replace(limit, slots=slots(name, rules)) for name, limit in declared().items()}


# ---------------------------------------------------------------- who holds: the record, and the running jobs

_providers: list[Callable[[str], list[dict[str, Any]]]] = []


def held_elsewhere(provider: Callable[[str], list[dict[str, Any]]]) -> None:
    """Holders this record does not list (the running jobs declaring a name): provider(name) -> [{run, pid, what}]."""
    _providers.append(provider)


def _path() -> Path:
    return config.DATA_DIR / "rebuildable" / "limits.json"


def _locked():
    return filelock.locked(_path().with_suffix(".lock"), "the record of limits")


def _alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    from kept.runs import jobs
    return jobs.alive(pid)


def _load() -> list[dict[str, Any]]:
    try:
        entries = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict) and _alive(int(e.get("pid", 0)))]


def _save(entries: list[dict[str, Any]]) -> None:
    path = _path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _run() -> int | None:
    run = os.environ.get(RUN_ENV, "")
    return int(run) if run.isdigit() else None


def _elsewhere(name: str) -> list[dict[str, Any]]:
    found = []
    for provider in _providers:
        try:
            found += provider(name)
        except Exception as e:  # noqa: BLE001 (a provider failing must not stop a take: it is logged)
            log.warning("limit %s: who else holds it could not be read: %s", name, e)
    return found


def _holders(name: str, entries: list[dict[str, Any]], others: list[dict[str, Any]],
             me: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The holders of `name`, each once: the record's, then the running jobs not in it (a job's process that took
    the name is in both). Never `me`, nor `me`'s own run."""
    mine = (me or {}).get("id")
    own_run = (me or {}).get("run")
    held = [e for e in entries if e["name"] == name and e["state"] == "holds" and e["id"] != mine]
    runs = {e.get("run") for e in held if e.get("run") is not None}
    return held + [o for o in others if o.get("run") not in runs and (own_run is None or o.get("run") != own_run)]


def holders(name: str) -> list[dict[str, Any]]:
    """Who holds `name` now: [{what, pid, run, since?}], the record's and the running jobs'."""
    others = _elsewhere(name)
    with _locked():
        return _holders(name, _load(), others)


def users() -> list[dict[str, Any]]:
    """Who holds and who waits in the record now (for `kept jobs turns` and the Jobs page)."""
    with _locked():
        return _load()


def _blocker(entries: list[dict[str, Any]], others: list[dict[str, Any]], me: dict[str, Any],
             count: int) -> dict | None:
    """Why `me` cannot hold now: the `count` slots are full (the first holder is named), or waiters ahead of it
    fill what is free (the first of them is named)."""
    held = _holders(me["name"], entries, others, me)
    free = count - len(held)
    ahead = [e for e in entries if e["name"] == me["name"] and e["state"] == "waits" and e["id"] != me["id"]
             and (e["since"], e["id"]) < (me["since"], me["id"])]
    if free > len(ahead):
        return None
    return held[0] if held else ahead[0]


class Hold:
    """A name taken: release it (or leave the `with`); a process that ends without releasing is dropped."""

    def __init__(self, entry: dict[str, Any]):
        self.entry = entry
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        with _locked():
            _save([e for e in _load() if e["id"] != self.entry["id"]])

    def __enter__(self) -> "Hold":
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def take(name: str, what: str, wait: float | None = None, stop: threading.Event | None = None) -> Hold:
    """Wait for a turn at `name` (`what` says who asks, for the others' messages); Busy after `wait` seconds (by
    default JOB_WAIT in a job's process, else ACTION_WAIT) or when `stop` is set, naming who holds it."""
    run = _run()
    wait = wait if wait is not None else (JOB_WAIT if run is not None else ACTION_WAIT)
    me = {"id": uuid.uuid4().hex, "pid": os.getpid(), "run": run, "name": name, "what": what, "state": "waits",
          "since": time.time()}
    deadline = time.monotonic() + wait
    said = ""
    try:
        while True:
            # read before the lock: neither the archive nor the settings are opened while the record is held
            others, count = _elsewhere(name), slots(name)
            with _locked():
                entries = _load()
                if not any(e["id"] == me["id"] for e in entries):
                    entries.append(me)
                blocker = _blocker(entries, others, me, count)
                if blocker is None:
                    me["state"] = "holds"
                    _save([me if e["id"] == me["id"] else e for e in entries])
                    if said:
                        log.info("%s: its turn came", what)
                    return Hold(me)
                _save(entries)
            why = f"{blocker['what']} {'holds' if blocker.get('state', 'holds') == 'holds' else 'is ahead for'} {name}"
            if time.monotonic() >= deadline or (stop is not None and stop.is_set()):
                raise Busy(why)
            if why != said:
                log.info("%s waits: %s", what, why)
                said = why
            pause = waiting.jittered(POLL)
            if stop is not None:
                stop.wait(pause)
            else:
                time.sleep(pause)
    except BaseException:  # refused, stopped, or failed: no waiting entry left behind
        with _locked():
            _save([e for e in _load() if e["id"] != me["id"]])
        raise
