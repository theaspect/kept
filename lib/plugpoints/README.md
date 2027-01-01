# plugpoints

Extension points, services and plug-ins for Python, after Eclipse's platform and OSGi: **the code that consumes declares a point, and
plug-ins contribute to it by its id**. The core of your application then knows no plug-in, and a plug-in never imports
the code that uses it.

Standard library only, Python 3.12 or later, one module. Apache-2.0.

## Why

A modular application usually starts with a core that knows its modules: a list of menu items here, a table of
pages there, an `if source == "x"` somewhere else. Each new module means a change to the core.

plugpoints turns it around, as Eclipse does:

- a **point** is declared by its *consumer*: the menu declares "menu items go here, each a `MenuItem`";
- a **plug-in** *contributes* to points by their ids: it names `"app.menu"`, it does not import the menu;
- a **registry** holds one build's plug-ins in the order the host gives, and answers "what was contributed to this
  point?".

Adding a module adds its contributions everywhere it has any; removing it removes them. The core does not change.

## Install

```
pip install plugpoints
```

or from the repository: `pip install git+https://github.com/theaspect/plugpoints`. It has no dependencies, and its
build needs none either (`build_backend.py` is its own build backend).

## A quick example

```python
from collections.abc import Callable
from dataclasses import dataclass

from plugpoints import Plugin, Point, Registry, Service


# --- the consumer: the menu declares its point and the type of what goes in it
@dataclass(frozen=True)
class MenuItem:
    label: str
    choose: Callable[[], object]
    order: int = 100


MENU = Point("app.menu", MenuItem, order=lambda item: item.order)

# --- the host: its build is these packages, in this order (a real host lists its own: ["app.reports", ...])
registry = Registry(lambda: ["__main__"])

# --- a plug-in (in a package of its own, usually): it contributes to the menu by the point's id, and publishes a
# service; it never imports the menu's code
registry.register(
    Plugin(
        "reports",
        "Reports",
        contributes={"app.menu": (MenuItem("Monthly report", lambda: print("report"), order=10),)},
        services={"render-report": Service(lambda month: f"report for {month}")},
    )
)

# --- the menu draws what was contributed, knowing no plug-in
for item in registry.contributions(MENU):
    print(item.label)  # Monthly report

print(registry.ask("render-report", "2026-01"))  # report for 2026-01
```

`registry.load()` imports the packages of the build (each registers its plug-ins as it is imported); `plugins()`,
`contributions()` and the service lookups call it for you.

## Concepts

### Point

```python
Point(id, type=object, many=True, order=None)
```

- `id`: a string, by convention the host's prefix and a name: `"app.menu"`.
- `type`: what each contribution must be (a type or a tuple of types). A contribution of another type is refused with
  a `TypeError` naming the plug-in, when the point is read.
- `many`: `False` for a point that uses one contribution, the first in order (`registry.one(point)`).
- `order`: a sort key over the contributions. Without it they come in the build's order.

A point is a plain value: declare it next to the code that reads it, with `registry.declare(point)` so a
test can find contributions to ids nobody declared (`registry.undeclared()`).

### Plugin

```python
Plugin(name, title, services={}, contributes={}, resources="", version="0.0.0", provides=(), requires=())
```

- `contributes`: a point's id -> a tuple of contributions.
- `services`: a name -> a `Service`, or a tuple of them (below). A bare value (a function) still works as
  `Service(value)` but is deprecated: registering it warns (DeprecationWarning), and it goes in 0.3.0.
- `resources`: a folder of the plug-in's own files beside the code that registered it (`"web"`);
  `registry.resources(name)` finds it with `importlib.resources`, on disk or inside a zip.
- `version`: Semantic Versioning, as OSGi's Bundle-Version; `provides`, `requires`: its capabilities and
  requirements (below).

### Services, as OSGi's

```python
Service(value, ranking=0, properties={})
```

What others call (a function, mostly), its ranking and its properties. Several plug-ins may publish under one name,
and one plug-in several (a tuple). A lookup gives them **the highest ranking first**, then in the build's order, as
OSGi does; a filter over their properties narrows it:

```python
registry.services("translator", "(&(language=ru)(local=true))")  # every matching value, best first
registry.service("translator")  # the best one; Unavailable when none
registry.ask("translator", text, missing=None, filter="(language=ru)")
registry.references("translator")  # ServiceReference(plugin, name, service), with attributes() for filters
```

A filter sees a service's properties, `objectClass` (its name), `service.ranking` and `plugin` (its plug-in's name).

### Filters, as OSGi's

`Filter("(&(language=ru)(strength>=2))")`: RFC 1960's LDAP syntax, as OSGi uses it. `(a=v)`, `(a~=v)` (case and
spaces ignored), `(a>=v)`, `(a<=v)`, `(a=*)` (present), `(a=x*y)` (substrings), `(&...)`, `(|...)`, `(!...)`;
`\(`, `\)`, `\*`, `\\` escape. Names ignore case. A value is read as the attribute's type: a number, a `Version`,
a boolean (`true`), text; a list matches when one of its items does. A filter that does not parse raises ValueError.
`Filter.escape(value)` makes a value safe to put in a filter (`f"(type={Filter.escape(name)})"`);
`Filter.all(*filters)` and `Filter.any(*filters)` join filters by `&` and `|`, leaving the empty ones out.

### Requirements and capabilities, as OSGi's module layer

```python
Capability(namespace, attributes={})  # Provide-Capability
Requirement(namespace, filter="", optional=False, multiple=False)  # Require-Capability
```

