"""Limits (D118; the user: "some kind of semaphore registration so jobs or actions will limit themselves"): one
registry of the named resources kept's work shares, and one way to take them.

- **Declared by the modules** (D101): a manifest's `limits`, and its engines' (D068), by name: how many at once
  (`slots`), the pause between two starts (`every`), a cap no setting passes (`most`: Telegram's session is one, its
  database opens once), and the module's own setting that sizes it (Q135: `setting`, "section.field" of a whole
  number the module publishes, drawn by the settings page). A name nobody declares allows one.
- **Taken where the resource is used**, not by each caller: opening Telegram's session takes `source:telegram` for as
  long as it is open, whoever opens it (a job, a command in a terminal, the settings page's mirror Test).
- **Read or write** (D150; the user: "you should not lock a resource you are not writing", "let's distinguish read
  and write locks"): a name taken to write is had alone (or by `slots` writers), one taken to read is shared by every
  reader; a reader waits for a writer holding it or waiting ahead of it, so writers are not starved. One run (or one
  process outside a job) never waits for itself, but for its own second writer: a sync's steps read the chat its
  downloads write.
- **Held only while used** (D150): a job counts as holding the names it declares (`Job.holds`) only until its process
  takes them itself; once it lets go of one (Telegram's session closed, its offline steps going on) it holds it no
  more, and the queue starts the next.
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
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config, filelock, registry, waiting

if TYPE_CHECKING:  # read where a setting decides, as before
    from kept.core.settings import Settings

log = logging.getLogger("kept.limits")

RUN_ENV = "KEPT_JOB_RUN"  # set by the jobs for their child process: its run's id (runs/jobs.py)
READ, WRITE = "read", "write"  # how a name is taken (D150)
ACTION_WAIT = 30.0  # seconds a page action or a command waits for its turn, then is refused (Q134)
JOB_WAIT = 600.0  # a job's process: the queue started it when the name was free; a page action may hold it
POLL = 1.0  # seconds between two looks while waiting (varied)


# its point (D218): each module's limits, name -> Limit: what its work shares, how many at once (D118)
LIMITS = registry.declare(registry.Point("kept.limits", dict))


@dataclass(frozen=True)
class Limit:
    slots: int = 1  # at once
    every: float = 0.0  # seconds between two starts
    most: int = 0  # no setting passes this (0: no cap)
    setting: str = ""  # "section.field": the module's setting giving `slots` (Q135)


class Busy(Exception):
    """The name stayed taken for the whole wait: the message says who holds it."""


# ---------------------------------------------------------------- what the modules declare


def declared() -> dict[str, Limit]:
    """Every limit the modules declare, by name: their manifests' and their engines' (the strictest when two declare
    one; a setting or a cap is kept from whichever names it)."""
    from kept.steps.modules import ENGINES

    given: list[dict[str, Limit]] = []
    for module in registry.modules():  # each module's own, then its engines', in the build's order
        given += module.contributes.get(LIMITS.id, ())
        given += [getattr(engine, "limits", {}) for engine in module.contributes.get(ENGINES.id, ())]
    found: dict[str, Limit] = {}
    for limits_of in given:
        for name, limit in limits_of.items():
            old = found.get(name)
            found[name] = (
                limit
                if old is None
                else Limit(
                    min(old.slots, limit.slots),
                    max(old.every, limit.every),
                    min(m for m in (old.most, limit.most) if m) if old.most or limit.most else 0,
                    old.setting or limit.setting,
                )
            )
    return found


def slots(name: str, rules: "Settings | None" = None) -> int:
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


def sized(rules: "Settings | None" = None) -> dict[str, Limit]:
    """The declared limits with their slots as in force (the settings read): for the steps' semaphores."""
    return {name: replace(limit, slots=slots(name, rules)) for name, limit in declared().items()}


# ---------------------------------------------------------------- who holds: the record, and the running jobs

_providers: list[Callable[[str], list[dict[str, Any]]]] = []


def held_elsewhere(provider: Callable[[str], list[dict[str, Any]]]) -> None:
    """Holders this record does not list (the running jobs declaring a name): provider(name) -> [{run, pid, what}]."""
    _providers.append(provider)


def _path() -> Path:
    return config.DATA_DIR / "scratch" / "limits.json"


def _locked() -> AbstractContextManager[None]:
    return filelock.locked(_path().with_suffix(".lock"), "the record of limits")


def _alive(entry: dict[str, Any]) -> bool:
    """Its process runs, and started before it held (a number Windows gave again is not it)."""
    from kept.core import processes

    pid = int(entry.get("pid", 0))
    since = entry.get("since")
    return pid == os.getpid() or processes.running(pid, float(since) if isinstance(since, (int, float)) else None)


def _load() -> list[dict[str, Any]]:
    try:
        entries = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict) and _alive(e)]


def _save(entries: list[dict[str, Any]]) -> None:
    path = _path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _run() -> int | None:
    run = os.environ.get(RUN_ENV, "")
    return int(run) if run.isdigit() else None


def who() -> str:
    """This process as the others' messages name it: its job's run, or the command typed."""
    import sys

    run = _run()
    return f"run {run}" if run is not None else "kept " + " ".join(sys.argv[1:3]).strip()


