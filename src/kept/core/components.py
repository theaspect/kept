"""Components and conditions (D239, Q288), after OSGi's Declarative Services and Conditions: whether a kind of work
can run here, and if not, why, said once for the circles and the Doctor.

- **A condition** is a service `condition` (plugpoints) with the property `osgi.condition.id`; its value checks it:
  `(settings, the chat's own settings or None) -> why it does not hold, or ""`. Its kind says whose it is: `setting`
  (the user turned it off: no fault), `here` (this PC cannot), `chat` (off in that chat's settings). `true` always
  holds.
- **A component** (`kept.components`) is one kind of work, as a circle is (Q285): the conditions and services it
  requires, the services it provides while satisfied, its step and its Doctor line.
- **Its state:** satisfied; unsatisfied, with each unmet requirement as plain data (a service's with the chase: who
  would provide it, in which state); failed: its step stopped with an error (`failures.json`), until it runs again
  without one.
"""

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from kept.core import config, filelock, registry

SETTING, HERE, CHAT = "setting", "here", "chat"  # whose a condition is
SATISFIED, UNSATISFIED, FAILED = "satisfied", "unsatisfied", "failed"
SERVICE = "condition"  # conditions are published under this name, each with its osgi.condition.id
ID = "osgi.condition.id"


@dataclass(frozen=True)
class Condition:
    id: str  # "tube.enabled"
    kind: str  # setting, here, chat
    check: Callable[[Any, "dict | None"], str]  # (settings, the chat's settings) -> why it does not hold, or ""


def condition(found: Condition) -> registry.Service:
    """A condition as a module publishes it: `services={components.SERVICE: (components.condition(...), ...)}`."""
    return registry.Service(found, properties={ID: found.id, "kind": found.kind})


TRUE = Condition("true", SETTING, lambda settings, chosen: "")  # always holds, as OSGi's


@dataclass(frozen=True)
class Component:
    """One kind of work (D239): what it requires and provides, its step, its Doctor line."""

    name: str  # "tube"
    title: str  # "Tube videos"
    conditions: tuple[str, ...] = ()  # condition ids, in the order their reasons are told
    requires: tuple[str, ...] = ()  # services it needs a satisfied provider of
    provides: tuple[str, ...] = ()  # services it gives while satisfied
    step: str = ""  # its runner step's name (its failures); its own name when empty
    what: str = ""  # its Doctor line: "Linked videos not downloaded yet"; none: not in the Doctor
    unit: str = "item"


COMPONENTS = registry.declare(registry.Point("kept.components", Component))


@dataclass
class Unmet:
    """One requirement a component misses: a condition (its kind, why) or a service (its would-be providers)."""

    requirement: str  # "condition" or "service"
    id: str
    why: str
    kind: str = ""  # a condition's
    providers: list[dict[str, Any]] = field(default_factory=list)  # a service's: [{component, title, state, why}]


@dataclass
class State:
    name: str
    title: str
    state: str  # satisfied, unsatisfied, failed
    unmet: list[Unmet] = field(default_factory=list)
    error: dict[str, str] | None = None  # failed: {"message", "at"}

    @property
    def why(self) -> str:
        """In words, for a circle's tip or the Doctor: the first unmet reason, or the failure."""
        if self.state == FAILED and self.error:
            return f"stopped with an error ({self.error.get('message', '')}); tried again on the next run"
        return self.unmet[0].why if self.unmet else ""


# ---------------------------------------------------------------- failures, kept across kept's processes


def _failures_file() -> Any:
    return config.scratch_dir() / "failures.json"


