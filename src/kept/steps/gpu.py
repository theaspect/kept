"""Steps across kept's processes (D089): the same step never runs in two processes at once, and models share a graphics
card only when they fit in its memory together, else they take turns.

Two jobs started together (a sync and the Offline steps, both queued by the doctor) each ran text in pictures,
Whisper and the search index over the same files: every video was transcribed twice, and two copies of the 4B vision
model did not fit on a 4 GB card together (2026-12-16). Now each step takes a lease before it works:

- its key (the step and its engine, "ocr:vision-4b"): one holder at a time, so what one process reads the other finds
  done when its turn comes (a step asks for its work again after each lease);
- for a step on a GPU, the memory it needs on that card (its model files, plus room to run): granted while the
  holders on that card fit in it together (HEADROOM of its own memory), or when the card is free; a model bigger than
  the card still runs, alone;
- the shortest work first per key and per card (each asks with how long its pending work should take; ties: first
  come, first served): transcripts and the search index go before hours of text in pictures (the user, 2026-12-16:
  "transcripts much faster and could go first"); a holder keeps its card for its turn (turn_seconds, an hour by
  default, D194) while it has work, whoever waits; then it gives it up after its batch (its model server stops) and
  queues again, so a long reading does not starve Whisper, and a model is not swapped for a few seconds of another's;
- work the user asked for (a step marked `asked`: an article's Translate button) first (Q292, D245): ahead of every
  waiter, and a holder not asked for gives its card up after its current batch while it waits.

The record is a JSON file in the data folder's rebuildable/ (`users.json`) changed under a lock file; an entry whose
process is gone is dropped. A card's memory comes from vulkaninfo (part of the graphics drivers); unknown, a card
takes one model at a time."""

import json
import logging
import os
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config, units, waiting

if TYPE_CHECKING:
    from kept.steps.pipeline import Step

log = logging.getLogger("kept.gpu")
HEADROOM = 0.92  # of a card's own memory that models may take together
ROOM_TO_RUN = 512 << 20  # beside the model files: the context, the work buffers
POLL = 2.0  # seconds between two looks while waiting
YIELD_AFTER = 600.0  # seconds a holder keeps a card others wait for, at most, before its turn ends
GIVE_UP_LOOK = 30.0  # seconds between two looks at whether the waiting step still has work
RECORD_WAIT = 30.0  # seconds to wait for the record's lock file: it is held only to read or write a small file

_devices: list[dict[str, Any]] | None = None
_devices_guard = threading.Lock()


@dataclass(frozen=True)
class Need:
    key: str  # the step and its engine: one holder at a time
    what: str  # for people: "Qwen3.5-4B (reading text in pictures)"
    device: int | None = None  # the Vulkan device index (vulkaninfo's order); None: no graphics card
    bytes: int = 0  # memory on that card
    rank: int = 0  # its step's rank (D176): a lower one goes first, before the shortest work
    # the model of a shared server (steps/llama.py): another holder of it in the same process has it loaded already, so
    # this one needs none of the card's memory more (text in pictures and translation on one Qwen)
    model: str = ""
    asked: bool = False  # work the user asked for (a page's button, a command): first on the card (Q292)


# ---------------------------------------------------------------- the cards


def parse_vulkaninfo(listing: str) -> list[dict[str, Any]]:
    """[{name, type, bytes}] in Vulkan's device order: bytes is the card's first device-local memory heap."""
    found: list[dict[str, Any]] = []
    heap: int | None = None
    for line in listing.splitlines():
        key, _, value = line.strip().partition("=")
        key = key.strip()
        if key == "deviceType":
            kind = value.strip()
            found.append(
                {
                    "name": "",
                    "bytes": None,
                    "type": "dedicated"
                    if kind.endswith("DISCRETE_GPU")
                    else "built-in"
                    if kind.endswith("INTEGRATED_GPU")
                    else kind.removeprefix("PHYSICAL_DEVICE_TYPE_").lower(),
                }
            )
        elif key == "deviceName" and found and not found[-1]["name"]:
            found[-1]["name"] = value.strip()
        elif key.startswith("memoryHeaps["):
            heap = None
        elif key == "size" and heap is None and value.strip()[:1].isdigit():
            heap = int(value.split()[0])
        elif key == "MEMORY_HEAP_DEVICE_LOCAL_BIT" and found and found[-1]["bytes"] is None and heap:
            found[-1]["bytes"] = heap
    return found


