"""Progress of long runs, to the terminal and the log: count, rate, time left, and named counters.

A line every `every_seconds` (not per item), plus a final line. Clock injectable for tests. Every figure reads
number first, as in a sentence: "Made-up chat media: 850 of 3,404 files (25%) · 18/min · about 2:10:00 left ·
847 stored, 3 failed, 4.2 GB". The counter `bytes` is shown as a size.

With a `phase` ("downloading files"), the state is also published for the viewer's progress bars: a small JSON file
per Progress, output/live/<pid>-<n>.json, rewritten at most every LIVE_EVERY seconds and removed at the end. A file not
rewritten for a minute (a process that died) is ignored by the viewer.
"""

import contextlib
import itertools
import json
import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kept.core import processes, registry

log = logging.getLogger("kept.progress")


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _size(n: float) -> str:
    from kept.core.units import size

    return size(n)


def _rate(per_second: float) -> str:
    """Slow runs (a file every few seconds) read better per minute: "18/min", not "0.3/s"."""
    return f"{per_second:.1f}/s" if per_second >= 1 else f"{per_second * 60:.0f}/min"


def _counter(name: str, count: int) -> str:
    return _size(count) if name == "bytes" else f"{count:,} {name.replace('_', ' ')}"


LIVE_EVERY = 2.0  # seconds between rewrites of the live file
STEPS: list[str] = []  # the running sync's steps in order (set by sync_chat): the live state says "step 2 of 4"

# The whole program of a run, as a washing machine shows it: every stage in order, each done, running, waiting, or
# off (with why). A stage is named by the start of its steps' phases ("transcribing" for "transcribing videos"); the
# modules provide them (registry.Stage, D212).


# its point (D212, D218): the modules' stages, by their place on the strip
STAGES = registry.declare(registry.Point("kept.stages", registry.Stage, order=lambda stage: stage.order))


def every_stage() -> "list[registry.Stage]":
    """Every module's stage, in its order on the strip."""
    return registry.contributions(STAGES)


def stages() -> tuple[str, ...]:
    """Every stage's name, in its order on the strip."""
    return tuple(s.name for s in every_stage())


def stage_looks() -> dict[str, dict[str, str]]:
    """How each stage looks, for the pages (the strip's pictograms and names)."""
    return {s.name: {"icon": s.icon, "short": s.short, "long": s.long, "nudge": s.nudge} for s in every_stage()}


OFF: dict[str, str] = {}  # the stages not run this time -> why
HELD: dict[str, str] = {}  # the stages whose work something other than the user holds (the disk's floor) -> why
_RUNNING: Counter[str] = Counter()  # phases published now (steps run at once, D061)
_DONE: set[str] = set()  # phases finished, or ended with nothing to do
_SEEN: set[str] = set()  # phases that published in this run: one not running now sleeps, it is not blocked
# a stage's own figures and state, from the part of the run that owns it (the background run's tracks, D197):
# {mode: running | blocked | sleeping | done, done, total, unit, left, detail}
_TRACKS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def step_of(phase: str) -> int:
    """1-based place of a phase among STEPS ("transcribing videos" is the step "transcribing"), 0 when not one."""
    return next((i + 1 for i, step in enumerate(STEPS) if phase.startswith(step)), 0)


_pinned = False  # a run of several tracks drew its own strip: each chat's plan leaves it alone (D195)


def pin(steps: list[str], off: dict[str, str] | None = None, held: dict[str, str] | None = None) -> None:
    """One strip for a run whose tracks go at once (the background run's messages, links and files, D195): each
    chat's sync would plan its own, and three at once redrew it over each other. `unpin` ends it."""
    global _pinned
    plan(steps, off, held)
    with _LOCK:
        _pinned = True


def pinned() -> bool:
    with _LOCK:
        return _pinned


def unpin() -> None:
    global _pinned
    with _LOCK:
        _pinned = False
    plan([])


def plan(steps: list[str], off: dict[str, str] | None = None, held: dict[str, str] | None = None) -> None:
    """A run's program: the stages it runs, in order, and the ones it does not, with why, and the ones held (not by
    the user: the disk's floor), with why; [] ends it. Left alone while a strip is pinned."""
    with _LOCK:
        if _pinned:
            return
        STEPS[:] = steps
        OFF.clear()
        OFF.update(off or {})
        HELD.clear()
        HELD.update(held or {})
        _RUNNING.clear()
        _DONE.clear()
        _SEEN.clear()
        _TRACKS.clear()


