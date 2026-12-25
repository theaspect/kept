"""The registry of modules (D101, specs/20-technical/90-MODULES.md): the core knows shapes, never implementations.

A module registers its manifest: the data it accepts and the results it produces (types such as `file:image`,
`text:transcript`), the services it publishes and consumes (`search:meaning`, `gpu`), its settings section, and a
factory for the runner steps that do its work when it can run here. The runner orders steps by type: a step waits for
every step or outside producer whose results match what it accepts. Which modules exist is said in one place,
`kept.installed` (the composition of this build); the core imports that list and nothing else. A module left out of
it counts for nothing even when something imports it (D152): `modules()` keeps the manifests registered from the
installed packages, and those a test registers for its length (`trial`).
"""

import importlib
import logging
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # importlib.resources is loaded where a folder is asked for
    from importlib.resources.abc import Traversable
    from pathlib import Path

log = logging.getLogger("kept.registry")


class Unavailable(Exception):
    """A module's service cannot run here (its model missing, switched off): the reason, said instead of an error."""


class LoginRequired(Exception):
    """A source is not logged in on this PC: the message says the command or the page that logs in (exit 4)."""


class Refused(Exception):
    """A module's route refused a request: the plain reason, answered as 400 (nothing typed is in it)."""


@dataclass(frozen=True)
class Manifest:
    name: str  # "ocr", "whisper", "embeddings"
    title: str  # for people: "Text in pictures"
    accepts: tuple[str, ...] = ()  # data types it works on
    produces: tuple[str, ...] = ()  # data types it makes (each result with its provenance, D090)
    publishes: tuple[str, ...] = ()  # services others may call
    consumes: tuple[str, ...] = ()  # services it calls on others
    settings: str = ""  # its section of the settings ("ocr": [ocr] in settings.toml)
    section: tuple = ()  # (icon, title, what it is about, folded by default) on the page
    declares: dict = field(default_factory=dict)  # "section.field" -> label, help, kind... (core/catalog.py)
    settings_type: type | None = None  # its section's class: its defaults
    parse: Callable[[dict], Any] | None = None  # its table of the layered settings -> an instance
    health: Callable[[Any], list] | None = None  # (settings) -> its checks for This PC: what, state, detail, fix
    engines: tuple = ()  # its engines in extension points (D068): check, Test, limits
    services: dict = field(default_factory=dict)  # service name -> the function others call (its tables stay its own)
    tables: tuple[str, ...] = ()  # its own tables in the shared databases (Q117): no one else's code reads them
    schema: str = ""  # its tables' statements in derived.sqlite (made with the file)
    steps: Callable[..., list] | None = None  # (settings, chat_id, label) -> its runner steps that can run here
    commands: dict = field(default_factory=dict)  # `kept GROUP`: group -> (summary, {action: cli.tree.Action})
    routes: dict = field(
        default_factory=dict
    )  # "GET /api/x" or "POST /api/x" -> fn(db, request) -> JSON (Refused: 400)
    jobs: tuple = ()  # its runs.jobs.Job entries: started from the Jobs page, as the core's
    limits: dict = field(
        default_factory=dict
    )  # name -> core.limits.Limit: what its work shares, how many at once (D118)
    models: tuple = ()  # its steps.models.Model entries: downloaded on demand, each saying
    # which settings need it (lean core item 15)
    doctor: Callable[..., list] | None = None  # (settings, running step names) -> [(key, what, unit, why)]: its steps
    # on in Settings that cannot run here (lean core item 18)
    pages: dict = field(default_factory=dict)  # "/path" -> Page: its own page in the viewer, with its header link
    caches: dict = field(default_factory=dict)  # key -> Cache: its files kept to save time, emptied on demand
    static: str = ""  # its own browser files: a folder beside the code registering it ("web"),
    # served at /static/modules/<name>/
    offer: "Offer | None" = None  # the setup guide offers to turn it on, apart from the levels (D169)
    tray: tuple = ()  # its TrayItem entries in the tray icon's menu (D210: modules provide, the tray only shows)
    stages: tuple = ()  # its Stage entries: its circles on a run's strip (D212)
    card_parts: str = ""  # the file in its `static` folder drawing its parts of a message card (D214): it exports
    # parts(kit) -> {type: (part, card) => template}
    levels: dict = field(default_factory=dict)  # its part of the guide's levels (D215): "light" | "recommended" |
    # "best" -> {"settings": {"section.field": value}, "models": [its downloads]}
    guide_checks: dict = field(default_factory=dict)  # its checks the guide shows (D215): what -> (plain words, needs
    # models: left out when Light, which wants none, is chosen)
    chats: "ChatSource | None" = None  # a source's chats: their ids, synced or imported, their mark (D217)
    text_words: str = ""  # its kind of text in words, for the search help's seen: (D216): "text in its pictures"
    chat_settings: dict = field(default_factory=dict)  # each chat's own switches it adds (D211): name -> label, kind,
    # default, help, short (the All chats table's header), choices; "applies": (settings, value) -> the settings a
    # sync of that chat runs with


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


