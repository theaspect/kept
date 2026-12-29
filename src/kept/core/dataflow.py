"""The dataflow the runner orders by (D101, D218): what each module takes and makes, the services it publishes and
calls, and the factory of its runner steps. Types are families: `file:image`, `text:transcript`; a step waits for every
step or outside producer whose results match what it accepts."""

import functools
from collections.abc import Callable
from typing import Any

from kept.core import registry

# its points: each module's dataflow (one Dataflow, read per module by `flow_of`, so a point of many: plugpoints'
# `many=False` means one for the whole build, and its `ambiguous()` found seven), and its steps' factory, (settings,
# chat_id, label) -> the runner steps that can run here
DATAFLOW = registry.declare(registry.Point("kept.dataflow", registry.Dataflow))
STEPS = registry.declare(registry.Point("kept.steps", object))


def flow_of(module: registry.Plugin) -> registry.Dataflow:
    """A module's dataflow; none declared, nothing taken or made."""
    return module.flow() if isinstance(module, registry.Plugin) else registry.Dataflow()


@functools.cache
def _filter(text: str) -> registry.Filter:
    return registry.Filter(text)


def matches(one: str, other: str) -> bool:
    """Two types of one family, by the OSGi filter a requirement for `other` has (registry.family): "text:" and
    "text:ocr" match, "file:video" and "file:" match, "text:" and "file:" do not."""
    return _filter(registry.family(other)).matches({"type": one})


def upstream(accepts: tuple[str, ...], producers: dict[str, tuple[str, ...]], own: str = "") -> tuple[str, ...]:
    """The producers (by name) whose results a step accepting `accepts` waits for."""
    return tuple(
        name for name, made in producers.items() if name != own and any(matches(p, a) for p in made for a in accepts)
    )


def _text_modules() -> list[tuple[str, registry.Plugin]]:
    """(kind, module) for every module adding text to messages (its `texts-of-message` service), in the build's
    order: the kind is the type it produces ("text:ocr" -> "ocr")."""
    found = []
    for m in registry.modules():
        if registry.published(m, "texts-of-message") is None:
            continue
        made = flow_of(m).produces
        found.append((next((p.partition(":")[2] for p in made if p.startswith("text:") and p != "text:"), m.name), m))
    return found


def text_kinds() -> list[tuple[str, Callable]]:
    """(kind, its texts-of-message service) for every module adding text to messages, in the build's order: each kind
    a column of the word index (`seen:ocr`, D105)."""
    return [(kind, registry.published(m, "texts-of-message")) for kind, m in _text_modules()]


def holds_texts(db: Any, kind: str) -> bool:
    """Whether the module adding a kind of text has any to add (its `holds-message-texts` service): a module that
    does not say may have some. A new column of the word index for a kind without any is added empty, at once."""
    holds = next((registry.published(m, "holds-message-texts", True) for k, m in _text_modules() if k == kind), False)
    return holds if isinstance(holds, bool) else bool(holds(db))


def publishing(service: str) -> list[registry.Plugin]:
    """The modules that answer to a family name (their `kept.feature` capabilities: "search" finds
    "search:meaning"), in the build's order, once each."""
    wanted = registry.Requirement(registry.FEATURE, registry.family(service, "name"))
    found = {p.name: p for p, _ in registry.REGISTRY.providers(wanted) if isinstance(p, registry.Plugin)}
    return list(found.values())  # once each (a module answering to two names), in the build's order


def steps(settings: Any, chat_id: int | None = None, label: str = "", accepting: str = "") -> list:
    """Every module's runner steps that can run here, as the settings enable them; `accepting` ("text:"): only the
    modules that accept that type are asked (the others' engines are not even made)."""
    found: list = []
    for module, make in registry.contributors(STEPS):
        if accepting and not any(matches(a, accepting) for a in flow_of(module).accepts):
            continue
        found += make(settings, chat_id, label)
    return found
