"""Detailed file log for analysis: logs/telegram-sync.log (rotating, git-ignored). TDLib's own log: logs/tdlib.log.

Secrets are masked before anything is written: API hash, database key, phone number, login codes, passwords, email.
Message content is logged only with `payloads = true` in settings.toml ([logging]).
"""

import logging
import logging.handlers
from typing import Any

from . import config

LOG_DIR = config.ROOT / "logs"
LOG_FILE = LOG_DIR / "telegram-sync.log"
TDLIB_LOG_FILE = LOG_DIR / "tdlib.log"

SECRET_FIELDS = {"api_hash", "database_encryption_key", "new_encryption_key", "phone_number", "code", "password",
                 "email_address", "token", "api_id"}

logger = logging.getLogger("telegram_sync")


def _level(name: str) -> int:
    return getattr(logging, name.upper(), logging.INFO)


def setup(level: str = "DEBUG", console_level: str = "INFO") -> None:
    """File log with everything at `level`; terminal (stderr) with progress and events at `console_level`."""
    # The package keeps a NullHandler (see __init__) so tests stay quiet; only a real handler means "already set up".
    # Checking `logger.handlers` alone made every command silent, with no log file (2026-12-14).
    if any(not isinstance(h, logging.NullHandler) for h in logger.handlers):
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=20 << 20, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s",
                                                "%Y-%m-%d %H:%M:%S"))
    file_handler.setLevel(_level(level))
    console = _ConsoleHandler()  # stderr: keeps stdout for command output
    console.setFormatter(_ConsoleFormatter())
    console.setLevel(_level(console_level))
    logger.addHandler(file_handler)
    logger.addHandler(console)
    logger.setLevel(min(_level(level), _level(console_level)))
    logger.propagate = False


class _ConsoleHandler(logging.StreamHandler):
    """Records logged with extra={"live": True} (progress updates) rewrite one line in place when stderr is a
    terminal; any other record first ends that line, so nothing is overwritten. Not a terminal (redirected to a
    file): every record is its own line, as usual."""

    def __init__(self) -> None:
        super().__init__()
        self._live = False

    def emit(self, record: logging.LogRecord) -> None:
        try:
            live = getattr(record, "live", False) and self.stream.isatty()
            if not live:
                if self._live:
                    self.stream.write("\n")
                    self._live = False
                super().emit(record)
                return
            import shutil
            width = max(shutil.get_terminal_size((100, 20)).columns - 1, 20)
            text = self.format(record)
            text = text if len(text) <= width else text[:width - 1] + "…"
            self.stream.write("\r" + text.ljust(width))  # pad: no leftovers from a longer previous line
            self.flush()
            self._live = True
        except Exception:
            self.handleError(record)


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