_sources: tuple[object, dict[str, ChatSource]] | None = None  # (the modules it was read from, name -> its chats)


def chat_sources() -> dict[str, ChatSource]:
    """Every source's chats, by its module's name, in the build's order (asked for each chat a page lists: read once
    per set of modules)."""
    global _sources
    every = modules()
    if _sources is None or _sources[0] is not _ordered:
        _sources = (_ordered, {m.name: m.chats for m in every if m.chats is not None})
    return _sources[1]


def chat_source(chat_id: int) -> tuple[str, ChatSource]:
    """The source a chat belongs to (by its id: its band, else the source with none) and how its chats behave."""
    sources = chat_sources()
    for name, source in sources.items():
        if source.band is not None and source.band[0] <= chat_id <= source.band[1]:
            return name, source
    return next(((n, s) for n, s in sources.items() if s.band is None), ("", ChatSource()))


@dataclass(frozen=True)
class Stage:
    """A circle on a run's strip (D212), as a washing machine shows its program: the module whose steps make it up says
    how it looks, where it goes and why it does not run; the core's progress and the page only draw it."""

    name: str  # the start of its steps' phases: "reading text in pictures"
    icon: str  # its pictogram: "🔤"
    short: str  # its name under the circle, short so it never wraps: "OCR"
    order: int  # its place on the strip: messages 10, links 20, files 30, YouTube 40, text in pictures 50,
    # transcripts 60, the search index 70
    long: str = ""  # what a short name means, in its tip: "text in pictures"
    nudge: str = ""  # a pictogram centred by eye: "nudge-play" (a play triangle's weight is off its middle)
    needs_files: bool = False  # a chat's sync without downloads does not run it
    off: Callable[[Any, "dict | None"], str] | None = None  # (settings, the chat's own settings, or None for a run
    # over every chat) -> why it does not run, "" when it does


def stages() -> list[Stage]:
    """Every module's stages in their order on the strip."""
    return sorted((s for m in modules() for s in m.stages), key=lambda s: s.order)


def stage_looks() -> dict[str, dict[str, str]]:
    """How each stage looks, for the pages (the strip's pictograms and names)."""
    return {s.name: {"icon": s.icon, "short": s.short, "long": s.long, "nudge": s.nudge} for s in stages()}


@dataclass(frozen=True)
class TrayItem:
    """A module's item in the tray icon's menu (D210): the tray draws what the modules provide, in the build's order
    above Stop serve, and knows none of them. Read each time the menu opens, so never stale."""

    label: str  # "Start with Windows"
    choose: Callable[[], object]  # a click; a failure is logged and serve goes on
    ticked: Callable[[], bool | None] | None = None  # a switch: ticked or not; None from it leaves the item out this
    # time (it cannot be used here: the source tree, say). No function: a plain item, always shown


