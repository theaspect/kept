"""Which reading of a picture counts (D090). Every engine's reading of a picture is kept (`media_text`, one row per
picture and engine): text read by Windows OCR stays when the 4B vision model reads the same picture later. What is
shown, searched and indexed for meaning is one reading per picture: that of the best engine that read it, the user's
engine order first (`ocr.engines`, the settings page), then QUALITY. So while a better engine is halfway through the
archive, every picture still has its text; the others stay, folded under the picture on the chat page."""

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


def best_sql(alias: str = "t") -> str:
    """A condition keeping only the best reading of each picture: `AND <best_sql('t')>` on `media_text t`."""
    return (
        f"{alias}.engine = (SELECT b.engine FROM media_text b WHERE b.sha256 = {alias}.sha256 "
        f"ORDER BY {rank_sql('b.engine')}, b.engine LIMIT 1)"
    )
