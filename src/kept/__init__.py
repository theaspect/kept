"""kept: your messages, links, pictures and notes from Telegram and other sources, archived and searchable on your own PC."""

import logging
import sys
from pathlib import Path

# kept's platform, plugpoints (D218): from the source tree, its own repo's package at lib/plugpoints (a git subtree);
# app\\kept.zip carries it beside kept, where this folder does not exist
_PLATFORM = Path(__file__).resolve().parents[2] / "lib" / "plugpoints" / "src"
if _PLATFORM.is_dir() and str(_PLATFORM) not in sys.path:
    sys.path.append(str(_PLATFORM))

# Silent unless the command line sets up the log (log.setup); keeps library use and tests from printing warnings.
logging.getLogger("kept").addHandler(logging.NullHandler())
