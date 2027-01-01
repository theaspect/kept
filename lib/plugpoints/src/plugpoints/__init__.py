"""plugpoints: extension points and the plug-ins contributing to them, after Eclipse's platform and OSGi.

- A consumer declares a `Point`: its id, the type of what is contributed to it, one or many, their order.
- A plug-in (`Plugin`) contributes to points by their ids, so it never imports its consumers, and publishes services:
  `Service`s under a name, with a ranking and properties, found by name and an OSGi filter (`Filter`).
- A plug-in provides `Capability`s and states `Requirement`s, as OSGi's module layer: the registry says who provides
  what a requirement asks for, which mandatory requirements nothing meets, and an order where providers come first.
- Events on topics, as OSGi's Event Admin (`Events`): sent to the plug-ins' handlers (services named
  `event.handler`, with the topics they take) and to those subscribed while running.
- The host says which packages make up its build, in their order (its composition). A plug-in registered from a
  package the composition does not name counts for nothing, but a test's (`Registry.trial`).

The platform knows no point of its own and nothing of its host. Standard library only.

    TRAY = Point("app.tray", TrayItem)                        # the tray's module: it consumes
    Plugin("startup", "Start with Windows",                   # a plug-in: it provides
           contributes={"app.tray": (TrayItem(...),)})
    for item in registry.contributions(TRAY): ...
"""

import functools
import importlib
import logging
import re
import sys
import threading
import warnings
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # importlib.resources is loaded where a folder is asked for
    from importlib.resources.abc import Traversable

__all__ = [
    "EVENT_HANDLER",
    "Capability",
    "Event",
    "Events",
    "Filter",
    "Plugin",
    "Point",
    "Registry",
    "Requirement",
    "Service",
    "ServiceReference",
    "Unavailable",
    "Version",
]

log = logging.getLogger("plugpoints")


class Unavailable(Exception):
    """Nothing provides what was asked for here: no plug-in publishes the service, none contributes to the point."""


# ---------------------------------------------------------------- versions, as OSGi's


@functools.total_ordering
@dataclass(frozen=True)
class Version:
    """major.minor.micro.qualifier, compared in that order (the qualifier as text), as OSGi's `Version`."""

    major: int = 0
    minor: int = 0
    micro: int = 0
    qualifier: str = ""

    @classmethod
    def parse(cls, text: "str | Version") -> "Version":
        """ "1", "1.2", "1.2.3" or "1.2.3.beta"; a Version as it is. ValueError for anything else."""
        if isinstance(text, Version):
            return text
        found = re.fullmatch(r"\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.([\w-]+))?\s*", str(text))
        if not found:
            raise ValueError(f"not a version: {text!r}")
        major, minor, micro, qualifier = found.groups()
        return cls(int(major), int(minor or 0), int(micro or 0), qualifier or "")

    def _key(self) -> tuple[int, int, int, str]:
        return self.major, self.minor, self.micro, self.qualifier

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() < other._key()

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.micro}" + (f".{self.qualifier}" if self.qualifier else "")


# ---------------------------------------------------------------- filters, OSGi's (RFC 1960's LDAP syntax)


