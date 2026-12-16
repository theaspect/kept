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
from typing import Any

log = logging.getLogger("kept.modules")


@dataclass(frozen=True)
class Limit:
    slots: int = 1          # at once
    every: float = 0.0      # seconds between two starts


@dataclass(frozen=True)
class Module:
    point: str
    key: str
    title: str
    check: Callable[[Any, bool], dict[str, Any]]   # (settings, live) -> {state: ok|warn|off, detail, where?, commands?}
    limits: dict[str, Limit] = field(default_factory=dict)


def _web_check(url: str, site: str, live: bool) -> dict[str, Any]:
    if not live:
        return {"state": "off", "detail": f"asks {site}: press Test to check it answers"}
    from kept.core import web
    try:
        body = web.get(url, {"User-Agent": "Kept archiver"}, site, timeout=15)
        if url.endswith("captions=1") and "captions" not in body.decode("utf-8", "replace"):
            return {"state": "warn", "detail": f"{site} answers, but without captions"}
        return {"state": "ok", "detail": f"{site} answers"}
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):  # the server answered: reachable (no neutral page to ask)
            return {"state": "ok", "detail": f"{site} answers ({e.code} for the test address)"}
        return {"state": "warn", "detail": f"{site} answered {e.code} {e.reason}"}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"state": "warn", "detail": f"{site} cannot be reached: {e}"}


def _probe_post(live: bool) -> dict[str, Any]:
    # a long-public post (X's first): a neutral address, nothing of the archive in it
    return _web_check("https://api.fxtwitter.com/2/status/20?captions=1", "FxEmbed", live)


# The engines of sources that are not modules yet (X, Telegram: D101's later steps); OCR's and Whisper's are in their
# modules' manifests (`engines`), gathered by all_engines()
MODULES: list[Module] = [
    Module("transcripts.sources", "fxembed", "FxEmbed captions", lambda s, live: _probe_post(live),
           {"net:api.fxtwitter.com": Limit(1, 1.0), "net:video.twimg.com": Limit(1, 1.0)}),
    Module("transcripts.sources", "x", "X captions",
           lambda s, live: _web_check("https://video.twimg.com/", "X's video server", live),
           {"net:api.fxtwitter.com": Limit(1, 1.0), "net:video.twimg.com": Limit(1, 1.0)}),
    Module("transcripts.voice_sources", "telegram", "Telegram",
           lambda s, live: {"state": "ok", "detail": "asked during a sync, through the Telegram session (Premium, "
                                                      "or the weekly free tries)"}, {"source:telegram": Limit(1)}),
]


def all_engines() -> list[Module]:
    """Every engine of every extension point: the registered modules' (D101), then the ones listed here."""
    from kept.core import registry
    return [e for m in registry.modules() for e in m.engines] + MODULES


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
    """Every resource limit the modules declare (the strictest when two declare one)."""
    found: dict[str, Limit] = {}
    for module in all_engines():
        for name, limit in module.limits.items():
            old = found.get(name)
            found[name] = limit if old is None else Limit(min(old.slots, limit.slots), max(old.every, limit.every))
    return found


def as_json(point: str, key: str, live: bool) -> bytes:
    return json.dumps(check(point, key, live), ensure_ascii=False).encode("utf-8")


def built(what: str, path, script: str) -> dict[str, Any]:
    from kept.steps.ocr import PROJECT_CMD
    if path.exists():
        return {"what": what, "state": "ok", "detail": "built"}
    return {"what": what, "state": "warn", "detail": "not built yet", "where": PROJECT_CMD, "commands": [script]}