def tray_items() -> list[TrayItem]:
    """Every module's tray menu items, in the build's order."""
    return [item for m in modules() for item in m.tray]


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
    its own `static` folder: /static/modules/<module>/<script>)."""

    title: str
    link: str  # the header's words: "🔍 Compare"
    tip: str
    component: str  # its element: "kept-compare"
    script: str  # its file in the module's static folder: "compare.js"


def card_part_scripts() -> list[str]:
    """Each module's card-parts file, as the page loads it (D214), in the build's order."""
    return [f"/static/modules/{m.name}/{m.card_parts}" for m in modules() if m.card_parts and m.static]


def pages() -> dict[str, tuple[Manifest, Page]]:
    """Every module's page by its path, in the build's order."""
    return {path: (m, page) for m in modules() for path, page in m.pages.items()}


def static_dir(name: str) -> "Traversable | None":
    """The folder of a module's own browser files (its `static`, beside the code that registered it) as an
    importlib.resources Traversable, or None: a folder in the source tree, a place inside app\\kept.zip (D125)."""
    from importlib import resources

    module = next((m for m in modules() if m.name == name and m.static), None)
    if module is None:
        return None
    return resources.files(_from[name]).joinpath(*module.static.split("/"))


_modules: dict[str, Manifest] = {}
_from: dict[str, str] = {}  # manifest name -> the package that registered it
_ordered: list[Manifest] | None = None  # modules() in the build's order, until the next register()
_loaded = False
_single: dict[str, Callable] = {}  # service(): the provider of each service asked for, until the next register()
_guard = threading.Lock()
_trials: set[str] = set()  # manifests a test registered (trial): counted as installed for its length


def register(manifest: Manifest) -> Manifest:
    """Called by a module when it is imported; registering the same name again replaces it (a reload, a test)."""
    import sys

    global _ordered
    _modules[manifest.name] = manifest
    _from[manifest.name] = sys._getframe(1).f_globals.get("__name__", "")
    _ordered = None
    _single.clear()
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
    """Every installed module, in the build's order (kept.installed), whatever order they were imported in: a
    manifest registered from a package installed.py does not name is left out (D152), but a test's (`trial`)."""
    global _ordered
    load()
    if _ordered is None:  # asked for every message a sync records: sorted once
        from kept import installed

        place = {name: i for i, name in enumerate(installed.MODULES)}
        kept = [m for m in _modules.values() if _from.get(m.name, "") in place or m.name in _trials]
        for m in _modules.values():
            if m not in kept:
                log.debug("module %s (from %s) is not in installed.py: left out", m.name, _from.get(m.name, "?"))
        _ordered = sorted(kept, key=lambda m: place.get(_from.get(m.name, ""), len(place)))
    return list(_ordered)


@contextmanager
def trial(*manifests: Manifest) -> Generator[Manifest | tuple[Manifest, ...]]:
    """Register made-up manifests for a test's length, counted as installed; then they are gone again."""
    global _ordered
    for manifest in manifests:
        _modules[manifest.name] = manifest
        _from[manifest.name] = "a test"
        _trials.add(manifest.name)
    _ordered = None
    _single.clear()
    try:
        yield manifests[0] if len(manifests) == 1 else manifests
    finally:
        for manifest in manifests:
            _modules.pop(manifest.name, None)
            _from.pop(manifest.name, None)
            _trials.discard(manifest.name)
        _ordered = None
        _single.clear()


def services(name: str) -> list[Callable]:
    """The functions every module publishes under a service name, in the build's order: "documents" (the texts it
    made, for the search index), "texts-of-message" (what it read in one message's files)."""
    return [m.services[name] for m in modules() if name in m.services]