class Filter:
    """An OSGi filter over a dictionary of attributes: `(&(language=ru)(strength>=2))`.

    `(a=v)` equal, `(a~=v)` approximately (case and spaces ignored), `(a>=v)`, `(a<=v)`, `(a=*)` present, `(a=x*y)`
    substrings; `(&...)`, `(|...)`, `(!...)`; `\\(`, `\\)`, `\\*`, `\\\\` escape. Attribute names ignore case. The value is
    read as the attribute's type: a number, a `Version`, a boolean ("true"), text; a list matches when one of its
    items does. ValueError for a filter that does not parse."""

    def __init__(self, text: str) -> None:
        self.text = text
        self._at = 0
        self._tree = self._filter()
        self._space()
        if self._at != len(text):
            raise ValueError(f"filter {text!r}: unexpected {text[self._at :]!r}")

    def __repr__(self) -> str:
        return f"Filter({self.text!r})"

    @staticmethod
    def escape(value: Any) -> str:
        """A value as a filter's text: backslashes, parentheses and stars escaped, so it is matched as it is:
        `f"(type={Filter.escape(name)})"`."""
        return re.sub(r"([\\()*])", r"\\\1", str(value))

    @staticmethod
    def all(*filters: "str | Filter | None") -> str:
        """The filters joined by `&` (each must match), the empty ones and None left out; one alone as it is."""
        return _joined("&", filters)

    @staticmethod
    def any(*filters: "str | Filter | None") -> str:
        """The filters joined by `|` (one must match), the empty ones and None left out; one alone as it is."""
        return _joined("|", filters)

    def matches(self, attributes: Mapping[str, Any]) -> bool:
        lowered = {str(k).lower(): v for k, v in attributes.items()}
        return self._eval(self._tree, lowered)

    # -- parsing
    def _space(self) -> None:
        while self._at < len(self.text) and self.text[self._at].isspace():
            self._at += 1

    def _expect(self, char: str) -> None:
        self._space()
        if self._at >= len(self.text) or self.text[self._at] != char:
            raise ValueError(f"filter {self.text!r}: {char!r} expected at {self._at}")
        self._at += 1

    def _filter(self) -> tuple:
        self._expect("(")
        self._space()
        op = self.text[self._at : self._at + 1]
        if op in ("&", "|"):
            self._at += 1
            parts = []
            self._space()
            while self.text[self._at : self._at + 1] == "(":
                parts.append(self._filter())
                self._space()
            if not parts:
                raise ValueError(f"filter {self.text!r}: {op} needs at least one filter")
            found: tuple = (op, parts)
        elif op == "!":
            self._at += 1
            found = ("!", self._filter())
        else:
            found = self._item()
        self._expect(")")
        return found

    def _item(self) -> tuple:
        match = re.compile(r"([^=~<>()\s][^=~<>()]*?)\s*(=|~=|>=|<=)").match(self.text, self._at)
        if not match:
            raise ValueError(f"filter {self.text!r}: an attribute and =, ~=, >= or <= expected at {self._at}")
        name, op = match.group(1).strip().lower(), match.group(2)
        self._at = match.end()
        parts, current = [], ""  # the value, split at unescaped stars
        while self._at < len(self.text) and self.text[self._at] != ")":
            char = self.text[self._at]
            if char == "\\" and self._at + 1 < len(self.text):
                current += self.text[self._at + 1]
                self._at += 2
                continue
            if char == "(":
                raise ValueError(f"filter {self.text!r}: '(' must be escaped in a value")
            if char == "*" and op == "=":
                parts.append(current)
                current = ""
            else:
                current += char
            self._at += 1
        parts.append(current)
        if op == "=" and parts == ["", ""]:
            return ("present", name)
        if op == "=" and len(parts) > 1:
            return ("substring", name, parts)
        return (op, name, parts[0])

    # -- matching
    def _eval(self, node: tuple, attributes: dict[str, Any]) -> bool:
        kind = node[0]
        if kind == "&":
            return all(self._eval(part, attributes) for part in node[1])
        if kind == "|":
            return any(self._eval(part, attributes) for part in node[1])
        if kind == "!":
            return not self._eval(node[1], attributes)
        name = node[1]
        if name not in attributes or attributes[name] is None:
            return False
        if kind == "present":
            return True
        value = attributes[name]
        values = list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]
        return any(_compare(kind, v, node[2]) for v in values)


