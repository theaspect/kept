"""The runner (D061, specs/20-technical/40-RUNNER.md): steps in parallel, limited by the resources they name.

A step is idempotent: `pending` is a query for what lacks its output, `process` does the heavy work (reading the
database at most), `keep` writes the results briefly. The runner gives each step a thread; a batch holds the step's
resources (`gpu`: one at a time, `cpu`: a few, `net:<host>`: one per host), and every `keep` holds `db.write`. So
what shares no resource runs at once, and no step paces itself.

Across kept's processes (in a job's, D150): a step of one chat reads it (`chat:<id>`, to read) for each batch, and a
step may name what it alone writes (`locks`: the search index); when another run holds it, the step leaves its work
to that run and ends.
"""

import logging
import os
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from kept.core import waiting

if TYPE_CHECKING:
    from kept.core.limits import Hold
    from kept.core.progress import Progress
    from kept.steps.gpu import Lease

log = logging.getLogger("kept.pipeline")


@dataclass(frozen=True)
class Work:
    key: str  # unique within the step: a file's sha256, a document id
    payload: Any = None


def here(db: sqlite3.Connection, work: list[Work]) -> list[Work]:
    """A step's work without the files on another disk that is away now (D256): left for when it answers, never
    tried and failed; the files are keyed by their sha256."""
    from kept.store import otherdisk

    away = otherdisk.away_files(db)
    return [w for w in work if w.key not in away] if away else work


@dataclass
class Done:
    key: str
    result: Any = None
    error: str = ""  # set: the item failed in this run (logged, not kept, tried again next run)


class Step(Protocol):
    # read-only for the runner: a step sets them on its class or in its __init__, as tuples of any length
    @property
    def name(self) -> str: ...
    @property
    def phase(self) -> str: ...
    @property
    def unit(self) -> str: ...
    @property
    def uses(self) -> tuple[str, ...]: ...
    @property
    def batch(self) -> int: ...

    # what it works on and what it makes (D101): it waits for every step or producer whose results match its accepts;
    # `after` (names) may add to that
    @property
    def accepts(self) -> tuple[str, ...]: ...
    @property
    def produces(self) -> tuple[str, ...]: ...

    def pending(self, db: sqlite3.Connection) -> list[Work]: ...
    def process(self, db: sqlite3.Connection, batch: list[Work]) -> list[Done]: ...  # reads only
    def keep(self, db: sqlite3.Connection, done: list[Done]) -> None: ...

    # optional: `locks`, ((name, "read" | "write"), ...) held across kept's processes while the step works (D150);
    # `scope`, "this chat" for a step of one chat: each batch reads `chat:<id>`


class Left(Exception):
    """Another run holds what a step needs (D150): the step leaves its work to that run and ends, not an error."""


def message_share(
    db: sqlite3.Connection, files_sql: str, done_sql: str, args: tuple, chat_id: int | None
) -> float | None:
    """Of the messages with such files (`files_sql`: conditions on `f` and `m`), the share whose every one is done
    (`done_sql`: a condition on `f`) (Q118: the stage's ring counts messages). None when none has such files."""
    chat = " AND f.chat_id = ?" if chat_id is not None else ""
    total, done = db.execute(
        f"SELECT count(*), coalesce(sum(done), 0) FROM (SELECT min(CASE WHEN {done_sql} THEN 1 ELSE 0 END) AS done "
        f"FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' AND {files_sql}{chat} "
        f"GROUP BY f.chat_id, f.message_id)",
        (*args, *([chat_id] if chat_id is not None else [])),
    ).fetchone()
    return done / total if total else None


def file_chats(db: sqlite3.Connection) -> dict[str, int]:
    """Each stored file's chat: the highest on the main page of those it is in (a file in several chats counts there)."""
    from kept.store.chat_settings import home_rank

    rank = home_rank(db)
    last = len(rank)
    found: dict[str, int] = {}
    for sha, chat in db.execute("SELECT sha256, chat_id FROM message_files WHERE status = 'stored'"):
        if sha not in found or rank.get(chat, last) < rank.get(found[sha], last):
            found[sha] = chat
    return found


