"""kept: your messages, links, pictures and notes from Telegram and other sources, archived and searchable on your own PC."""

import logging

# Silent unless the command line sets up the log (log.setup); keeps library use and tests from printing warnings.
logging.getLogger("kept").addHandler(logging.NullHandler())