def devices() -> list[dict[str, Any]]:
    """This PC's cards (vulkaninfo, once per process); [] without vulkaninfo."""
    global _devices
    with _devices_guard:
        if _devices is None:
            listing = ""
            try:  # into a file: started without a console (a job), vulkaninfo printing to a pipe never ends
                import tempfile

                with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".vulkan-") as work:
                    out = Path(work) / "vulkaninfo.txt"
                    subprocess.run(
                        ["vulkaninfo", "--text", "-o", str(out)],
                        capture_output=True,
                        timeout=30,
                        stdin=subprocess.DEVNULL,
                        cwd=work,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    listing = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
            except (OSError, subprocess.TimeoutExpired) as e:
                log.warning("vulkaninfo: cannot run (%s): each card takes one model at a time", e)
            _devices = parse_vulkaninfo(listing)
            log.debug(
                "cards: %s",
                "; ".join(
                    f"{i}: {d['name']} ({d['type']}, {units.size(d['bytes']) if d['bytes'] else 'memory unknown'})"
                    for i, d in enumerate(_devices)
                )
                or "none",
            )
        return _devices


def dedicated() -> int | None:
    """The first dedicated card's index (what llama.cpp and Whisper use by default here), else the first card's."""
    found = devices()
    return next((i for i, d in enumerate(found) if d["type"] == "dedicated"), 0 if found else None)


def budget(device: int | None) -> int | None:
    found = devices()
    if device is None or not 0 <= device < len(found) or not found[device]["bytes"]:
        return None
    return int(found[device]["bytes"] * HEADROOM)


def need_of(step: "Step") -> Need:
    """A runner step's lease: its key, and for a step on a GPU its card and the memory its engine's model takes."""
    engine = getattr(step, "engine", None)
    key = f"{step.name}:{getattr(engine, 'name', '')}"
    rank = int(getattr(step, "rank", 0))
    what = f"{getattr(engine, 'title', '') or getattr(engine, 'name', '') or step.name} ({step.phase})"
    if "gpu" not in getattr(step, "uses", ()):
        return Need(key, what, rank=rank)
    device = getattr(engine, "gpu_device", -1)
    device = device if isinstance(device, int) and device >= 0 else dedicated()
    files = sum(
        p.stat().st_size
        for p in (getattr(engine, name, None) for name in ("weights", "projector", "model"))
        if isinstance(p, Path) and p.exists()
    )
    copies = max(1, int(getattr(engine, "workers", 1) or 1))
    shared = getattr(engine, "server_model", "")
    model = shared if isinstance(shared, str) else ""
    asked = getattr(step, "asked", False) is True
    return Need(key, what, device, int(files * 1.2 + ROOM_TO_RUN) * copies, rank, model, asked)


# ---------------------------------------------------------------- the record


def _path() -> Path:
    return config.DATA_DIR / "scratch" / "users.json"


def _locked() -> AbstractContextManager[None]:
    """The record, read and written by one process at a time (a lock file beside it)."""
    from kept.core import filelock

    return filelock.locked(_path().parent / "users.lock", "the GPU record", RECORD_WAIT)


def _alive(entry: dict[str, Any]) -> bool:
    """Its process runs, and started before it used the card (a number Windows gave again is not it)."""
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


def users() -> list[dict[str, Any]]:
    """Who holds and who waits now (for the command line and the page)."""
    with _locked():
        return _load()


def _blocker(entries: list[dict[str, Any]], me: dict[str, Any]) -> dict[str, Any] | None:
    """Why `me` cannot hold now: a holder of its key, a waiter ahead of it (same key or card), or the card's memory."""
    holders = [e for e in entries if e["state"] == "holds" and e["id"] != me["id"]]
    for e in holders:
        if e["key"] == me["key"]:
            return e
    for e in entries:
        if (
            e["state"] == "waits"
            and e["id"] != me["id"]
            and _ahead(e, me)
            and (e["key"] == me["key"] or (me["device"] is not None and e["device"] == me["device"]))
        ):
            return e
    if me["device"] is None:
        return None
    on_card = [e for e in holders if e["device"] == me["device"]]
    if not on_card:
        return None
    if me.get("model") and any(e.get("model") == me["model"] and e["pid"] == me["pid"] for e in on_card):
        return None  # its model is loaded in this process already: the shared server answers both
    room = budget(me["device"])
    if room is not None and sum(e["bytes"] for e in on_card) + me["bytes"] <= room:
        return None
    return max(on_card, key=lambda e: e["bytes"])


def _ahead(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether a waiter goes before another: what the user asked for first (Q292), then the lower rank (D176: the
    search index and transcripts before text in pictures and faces), then the shorter expected work, then the one that
    came first."""

    def order(e: dict[str, Any]) -> tuple:
        return (not e.get("asked"), e.get("rank") or 0, e.get("expected") or 0.0, e["since"])

    return order(one) < order(other)


def turn_seconds() -> float:
    """How long a model keeps its card while others wait ([background] card_turn_minutes, D194): the user, "we
    definitely don't want to swap back and forth"; the search index took the card 122 times in one run, a few seconds
    of work each, and the picture reader was loaded 91 times (2026-12-22)."""
    from kept.core import settings

    try:
        return settings.load().background.card_turn_minutes * 60.0
    except Exception as e:  # noqa: BLE001 (a settings file that cannot be read: the default turn)
        log.debug("gpu: the turn's length not read: %s", e)
        return YIELD_AFTER


class Lease:
    def __init__(self, entry: dict[str, Any], turn: float | None = None) -> None:
        self.entry = entry
        self.since = time.monotonic()
        self.turn = YIELD_AFTER if turn is None else turn

    @property
    def on_card(self) -> bool:
        return self.entry.get("device") is not None

    def within_turn(self) -> bool:
        """Its turn is not over: it keeps the card while it has work, whoever waits (D194)."""
        return time.monotonic() - self.since < self.turn

    def others_waiting(self) -> bool:
        """Someone waits for this lease's key or card."""
        with _locked():
            return any(
                e["state"] == "waits"
                and (
                    e["key"] == self.entry["key"]
                    or (self.entry["device"] is not None and e["device"] == self.entry["device"])
                )
                for e in _load()
            )

    def turn_over(self) -> bool:
        """Held its turn while another waits, or the user's own work waits for its card (Q292): time to give it up."""
        return (not self.within_turn() and self.others_waiting()) or self.asked_waiting()

    def asked_waiting(self) -> bool:
        """Work the user asked for waits for this card (or key), and this lease's is not such work."""
        if self.entry.get("asked"):
            return False
        with _locked():
            return any(
                e["state"] == "waits"
                and e.get("asked")
                and (
                    e["key"] == self.entry["key"]
                    or (self.entry["device"] is not None and e["device"] == self.entry["device"])
                )
                for e in _load()
            )

    def release(self) -> None:
        with _locked():
            _save([e for e in _load() if e["id"] != self.entry["id"]])


def take(
    need: Need,
    scope: str = "all",
    stop: threading.Event | None = None,
    leave: Callable[[dict[str, Any]], bool] | None = None,
    nothing_left: Callable[[], bool] | None = None,
    expected: float = 0.0,
    on_wait: Callable[[str], None] | None = None,
) -> Lease | None:
    """Wait for the lease; None when stopped, when `leave` says the holder does the work, or when `nothing_left`.
    `expected`: how many seconds the pending work should take (the shortest goes first)."""
    from kept.core import limits

    run = os.environ.get(limits.RUN_ENV, "")
    me = {
        "id": uuid.uuid4().hex,
        "pid": os.getpid(),
        "run": int(run) if run.isdigit() else None,
        "key": need.key,
        "what": need.what,
        "device": need.device,
        "bytes": need.bytes,
        "rank": need.rank,
        "model": need.model,
        "asked": need.asked,
        "scope": scope,
        "state": "waits",
        "since": time.time(),
        "expected": expected,
    }
    said = ""
    looked = time.monotonic()
    try:
        while True:
            with _locked():
                entries = _load()
                if not any(e["id"] == me["id"] for e in entries):
                    entries.append(me)
                blocker = _blocker(entries, me)
                if blocker is None:
                    me["state"] = "holds"
                    _save([me if e["id"] == me["id"] else e for e in entries])
                    if said:
                        log.info("%s: its turn came", need.what)
                    return Lease(me, turn_seconds())
                _save(entries)
            gone = (stop is not None and stop.is_set()) or (leave is not None and leave(blocker))
            if not gone and nothing_left is not None and time.monotonic() - looked >= GIVE_UP_LOOK:
                looked = time.monotonic()
                gone = nothing_left()
            if gone:
                with _locked():
                    _save([e for e in _load() if e["id"] != me["id"]])
                return None
            why = (
                f"{blocker['what']}"
                + (f" (run {blocker['run']})" if blocker.get("run") else "")
                + (
                    " holds the card"
                    if blocker["key"] != me["key"] and blocker["state"] == "holds"
                    else " does it now"
                    if blocker["state"] == "holds"
                    else " is ahead in the queue"
                )
            )
            if why != said:
                log.info("%s waits: %s", need.what, why)
                said = why
                if on_wait is not None:  # its bar says so too (a waiting step showed nothing, 2026-12-17)
                    on_wait(why)
            if stop is not None:
                stop.wait(waiting.jittered(POLL))
            else:
                time.sleep(waiting.jittered(POLL))
    except BaseException:  # stopped hard, or a caller's callback failed: no waiting entry left behind
        with _locked():
            _save([e for e in _load() if e["id"] != me["id"]])
        raise