def in_page_order(
    db: sqlite3.Connection, step: Step, work: list[Work]
) -> tuple[list[Work], Callable[[Work], int | None] | None]:
    """A step's work in the main page's order (D135, the user: "the LLM track should also start from the top chat"):
    the items of the ★ chats from the top first, then the hidden ones', then the rest; a step says each item's chat
    (`chat_of(db)` -> a function of a Work). Within a chat, as the step listed them. A step with passes
    (`pass_of(work)` -> 0, 1…) has each pass in that order, the next after every chat's items of the one before. With that function, or None when
    the step does not say (each chat's card says what the step does for it, D201)."""
    chat_of = getattr(step, "chat_of", None)
    if chat_of is None or not work:
        return work, None
    from kept.store.chat_settings import home_rank, removed

    rank = home_rank(db)
    last = len(rank)
    of = chat_of(db)
    gone = removed(db)  # removed from kept (Q217): its items are not worked on
    if gone:
        work = [w for w in work if of(w) not in gone]
    pass_of = getattr(step, "pass_of", lambda w: 0)  # a step's later pass after all its first one's (Q291: articles)
    return sorted(work, key=lambda w: (pass_of(w), rank.get(of(w), last))), of


def per_chat(work: list[Work], of: Callable[[Work], int | None] | None) -> Counter[int]:
    """How many of these items each chat has (D201); none known without the step's `chat_of`."""
    if of is None:
        return Counter()
    return Counter(chat for chat in map(of, work) if chat is not None)


