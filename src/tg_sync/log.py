"""Detailed file log for analysis: logs/tg-sync.log (rotating, git-ignored). TDLib's own log: logs/tdlib.log.

Secrets are masked before anything is written: API hash, database key, phone number, login codes, passwords, email.
Message content is logged only with `payloads = true` in settings.toml ([logging]).
"""

import logging
import logging.handlers
import time
from typing import Any

from . import config

LOG_DIR = config.ROOT / "logs"
LOG_FILE = LOG_DIR / "tg-sync.log"
TDLIB_LOG_FILE = LOG_DIR / "tdlib.log"

SECRET_FIELDS = {"api_hash", "database_encryption_key", "new_encryption_key", "phone_number", "code", "password",
                 "email_address", "token", "api_id"}

logger = logging.getLogger("tg_sync")


# Below DEBUG: one line per viewer request (page, media range, status poll). Shown only when a level is "TRACE".
TRACE = 5
logging.addLevelName(TRACE, "TRACE")


class _SharedRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """A sync and the viewer write the same file. Windows refuses to rename a file another process has open
    (WinError 32), so then the rotation is skipped, the file keeps growing, and it is tried again a minute later:
    not a logging error on every record (2026-12-14)."""
    RETRY_SECONDS = 60.0
    retry_at = 0.0

    def shouldRollover(self, record: logging.LogRecord) -> bool:
        if time.monotonic() < self.retry_at:
            return False
        return bool(super().shouldRollover(record))

    def doRollover(self) -> None:
        try:
            super().doRollover()
        except PermissionError:
            self.retry_at = time.monotonic() + self.RETRY_SECONDS
            if self.stream is None:
                self.stream = self._open()


def _level(name: str) -> int:
    if name.upper() == "TRACE":
        return TRACE
    return getattr(logging, name.upper(), logging.INFO)


def setup(level: str = "DEBUG", console_level: str = "INFO", max_file_mb: int = 20, keep_files: int = 5) -> None:
    """File log with everything at `level`, a new file every `max_file_mb` (0: never) keeping `keep_files` older
    ones; terminal (stderr) with progress and events at `console_level`."""
    # The package keeps a NullHandler (see __init__) so tests stay quiet; only a real handler means "already set up".
    # Checking `logger.handlers` alone made every command silent, with no log file (2026-12-14).
    if any(not isinstance(h, logging.NullHandler) for h in logger.handlers):
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = _SharedRotatingFileHandler(LOG_FILE, maxBytes=max_file_mb << 20, backupCount=keep_files,
                                              encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s",
                                                "%Y-%m-%d %H:%M:%S"))
    file_handler.setLevel(_level(level))
    file_handler.addFilter(_ThinLiveRecords())
    console = _ConsoleHandler()  # stderr: keeps stdout for command output
    console.setFormatter(_ConsoleFormatter())
    console.setLevel(_level(console_level))
    logger.addHandler(file_handler)
    logger.addHandler(console)
    logger.setLevel(min(_level(level), _level(console_level)))
    logger.propagate = False


class _ThinLiveRecords(logging.Filter):
    """For the log file: live progress updates (one a second on the terminal) at most every LIVE_EVERY seconds per
    logger; every other record passes."""

    LIVE_EVERY = 10.0

    def __init__(self) -> None:
        super().__init__()
        self._last: dict[str, float] = {}

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "live", False):
            return True
        if record.created - self._last.get(record.name, 0.0) < self.LIVE_EVERY:
            return False
        self._last[record.name] = record.created
        return True


class _ConsoleHandler(logging.StreamHandler):
    """Records logged with extra={"live": True} (progress updates) rewrite one line in place when stderr is a
    terminal, led by a spinner that a background thread turns ~10 times a second until the line ends; any other
    record first ends that line, so nothing is overwritten. Not a terminal (redirected to a file): every record is
    its own line, as usual, without spinner."""

    BRAILLE, ASCII = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", "|/-\\"
    TURN_SECONDS = 0.1

    def __init__(self) -> None:
        super().__init__()
        self._live_text: str | None = None  # the live line being shown (without spinner), or None
        self._drawn = 0                     # characters of the last live line drawn, to blank its leftovers
        self._frame = 0
        self._spinner_thread = None

    def _frames(self) -> str:
        try:
            self.BRAILLE.encode(getattr(self.stream, "encoding", None) or "utf-8")
            return self.BRAILLE
        except (UnicodeEncodeError, LookupError):
            return self.ASCII

    def _draw(self) -> None:
        """Rewrite the live line with the next spinner frame. Call with the handler lock held."""
        import shutil
        frames = self._frames()
        self._frame = (self._frame + 1) % len(frames)
        # Two columns of margin: some terminals report one more column than they show, and a line that reaches
        # the last column wraps, which breaks rewriting it in place.
        width = max(shutil.get_terminal_size((100, 20)).columns - 2, 20)
        text = f"{frames[self._frame]} {self._live_text}"
        text = text if len(text) <= width else text[:width - 1] + "…"
        self.stream.write("\r" + text + " " * max(self._drawn - len(text), 0))  # blank a longer previous line
        self._drawn = len(text)
        self.flush()

    def _spin(self) -> None:
        import time
        while True:
            time.sleep(self.TURN_SECONDS)
            with self.lock:
                if self._live_text is None:
                    self._spinner_thread = None
                    return
                self._draw()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            live = getattr(record, "live", False) and self.stream.isatty()
            with self.lock:
                if not live:
                    if self._live_text is not None:
                        self.stream.write("\n")
                        self._live_text = None
                        self._drawn = 0
                else:
                    self._live_text = record.getMessage()  # no timestamp on the live line: it saves the room
                    self._draw()
                    if self._spinner_thread is None:
                        import threading
                        self._spinner_thread = threading.Thread(target=self._spin, name="spinner", daemon=True)
                        self._spinner_thread.start()
                    return
            super().emit(record)
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        with self.lock:
            if self._live_text is not None:
                self.stream.write("\n")
                self._live_text = None
        super().close()


class _ConsoleFormatter(logging.Formatter):
    """Short lines for the terminal: time, and the level only when it is a warning or worse."""

    def format(self, record: logging.LogRecord) -> str:
        stamp = self.formatTime(record, "%H:%M:%S")
        level = f" {record.levelname}:" if record.levelno >= logging.WARNING else ""
        return f"{stamp}{level} {record.getMessage()}"


def redact(value: Any) -> Any:
    """A copy with every secret field masked, at any depth."""
    if isinstance(value, dict):
        return {k: ("***" if k in SECRET_FIELDS else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value