def failures() -> dict[str, dict[str, str]]:
    """Step name -> {"message", "at"}: the steps that stopped with an error and have not run cleanly since."""
    try:
        found = json.loads(_failures_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _change(step: str, value: dict[str, str] | None) -> None:
    path = _failures_file()
    with filelock.locked(path.with_suffix(".lock"), "the record of failed steps"):
        found = failures()
        if value is None and step not in found:
            return
        if value is None:
            found.pop(step, None)
        else:
            found[step] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")


def record_failure(step: str, message: str) -> None:
    """A step stopped with an error (the runner): its component is failed until the step runs without one."""
    _change(step, {"message": message[:500], "at": datetime.now(UTC).isoformat(timespec="seconds")})


def clear_failure(step: str) -> None:
    """A step ran to its end without an error (the runner)."""
    _change(step, None)


# ---------------------------------------------------------------- states


def components() -> list[Component]:
    return registry.contributions(COMPONENTS)


def component(name: str) -> Component | None:
    return next((c for c in components() if c.name == name), None)


def check(condition_id: str, settings: Any, chosen: "dict | None" = None) -> tuple[str, str]:
    """(kind, why it does not hold or "") of a condition by its id; one nobody publishes does not hold."""
    if condition_id == TRUE.id:
        return SETTING, ""
    found = registry.services(SERVICE, f"({ID}={registry.Filter.escape(condition_id)})")
    if not found:
        return HERE, f"nothing provides the condition {condition_id}"
    held: Condition = found[0]
    return held.kind, held.check(settings, chosen)


def state(
    of: "str | Component", settings: Any, chosen: "dict | None" = None, _seen: frozenset[str] = frozenset()
) -> State:
    """A component's state: its conditions (in order), the services it requires (each with a satisfied provider, the
    chase otherwise), then its step's recorded failure."""
    found = component(of) if isinstance(of, str) else of
    if found is None:
        return State(str(of), str(of), UNSATISFIED, [Unmet("component", str(of), f"no module provides {of}")])
    unmet = []
    for condition_id in found.conditions:
        kind, why = check(condition_id, settings, chosen)
        if why:
            unmet.append(Unmet("condition", condition_id, why, kind))
    for service in found.requires:
        unmet += _service_unmet(service, settings, chosen, _seen | {found.name})
    if unmet:
        return State(found.name, found.title, UNSATISFIED, unmet)
    error = failures().get(found.step or found.name)
    if error:
        return State(found.name, found.title, FAILED, error=error)
    return State(found.name, found.title, SATISFIED)


def _service_unmet(service: str, settings: Any, chosen: "dict | None", seen: frozenset[str]) -> list[Unmet]:
    """A required service: none published, or every component providing it not satisfied (the chase)."""
    if not registry.services(service):
        return [Unmet("service", service, f"nothing provides {service}")]
    givers = [c for c in components() if service in c.provides]
    if not givers:
        return []  # published by a module with no component of its own: always there
    providers = []
    for giver in givers:
        if giver.name in seen:  # a circle: said, not followed
            providers.append({"component": giver.name, "title": giver.title, "state": UNSATISFIED,
                              "why": "it requires this one in turn"})  # fmt: skip
            continue
        had = state(giver, settings, chosen, seen)
        providers.append({"component": giver.name, "title": giver.title, "state": had.state, "why": had.why})
    if any(p["state"] == SATISFIED for p in providers):
        return []
    first = providers[0]
    return [Unmet("service", service, f"{first['title']} provides {service} and cannot: {first['why']}",
                  providers=providers)]  # fmt: skip


class _ThisThread(logging.Filter):
    def __init__(self) -> None:
        super().__init__()
        self.thread = threading.get_ident()

    def filter(self, record: logging.LogRecord) -> bool:
        return record.thread != self.thread


def quietly(logger: logging.Logger, ask: Callable[[], Any]) -> Any:
    """`ask()` with the logger's records from this thread left out: a condition asks a module's engine whether it can
    run, and the engine's own "cannot run here" warning is for its run, not for every circle drawn. Other threads log
    as ever."""
    hush = _ThisThread()
    logger.addFilter(hush)
    try:
        return ask()
    finally:
        logger.removeFilter(hush)


def off(*names: str) -> Callable[[Any, "dict | None"], str]:
    """A Stage's `off` for the components making it up: "" while one of them can run, else the first one's why."""

    def why_off(settings: Any, chosen: "dict | None" = None) -> str:
        states = [state(name, settings, chosen) for name in names]
        if any(s.state == SATISFIED for s in states):
            return ""
        return next((s.why for s in states if s.why), "")

    return why_off


def held(*names: str) -> Callable[[Any, "dict | None"], str]:
    """A Stage's `held` for the components making it up: why none can run when what stops the first one is not the
    user's switch (a `here` condition, a service: the disk, a model, a key), else "" (then `off` says it)."""

    def why_held(settings: Any, chosen: "dict | None" = None) -> str:
        states = [state(name, settings, chosen) for name in names]
        if any(s.state == SATISFIED for s in states):
            return ""
        first = next((s for s in states if s.unmet), None)
        if first is None or first.unmet[0].kind in (SETTING, CHAT):
            return ""
        return first.why

    return why_held


def doctor(settings: Any, running: set[str], among: "list[Component] | None" = None) -> list[tuple[str, str, str, str]]:
    """The Doctor's lines (key, what, unit, why): each component with a line, on in Settings (its `setting`
    conditions hold), that cannot run here (a `here` condition, a missing service) or failed, its step not running."""
    found = []
    for c in components() if among is None else among:
        if not c.what or (c.step or c.name) in running:
            continue
        had = state(c, settings)
        if had.state == SATISFIED or any(u.kind in (SETTING, CHAT) for u in had.unmet):
            continue  # it runs, or the user turned it off: nothing missing
        found.append((c.step or c.name, c.what, c.unit, had.why))
    return found
