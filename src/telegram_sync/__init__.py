"""telegram-sync: archive Telegram messages, with full link previews, through TDLib."""

import logging

# Silent unless the command line sets up the log (log.setup); keeps library use and tests from printing warnings.
logging.getLogger("telegram_sync").addHandler(logging.NullHandler())
