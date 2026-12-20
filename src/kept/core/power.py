"""Power levels (D132, Q153-Q155): what kept may spend of this PC. Background work is Off, Low power or Full power (the
tray, Settings); every job is marked low, high, or low then high (jobs.Job.power), every offline step low or high
(a step's `power`: reading pictures, transcribing and the search index are high: the graphics card, every core).

- Full power: everything runs.
- Low power: the low parts run; a high step waits (its job does the rest and ends; the step runs when Full power is
  on again), and a job that is only high waits in the queue.
- Off: everything pauses (D131), and a job typed in a terminal does its low part only.

A job the user starts (the Jobs page, a chat's Sync, Retry now, or a terminal) follows the level too, unless Settings
says otherwise (`background.own_jobs`: on by default, Q154).
"""

import functools
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # loaded where asked, as before
    from kept.core.settings import Settings

HIGH, LOW = "high", "low"
LEVELS = {"off": "Off", "low": "Low power", "full": "Full power"}
TIPS = {
    "off": "pause every job: running ones stop, saving their work, and wait in the queue",
    "low": "reading Telegram and downloading go on; reading pictures, transcribing and the search index wait",
    "full": "everything runs",
}  # what each level does: the menu's tips, `kept background show`
WAITS = "waits for Full power (the tray, or Settings: Background work)"


def level(settings: "Settings | None" = None) -> str:
    """ "off", "low" or "full", as the settings say now."""
    if settings is None:
        from kept.core import settings as settings_file

        settings = settings_file.load()
    b = settings.background
    if not b.enabled:
        return "off"
    return b.power if b.power in LEVELS else "full"


def user_how(how: str) -> bool:
    """Whether a run started this way was started by the user (the page, a terminal), not by kept itself."""
    return how.startswith(("web page", "command line"))


@functools.lru_cache(maxsize=1)
def _this_run_how() -> str:
    """How the job of this process was started (its run's row), or "command line" for a command typed here."""
    run = os.environ.get("KEPT_JOB_RUN", "")
    if not run.isdigit():
        return "command line"
    try:
        from kept.store import archive

        db = archive.connect_readonly()
        try:
            row = db.execute("SELECT how FROM job_runs WHERE id = ?", (int(run),)).fetchone()
        finally:
            db.close()
    except Exception:  # the archive busy or gone: as the user's own
        return "command line"
    return row[0] if row else "command line"


def high_allowed(how: str | None = None, settings: "Settings | None" = None) -> bool:
    """Whether high-power work may run for a job started `how` (None: this process's job)."""
    if settings is None:
        from kept.core import settings as settings_file

        settings = settings_file.load()
    if level(settings) == "full":
        return True
    started = _this_run_how() if how is None else how
    return user_how(started) and not settings.background.own_jobs


def mark(power: str) -> str:
    """A job's or step's mark for the pages: ⚡ low, ⚡⚡ high, both for a job with a high part after a low one."""
    return {"low": "⚡ low power", "high": "⚡⚡ high power", "low+high": "⚡ low, then ⚡⚡ high power"}.get(power, "")