def _compare(op: str, value: Any, wanted: Any) -> bool:
    """One attribute value against the filter's, read as the value's type."""
    if op == "substring":
        text, parts = str(value), wanted
        if not text.startswith(parts[0]) or not text.endswith(parts[-1]):
            return False
        at = len(parts[0])
        for part in parts[1:-1]:
            at = text.find(part, at)
            if at < 0:
                return False
            at += len(part)
        return at <= len(text) - len(parts[-1])
    try:
        if isinstance(value, bool):
            mine, theirs = value, wanted.strip().lower() == "true"
            return mine == theirs if op in ("=", "~=") else False
        if isinstance(value, (int, float)):
            theirs_number: float = float(wanted) if isinstance(value, float) else int(wanted.strip())
            return _ordered(op, value, theirs_number)
        if isinstance(value, Version):
            return _ordered(op, value, Version.parse(wanted))
    except ValueError:
        return False
    if op == "~=":
        return "".join(str(value).lower().split()) == "".join(wanted.lower().split())
    return _ordered(op, str(value), wanted)


def _ordered(op: str, value: Any, wanted: Any) -> bool:
    if op in ("=", "~="):
        return value == wanted
    return value >= wanted if op == ">=" else value <= wanted


def _joined(op: str, filters: "tuple[str | Filter | None, ...]") -> str:
    parts = [f.text if isinstance(f, Filter) else f for f in filters if f]
    for part in parts:
        Filter(part)  # each must parse: ValueError naming it otherwise
    return parts[0] if len(parts) == 1 else f"({op}{''.join(parts)})" if parts else ""


def _filter_of(filter: "str | Filter | None") -> "Filter | None":
    return Filter(filter) if isinstance(filter, str) else filter


# ---------------------------------------------------------------- services, requirements and capabilities


@dataclass(frozen=True)
class Service:
    """A service as OSGi's: what others call (a function, mostly), its ranking (the highest first, 0 by default) and
    its properties (what a filter looks at)."""

    value: Any
    ranking: int = 0
    properties: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ServiceReference:
    """A published service as found: its plug-in, its name, the service (value, ranking, properties)."""

    plugin: "Plugin"
    name: str
    service: Service

    @property
    def value(self) -> Any:
        return self.service.value

    def attributes(self) -> dict[str, Any]:
        """What a filter over services looks at: its properties, `objectClass` (its name), `service.ranking`, and the
        plug-in's name as `plugin`."""
        return {
            **self.service.properties,
            "objectClass": [self.name],
            "service.ranking": self.service.ranking,
            "plugin": self.plugin.name,
        }


@dataclass(frozen=True)
class Capability:
    """Something a plug-in provides, in a namespace, with attributes a requirement's filter looks at: as OSGi's
    `Provide-Capability: kept.data; type=text:ocr`."""

    namespace: str
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Requirement:
    """Something a plug-in needs, in a namespace, matched by a filter over the capabilities' attributes: as OSGi's
    `Require-Capability: kept.data; filter:="(type=text:*)"`. `optional`: met or not, the plug-in is resolved
    (`resolution:=optional`); `multiple`: it uses every provider, not one (`cardinality:=multiple`)."""

    namespace: str
    filter: str = ""
    optional: bool = False
    multiple: bool = False


IDENTITY = "osgi.identity"  # every plug-in provides one: its name and version
SERVICE = "osgi.service"  # and one per service it publishes: objectClass, its properties


@dataclass(frozen=True)
class Point:
    """An extension point, declared by the code that consumes it. Plug-ins contribute to it by its id."""

    id: str  # "app.tray": the host's prefix, then the point's own name
    type: type | tuple[type, ...] = object  # each contribution is one of these; another is refused when read
    many: bool = True  # False: one is used, the first in the build's order (Registry.one)
    order: Callable[[Any], Any] | None = None  # a sort key over the contributions; None: the build's order


