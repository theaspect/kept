"""User settings: defaults here, overridden by settings.toml in the project root (optional, git-ignored).

No secrets ever go here: those live in the vault (keystore.py).
"""

import tomllib
from dataclasses import dataclass, field

from . import config

SETTINGS_FILE = config.ROOT / "settings.toml"


@dataclass(frozen=True)
class MediaSettings:
    # A file is kept inside SQLite only if it is at most this big AND not of an always-external type (D013).
    inline_max_bytes: int = 256 * 1024
    always_external_extensions: tuple[str, ...] = (
        ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".3gp", ".mpg", ".mpeg", ".wmv", ".flv")
    always_external_mime_prefixes: tuple[str, ...] = ("video/",)


@dataclass(frozen=True)
class LoggingSettings:
    level: str = "DEBUG"           # logs/telegram-sync.log
    payloads: bool = False         # also log full TDLib requests/answers/updates (secrets masked, content included)
    tdlib_verbosity: int = 2       # logs/tdlib.log: 1 errors, 2 warnings, 3 info, 4+ debug (very large)


@dataclass(frozen=True)
class Settings:
    media: MediaSettings = field(default_factory=MediaSettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)


def load() -> Settings:
    if not SETTINGS_FILE.exists():
        return Settings()
    data = tomllib.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    media, logs = data.get("media", {}), data.get("logging", {})
    defaults, log_defaults = MediaSettings(), LoggingSettings()
    return Settings(
        media=MediaSettings(
            inline_max_bytes=int(media.get("inline_max_bytes", defaults.inline_max_bytes)),
            always_external_extensions=tuple(e.lower() for e in media.get(
                "always_external_extensions", defaults.always_external_extensions)),
            always_external_mime_prefixes=tuple(m.lower() for m in media.get(
                "always_external_mime_prefixes", defaults.always_external_mime_prefixes)),
        ),
        logging=LoggingSettings(
            level=str(logs.get("level", log_defaults.level)),
            payloads=bool(logs.get("payloads", log_defaults.payloads)),
            tdlib_verbosity=int(logs.get("tdlib_verbosity", log_defaults.tdlib_verbosity)),
        ),
    )
