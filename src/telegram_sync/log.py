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


def setup(level: str = "DEBUG") -> None:
    if logger.handlers:
        return
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=20 << 20, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s",
                                           "%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.DEBUG))
    logger.propagate = False


def redact(value: Any) -> Any:
    """A copy with every secret field masked, at any depth."""
    if isinstance(value, dict):
        return {k: ("***" if k in SECRET_FIELDS else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value