def service(name: str, source: str | None = None) -> Callable:
    """The one function published under a service name: the first in the build's order, or, for a message's own
    services (its card, its files, its links: store/items.py), the one its source's module publishes (D060, D115:
    `source` is that module's name). Unavailable when no module publishes it."""
    if source is not None:
        mine = _single.get(f"{source}/{name}")
        if mine is not None:
            return mine
        for module in modules():
            if module.name == source and name in module.services:
                _single[f"{source}/{name}"] = module.services[name]
                return module.services[name]
        raise Unavailable(f"{source} publishes no {name!r}")
    found = _single.get(name)
    if found is not None:
        return found
    providers = services(name)
    if not providers:
        raise Unavailable(f"no module publishes {name!r}")
    _single[name] = providers[0]
    return providers[0]


def ask(name: str, *args: Any, missing: Any = None) -> Any:
    """The answer of the one function published under `name`, or `missing` when no module publishes it (a module
    not in this build: nothing read, nothing heard)."""
    try:
        provider = service(name)
    except Unavailable:
        return missing
    return provider(*args)


def commands() -> dict[str, tuple[str, dict]]:
    """Every module's command groups (`kept telegram ...`), in the build's order; the first module naming a group
    wins."""
    found: dict[str, tuple[str, dict]] = {}
    for m in modules():
        for group, spec in m.commands.items():
            found.setdefault(group, spec)
    return found


def route(method: str, path: str) -> Callable | None:
    """The module's function answering a viewer request ("GET", "/api/telegram"), or None: called with the archive
    and the request (the query's parameters, or the posted JSON), it answers what is sent back as JSON."""
    key = f"{method} {path}"
    return next((m.routes[key] for m in modules() if key in m.routes), None)


def text_kinds() -> list[tuple[str, Callable]]:
    """(kind, its texts-of-message service) for every module adding text to messages, in the build's order: the kind
    is the type it produces ("text:ocr" -> "ocr"), a column of the word index (`seen:ocr`, D105)."""
    found = []
    for m in modules():
        if "texts-of-message" not in m.services:
            continue
        kind = next((p.partition(":")[2] for p in m.produces if p.startswith("text:") and p != "text:"), m.name)
        found.append((kind, m.services["texts-of-message"]))
    return found


def seen_kinds() -> list[tuple[str, str]]:
    """(kind, its words) for the search's seen: filter (D216): the message's own text, then each module's kind of
    text, in the build's order."""
    words = {m.name: m.text_words for m in modules()}
    found = [("text", "the message's own text")]
    for kind, service in text_kinds():
        module = next((m for m in modules() if m.services.get("texts-of-message") is service), None)
        found.append((kind, words.get(module.name, "") if module else ""))
    return found


def publishing(service: str) -> list[Manifest]:
    """The modules that publish a service (its family matches: "search" finds "search:meaning")."""
    return [m for m in modules() if any(matches(s, service) for s in m.publishes)]


def matches(one: str, other: str) -> bool:
    """Two types of one family: "text:" and "text:ocr" match, "file:video" and "file:" match, "text:" and "file:"
    do not."""
    return one.startswith(other) or other.startswith(one)


def upstream(accepts: tuple[str, ...], producers: dict[str, tuple[str, ...]], own: str = "") -> tuple[str, ...]:
    """The producers (by name) whose results a step accepting `accepts` waits for."""
    return tuple(
        name for name, made in producers.items() if name != own and any(matches(p, a) for p in made for a in accepts)
    )


def steps(settings: Any, chat_id: int | None = None, label: str = "", accepting: str = "") -> list:
    """Every module's runner steps that can run here, as the settings enable them; `accepting` ("text:"): only the
    modules that accept that type are asked (the others' engines are not even made)."""
    found: list = []
    for manifest in modules():
        if manifest.steps is None:
            continue
        if accepting and not any(matches(a, accepting) for a in manifest.accepts):
            continue
        found += manifest.steps(settings, chat_id, label)
    return found