@dataclass(frozen=True)
class Plugin:
    """What a plug-in brings: its contributions to points, its services, its capabilities and requirements, its own
    files."""

    name: str  # unique in the build: "startup"
    title: str  # for people: "Start with Windows"
    # name -> a Service, or several (a tuple of Services); a bare value is deprecated: Service(value), with a warning
    services: dict[str, Any] = field(default_factory=dict)
    contributes: dict[str, tuple] = field(default_factory=dict)  # a point's id -> what it contributes to it
    resources: str = ""  # its own files: a folder beside the code registering it ("web")
    version: str = "0.0.0"  # Semantic Versioning, as Bundle-Version (a Version, or its text)
    provides: tuple[Capability, ...] = ()
    requires: tuple[Requirement, ...] = ()

    def published(self) -> list[tuple[str, Service]]:
        """(name, Service) for each service it publishes, in its order; a bare value counts as Service(value)."""
        found = []
        for name, value in self.services.items():
            if not _is_service(value):
                found.append((name, Service(value)))
                continue
            found += [(name, one) for one in (value if isinstance(value, (tuple, list)) else (value,))]
        return found

    def bare(self) -> list[str]:
        """The names it publishes a bare value under (deprecated: a Service is the form)."""
        return [name for name, value in self.services.items() if not _is_service(value)]

    def capabilities(self) -> list[Capability]:
        """What it provides: its identity (name, version), one `osgi.service` capability per service, then its own."""
        identity = Capability(
            IDENTITY, {IDENTITY: self.name, "type": "plugpoints.plugin", "version": Version.parse(self.version)}
        )
        services = [
            Capability(SERVICE, {**s.properties, "objectClass": [name], "service.ranking": s.ranking})
            for name, s in self.published()
        ]
        return [identity, *services, *self.provides]

    def requirements(self) -> list[Requirement]:
        """What it requires: its `requires` (a subclass may add requirements of its own, as it may capabilities)."""
        return list(self.requires)


def _warn_bare(plugin: "Plugin") -> None:
    """A bare value in `services` is deprecated (D008): it is removed once its last user has moved to Service."""
    if names := plugin.bare():
        warnings.warn(
            f"plug-in {plugin.name}: publish {', '.join(names)} as Service(...); a bare value is deprecated",
            DeprecationWarning,
            stacklevel=3,
        )


def _is_service(value: Any) -> bool:
    return isinstance(value, Service) or (
        isinstance(value, (tuple, list)) and bool(value) and all(isinstance(v, Service) for v in value)
    )


