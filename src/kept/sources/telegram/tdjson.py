"""TDLib's JSON interface through ctypes (D003).

tdjson.dll exports four functions: td_create_client_id, td_send, td_receive, td_execute. Requests and responses are
JSON objects tagged with "@type"; a response carries back its request's "@extra". Everything else that arrives is an
update. Several threads may ask at once (a sync's reading and its downloads): td_receive must not be called from two
threads at a time, so one waiting thread receives for all and hands each answer to the thread that asked; the updates
it meets are queued for `receive`.
"""

import ctypes
import functools
import json
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any, TypeVar

from kept.core import config
from kept.core.limits import Hold
from kept.core.log import redact
from kept.core.throttle import SourceError

_dll = None
log = logging.getLogger("kept.tdjson")
T = TypeVar("T")
LOG_PAYLOADS: bool = False  # set from settings: full (redacted) payloads in the log


def _payload(obj: dict[str, Any]) -> str:
    return json.dumps(redact(obj), ensure_ascii=False)[:4000] if LOG_PAYLOADS else ""


def _load() -> ctypes.CDLL:
    global _dll
    if _dll is not None:
        return _dll
    dll_path = config.BIN_DIR / "tdjson.dll"
    if not dll_path.exists():
        raise FileNotFoundError(f"{dll_path} missing: run scripts\\build-tdlib.cmd")
    os.add_dll_directory(str(config.BIN_DIR))  # libcrypto, libssl, zlib1 sit beside it
    dll = ctypes.CDLL(str(dll_path))
    dll.td_create_client_id.restype = ctypes.c_int
    dll.td_create_client_id.argtypes = []
    dll.td_send.restype = None
    dll.td_send.argtypes = [ctypes.c_int, ctypes.c_char_p]
    dll.td_receive.restype = ctypes.c_char_p
    dll.td_receive.argtypes = [ctypes.c_double]
    dll.td_execute.restype = ctypes.c_char_p
    dll.td_execute.argtypes = [ctypes.c_char_p]
    _dll = dll
    return dll


class TdError(SourceError):
    """TDLib's answer of an error: its code (429: a flood wait, which the throttle honours) and message."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(code, message, prefix="TDLib error")


class TdTimeout(TdError, TimeoutError):
    """No answer within the time given: a failed request like any other (408), so one slow link preview does not
    end a sync."""

    def __init__(self, request_type: str, seconds: float) -> None:
        super().__init__(408, f"no answer to {request_type} within {seconds:.0f} s (timeout)")


@functools.lru_cache(maxsize=1)
def version() -> str:
    """TDLib's version (asked synchronously, no session), or "" when tdjson.dll cannot load here."""
    try:
        found = execute({"@type": "getOption", "name": "version"}) or {}
        return str(found.get("value", ""))
    except (OSError, AttributeError, ValueError):
        return ""


def execute(request: dict[str, Any]) -> dict[str, Any] | None:
    """Run a synchronous TDLib request (only those marked "Can be called synchronously")."""
    result = _load().td_execute(json.dumps(request).encode("utf-8"))
    return json.loads(result) if result else None


def configure_logging(path: str, verbosity: int = 2) -> None:
    """Send TDLib's own log to a file. 1 errors, 2 warnings, 3 info, 4+ debug (very large)."""
    log.debug("TDLib log: %s at verbosity %d", path, verbosity)
    execute({"@type": "setLogVerbosityLevel", "new_verbosity_level": verbosity})
    execute(
        {
            "@type": "setLogStream",
            "log_stream": {"@type": "logStreamFile", "path": path, "max_file_size": 10 << 20, "redirect_stderr": False},
        }
    )


# Updates whose latest value is kept whichever loop happened to receive them (e.g. the chat folders, sent once at
# start while the session is still logging in).
REMEMBERED_UPDATES = {"updateChatFolders", "updateConnectionState"}  # the login says when Telegram is unreachable


