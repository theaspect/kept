"""Pacing (D016): our request rate to Telegram, Telegram's own "retry after N", and per-site delays on the web.

Clock and sleep are injectable so the logic is tested without waiting.
"""

import logging
import random
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import urlsplit

from kept.core.settings import ThrottleSettings

log = logging.getLogger("kept.throttle")
_RETRY_AFTER = re.compile(r"retry after (\d+)", re.IGNORECASE)


class SourceError(Exception):
    """An error a source's client answers with: a code and a message (TDLib's TdError is one: 429 is a flood wait)."""

    def __init__(self, code: int, message: str, prefix: str = "error") -> None:
        super().__init__(f"{prefix} {code}: {message}")
        self.code = code
        self.message = message


class Client(Protocol):
    """A source's client as the throttle paces it (TDLib's TdClient)."""

    def request(self, request: dict[str, Any], timeout: float = ..., expected_errors: frozenset[int] = ...) -> dict: ...


class FloodWaitTooLong(Exception):
    """Telegram asked to wait longer than max_flood_wait_seconds: the run stops instead of hanging."""

    def __init__(self, seconds: int, request_type: str) -> None:
        super().__init__(
            f"Telegram asks to wait {seconds} s before more {request_type} requests; stopping. "
            f"Try again later, or raise max_flood_wait_seconds in settings.toml."
        )
        self.seconds = seconds


def retry_after(error: SourceError) -> int | None:
    """Seconds Telegram asks to wait, if this is a flood-wait error (429 "Too Many Requests: retry after N")."""
    if error.code != 429:
        return None
    match = _RETRY_AFTER.search(error.message)
    return int(match.group(1)) if match else 30


class Throttle:
    def __init__(
        self,
        rules: ThrottleSettings,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.rules = rules
        self.clock = clock
        self.sleep = sleep
        self._next_telegram = 0.0
        self._next_by_host: dict[str, float] = {}
        self.total_waited = 0.0
        self.downloaded_bytes = 0  # this run, for the cap and max_download_bytes_per_run
        self._download_started: float | None = None
        self.web_calls: Counter[str] = Counter()  # requests to each outside host this run
        self.web_blocked: set[str] = set()  # hosts that asked us to back off: left alone this run
        self._lock = threading.Lock()  # a sync's reading and downloads share one throttle (each takes its own slot)

    def _wait_until(self, moment: float, why: str) -> None:
        delay = moment - self.clock()
        if delay > 0:
            log.debug("throttle: waiting %.2f s (%s)", delay, why)
            self.sleep(delay)
            with self._lock:
                self.total_waited += delay

    def before_telegram(self) -> None:
        """Call before each of our own Telegram requests: waits for the next free slot (threads take turns)."""
        with self._lock:
            moment = max(self._next_telegram, self.clock())
            self._next_telegram = moment + 1.0 / self.rules.telegram_requests_per_second
        self._wait_until(moment, "telegram rate")

    def hold_telegram(self, seconds: float) -> None:
        """Telegram asked us to wait (a flood wait): no thread sends before then."""
        with self._lock:
            self._next_telegram = max(self._next_telegram, self.clock() + seconds)

    def after_history_page(self) -> None:
        if self.rules.pause_between_batches_seconds > 0:
            self._wait_until(self.clock() + self.rules.pause_between_batches_seconds, "between history pages")

    def after_download(self, size: int) -> None:
        """Account for `size` downloaded bytes; pause so the run's average stays under download_bytes_per_second."""
        with self._lock:
            if self._download_started is None:
                self._download_started = self.clock()
            self.downloaded_bytes += size
            moment = self._download_started + self.downloaded_bytes / max(self.rules.download_bytes_per_second, 1)
        if self.rules.download_bytes_per_second > 0:
            self._wait_until(moment, "download speed cap")

    def between_files(self) -> None:
        if self.rules.pause_between_files_seconds > 0:
            self._wait_until(self.clock() + self.rules.pause_between_files_seconds, "between files")

    def download_budget_left(self) -> bool:
        cap = self.rules.max_download_bytes_per_run
        return cap <= 0 or self.downloaded_bytes < cap

    def before_web(self, url: str) -> None:  # web_calls / web_blocked: per-host counts and refusals, this run
        """Call before each request to an outside site; spaces requests to the same host."""
        host = urlsplit(url).hostname or url
        with self._lock:
            moment = max(self._next_by_host.get(host, 0.0), self.clock())
            self._next_by_host[host] = moment + self.rules.web_min_delay_seconds
        self._wait_until(moment, f"web delay for {host}")

    def request(
        self,
        td: Client,
        request: dict[str, Any],
        attempts: int = 5,
        timeout: float = 120.0,
        expected_errors: frozenset[int] = frozenset(),
        paced: bool = True,
    ) -> dict[str, Any]:
        """td.request with our pacing (unless `paced` is False: download parts are paced by the speed cap
        instead), honouring Telegram's flood waits up to max_flood_wait_seconds."""
        for attempt in range(1, attempts + 1):
            if paced:
                self.before_telegram()
            try:
                return td.request(request, timeout=timeout, expected_errors=expected_errors)
            except SourceError as e:
                seconds = retry_after(e)
                if seconds is None or attempt == attempts:
                    raise
                if seconds > self.rules.max_flood_wait_seconds:
                    log.error("flood wait %d s on %s exceeds the limit; stopping", seconds, request.get("@type"))
                    raise FloodWaitTooLong(seconds, request.get("@type", "")) from e
                pause = seconds + random.uniform(0.5, 2.0)  # a little jitter on top of what Telegram asked
                log.warning(
                    "flood wait: Telegram asks %d s before more %s; waiting %.1f s (attempt %d)",
                    seconds,
                    request.get("@type"),
                    pause,
                    attempt,
                )
                self.hold_telegram(pause)  # the other threads wait too
                self._wait_until(self.clock() + pause, "telegram flood wait")
        raise AssertionError("unreachable")