class Registry:
    """The plug-ins of one build. A host makes one, gives it its composition, and its plug-ins register into it as
    they are imported (`load` imports the composition's packages, once)."""

    def __init__(self, composition: Callable[[], Sequence[str]]) -> None:
        self._composition = composition  # the build's packages in their order, asked for when first needed
        self._plugins: dict[str, Plugin] = {}
        self._from: dict[str, str] = {}  # a plug-in's name -> the package that registered it
        self._trials: set[str] = set()  # registered by a test (trial): counted as in the build for its length
        self._ordered: list[Plugin] | None = None  # plugins(), until the next change
        self._found: dict[str, Any] = {}  # what was looked up (services, contributions), until the next change
        self._points: dict[str, Point] = {}  # the points their consumers declared, by id
        self._loaded = False
        self._guard = threading.Lock()
        self.generation = 0  # counted up at each change: a host's own caches compare it

    # ---------------------------------------------------------------- the plug-ins
    def register(self, plugin: Plugin, package: str = "") -> Plugin:
        """Called by a plug-in as it is imported; the same name again replaces it (a reload, a test). `package` is
        where it comes from (one the composition names, or it counts for nothing); by default the caller's module."""
        self._plugins[plugin.name] = plugin
        self._from[plugin.name] = package or sys._getframe(1).f_globals.get("__name__", "")
        _warn_bare(plugin)
        self._changed()
        return plugin

    def forget(self, name: str) -> None:
        """Take a plug-in out (a test's stray one)."""
        self._plugins.pop(name, None)
        self._from.pop(name, None)
        self._trials.discard(name)
        self._changed()

    def load(self) -> None:
        """Import the packages of the build, once: each registers its plug-ins."""
        with self._guard:
            if self._loaded:
                return
            self._loaded = True
        for package in self._composition():
            importlib.import_module(package)

    def plugins(self) -> list[Plugin]:
        """Every plug-in of the build, in the composition's order whatever order they were imported in."""
        self.load()
        if self._ordered is None:
            place = {package: i for i, package in enumerate(self._composition())}
            ordered = []
            for p in self._plugins.values():
                if self._from.get(p.name, "") in place or p.name in self._trials:
                    ordered.append(p)
                    continue
                log.debug("plug-in %s (from %s) is not in the build: left out", p.name, self._from.get(p.name, "?"))
            self._ordered = sorted(ordered, key=lambda p: place.get(self._from.get(p.name, ""), len(place)))
        return list(self._ordered)

    def plugin(self, name: str) -> Plugin | None:
        """The plug-in of that name, if the build has it."""
        return next((p for p in self.plugins() if p.name == name), None)

    def package_of(self, name: str) -> str:
        """The package a plug-in was registered from."""
        return self._from.get(name, "")

    @contextmanager
    def trial(self, *plugins: Plugin) -> Generator[Plugin | tuple[Plugin, ...]]:
        """Register made-up plug-ins for a test's length, counted as in the build; then they are gone again, and a
        plug-in one of them stood in for by its name is back as it was (a trial named like a real plug-in once took
        that plug-in out of the build for every test after it)."""
        before = {p.name: (self._plugins.get(p.name), self._from.get(p.name), p.name in self._trials) for p in plugins}
        for plugin in plugins:
            self._plugins[plugin.name] = plugin
            self._from[plugin.name] = "a test"
            self._trials.add(plugin.name)
        self._changed()
        try:
            yield plugins[0] if len(plugins) == 1 else plugins
        finally:
            for name, (plugin, package, trial) in before.items():
                self.forget(name)
                if plugin is not None:
                    self._plugins[name] = plugin
                    self._from[name] = package or ""
                    if trial:
                        self._trials.add(name)
            self._changed()

    # ---------------------------------------------------------------- points
    def declare(self, point: Point) -> Point:
        """Record a point as its consumer declares it (when its module is imported), so that a contribution to an id
        nobody declared can be found (`undeclared`). Declaring the same id again replaces it (a reload)."""
        self._points[point.id] = point
        return point

    def points(self) -> list[Point]:
        """The declared points, by id."""
        return [self._points[key] for key in sorted(self._points)]

    def undeclared(self) -> list[tuple[str, str]]:
        """(plug-in, point id) for each contribution to a point nobody declared: a mistyped id, or a consumer whose
        module was not imported. Contributions to such an id are never read."""
        return [(p.name, key) for p in self.plugins() for key in p.contributes if key not in self._points]

    def contributors(self, point: Point) -> list[tuple[Plugin, Any]]:
        """(plug-in, contribution) for every contribution to the point, in its order. One of another type than the
        point's is refused: TypeError, naming the plug-in."""
        key = f"point {point.id}"
        if key not in self._found:
            found = []
            for plugin in self.plugins():
                for item in plugin.contributes.get(point.id, ()):
                    if not isinstance(item, point.type):
                        raise TypeError(f"{plugin.name} contributes a {type(item).__name__} to {point.id}")
                    found.append((plugin, item))
            if point.order is not None:
                order = point.order
                found.sort(key=lambda pair: order(pair[1]))
            self._found[key] = found
        return list(self._found[key])

    def contributions(self, point: Point) -> list[Any]:
        """Every contribution to the point, in its order."""
        return [item for _, item in self.contributors(point)]

    def ambiguous(self) -> list[tuple[str, list[str]]]:
        """(point id, plug-ins) for each declared point taking one contribution that has more than one: `one()` takes
        the first in its order and the others are never read (a forgotten duplicate, or two plug-ins competing)."""
        found = []
        for point in self.points():
            if point.many:
                continue
            givers = [p.name for p, _ in self.contributors(point)]
            if len(givers) > 1:
                found.append((point.id, givers))
        return found

    def one(self, point: Point) -> Any:
        """The contribution used of a point taking one: the first in its order. Unavailable when there is none."""
        found = self.contributions(point)
        if not found:
            raise Unavailable(f"nothing contributes to {point.id!r}")
        return found[0]

    # ---------------------------------------------------------------- services
    def references(self, name: str, filter: "str | Filter | None" = None) -> list[ServiceReference]:
        """Every service published under the name whose attributes the filter matches (`ServiceReference.attributes`),
        as OSGi orders them: the highest ranking first, then the build's order."""
        key = f"references {name}"
        if key not in self._found:
            found = [ServiceReference(p, n, s) for p in self.plugins() for n, s in p.published() if n == name]
            found.sort(key=lambda r: -r.service.ranking)  # stable: the build's order within a ranking
            self._found[key] = found
        wanted = _filter_of(filter)
        return [r for r in self._found[key] if wanted is None or wanted.matches(r.attributes())]

    def services(self, name: str, filter: "str | Filter | None" = None) -> list[Any]:
        """Every value published under the name (and matching the filter), the highest ranking first, then the
        build's order."""
        return [r.value for r in self.references(name, filter)]

    def service(self, name: str, plugin: str | None = None, filter: "str | Filter | None" = None) -> Any:
        """The one value published under the name: the highest ranking's (the first in the build's order among
        equals), or the named plug-in's; matching the filter. Unavailable when none does."""
        found = [r for r in self.references(name, filter) if plugin is None or r.plugin.name == plugin]
        if not found:
            raise Unavailable(f"{plugin} does not publish {name!r}" if plugin else f"nothing publishes {name!r}")
        return found[0].value

    def ask(self, name: str, *args: Any, missing: Any = None, filter: "str | Filter | None" = None) -> Any:
        """The answer of the one value published under the name (`service`), or `missing` when none is."""
        try:
            provider = self.service(name, filter=filter)
        except Unavailable:
            return missing
        return provider(*args)

    # ---------------------------------------------------------------- requirements and capabilities
    def providers(self, requirement: Requirement) -> list[tuple[Plugin, Capability]]:
        """(plug-in, capability) for each capability in the requirement's namespace that its filter matches, in the
        build's order."""
        wanted = Filter(requirement.filter) if requirement.filter else None
        return [
            (p, c)
            for p in self.plugins()
            for c in p.capabilities()
            if c.namespace == requirement.namespace and (wanted is None or wanted.matches(c.attributes))
        ]

    def unresolved(self) -> list[tuple[str, Requirement]]:
        """(plug-in, requirement) for each mandatory requirement nothing in the build provides, as OSGi's resolver
        would refuse it: a service nobody publishes, data nobody makes."""
        return [
            (p.name, r) for p in self.plugins() for r in p.requirements() if not r.optional and not self.providers(r)
        ]

    def ordered(self) -> list[Plugin]:
        """The plug-ins in an order where each comes after the others providing what it requires (itself aside),
        otherwise the build's order. ValueError naming them when they require each other in a circle."""
        plugins = self.plugins()
        after = {
            p.name: {q.name for r in p.requirements() for q, _ in self.providers(r) if q.name != p.name}
            for p in plugins
        }
        done: list[Plugin] = []
        placed: set[str] = set()
        while len(done) < len(plugins):
            ready = [p for p in plugins if p.name not in placed and after[p.name] <= placed]
            if not ready:
                left = sorted(p.name for p in plugins if p.name not in placed)
                raise ValueError(f"these plug-ins require each other in a circle: {', '.join(left)}")
            done.append(ready[0])
            placed.add(ready[0].name)
        return done

    # ---------------------------------------------------------------- files
    def resources(self, name: str) -> "Traversable | None":
        """A plug-in's own files (its `resources` folder, beside the code that registered it), as importlib.resources
        has them: a folder on disk or a place inside a zip. None: no such plug-in, or it has none."""
        plugin = self.plugin(name)
        if plugin is None or not plugin.resources:
            return None
        from importlib import resources

        return resources.files(self._from[name]).joinpath(*plugin.resources.split("/"))

    def _changed(self) -> None:
        self._ordered = None
        self._found.clear()
        self.generation += 1


