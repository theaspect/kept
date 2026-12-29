"""plugpoints: extension points and the plug-ins contributing to them, after Eclipse's platform and OSGi.

- A consumer declares a `Point`: its id, the type of what is contributed to it, one or many, their order.
- A plug-in (`Plugin`) contributes to points by their ids, so it never imports its consumers, and publishes services:
  named functions others call.
- The host says which packages make up its build, in their order (its composition). A plug-in registered from a
  package the composition does not name counts for nothing, but a test's (`Registry.trial`).

The platform knows no point of its own and nothing of its host. Standard library only.

    TRAY = Point("app.tray", TrayItem)                        # the tray's module: it consumes
    Plugin("startup", "Start with Windows",                   # a plug-in: it provides
           contributes={"app.tray": (TrayItem(...),)})
    for item in registry.contributions(TRAY): ...
"""

import importlib
import logging
import sys
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # importlib.resources is loaded where a folder is asked for
    from importlib.resources.abc import Traversable

__all__ = ["Plugin", "Point", "Registry", "Unavailable"]

log = logging.getLogger("plugpoints")


class Unavailable(Exception):
    """Nothing provides what was asked for here: no plug-in publishes the service, none contributes to the point."""


@dataclass(frozen=True)
class Point:
    """An extension point, declared by the code that consumes it. Plug-ins contribute to it by its id."""

    id: str  # "app.tray": the host's prefix, then the point's own name
    type: type | tuple[type, ...] = object  # each contribution is one of these; another is refused when read
    many: bool = True  # False: one is used, the first in the build's order (Registry.one)
    order: Callable[[Any], Any] | None = None  # a sort key over the contributions; None: the build's order


@dataclass(frozen=True)
class Plugin:
    """What a plug-in brings: its contributions to points, its services, its own files."""

    name: str  # unique in the build: "startup"
    title: str  # for people: "Start with Windows"
    services: dict[str, Any] = field(default_factory=dict)  # name -> what others call (a function, mostly)
    contributes: dict[str, tuple] = field(default_factory=dict)  # a point's id -> what it contributes to it
    resources: str = ""  # its own files: a folder beside the code registering it ("web")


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
        """Register made-up plug-ins for a test's length, counted as in the build; then they are gone again."""
        for plugin in plugins:
            self._plugins[plugin.name] = plugin
            self._from[plugin.name] = "a test"
            self._trials.add(plugin.name)
        self._changed()
        try:
            yield plugins[0] if len(plugins) == 1 else plugins
        finally:
            for plugin in plugins:
                self.forget(plugin.name)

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

    def one(self, point: Point) -> Any:
        """The contribution used of a point taking one: the first in its order. Unavailable when there is none."""
        found = self.contributions(point)
        if not found:
            raise Unavailable(f"nothing contributes to {point.id!r}")
        return found[0]

    # ---------------------------------------------------------------- services
    def services(self, name: str) -> list[Any]:
        """Every function published under the name, in the build's order."""
        return [p.services[name] for p in self.plugins() if name in p.services]

    def service(self, name: str, plugin: str | None = None) -> Any:
        """The one function published under the name: the first in the build's order, or the named plug-in's.
        Unavailable when none publishes it."""
        key = f"service {plugin or ''}/{name}"
        found = self._found.get(key)
        if found is not None:
            return found
        if plugin is not None:
            own = self.plugin(plugin)
            if own is None or name not in own.services:
                raise Unavailable(f"{plugin} does not publish {name!r}")
            found = own.services[name]
        else:
            providers = self.services(name)
            if not providers:
                raise Unavailable(f"nothing publishes {name!r}")
            found = providers[0]
        self._found[key] = found
        return found

    def ask(self, name: str, *args: Any, missing: Any = None) -> Any:
        """The answer of the one function published under the name, or `missing` when none publishes it."""
        try:
            provider = self.service(name)
        except Unavailable:
            return missing
        return provider(*args)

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
