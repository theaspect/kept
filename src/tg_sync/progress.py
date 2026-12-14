"""Progress of long runs, to the terminal and the log: count, rate, time left, and named counters.

A line every `every_seconds` (not per item), plus a final line. Clock injectable for tests. Every figure reads
number first, as in a sentence: "Made-up chat media: 850 of 3,404 files (25%) · 18/min · about 2:10:00 left ·
847 stored, 3 failed, 4.2 GB". The counter `bytes` is shown as a size.
"""

import logging
import time
from collections import Counter
from collections.abc import Callable

log = logging.getLogger("tg_sync.progress")


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _size(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _rate(per_second: float) -> str:
    """Slow runs (a file every few seconds) read better per minute: "18/min", not "0.3/s"."""
    return f"{per_second:.1f}/s" if per_second >= 1 else f"{per_second * 60:.0f}/min"


def _counter(name: str, count: int) -> str:
    return _size(count) if name == "bytes" else f"{count:,} {name.replace('_', ' ')}"


class Progress:
    def __init__(self, label: str, total: int | None = None, unit: str = "messages", every_seconds: float = 1.0,
                 clock: Callable[[], float] = time.monotonic, logger: logging.Logger = log):
        self.label, self.total, self.unit = label, total, unit
        self.every_seconds, self.clock, self.logger = every_seconds, clock, logger
        self.done = 0
        self.counters: Counter[str] = Counter()
        self.started = self.last_report = clock()

    def update(self, done: int = 1, **counters: int) -> None:
        self.done += done
        self.counters.update(counters)
        if self.total and self.done >= self.total:
            return  # finish() prints the final line; no "100% ... 0:00 left" right before it
        if self.clock() - self.last_report >= self.every_seconds:
            self.report()

    def line(self, final: bool = False) -> str:
        elapsed = max(self.clock() - self.started, 1e-9)
        rate = self.done / elapsed
        parts = [f"{self.label}: {self.done:,}"]
        if self.total:
            parts[0] += f" of {self.total:,}"
        parts[0] += f" {self.unit}"
        if self.total:
            parts[0] += f" ({100 * self.done / self.total:.0f}%)"
        parts.append(_rate(rate))
        if final:
            parts.append(f"took {_duration(elapsed)}")
        elif self.total and rate > 0:
            parts.append(f"about {_duration((self.total - self.done) / rate)} left")
        if self.counters:
            parts.append(", ".join(_counter(name, count) for name, count in self.counters.items()))
        return " · ".join(parts)

    def report(self) -> None:
        self.logger.info(self.line(), extra={"live": True})  # rewritten in place on a terminal
        self.last_report = self.clock()

    def finish(self) -> None:
        self.logger.info(self.line(final=True))
