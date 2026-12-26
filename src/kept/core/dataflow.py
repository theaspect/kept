"""The dataflow the runner orders by (D101, D218): what each module takes and makes, the services it publishes and
calls, and the factory of its runner steps. Types are families: `file:image`, `text:transcript`; a step waits for every
step or outside producer whose results match what it accepts."""

from collections.abc import Callable
from typing import Any

from kept.core import registry

# its points: each module's dataflow (one Dataflow), and its steps' factory, (settings, chat_id, label) -> the runner
# steps that can run here
DATAFLOW = registry.declare(registry.Point("kept.dataflow", registry.Dataflow, many=False))
STEPS = registry.declare(registry.Point("kept.steps", object))


def flow_of(module: registry.Plugin) -> registry.Dataflow:
    """A module's dataflow; none declared, nothing taken or made."""
    return next(iter(module.contributes.get(DATAFLOW.id, ())), registry.Dataflow())


def matches(one: str, other: str) -> bool:
    """Two types of one family: "text:" and "text:ocr" match, "file:video" and "file:" match, "text:" and "file:"
    do not."""
    return one.startswith(other) or other.startswith(one)


def upstream(accepts: tuple[str, ...], producers: dict[str, tuple[str, ...]], own: str = "") -> tuple[str, ...]:
    """The producers (by name) whose results a step accepting `accepts` waits for."""
    return tuple(
        name for name, made in producers.items() if name != own and any(matches(p, a) for p in made for a in accepts)
    )


def text_kinds() -> list[tuple[str, Callable]]:
    """(kind, its texts-of-message service) for every module adding text to messages, in the build's order: the kind
    is the type it produces ("text:ocr" -> "ocr"), a column of the word index (`seen:ocr`, D105)."""
    found = []
    for m in registry.modules():
        if "texts-of-message" not in m.services:
            continue
        made = flow_of(m).produces
        kind = next((p.partition(":")[2] for p in made if p.startswith("text:") and p != "text:"), m.name)
        found.append((kind, m.services["texts-of-message"]))
    return found


def publishing(service: str) -> list[registry.Plugin]:
    """The modules that publish a service (its family matches: "search" finds "search:meaning")."""
    return [m for m in registry.modules() if any(matches(s, service) for s in flow_of(m).publishes)]


def steps(settings: Any, chat_id: int | None = None, label: str = "", accepting: str = "") -> list:
    """Every module's runner steps that can run here, as the settings enable them; `accepting` ("text:"): only the
    modules that accept that type are asked (the others' engines are not even made)."""
    found: list = []
    for module, make in registry.contributors(STEPS):
        if accepting and not any(matches(a, accepting) for a in flow_of(module).accepts):
            continue
        found += make(settings, chat_id, label)
    return found