# ---------------------------------------------------------------- events, as OSGi's Event Admin

EVENT_HANDLER = "event.handler"  # a service taking events: properties event.topics (a pattern or a list), event.filter
_TOPIC = re.compile(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*")


def _pattern(topic: str) -> str:
    """A topic a handler takes: a topic, `*` (every one), or one ending in `/*` (the topics under it)."""
    if topic == "*" or _TOPIC.fullmatch(topic.removesuffix("/*")):
        return topic
    raise ValueError(f"topic {topic!r}: tokens of letters, digits, _ and - between slashes; * alone or at the end")


@dataclass(frozen=True)
class Event:
    """What happened: a topic (`app/chat/changed`: tokens between slashes, from the general to the specific) and its
    properties. `matches("app/chat/*")`: whether a handler of that pattern takes it."""

    topic: str
    properties: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not _TOPIC.fullmatch(self.topic):
            raise ValueError(f"topic {self.topic!r}: tokens of letters, digits, _ and - between slashes")

    def matches(self, pattern: str) -> bool:
        if pattern == "*" or pattern == self.topic:
            return True
        return pattern.endswith("/*") and self.topic.startswith(pattern[:-1])


class Events:
    """Events as OSGi's Event Admin, in one process: `send` hands an event to every handler whose topics take it and
    whose filter (over the event's properties, `event.topics` among them as `event.topics`) matches, at once, on the
    sender's thread. The plug-ins' handlers come first (services named `EVENT_HANDLER`, best ranking first), then
    those subscribed while running, in the order they came. A handler that raises is logged and the others still get
    the event: a listener never breaks the one who told. Carrying events between processes is the host's."""

    def __init__(self, registry: "Registry | None" = None) -> None:
        self._registry = registry
        self._subscribed: list[tuple[tuple[str, ...], Filter | None, Callable[[Event], Any]]] = []
        self._guard = threading.Lock()

    def subscribe(
        self, topics: "str | Sequence[str]", handler: Callable[[Event], Any], filter: "str | Filter | None" = None
    ) -> Callable[[], None]:
        """Take the events of these topics (`app/chat/*`) while running; the function returned ends it."""
        entry = (
            tuple(_pattern(t) for t in ([topics] if isinstance(topics, str) else topics)),
            _filter_of(filter),
            handler,
        )
        with self._guard:
            self._subscribed.append(entry)

        def unsubscribe() -> None:
            with self._guard:
                if entry in self._subscribed:
                    self._subscribed.remove(entry)

        return unsubscribe

    def handlers(self, event: Event) -> list[Callable[[Event], Any]]:
        """Who takes the event, in the order they get it."""
        found = []
        attributes = {**event.properties, "event.topics": event.topic}
        for reference in self._registry.references(EVENT_HANDLER) if self._registry else []:
            given = reference.service.properties
            topics = given.get("event.topics") or ()
            patterns = [topics] if isinstance(topics, str) else list(topics)
            wanted = _filter_of(given.get("event.filter"))
            if any(event.matches(_pattern(t)) for t in patterns) and (wanted is None or wanted.matches(attributes)):
                found.append(reference.value)
        with self._guard:
            subscribed = list(self._subscribed)
        found += [
            h
            for patterns, wanted, h in subscribed
            if any(event.matches(t) for t in patterns) and (wanted is None or wanted.matches(attributes))
        ]
        return found

    def send(self, topic: "str | Event", properties: "Mapping[str, Any] | None" = None) -> int:
        """Hand the event to each handler that takes it, now; how many took it."""
        event = topic if isinstance(topic, Event) else Event(topic, dict(properties or {}))
        taken = 0
        for handler in self.handlers(event):
            try:
                handler(event)
            except Exception:
                log.exception("event %s: a handler failed", event.topic)
            taken += 1
        return taken