class Resources:
    """The limiters: a semaphore per resource name, created on first use, sized by the limits the modules declare
    (modules.py, D068): slots at once, and seconds between two starts. Without a declaration: `cpu` allows
    `cpu_slots`, any other name one."""

    def __init__(
        self,
        cpu_slots: int | None = None,
        limits: dict[str, Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cpu_slots = cpu_slots or max(1, (os.cpu_count() or 2) // 2)
        self.limits = dict(limits or {})
        self.clock, self.sleep = clock, sleep
        self._locks: dict[str, threading.Semaphore] = {}
        self._last: dict[str, float] = {}
        self._guard = threading.Lock()

    def _lock(self, name: str) -> threading.Semaphore:
        with self._guard:
            if name not in self._locks:
                limit = self.limits.get(name)
                slots = limit.slots if limit else (self.cpu_slots if name == "cpu" else 1)
                self._locks[name] = threading.Semaphore(max(1, slots))
            return self._locks[name]

    def _pace(self, name: str) -> None:
        limit = self.limits.get(name)
        if not limit or not limit.every:
            return
        with self._guard:
            wait = self._last.get(name, -1e9) + limit.every - self.clock()
            self._last[name] = self.clock() + max(0.0, wait)
        if wait > 0:
            self.sleep(wait)

    LOOK = 5.0  # seconds between two looks for a free slot (varied)
    SAY = 600.0  # a wait this long is logged, and again each time as long again
    GIVE_UP = 3600.0  # then the step gives up: an error in the run's report, not a run that never ends

    def _acquire(self, name: str, lock: threading.Semaphore) -> None:
        started = time.monotonic()
        said = 0.0
        while not lock.acquire(timeout=waiting.jittered(self.LOOK)):
            waited = time.monotonic() - started
            if waited >= self.GIVE_UP:
                raise TimeoutError(f"no free {name} slot within {waited / 60:.0f} minutes")
            if waited - said >= self.SAY:
                log.warning("still waiting for a free %s slot after %.0f minutes", name, waited / 60)
                said = waited

    @contextmanager
    def hold(self, names: Iterable[str]) -> Generator[None]:
        """Hold every named resource, always in the same order (no two steps can wait on each other), each after
        its pause since the last start."""
        with ExitStack() as stack:
            for name in sorted(set(names)):
                lock = self._lock(name)
                self._acquire(name, lock)
                stack.callback(lock.release)
                self._pace(name)
            yield


@dataclass
class _State:
    running: bool = True
    kept: int = 0
    failed: int = 0
    seconds: float = 0.0  # spent processing, and on how many items: the step's pace (the GPU queue's shortest first)
    left: int = 0  # its work not tried yet, as it last looked: a step of a higher rank waits for it (D176)
    resting: bool = False  # gave the card to a model that waited: it asks again after a turn (D194)
    done_for_now: bool = False  # had its turn in this round (Runner.step_limit): its work waits for the next
    items: int = 0


@dataclass
class Report:
    kept: dict[str, int] = field(default_factory=dict)
    failed: dict[str, int] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)  # step -> what stopped it


# Steps take leases across kept's processes (gpu.py, D089): on in a job's process (__main__ records its run), where
# another job may run the same steps; off elsewhere (tests, the viewer), where nothing else competes.
LEASES = False


def use_leases() -> None:
    global LEASES
    LEASES = True


def join(thread: threading.Thread) -> None:
    """Wait for a thread in short waits: Stop (KeyboardInterrupt raised in the main thread, jobs.watch_stop) reaches
    the main thread between two. On Windows a plain join() cannot be interrupted: Stop waited for every step to
    finish, hours with a vision model (D089)."""
    while thread.is_alive():
        thread.join(0.5)


class Runner:
    """Runs steps until none has work left. `connect` opens a database connection for one thread (each step gets
    its own: SQLite connections stay in their thread)."""

    IDLE_WAIT = 5.0  # seconds a step with nothing to do waits for a step it comes after, before looking again

    def __init__(
        self,
        connect: Callable[[], sqlite3.Connection],
        resources: Resources | None = None,
        label: str = "",
        chat_id: int | None = None,
        step_limit: float | None = None,
    ) -> None:
        if resources is None:
            from kept.steps import modules

            resources = Resources(limits=modules.limits())  # the limits the modules declare (D068)
        self.connect, self.resources = connect, resources
        self.label, self.chat_id = label, chat_id
        # seconds of work a step does in this run at most (the background run's rounds, D194: "have an upper limit
        # for each step run during mend"); None: until its work is done
        self.step_limit = step_limit
        self.leases = LEASES
        self._states: dict[str, _State] = {}
        self._produces: dict[str, tuple[str, ...]] = {}  # each step's and producer's result types (D101)
        self._after: dict[str, tuple[str, ...]] = {}  # each step's upstream: whose results it waits for
        self._ranks: dict[str, int] = {}  # each step's rank: a lower one's work goes first (D176)
        self._alongside: set[str] = set()  # steps sharing nothing with the others: no one waits for them (D256)
        self._changed = threading.Condition()
        self._stop = threading.Event()
        self._power_said: set[str] = set()  # the high steps that said they wait for Full power
        self.report = Report()

    def stop(self) -> None:
        """Stop every step after its current batch (Ctrl+C): what was kept stays, the rest waits for the next run."""
        self._stop.set()
        with self._changed:
            self._changed.notify_all()

    # ---- producers outside the runner (a sync's downloads)
    def producer(self, name: str, produces: tuple[str, ...] = ()) -> None:
        """Register a producer that runs elsewhere (a sync's downloads, producing `file:`): the steps accepting what
        it produces, or naming it `after`, keep waiting for work until `finished(name)`."""
        with self._changed:
            self._states[name] = _State()
            self._produces[name] = produces

    def produced(self, name: str) -> None:
        """The outside producer made new input (a file stored): wake the steps waiting on it."""
        with self._changed:
            self._changed.notify_all()

    def finished(self, name: str) -> None:
        with self._changed:
            if name in self._states:
                self._states[name].running = False
            self._changed.notify_all()

    # ---- running
    def run(self, steps: Sequence[Step]) -> Report:
        """Run the steps in parallel until done; returns how many items each kept and how many failed."""
        from kept.core import dataflow

        with self._changed:
            for step in steps:
                self._states[step.name] = _State()
                self._produces[step.name] = getattr(step, "produces", ())
                self._ranks[step.name] = int(getattr(step, "rank", 0))
                if getattr(step, "alongside", False):
                    self._alongside.add(step.name)
            for step in steps:  # by type: whoever makes what it accepts; plus any it names
                typed = dataflow.upstream(getattr(step, "accepts", ()), self._produces, own=step.name)
                self._after[step.name] = tuple(dict.fromkeys((*typed, *getattr(step, "after", ()))))
        threads = [
            threading.Thread(target=self._loop, args=(step,), name=f"step-{step.name}", daemon=True) for step in steps
        ]
        for thread in threads:
            thread.start()
        try:
            for thread in threads:
                join(thread)
        except KeyboardInterrupt:  # Stop: the steps' threads end with the process (their batch is not kept)
            self.stop()
            raise
        return self.report

    @staticmethod
    def _close(step: Step) -> None:
        close = getattr(step, "close", None)
        if close is None:
            return
        try:
            close()
        except Exception:
            log.exception("%s: closing failed", step.name)

    def _take(
        self,
        step: Step,
        db: sqlite3.Connection,
        tried: set[str],
        pending: int = 0,
        progress: "Progress | None" = None,
    ) -> "Lease | None":
        """Wait for the step's lease (gpu.py). None: stopped, nothing left, or left to a run that reads every chat:
        a step of one chat leaves its work to it once its own downloads are done."""
        from kept.steps import gpu

        need = gpu.need_of(step)

        def leave(holder: dict[str, Any]) -> bool:
            if holder["key"] != need.key or holder.get("scope") != "all" or self.chat_id is None:
                return False
            if self._upstream_running(step):
                return False
            log.info(
                "%s: left to %s%s, which reads every chat",
                step.name,
                holder["what"],
                f" (run {holder['run']})" if holder.get("run") else "",
            )
            return True

        def nothing_left() -> bool:
            return not self._upstream_running(step) and not [
                w for w in here(db, step.pending(db)) if w.key not in tried
            ]

        scope = "all" if self.chat_id is None else str(self.chat_id)
        state = self._states[step.name]  # its pace in this run once measured, else what the step expects
        each = state.seconds / state.items if state.items else getattr(step, "seconds_each", 1.0)

        def on_wait(why: str) -> None:  # written at once: doing() writes at most every few seconds
            if progress is None:  # never: passed only with a bar
                return
            progress.activity = f"waits for the card: {why}"
            progress.mode = "blocked"  # its circle says so (D197)
            progress.publish()

        found = gpu.take(
            need,
            scope,
            self._stop,
            leave,
            nothing_left,
            expected=pending * each,
            on_wait=on_wait if progress is not None else None,
        )
        if progress is not None and progress.activity:
            progress.activity = ""  # its turn came
            progress.mode = ""
            progress.publish()
        return found

    def _who(self, step: Step) -> str:
        from kept.core import limits

        return f"{limits.who()} ({getattr(step, 'phase', step.name)})"

    def _locks(self, step: Step) -> "list[Hold]":
        """The step's own names (`locks`), taken with its first work, without waiting: held elsewhere, Left."""
        from kept.core import limits

        held: list[Hold] = []
        try:
            for name, mode in getattr(step, "locks", ()):
                held.append(limits.take(name, self._who(step), wait=0, mode=mode))
        except limits.Busy as e:
            for hold in held:
                hold.release()
            raise Left(f"left to another run: {e}") from None
        return held

    @contextmanager
    def _reading(self, step: Step) -> Generator[None]:
        """A batch of a step of one chat reads it (D150): a sync of that chat in another run writes it, and its own
        steps read what it stores, so this step leaves its work to that run."""
        if not self.leases or self.chat_id is None or getattr(step, "scope", "") != "this chat":
            yield
            return
        from kept.core import limits

        try:
            hold = limits.take(f"chat:{self.chat_id}", self._who(step), wait=0, mode=limits.READ)
        except limits.Busy as e:
            raise Left(f"left to another run: {e}") from None
        with hold:
            yield

    def _progress(self, step: Step, db: sqlite3.Connection, work: list[Work]) -> "Progress":
        """The step's bar, made when it first has work (before it waits for the card: the wait shows on it)."""
        from kept.core.progress import Progress

        progress = Progress(
            f"{self.label} {step.phase}".strip(),
            total=len(work),
            unit=step.unit,
            phase=step.phase,
            chat_id=self.chat_id,
        )
        done_count = getattr(step, "done_count", None)
        if done_count is not None:  # against the whole chat (or archive): what it did before counts
            progress.earlier = {"done": done_count(db) - progress.done, "of": getattr(step, "scope", "this chat")}
        return progress

    def _left(self, state: "_State", left: int) -> None:
        with self._changed:
            if state.left != left:
                state.left = left
                self._changed.notify_all()  # a step waiting for this one may go on

    def _outranked(self, step: Step, lease: "Lease | None" = None) -> str:
        """The step of a lower rank in this run that still has work, which goes first (D176: the search index and
        transcripts before text in pictures and faces, those before X's translations); '' when none. A step within
        its turn on the card keeps it (D194: the search index took the card after every batch of pictures, each
        time a model unloaded and another loaded), and a resting step goes first only once it asks again."""
        if lease is not None and lease.within_turn():
            return ""
        if getattr(step, "alongside", False):  # it shares nothing with the others (the move: D256): never waits
            return ""
        rank = self._ranks.get(step.name, 0)
        with self._changed:
            return next(
                (
                    name
                    for name, other in self._states.items()
                    if other.running
                    and other.left
                    and not other.resting
                    and name not in self._alongside
                    and self._ranks.get(name, 0) < rank
                ),
                "",
            )

    @staticmethod
    def _behind(progress: "Progress", ahead: str) -> None:
        """Blocked behind a step of a lower rank (D176), saying which one, again whenever it changes: written once, it
        said "waits for speech" for minutes after the search index had taken the card (the user, 2026-12-23: "why ocr
        blocked not transcripts running")."""
        why = f"waits for {ahead.replace('_', ' ')}, which goes first"
        if progress.mode == "blocked" and progress.activity == why:
            return
        progress.activity, progress.mode = why, "blocked"
        progress.publish()

    @staticmethod
    def _say_mode(progress: "Progress | None", mode: str) -> None:
        """The step's circle: 'sleeping' while it rests a turn, '' at work (D197)."""
        if progress is None or progress.mode == mode:
            return
        progress.mode = mode
        progress.publish()

    def _rest(self, state: "_State", resting: bool) -> None:
        with self._changed:
            if state.resting != resting:
                state.resting = resting
                self._changed.notify_all()  # a step it outranked may go on

    def _resting(self, state: "_State", until: float, step: Step) -> bool:
        """Whether the step still rests (D194): its turn of rest not over, and what feeds it still at work (when that
        ends, its last round comes at once)."""
        resting = time.monotonic() < until and self._upstream_running(step)
        self._rest(state, resting)
        return resting

    def _upstream_running(self, step: Step) -> bool:
        after = self._after.get(step.name, getattr(step, "after", ()))
        return any(self._states[name].running for name in after if name in self._states)

    def _each_chat(self, progress: "Progress", work: list[Work], of: Callable[[Work], int | None] | None) -> None:
        """A step over every chat: the items each chat has left, for its card (D201)."""
        if self.chat_id is None and of is not None:
            progress.chats = per_chat(work, of)

    def _working_on(self, progress: "Progress", chats: list[int]) -> None:
        """The chats of the batch at work (D201), said at once: a batch of pictures takes a while, and the throttled
        update after it would say it too late (85-BUG-PATTERNS 7b)."""
        if self.chat_id is not None or progress.on == chats:
            return
        progress.on = chats
        progress.publish()

    SHARE_EVERY = 30.0  # seconds between two counts of a step's ring in messages (Q118): cheap, not free

    @staticmethod
    def _share(step: Step, db: sqlite3.Connection, progress: "Progress", last: float) -> float:
        """The step's ring in messages, counted again at most every SHARE_EVERY seconds; returns when it was."""
        message_share = getattr(step, "message_share", None)
        if message_share is None or (last and time.monotonic() - last < Runner.SHARE_EVERY):
            return last
        try:
            progress.share = message_share(db)
        except sqlite3.Error as e:  # the ring is a nicety: the work goes on
            log.debug("%s: its share in messages not counted: %s", step.name, e)
        return time.monotonic()

    def _power_allows(self, step: Step) -> bool:
        """A high-power step (D132) runs only while the power level allows it: asked again before each batch, so Low
        power reaches a run already going. Said once in the run's log when it waits."""
        if getattr(step, "power", "low") != "high":
            return True
        from kept.core import power

        if power.high_allowed():
            return True
        if step.name not in self._power_said:
            self._power_said.add(step.name)
            log.info("%s %s", getattr(step, "phase", step.name), power.WAITS)
            print(f"{getattr(step, 'phase', step.name).capitalize()}: {power.WAITS}", flush=True)
        return False

    def _loop(self, step: Step) -> None:
        db = self.connect()
        db.execute("PRAGMA busy_timeout = 30000")  # a sync, or another step's keep, may be writing
        tried: set[str] = set()
        progress = None
        lease = None
        locks = None  # the step's own names across kept's processes (D150), taken with its first work
        state = self._states[step.name]
        rested_until = 0.0  # it gave the card to a model that waited: it asks again after this (D194)
        try:
            while not self._stop.is_set():
                if not self._power_allows(step):  # before it looks for work or asks for the card (D132)
                    break
                if self._resting(state, rested_until, step):
                    with self._changed:
                        self._changed.wait(self.IDLE_WAIT)
                    continue
                work, of = in_page_order(db, step, [w for w in here(db, step.pending(db)) if w.key not in tried])
                self._left(state, len(work))
                if work and (ahead := self._outranked(step, lease)):  # its turn after theirs (D176): the card too
                    if lease is not None:
                        log.info("%s: waits for %s, which goes first", step.name, ahead)
                        self._close(step)
                        lease.release()
                        lease = None
                    if progress is None:  # its circle says how much waits, and why (D197: OCR was blank)
                        progress = self._progress(step, db, work)
                        shared_at = self._share(step, db, progress, 0.0)
                    self._each_chat(progress, work, of)
                    self._behind(progress, ahead)
                    with self._changed:
                        self._changed.wait(self.IDLE_WAIT)
                    continue
                if not work:
                    if lease is not None and lease.others_waiting():
                        # idle on a card another step waits for, maybe the very step whose results it waits for: the
                        # search index held it while the picture reader waited, 46 minutes (2026-12-17)
                        log.info("%s: nothing to do yet: gives the card to the next in line", step.name)
                        self._close(step)
                        lease.release()
                        if lease.on_card:  # no coming back for a few new items: its work waits a turn (D194)
                            rested_until = time.monotonic() + lease.turn
                            self._rest(state, True)
                            self._say_mode(progress, "sleeping")
                        lease = None
                    with self._changed:
                        if not self._upstream_running(step):
                            break
                        self._changed.wait(self.IDLE_WAIT)
                    continue
                if self.leases and locks is None:
                    locks = self._locks(step)
                if self.leases and lease is None:  # the step's turn across kept's processes (D089), then its work again
                    if progress is None:
                        progress = self._progress(step, db, work)
                        shared_at = self._share(step, db, progress, 0.0)
                    lease = self._take(step, db, tried, len(work), progress)
                    if lease is None:
                        break
                    continue
                if progress is None:
                    progress = self._progress(step, db, work)
                    shared_at = self._share(step, db, progress, 0.0)
                elif progress.done + len(work) > (progress.total or 0):
                    progress.total = progress.done + len(work)
                if progress.mode:  # at work again: no longer blocked, nor resting (D197)
                    progress.activity = ""
                    self._say_mode(progress, "")
                self._each_chat(progress, work, of)
                for start in range(0, len(work), step.batch):
                    if self._stop.is_set() or not self._power_allows(step) or self._outranked(step, lease):
                        break  # outranked: it looks again, and waits while the other has work
                    batch = work[start : start + step.batch]
                    tried.update(w.key for w in batch)
                    self._working_on(progress, sorted(per_chat(batch, of)))
                    started = time.monotonic()
                    with self._reading(step):
                        with self.resources.hold([u for u in step.uses if not (self.leases and u == "gpu")]):
                            done = step.process(db, batch)  # with leases, the card's memory decides what runs together
                        ok = [d for d in done if not d.error]
                        for failed in (d for d in done if d.error):
                            log.debug("%s: %s failed: %s", step.name, failed.key[:16], failed.error)
                        with self.resources.hold(["db.write"]):
                            from kept.store import archive

                            archive.writing(
                                db, lambda ok=ok: step.keep(db, ok), f"{step.name}: keeping a batch of {len(ok)}"
                            )
                    state.kept += len(ok)
                    state.failed += len(done) - len(ok)
                    state.seconds += time.monotonic() - started
                    state.items += len(batch)
                    progress.worked = state.seconds  # its pace, not its waits for the card
                    if isinstance(progress.chats, Counter):  # a step over every chat: this batch's are done
                        progress.chats.subtract(per_chat(batch, of))
                    progress.update(len(batch), kept=len(ok), failed=len(done) - len(ok))
                    shared_at = self._share(step, db, progress, shared_at)
                    log.debug("%s: batch of %d in %.0f ms", step.name, len(batch), (time.monotonic() - started) * 1000)
                    with self._changed:
                        self._changed.notify_all()  # steps after this one may have work now
                    if lease is not None and lease.turn_over():  # held long while another waits: its turn
                        log.info("%s: gives the card to the next in line, then waits for its turn again", step.name)
                        self._close(step)
                        lease.release()
                        lease = None
                        break
                    if self.step_limit is not None and state.seconds >= self.step_limit:
                        log.info("%s: had its turn in this round; the rest waits for the next", step.name)
                        state.done_for_now = True
                        break
                self._working_on(progress, [])  # between two lists of its work: on no chat
                if state.done_for_now:
                    break
        except Left as e:  # another run does this work (D150): said once, not an error
            log.info("%s: %s", step.name, e)
        except Exception as e:  # one step failing must not stop the others: logged in full, reported
            log.exception("%s stopped", step.name)
            self.report.errors[step.name] = str(e)
            _failed(step.name, str(e))  # its component shows failed until it runs cleanly (D239)
        else:
            _failed(step.name, None)
        finally:
            self._close(step)  # a step's own server (a vision model) stops with it
            if lease is not None:
                lease.release()
            for hold in locks or ():
                hold.release()
            if progress is not None:
                progress.finish()
            from kept.core.progress import mark_done

            if not state.done_for_now:  # its turn of the round over, with work left: it sleeps, it is not done
                mark_done(step.phase)  # its stage shows done, with or without work
            with self._changed:
                state.running = False
                state.left = 0
                self._changed.notify_all()
            self.report.kept[step.name] = state.kept
            self.report.failed[step.name] = state.failed
            db.close()


def _failed(step: str, message: str | None) -> None:
    """A step's failure kept for its component (D239), or cleared; a record that cannot be written is logged and
    never stops the run."""
    from kept.core import components

    try:
        if message is None:
            components.clear_failure(step)
        else:
            components.record_failure(step, message)
    except (OSError, TimeoutError) as e:
        log.warning("%s: its failure could not be recorded (%s)", step, e)
