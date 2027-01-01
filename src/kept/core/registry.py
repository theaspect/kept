"""The registry of modules (D101, specs/20-technical/90-MODULES.md): the core knows shapes, never implementations.

A module registers itself as a plugpoints Plugin (D218): its name and title, the services it publishes, its own files,
and what it contributes to kept's extension points, each declared by the code that consumes it (the tray, the runner's
dataflow, the settings, the guide...). Which modules exist is said in one place, `kept.installed` (the composition of
this build); the core imports that list and nothing else. A module left out of it counts for nothing even when
something imports it (D152): `modules()` keeps the plug-ins registered from the installed packages, and those a test
registers for its length (`trial`). The types modules contribute (Stage, TrayItem, Page...) are defined here, so a
module never imports the code that consumes them.
"""

import functools
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import plugpoints
from plugpoints import Capability, Filter, Point, Requirement, Service, Unavailable  # noqa: F401  (registry.Point...)

if TYPE_CHECKING:  # importlib.resources is loaded where a folder is asked for
    from importlib.resources.abc import Traversable
    from pathlib import Path

log = logging.getLogger("kept.registry")


class LoginRequired(Exception):
    """A source is not logged in on this PC: the message says the command or the page that logs in (exit 4)."""


class Refused(Exception):
    """A module's route refused a request: the plain reason, answered as 400 (nothing typed is in it)."""


@dataclass(frozen=True)
class Dataflow:
    """What a module takes and makes, and the services it publishes and calls (D101), contributed to `kept.dataflow`
    (core/dataflow.py)."""

    accepts: tuple[str, ...] = ()  # data types it works on
    produces: tuple[str, ...] = ()  # data types it makes (each result with its provenance, D090)
    publishes: tuple[str, ...] = ()  # what others may ask of it by a family name ("search:meaning", "card-part:...")
    consumes: tuple[str, ...] = ()  # the resources its work takes ("gpu", "net:<host>"): the runner's limits


# What a module's Dataflow says, as plugpoints' (OSGi's) capabilities and requirements (plugpoints D008, kept D238)
DATA = "kept.data"  # a type of data it makes: {"type": "text:ocr"}
FEATURE = "kept.feature"  # a family name it answers to: {"name": "search:meaning"}
RESOURCE = "kept.resource"  # a resource its work takes: {"name": "gpu"}


@functools.cache
def family(kind: str, key: str = "type") -> str:
    """The OSGi filter for a name's family (D101) over the attribute `key`: 'file:image' matches itself and what is
    under it ('file:image*'), and 'file:' (a maker of files of any kind); 'text:' matches every text."""
    under = f"({key}={Filter.escape(kind)}*)"
    above = [f"({key}={Filter.escape(kind[: i + 1])})" for i, c in enumerate(kind[:-1]) if c == ":"]
    return f"(|{under}{''.join(above)})" if above else under


@dataclass(frozen=True)
class Plugin(plugpoints.Plugin):
    """A kept module: plugpoints' plug-in, its Dataflow (`kept.dataflow`) read as capabilities (what it makes, the
    family names it answers to) and requirements (what it takes, the resources its work uses: optional, many)."""

    def flow(self) -> Dataflow:
        return next(iter(self.contributes.get("kept.dataflow", ())), Dataflow())

    def capabilities(self) -> list[Capability]:
        flow = self.flow()
        return [
            *super().capabilities(),
            *(Capability(DATA, {"type": t}) for t in flow.produces),
            *(Capability(FEATURE, {"name": n}) for n in flow.publishes),
        ]

    def requirements(self) -> list[Requirement]:
        flow = self.flow()
        return [
            *super().requirements(),
            *(Requirement(DATA, family(t), optional=True, multiple=True) for t in flow.accepts),
            *(Requirement(RESOURCE, f"(name={n})", optional=True) for n in flow.consumes),
        ]


@dataclass(frozen=True)
class Tables:
    """A module's own tables in the shared databases (Q117: no one else's code reads them), contributed to
    `kept.tables` (store/archive.py)."""

    names: tuple[str, ...] = ()
    schema: str = ""  # their statements in derived.sqlite (made with the file), or in `file`
    # a file of the module's own in the costly level (D254, 45-TRANSLATION 5b.3): what days of the graphics card made
    # (the vectors, the faces), apart from the rebuildable derived.sqlite; attached under its name without
    # ".sqlite", which `schema` names ("vectors.sqlite": CREATE TABLE vectors.vector_docs ...); made when missing
    file: str = ""


@dataclass(frozen=True)
class SettingsSection:
    """A module's section of the settings (D101), contributed to `kept.settings` (core/settings.py)."""

    key: str  # its table in settings.toml: "ocr" for [ocr]
    defaults: type | None = None  # its section's class: its defaults
    parse: Callable[[dict], Any] | None = None  # its table of the layered settings -> an instance
    section: tuple = ()  # (icon, title, what it is about, folded by default) on the page
    declares: dict = field(default_factory=dict)  # "section.field" -> label, help, kind... (core/catalog.py)


@dataclass(frozen=True)
class Cache:
    """A file of its own a module keeps to save time, made again when lost, emptied on demand from the Data folder
    page or `kept data empty` (the user, 2026-12-24: "make sure that db is purgeable", "on demand")."""

    title: str  # "Search queries' vectors"
    about: str  # what is lost when it is emptied
    path: Callable[[], "Path"]  # the file (its -wal and -shm go with it)
    forget: Callable[[], None] | None = None  # what the module holds of it in memory, dropped too