def track(stage: str, **figures: Any) -> None:
    """A stage's own figures, from the part of the run that owns it (D197: under its circle how much is left, in its
    tip whether it runs, is blocked or sleeps, and how far): mode, done, total, unit, left, detail."""
    with _LOCK:
        _TRACKS.setdefault(stage, {}).update(figures)


def drop(stage: str, why: str) -> None:
    """A planned stage that turns out not to run (its engine cannot run here, say); not on a pinned strip."""
    with _LOCK:
        if _pinned:
            return
        if stage in STEPS:
            STEPS.remove(stage)
            OFF[stage] = why


def mark_done(phase: str, pinned: bool = False) -> None:
    """A step ended (with or without work): its stage shows done once no phase of it runs. While a strip is pinned,
    only its own run says so (`pinned`): one chat's reading done is not the track's."""
    with _LOCK:
        if _pinned and not pinned and any(phase.startswith(stage) for stage in _TRACKS):
            return  # a track's stage: its own run says when it is done
        _DONE.add(phase)


def pipeline() -> list[dict[str, str]] | None:
    """The program as the viewer draws it: [{stage, state, why, and its own figures}], or None outside a planned
    run. The state: running, done, sleeping (it ran in this run, and waits for its next turn), waiting (not yet),
    off; a track's own mode first (D197)."""
    every = stages()  # read before the lock: loading the modules may report progress
    with _LOCK:
        if not STEPS:
            return None
        found = []
        for stage in every:
            if stage in STEPS:
                state = (
                    "running"
                    if any(p.startswith(stage) for p in +_RUNNING)
                    else "done"
                    if any(p.startswith(stage) for p in _DONE)
                    else "sleeping"
                    if any(p.startswith(stage) for p in _SEEN)
                    else "waiting"
                )
                own = dict(_TRACKS.get(stage) or {})
                mode = own.pop("mode", None) or state
                if stage in HELD and mode != "running":  # it has work and something holds it (not its turn)
                    found.append({"stage": stage, **own, "state": "held", "why": HELD[stage]})
                    continue
                found.append({"stage": stage, "why": "", **own, "state": mode})
            elif stage in HELD:
                found.append({"stage": stage, "state": "held", "why": HELD[stage]})
            elif stage in OFF:
                found.append({"stage": stage, "state": "off", "why": OFF[stage]})
        return found


_LIVE_NUMBERS = itertools.count(1)


def live_dir() -> Path:
    from kept.core import config

    return config.scratch_dir() / "live"


LIVE_STALE = 60  # seconds: a live file this old counts only while its process still runs (asked of Windows)
LIVE_OLDEST = 6 * 3600  # seconds: older than this it never counts (the process id may belong to another program now)


