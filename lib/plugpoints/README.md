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

from plugpoints import Plugin, Point, Registry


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
        services={"render-report": lambda month: f"report for {month}"},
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
Plugin(name, title, services={}, contributes={}, resources="")
```

- `contributes`: a point's id -> a tuple of contributions.
- `services`: a name -> what others call (a function, mostly): the many-providers, ask-by-name side, like OSGi's
  service registry. `registry.services(name)` lists every provider, `service(name)` gives the first in the build's
  order (or the named plug-in's: `service(name, "reports")`), and `ask(name, *args, missing=None)` calls it, or
  answers `missing` when no plug-in publishes it.
- `resources`: a folder of the plug-in's own files beside the code that registered it (`"web"`);
  `registry.resources(name)` finds it with `importlib.resources`, on disk or inside a zip.

`Plugin` is a frozen dataclass: subclass it to add fields of your own while you move them to points.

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
| `services(name)` / `service(name, plugin=None)` / `ask(...)` | the services, as above |
| `resources(name)` | a plug-in's own files |
| `declare(point)` / `points()` | records a point as its consumer declares it / the declared ones |
| `undeclared()` | `(plugin, id)` for each contribution to an id nobody declared: a typo, never read |
| `trial(*plugins)` | a context manager: made-up plug-ins counted as in the build for a test's length |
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
