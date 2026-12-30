"""Which reading of a picture counts (D090). Every engine's reading of a picture is kept (a projection `ocr` of its
file, one per engine: D249): text read by Windows OCR stays when the 4B vision model reads the same picture later.
What is shown, searched and indexed for meaning is one reading per picture: that of the best engine that read it, the
user's engine order first (`ocr.engines`, the settings page), then QUALITY. The same order is the engines' strength
(Q293: "a"): an engine leaves a picture alone that a better one has read. So while a better engine is halfway through
the archive, every picture still has its text; the others stay, folded under the picture on the chat page."""

import re
import time

from kept.core import settings as settings_file

QUALITY = ("vision-4b", "vision-0.8b", "windows")  # best first: the engines kept has
CACHE_SECONDS = 30.0
_cache: tuple[float, tuple[str, ...]] | None = None


def order() -> tuple[str, ...]:
    """The engines, best first: the user's order, then the rest of QUALITY (read again every CACHE_SECONDS)."""
    global _cache
    now = time.monotonic()
    if _cache is None or now - _cache[0] > CACHE_SECONDS:
        configured = [e for e in settings_file.load().ocr.engines if re.fullmatch(r"[a-z0-9._-]+", e)]
        _cache = (now, tuple(dict.fromkeys([*configured, *QUALITY])))
    return _cache[1]


def rank(engine: str, engines: tuple[str, ...] | None = None) -> int:
    engines = engines or order()
    return engines.index(engine) if engine in engines else len(engines)


def rank_sql(column: str, engines: tuple[str, ...] | None = None) -> str:
    """An SQL expression ranking `column` (an engine) by order(): 0 is best."""
    engines = engines or order()
    return (
        "CASE " + column + "".join(f" WHEN '{e}' THEN {i}" for i, e in enumerate(engines)) + f" ELSE {len(engines)} END"
    )


def best_sql(alias: str = "p") -> str:
    """A condition keeping only the best reading of each picture: `AND <best_sql('p')>` on `projections p` (its
    `ocr` projections, ok)."""
    return (
        f"{alias}.producer = (SELECT b.producer FROM projections b WHERE b.resource_kind = 'file' AND "
        f"b.resource_key = {alias}.resource_key AND b.kind = 'ocr' AND b.status = 'ok' "
        f"ORDER BY {rank_sql('b.producer')}, b.producer LIMIT 1)"
    )


def stronger(engine: str, engines: tuple[str, ...] | None = None) -> list[str]:
    """The engines better than this one (Q293: Settings' order is the strength): a picture one of them has read is
    left alone."""
    engines = engines or order()
    return [e for e in engines if rank(e, engines) < rank(engine, engines)]