def live_states() -> dict[int | None, dict[str, Any]]:
    """What running syncs and commands are doing right now (the Status page, the status bar, `kept status`) (output/live/<pid>-<n>.json, one per running step, written
    by progress.Progress): chat id (None: a run over all chats) -> its main state, with the chat's other steps
    running at the same time under "others" (D061). The main one is a step with work left: the earliest step of the
    run, else the newest. A step that caught up with what came before it (the search index, 17 of 17, waiting for
    the picture reader's text) stood for a whole run at 100% (2026-12-17)."""
    found: dict[int | None, list[dict[str, Any]]] = {}
    folder = live_dir()
    if not folder.is_dir():
        return {}
    now = time.time()
    for path in folder.glob("*.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # being replaced right now: the next poll reads it
        age = now - state.get("updated", 0)
        # a step can stand still for minutes (links waiting on a site, a long Whisper batch): its file still counts
        # while the process runs; a process that stopped without removing its file is left out
        if age > LIVE_OLDEST or (age > LIVE_STALE and not processes.running(int(state.get("pid") or 0))):
            # its process is gone (a crash, a kill): read on every poll otherwise (25 such files, 2026-12-17)
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
            continue
        found.setdefault(state.get("chat_id"), []).append(state)
    main: dict[int | None, dict[str, Any]] = {}
    for key, states in found.items():
        states.sort(key=lambda s: (_caught_up(s), s.get("step") or 99, -s.get("updated", 0)))
        main[key] = {**states[0], "others": states[1:]}
    return main


def _caught_up(state: dict[str, Any]) -> bool:
    """A step that did all it has been given so far (it may get more)."""
    total = state.get("total")
    return bool(total) and (state.get("done") or 0) >= total


class Progress:
    def __init__(
        self,
        label: str,
        total: int | None = None,
        unit: str = "messages",
        every_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger = log,
        phase: str = "",
        chat_id: int | None = None,
        total_bytes: int = 0,
    ) -> None:
        self.label, self.total, self.unit = label, total, unit
        self.every_seconds, self.clock, self.logger = every_seconds, clock, logger
        self.phase, self.chat_id, self.total_bytes = phase, chat_id, total_bytes
        self.done = 0
        self.live_name = f"{os.getpid()}-{next(_LIVE_NUMBERS)}"  # one file per Progress: steps run at once
        self.counters: Counter[str] = Counter()
        self.started = self.last_report = clock()
        # the seconds it has worked, when its owner knows them (a step that waits for the graphics card): its pace
        # and the time left come from them, not from the clock. 39 hours left at 0/min, 4 pictures a minute in fact:
        # six hours of waiting for the card were counted as work (2026-12-22)
        self.worked: float | None = None
        self.last_published = float("-inf")
        self.current: dict | None = None  # the file being downloaded: what, got, of (bytes)
        self.activity = ""
        self.mode = ""  # "blocked": waits for the card or a lock; "sleeping": rests a turn (D194, D197)
        # for the live bar only (the terminal line keeps exact figures): an expected total when `total` is unknown,
        # or how far through, 0..1, when even that is unknown
        self.estimate: int = 0
        self.fraction: float | None = None
        self.fraction_from: float | None = None  # the fraction when this run began measuring: its pace is the gain
        self.reached = ""  # how far back a reading has got ("2024-06-03"), said when there is no fraction to show
        # what was done before this run (the chat's files already stored): the bar counts against the whole chat,
        # the time left from this run's pace alone
        self.earlier: dict[str, Any] = {}  # {done, bytes: counts; of: what they are of, "this chat"}
        # the stage's ring (Q118): messages whose part of this stage is done, of those that need it, 0..1
        self.share: float | None = None
        # a step over every chat (D201): the items each chat still has, and the chats of the batch at work now, so
        # each chat's card says what this step does for it, not for the whole run (Q197)
        self.chats: dict[int, int] | None = None  # None: not known (a step of one chat, or one that cannot tell)
        self.on: list[int] = []
        self.publish()

    def doing(self, activity: str) -> None:
        """What the step is busy with between its counted items ("checking links: message 3 of 50 of this page"):
        shown under the bar, and it keeps the live file fresh while the count stands still."""
        self.activity = activity
        if self.clock() - self.last_published >= LIVE_EVERY:
            self.publish()

    def current_file(self, what: str, got: int, of: int) -> None:
        """Part of one file arrived: the live state shows it (published at most every LIVE_EVERY seconds)."""
        self.current = {"what": what, "got": got, "of": of}
        if self.clock() - self.last_published >= LIVE_EVERY:
            self.publish()

    def update(self, done: int = 1, **counters: int) -> None:
        self.done += done
        self.counters.update(counters)
        self.current = None
        if self.clock() - self.last_published >= LIVE_EVERY:
            self.publish()
        if self.total and self.done >= self.total:
            return  # finish() prints the final line; no "100% ... 0:00 left" right before it
        if self.clock() - self.last_report >= self.every_seconds:
            self.report()

    def _working(self) -> float:
        """The seconds its pace is measured over: the work's own, or since it began."""
        return self.worked if self.worked is not None else self.clock() - self.started

    def left_seconds(self) -> float | None:
        elapsed = self._working()
        got = self.counters["bytes"] + (self.current["got"] if self.current else 0)
        if self.total_bytes and got and elapsed > 0:  # by bytes: files differ hugely in size
            return max(0.0, (self.total_bytes - got) / (got / elapsed))
        expected = self.total or self.estimate
        if expected and self.done and elapsed > 0:
            return max(0.0, (expected - self.done) / (self.done / elapsed))
        if self.fraction and elapsed > 0:  # a share that may start high (a chat partly archived): its gain's pace
            gain = self.fraction - (self.fraction_from or 0.0)
            return max(0.0, elapsed * (1 - self.fraction) / gain) if gain > 0 else None
        return None

    def publish(self) -> None:
        """The state for the viewer (only with a phase); never stops the run if the file cannot be written."""
        if not self.phase:
            return
        if self.last_published == float("-inf"):
            with _LOCK:
                _RUNNING[self.phase] += 1
                _SEEN.add(self.phase)
        self.last_published = self.clock()
        state = {
            "pid": os.getpid(),
            "updated": time.time(),
            "chat_id": self.chat_id,
            "phase": self.phase,
            "done": self.done,
            "total": self.total,
            "unit": self.unit,
            "bytes": self.counters["bytes"],
            "total_bytes": self.total_bytes,
            "left_seconds": self.left_seconds(),
            "current": self.current,
            "estimate": self.estimate,
            "fraction": self.fraction,
            "reached": self.reached,
            "earlier": self.earlier,
            "share": self.share,
            "step": step_of(self.phase),
            "activity": self.activity,
            "mode": self.mode,  # "" at work, "blocked" waiting for the card, "sleeping" resting a turn (D197)
            "steps": len(STEPS),
            "pipeline": pipeline(),
            "counters": {k: v for k, v in self.counters.items() if k != "bytes"},
            "chats": None if self.chats is None else {str(c): n for c, n in self.chats.items() if n > 0},
            "on": self.on,
        }
        path = live_dir() / f"{self.live_name}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, path)
        except OSError as e:
            log.debug("live progress not written: %s", e)

    def unpublish(self) -> None:
        if not self.phase:
            return
        with _LOCK:
            if _RUNNING[self.phase] > 0:
                _RUNNING[self.phase] -= 1
            _DONE.add(self.phase)
        try:
            (live_dir() / f"{self.live_name}.json").unlink(missing_ok=True)
        except OSError as e:
            log.debug("live progress not removed: %s", e)

    def line(self, final: bool = False) -> str:
        """The line the log and the terminal show: counted as the page counts it (against the whole chat when what
        earlier runs did is known, the bytes beside the files), with the page's estimate (by bytes, when the sizes
        are known). The log said "1,316 of 10,998 files, 9 h left" while the page said "15,462 of 25,158, 17 h
        left" for the same files (2026-12-17)."""
        elapsed = max(self.clock() - self.started, 1e-9)
        rate = self.done / max(self._working(), 1e-9)
        done, total, unit = self.done, self.total, self.unit
        got = self.counters["bytes"] + (self.current["got"] if self.current else 0)
        total_bytes = self.total_bytes
        if self.earlier and total:  # against the whole chat: what was done before this run counts too
            done, total = done + self.earlier.get("done", 0), total + self.earlier.get("done", 0)
            got, total_bytes = got + self.earlier.get("bytes", 0), total_bytes + self.earlier.get("bytes", 0)
            unit = f"{unit} of {self.earlier.get('of', 'this chat')}"
        parts = [f"{self.label}: {done:,}"]
        if total:
            parts[0] += f" of {total:,}"
        parts[0] += f" {unit}"
        if total and not total_bytes:
            parts[0] += f" ({100 * done / total:.0f}%)"
        if total_bytes:
            parts.append(f"{_size(got)} of {_size(total_bytes)} ({min(100.0, 100 * got / total_bytes):.0f}%)")
        parts.append(_rate(rate))
        left = self.left_seconds()
        if final:
            parts.append(f"took {_duration(elapsed)}")
        elif total and left is not None:
            parts.append(f"about {_duration(left)} left")
        if self.counters:
            parts.append(", ".join(_counter(name, count) for name, count in self.counters.items()))
        return " · ".join(parts)

    def report(self) -> None:
        self.logger.info(self.line(), extra={"live": True})  # rewritten in place on a terminal
        self.last_report = self.clock()

    def finish(self) -> None:
        self.logger.info(self.line(final=True))
        self.unpublish()