def _elsewhere(name: str) -> list[dict[str, Any]]:
    found = []
    for provider in _providers:
        try:
            found += provider(name)
        except Exception as e:  # noqa: BLE001 (a provider failing must not stop a take: it is logged)
            log.warning("limit %s: who else holds it could not be read: %s", name, e)
    return found


def _holders(
    name: str, entries: list[dict[str, Any]], others: list[dict[str, Any]], me: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """The holders of `name`, each once: the record's, then the running jobs not in it. A job whose process is in the
    record for the name (holding, waiting, or done with it) is the record's alone: once it let go, it holds nothing
    (D150). Never `me`, nor `me`'s own run's declaration."""
    mine = (me or {}).get("id")
    own_run = (me or {}).get("run")
    held = [e for e in entries if e["name"] == name and e["state"] == "holds" and e["id"] != mine]
    runs = {e.get("run") for e in entries if e["name"] == name and e.get("run") is not None}
    return held + [o for o in others if o.get("run") not in runs and (own_run is None or o.get("run") != own_run)]


def holders(name: str) -> list[dict[str, Any]]:
    """Who holds `name` now: [{what, pid, run, since?, mode}], the record's and the running jobs' (a job's
    declaration is to write)."""
    others = _elsewhere(name)
    with _locked():
        return _holders(name, _load(), others)


def users() -> list[dict[str, Any]]:
    """Who holds and who waits in the record now (for `kept jobs turns` and the Jobs page); not who let go."""
    with _locked():
        return [e for e in _load() if e["state"] != "done"]


def _same(me: dict[str, Any], other: dict[str, Any]) -> bool:
    """One run, or one process outside a job."""
    if me.get("run") is not None:
        return other.get("run") == me["run"]
    return other.get("run") is None and other.get("pid") == me["pid"]


def _blocks(me: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether `other` (holding, or waiting ahead) keeps `me` out: two readers share; one run never keeps itself out
    but for a second writer (D150)."""
    both_write = me.get("mode", WRITE) == WRITE and other.get("mode", WRITE) == WRITE
    if _same(me, other):
        return both_write
    return me.get("mode", WRITE) == WRITE or other.get("mode", WRITE) == WRITE


def _blocker(
    entries: list[dict[str, Any]], others: list[dict[str, Any]], me: dict[str, Any], count: int
) -> dict | None:
    """Why `me` cannot hold now, naming the first in its way: for a reader, a writer holding or waiting ahead; for a
    writer, any reader holding, or the `count` slots full (or filled by those waiting ahead)."""
    held = [h for h in _holders(me["name"], entries, others, me) if _blocks(me, h)]
    ahead = [
        e
        for e in entries
        if e["name"] == me["name"]
        and e["state"] == "waits"
        and e["id"] != me["id"]
        and (e["since"], e["id"]) < (me["since"], me["id"])
        and _blocks(me, e)
    ]
    if me.get("mode", WRITE) == READ:
        return next(iter(held + ahead), None)
    readers = [h for h in held if h.get("mode", WRITE) == READ]
    if readers:
        return readers[0]
    if count - len(held) > len(ahead):
        return None
    return held[0] if held else ahead[0]


class Hold:
    """A name taken: release it (or leave the `with`); a process that ends without releasing is dropped."""

    def __init__(self, entry: dict[str, Any]) -> None:
        self.entry = entry
        self._released = False

    def release(self) -> None:
        """Let go. A job's process leaves a mark that it is done with the name (D150): the queue no longer counts its
        run as holding what the job declares."""
        if self._released:
            return
        self._released = True
        me = self.entry
        with _locked():
            kept = [
                e
                for e in _load()
                if e["id"] != me["id"]
                and not (e["state"] == "done" and e["name"] == me["name"] and e.get("run") == me.get("run"))
            ]
            if me.get("run") is not None:
                kept.append({**me, "id": uuid.uuid4().hex, "state": "done", "since": time.time()})
            _save(kept)

    def __enter__(self) -> "Hold":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def take(
    name: str, what: str, wait: float | None = None, stop: threading.Event | None = None, mode: str = WRITE
) -> Hold:
    """Wait for a turn at `name` (`what` says who asks, for the others' messages), to read or to write it (D150);
    Busy after `wait` seconds (by default JOB_WAIT in a job's process, else ACTION_WAIT; 0: only if free now) or
    when `stop` is set, naming who holds it."""
    if mode not in (READ, WRITE):
        raise ValueError(f"a limit is taken to read or to write, not {mode!r}")
    run = _run()
    wait = wait if wait is not None else (JOB_WAIT if run is not None else ACTION_WAIT)
    me = {
        "id": uuid.uuid4().hex,
        "pid": os.getpid(),
        "run": run,
        "name": name,
        "what": what,
        "state": "waits",
        "since": time.time(),
        "mode": mode,
    }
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
            why = (
                f"{blocker['what']} {'holds' if blocker.get('state', 'holds') == 'holds' else 'is ahead for'} "
                f"{name}{' (reading it)' if blocker.get('mode', WRITE) == READ else ''}"
            )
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