@dataclass(frozen=True)
class ChatSource:
    """How a source's chats behave (D217): the core asks the chat's source, never "is it Telegram?"."""

    band: tuple[int, int] | None = None  # its chats' ids, a band Telegram never gives (D115); None: every other id
    synced: bool = False  # its chats' history is read by syncs: coverage tracked, a failure retried by a sync
    live: str = "importing now"  # its "now" mark while the archive changes: "syncing now"
    mark: tuple[str, str, str] = ("", "", "")  # on a chat's picture: (class, words, the mark drawn as SVG)


@dataclass(frozen=True)
class Stage:
    """A circle on a run's strip (D212), as a washing machine shows its program: the module whose steps make it up says
    how it looks, where it goes and why it does not run; the core's progress and the page only draw it."""

    name: str  # the start of its steps' phases: "reading text in pictures"
    icon: str  # its pictogram: "🔤"
    short: str  # its name under the circle, short so it never wraps: "OCR"
    order: int  # its place on the strip: messages 10, links 20, files 30, Tube 40, text in pictures 50,
    # transcripts 60, the search index 70
    long: str = ""  # what a short name means, in its tip: "text in pictures"
    nudge: str = ""  # a pictogram centred by eye: "nudge-play" (a play triangle's weight is off its middle)
    needs_files: bool = False  # a chat's sync without downloads does not run it
    off: Callable[[Any, "dict | None"], str] | None = None  # (settings, the chat's own settings, or None for a run
    # over every chat) -> why it does not run, "" when it does
    # (the same) -> why its work is held by something other than the user's switch (the disk's floor, a model not
    # downloaded, the secret store locked): drawn apart from off and from waiting its turn (the user, 2026-12-30)
    held: Callable[[Any, "dict | None"], str] | None = None


@dataclass(frozen=True)
class TrayItem:
    """A module's item in the tray icon's menu (D210): the tray draws what the modules provide, in the build's order
    above Stop serve, and knows none of them. Read each time the menu opens, so never stale."""

    label: str  # "Start with Windows"
    choose: Callable[[], object]  # a click; a failure is logged and serve goes on
    ticked: Callable[[], bool | None] | None = None  # a switch: ticked or not; None from it leaves the item out this
    # time (it cannot be used here: the source tree, say). No function: a plain item, always shown


@dataclass(frozen=True)
class Offer:
    """What the setup guide offers to turn on beside what it does with photos and videos (D169): asked apart, as it is
    not for everyone (faces are biometric data). On sets one switch and fetches its models; off sets it back."""

    setting: str  # the switch it turns on: "faces.enabled"
    title: str  # "Find people in pictures"
    what: str  # what it does, for someone new to kept
    models: tuple[str, ...] = ()  # its downloads (steps.models keys), fetched when it is turned on


@dataclass(frozen=True)
class Page:
    """A module's page (D116): its title, its link in the viewer's header, and the component it draws (a script of
    its own `resources` folder: /static/modules/<module>/<script>)."""

    title: str
    link: str  # the header's words: "🔍 Compare"
    tip: str
    component: str  # its element: "kept-compare"
    script: str  # its file in the module's static folder: "compare.js"


def static_dir(name: str) -> "Traversable | None":
    """The folder of a module's own browser files (its `resources`, beside the code that registered it) as an
    importlib.resources Traversable, or None: a folder in the source tree, a place inside app\\kept.zip (D125)."""
    return REGISTRY.resources(name)


def _composition() -> list[str]:
    from kept import installed

    return list(installed.MODULES)


# the modules of this build (D218): kept.installed says which packages, in their order
REGISTRY = plugpoints.Registry(_composition)


def register(module: Plugin) -> Plugin:
    """Called by a module when it is imported; registering the same name again replaces it (a reload, a test). Its
    own files (`resources`) are served at /static/modules/<name>/."""
    REGISTRY.register(module, sys._getframe(1).f_globals.get("__name__", ""))
    return module


def modules() -> list[Plugin]:
    """Every installed module, in the build's order (kept.installed), whatever order they were imported in: one
    registered from a package installed.py does not name is left out (D152), but a test's (`trial`). Each is kept's
    Plugin (every module and test makes one through `registry.Plugin`)."""
    return cast(list[Plugin], REGISTRY.plugins())


load = REGISTRY.load  # import the modules this build carries, once
# extension points (D218): each declared by the code that consumes it, as Point(id, type of its contributions, ...);
# a module contributes by the point's id in its manifest's `contributes`: {"kept.tray": (TrayItem(...),)}
declare = REGISTRY.declare
contributions = REGISTRY.contributions  # what was contributed to a point, in its order


def contributors(point: Point) -> list[tuple[Plugin, Any]]:
    """(module, contribution) for every contribution to the point, in its order."""
    return cast(list[tuple[Plugin, Any]], REGISTRY.contributors(point))


trial = REGISTRY.trial  # made-up manifests for a test's length, counted as installed
services = REGISTRY.services  # every function published under a service name, the highest ranking first
ask = REGISTRY.ask  # the one published function's answer, or `missing`


def published(module: Plugin, name: str, default: Any = None) -> Any:
    """What one module publishes under a service name (the value of its Service), or `default`."""
    return next((s.value for n, s in module.published() if n == name), default)


def service(name: str, source: str | None = None) -> Callable:
    """The one function published under a service name: the first in the build's order, or, for a message's own
    services (its card, its files, its links: store/items.py), the one its source's module publishes (D060, D115:
    `source` is that module's name). Unavailable when no module publishes it."""
    return REGISTRY.service(name, source)