A plug-in provides capabilities and states requirements: `Capability("app.data", {"type": "text:ocr"})`,
`Requirement("app.data", "(type=text:*)")`. Every plug-in also provides its identity (namespace `osgi.identity`: its
name and `version`) and one `osgi.service` capability per service (`objectClass` and its properties), so a requirement
can ask for a plug-in at a version range or for a service. `providers(requirement)` says who meets it,
`unresolved()` which mandatory ones nothing meets (as OSGi's resolver would refuse them), `ordered()` the plug-ins
with providers first. `Version.parse("1.2.3")` compares as OSGi's versions. The registry reads a plug-in's
`capabilities()` and `requirements()`: a subclass of `Plugin` may add some of its own, derived from its other fields
(a host's own declaration of what a plug-in takes and makes, for one).

`Plugin` is a frozen dataclass: subclass it to add fields of your own while you move them to points.

### Events, as OSGi's Event Admin

```python
events = Events(registry)
events.subscribe("app/chat/*", lambda event: print(event.topic, event.properties))  # returns a function to stop
events.send("app/chat/changed", {"chat": 7})  # each handler taking it, now, on this thread
```

An event is a topic (tokens between slashes, the general first: `app/chat/changed`) and its properties. A handler
takes a topic, `*`, or the topics under one (`app/chat/*`, not `app/chat` itself), and may add a filter over the
event's properties (the topic among them as `event.topics`). A plug-in publishes its handlers as services named
`EVENT_HANDLER` (`"event.handler"`) with the properties `event.topics` (one pattern or a list) and `event.filter`;
others subscribe while running. `send` hands the event to the plug-ins' handlers first, the best ranking first, then
to the subscribed ones in the order they came, and says how many took it. A handler that raises is logged and the
others still get the event. `handlers(event)` says who would take it. Events stay in the process: carrying them to
another is the host's.

### Registry

```python
Registry(composition)
```

`composition` is a function returning the build's packages in their order. It decides two things:

- **which plug-ins count**: one registered from a package the composition does not name is left out, even when
  something imported it;
- **their order**: plug-ins come in the composition's order, whatever order they were imported in.

| Method | Answers |
| --- | --- |
| `register(plugin, package="")` | records it (the same name again replaces it); `package` defaults to the caller's module |
| `plugins()` / `plugin(name)` | the build's plug-ins, in order / one of them |
| `contributions(point)` | what was contributed to the point, in its order |
| `contributors(point)` | the same as `(plugin, contribution)` pairs |
| `one(point)` | the first contribution; `Unavailable` when there is none |
| `references(name, filter=None)` | the services published under the name, best first, as `ServiceReference`s |
| `services(name, filter=None)` / `service(name, plugin=None, filter=None)` / `ask(...)` | their values, as above |
| `providers(requirement)` | `(plugin, capability)` for each capability meeting it |
| `unresolved()` | `(plugin name, requirement)` for each mandatory requirement nothing meets |
| `ordered()` | the plug-ins, each after those providing what it requires; ValueError for a circle |
| `resources(name)` | a plug-in's own files |
| `declare(point)` / `points()` | records a point as its consumer declares it / the declared ones |
| `undeclared()` | `(plugin, id)` for each contribution to an id nobody declared: a typo, never read |
| `ambiguous()` | `(point id, plug-ins)` for each declared point taking one that has several: all but the first never read |
| `trial(*plugins)` | a context manager: made-up plug-ins counted as in the build for a test's length; one named like a plug-in of the build stands in for it, which is back after |
| `forget(name)` | takes a plug-in out |
| `generation` | counts every change, for caches of your own |

Lookups are cached until the next change.

### Testing with `trial`

```python
with registry.trial(Plugin("fake", "Fake", contributes={"app.menu": (MenuItem("Try", print),)})):
    assert [i.label for i in registry.contributions(MENU)][-1] == "Try"
# gone again here
```

## Compared with

- **Entry points** (`importlib.metadata`) find installed distributions' plug-ins; plugpoints says what they contribute
  and to which consumer, and orders them by the host's composition. They combine well: an entry point can name the
  package to put in the composition.
- **pluggy** (pytest's) calls hooks: a consumer calls every implementation of a function. plugpoints holds data
  contributions (menu items, pages, settings) that the consumer reads and draws, plus services when a call is meant.
- **stevedore** loads drivers and extensions through entry points; plugpoints has no loading of its own beyond
  importing the host's packages.
- **Eclipse**: points and extensions are the same idea; the schema of a point is a Python type, and contributions
  are Python values rather than XML.
- **Envisage** (Enthought) is Eclipse's plug-in model in Python too: extension points as list traits, contributions
  by plug-in order, and a service registry with properties queried by Python expressions. plugpoints needs no
  Traits, checks a contribution's type when it is read and names the plug-in that gave a wrong one, and ranks
  services rather than keeping registration order.
- **iPOPO / Pelix** is OSGi in Python: bundles with a lifecycle, a dynamic service registry with LDAP filters and
  ranking, and a component model after Declarative Services (`@Requires`, `@Validate`). plugpoints is the static
  part of that world (a build fixed at start, no threads, no install or removal while running), and compares a
  filter's value as the property's type, not its `repr`.
- **OSGi**, which Eclipse runs on, is its other source: services published under a name and looked up by it. What
  plugpoints shares with OSGi, where it differs (one process, a static build: no class loaders, nothing installed
  while running) and what it may take next are in [.claude/specs/30-OSGI.md](.claude/specs/30-OSGI.md).

## Notes

- Plug-ins register when their modules are imported; register at import time, read afterwards. Registration is not
  locked: do it from one thread, as imports are.
- The platform imports only the standard library, and knows no point of its own.

## Development

```
python -m unittest                         # the tests
python build_backend.py --out dist         # the sdist and the wheel, the same bytes for the same tree
pip install -e .                           # an editable install
```

Releasing: set the version in `pyproject.toml`, then push a tag `v<version>`. The `publish` workflow tests, builds and,
once the owner approves, uploads it to PyPI by trusted publishing (`publish.py`, standard library too): no token is kept
anywhere. The rules for changing plugpoints are in [.claude/CLAUDE.md](.claude/CLAUDE.md).

plugpoints was extracted from [kept](https://github.com/theaspect/kept), an archive of your messages, where every
source, step and page is a plug-in.

## License

Apache-2.0: see [LICENSE](LICENSE).
