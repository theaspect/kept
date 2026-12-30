"""Free space on the data folder's disk (Q294, D247): kept stops downloading before it fills the disk. Telegram's files,
X's pictures and videos, linked videos (Tube) and models are each checked before they are fetched: a file that would
leave less than the floor ([throttle] min_free_gb, 50 GB by default) free waits, never failed, and is fetched once
space is freed. The archive's backup before an upgrade checks its own room (archive.backup)."""

import shutil
from pathlib import Path
from typing import Any

from kept.core import config, units

GB = 10**9  # as units.size shows sizes: the setting's 50 GB is shown as 50.0 GB


def disk() -> Path:
    """The data folder (or the nearest of its parents that exists): its disk is where kept writes."""
    folder = config.backup_dir()
    return next((p for p in (folder, *folder.parents) if p.exists()), folder)


def free() -> int:
    return shutil.disk_usage(disk()).free


def floor(settings: Any) -> int:
    """The bytes kept leaves free (Settings: 0, no floor)."""
    return max(0, int(settings.throttle.min_free_gb)) * GB


def room(settings: Any) -> int:
    """How many bytes kept may still write before the floor (0 when it is reached)."""
    return max(0, free() - floor(settings))


def short_of(need: int, settings: Any) -> str:
    """Why `need` bytes more would go below the floor ("" when they fit): "48.3 GB free on C:, 50 GB kept free"."""
    keep = floor(settings)
    if not keep:
        return ""
    left = free()
    if left - max(0, need) >= keep:
        return ""
    drive = disk().drive or str(disk().anchor) or str(disk())
    return (
        f"{units.size(left)} free on {drive}, {units.size(keep)} kept free (Settings, Pace and limits: Keep free on "
        "the data folder's disk)"
    )
