"""Modules (D068): the pluggable parts of each extension point, with their checks and their own limits.

An extension point is an ordered list on the settings page (video transcript sources, voice transcript sources...).
Each module of it declares: its title, a **check** (can it run here, and if not, what fixes it; a check that would ask
an outside site runs only when the user presses Test), and the **limits** of the resources it uses (one request at a
time to a host with a pause between, the GPU's one slot), from which the runner builds its limiters (D061).
"""

import json
import logging
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.modules")
PROJECT_CMD = "a Command Prompt in the project folder"  # where a part not built yet is built (scripts\build-*.cmd)


from kept.core import registry  # noqa: E402
from kept.core.limits import Limit  # noqa: E402  (declared here by the engines; one registry: core/limits.py, D118)

# its point (D068, D218): each module's engines in the extension points (check, Test, limits)
ENGINES = registry.declare(registry.Point("kept.engines", object))


@dataclass(frozen=True)
class Module:
    point: str
    key: str
    title: str
    check: Callable[
        ["Settings", bool], dict[str, Any]
    ]  # (settings, live) -> {state: ok|warn|off, detail, where?, commands?}
    limits: dict[str, Limit] = field(default_factory=dict)


def web_check(url: str, site: str, live: bool) -> dict[str, Any]:
    """An engine's check that a site answers: asked only when the user presses Test (`live`)."""
    if not live:
        return {"state": "off", "detail": f"asks {site}: press Test to check it answers"}
    from kept.core import web

    try:
        body = web.get(url, {"User-Agent": "kept archiver"}, site, timeout=15)
        if url.endswith("captions=1") and "captions" not in body.decode("utf-8", "replace"):
            return {"state": "warn", "detail": f"{site} answers, but without captions"}
        return {"state": "ok", "detail": f"{site} answers"}
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):  # the server answered: reachable (no neutral page to ask)
            return {"state": "ok", "detail": f"{site} answers ({e.code} for the test address)"}
        return {"state": "warn", "detail": f"{site} answered {e.code} {e.reason}"}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"state": "warn", "detail": f"{site} cannot be reached: {e}"}


def all_engines() -> list[Module]:
    """Every engine of every extension point, each declared by its module (D101: `engines` in the manifest), in the
    build's order."""
    from kept.core import registry

    return registry.contributions(ENGINES)


def find(point: str, key: str) -> Module | None:
    return next((m for m in all_engines() if m.point == point and m.key == key), None)


def check(point: str, key: str, live: bool = False) -> dict[str, Any]:
    """A module's check, never raising: what the settings page shows beside it."""
    from kept.core import settings

    module = find(point, key)
    if module is None:
        return {"state": "warn", "detail": f"no module {key!r} for {point}"}
    try:
        return module.check(settings.load(), live)
    except Exception as e:  # a check must never break the page
        log.warning("module check %s/%s failed: %s", point, key, e)
        return {"state": "warn", "detail": f"the check itself failed: {e}"}


def limits() -> dict[str, Limit]:
    """Every limit the modules declare, sized as in force (their settings read): the steps' semaphores (D118)."""
    from kept.core.limits import sized

    return sized()


def as_json(point: str, key: str, live: bool) -> bytes:
    return json.dumps(check(point, key, live), ensure_ascii=False).encode("utf-8")


def built(what: str, path: Path, script: str) -> dict[str, Any]:
    if path.exists():
        return {"what": what, "state": "ok", "detail": "ready"}
    from kept.core import config

    if config.INSTALLED:  # a part of the app is missing: nothing to build here
        return {"what": what, "state": "warn", "detail": f"{path.name} is missing from the app: reinstall kept"}
    return {"what": what, "state": "warn", "detail": "not built yet", "where": PROJECT_CMD, "commands": [script]}