class TdClient:
    kept_hold: Hold | None = None  # its turn at Telegram's session, while open (session.open_session)

    def __init__(self) -> None:
        self._dll = _load()
        self.client_id = self._dll.td_create_client_id()
        self._next_extra = 0
        self._backlog: deque[dict[str, Any]] = deque()
        self.latest: dict[str, dict[str, Any]] = {}
        self._turn = threading.Condition()  # guards the fields below; notified when an answer is handed over
        self._receiving = False  # a thread is in td_receive (only one may be)
        self._waiting: set[str] = set()  # requests whose threads wait for their answer
        self._answers: dict[str, dict[str, Any]] = {}  # answers one thread received for another

    def send(self, request: dict[str, Any], awaited: bool = False) -> str:
        """Send a request; `awaited`: its thread will wait for the answer (request), so another thread receiving
        hands it over instead of queueing it for receive()."""
        with self._turn:
            self._next_extra += 1
            extra = f"r{self._next_extra}"
            if awaited:
                self._waiting.add(extra)  # before sending: the answer may come at once, to another thread
        payload = dict(request, **{"@extra": extra})
        log.debug("send %s %s %s", extra, request.get("@type"), _payload(request))
        self._dll.td_send(self.client_id, json.dumps(payload).encode("utf-8"))
        return extra

    def _receive_raw(self, timeout: float) -> dict[str, Any] | None:
        # td_receive serves every client of the process; this program has one, but filter anyway.
        while True:
            raw = self._dll.td_receive(timeout)
            if not raw:
                return None
            event = json.loads(raw)
            if event.get("@client_id", self.client_id) != self.client_id:
                continue
            if event.get("@type") in REMEMBERED_UPDATES:
                self.latest[event["@type"]] = event
            if "@extra" not in event:
                log.debug("update %s %s", event.get("@type"), _payload(event))
            return event

    def wait_for(self, update_type: str, timeout: float = 3.0) -> dict[str, Any] | None:
        """The latest remembered update of this type, waiting up to `timeout` seconds if none came yet."""
        return self._until(lambda: self.latest.get(update_type), time.monotonic() + timeout)

    def receive(self, timeout: float = 1.0) -> dict[str, Any] | None:
        """Next update (queued ones first), or None after `timeout` seconds."""
        return self._until(lambda: self._backlog.popleft() if self._backlog else None, time.monotonic() + timeout)

    def _answer(self, extra: str, deadline: float) -> dict[str, Any] | None:
        """The answer to `extra`, or None at the deadline."""
        return self._until(lambda: self._answers.pop(extra, None), deadline)

    def _until(self, found: Callable[[], T | None], deadline: float) -> T | None:
        """What `found` finds (it looks under the lock), or None at the deadline. While no other thread is in
        td_receive this one receives for all, handing answers to the threads that asked and queueing updates for
        receive(); while one is, this one waits for what it hands over. td_receive from two threads at once makes
        TDLib abort the process (a sync closing while its download waited, 2026-12-17)."""
        while True:
            with self._turn:
                while True:
                    if (got := found()) is not None:
                        return got
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return None
                    if not self._receiving:
                        self._receiving = True
                        break
                    self._turn.wait(min(left, 1.0))
            event = None
            try:
                event = self._receive_raw(min(1.0, left))
            finally:
                with self._turn:
                    self._receiving = False
                    if event is not None:
                        if event.get("@extra") in self._waiting:
                            self._answers[event["@extra"]] = event
                        else:  # an update, or the answer to a bare send(): for receive()
                            self._backlog.append(event)
                    self._turn.notify_all()

    def request(
        self, request: dict[str, Any], timeout: float = 120.0, expected_errors: frozenset[int] = frozenset()
    ) -> dict[str, Any]:
        """Send and wait for the answer; raise TdError on an "error" answer. Error codes in `expected_errors` are
        normal answers for this call (loadChats' 404 = everything loaded) and are logged quietly. Thread-safe."""
        started = time.monotonic()
        extra = self.send(request, awaited=True)
        try:
            event = self._answer(extra, started + timeout)
        finally:
            with self._turn:
                self._waiting.discard(extra)
                self._answers.pop(extra, None)
        if event is None:
            log.error("timeout %s %s after %.0f s", extra, request.get("@type"), timeout)
            raise TdTimeout(request.get("@type", "request"), timeout)
        elapsed_ms = (time.monotonic() - started) * 1000
        if event.get("@type") == "error":
            level = logging.DEBUG if event.get("code") in expected_errors else logging.WARNING
            log.log(
                level,
                "answer %s %s -> error %s %s (%.0f ms)",
                extra,
                request.get("@type"),
                event.get("code"),
                event.get("message"),
                elapsed_ms,
            )
            raise TdError(event.get("code", 0), event.get("message", ""))
        log.debug(
            "answer %s %s -> %s (%.0f ms) %s",
            extra,
            request.get("@type"),
            event.get("@type"),
            elapsed_ms,
            _payload(event),
        )
        return event
