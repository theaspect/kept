"""The registry of modules (D101, specs/20-technical/90-MODULES.md): the core knows shapes, never implementations.

A module registers its manifest: the data it accepts and the results it produces (types such as `file:image`,
`text:transcript`), the services it publishes and consumes (`search:meaning`, `gpu`), its settings section, and a
factory for the runner steps that do its work when it can run here. The runner orders steps by type: a step waits for
every step or outside producer whose results match what it accepts. Which modules exist is said in one place,
`kept.installed` (the composition of this build); the core imports that list and nothing else.
"""

import importlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Manifest:
    name: str                                   # "ocr", "whisper", "embeddings"
    title: str                                  # for people: "Text in pictures"
    accepts: tuple[str, ...] = ()               # data types it works on
    produces: tuple[str, ...] = ()              # data types it makes (each result with its provenance, D090)
    publishes: tuple[str, ...] = ()             # services others may call
    consumes: tuple[str, ...] = ()              # services it calls on others
    settings: str = ""                          # its section of the settings
    steps: Callable[..., list] | None = None    # (settings, chat_id, label) -> its runner steps that can run here


_modules: dict[str, Manifest] = {}
_loaded = False
_guard = threading.Lock()


def register(manifest: Manifest) -> Manifest:
    """Called by a module when it is imported; registering the same name again replaces it (a reload, a test)."""
    _modules[manifest.name] = manifest
    return manifest


def load() -> None:
    """Import the modules this build carries (kept.installed.MODULES), once."""
    global _loaded
    with _guard:
        if _loaded:
            return
        _loaded = True
    from kept import installed
    for name in installed.MODULES:
        importlib.import_module(name)


def modules() -> list[Manifest]:
    load()
    return list(_modules.values())


def publishing(service: str) -> list[Manifest]:
    """The modules that publish a service (its family matches: "search" finds "search:meaning")."""
    return [m for m in modules() if any(matches(s, service) for s in m.publishes)]


def matches(one: str, other: str) -> bool:
    """Two types of one family: "text:" and "text:ocr" match, "file:video" and "file:" match, "text:" and "file:"
    do not."""
    return one.startswith(other) or other.startswith(one)


def upstream(accepts: tuple[str, ...], producers: dict[str, tuple[str, ...]], own: str = "") -> tuple[str, ...]:
    """The producers (by name) whose results a step accepting `accepts` waits for."""
    return tuple(name for name, made in producers.items()
                 if name != own and any(matches(p, a) for p in made for a in accepts))


def steps(settings: Any, chat_id: int | None = None, label: str = "") -> list:
    """Every module's runner steps that can run here, as the settings enable them."""
    found: list = []
    for manifest in modules():
        if manifest.steps is not None:
            found += manifest.steps(settings, chat_id, label)
    return found
