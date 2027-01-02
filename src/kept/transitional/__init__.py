"""Transitional code (70-RELEASES, D076): everything that exists only to bring data, settings or files from an older
version of kept to the current one. It lives here alone: only `kept.upgrade` imports this package (a test checks),
so the rest of the code knows the current shapes only.

Each transition is a module here, named for what it upgrades and to which version (`archive_0033_add_notes.py`,
`vault_format_3.py`), starting with its card: from what, to what, the version that introduced it, and when it may be
removed (the support window, 70-RELEASES). It registers itself below. The development data was upgraded once
before the first release and that code removed (2026-12-15); what came after is here.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path

# archive schema number -> what makes it from the number before (applied after a backup, in order, each in one
# transaction): the SQL, or a function given the connection when SQL alone cannot (re-keying JSON, D111)
ARCHIVE: dict[int, str | Callable[[sqlite3.Connection], None]] = {}

# secret store format number -> a function(data: dict) -> dict that makes it from the number before
VAULT: dict[int, Callable[[dict], dict]] = {}

# the data folder's layout: functions (data folder, say) -> whether they moved anything, run when kept starts before
# anything opens the data (D254)
FOLDERS: list[Callable[[Path, Callable[[str], object]], bool]] = []

MODULES: list[str] = [  # the transitions' module names, imported by load() so each registers itself
    "archive_0033_job_queue",
    "archive_0034_stable_ids",
    "archive_0035_imports",
    "archive_0036_favourites",
    "archive_0037_timeline_index",
    "archive_0038_people",
    "archive_0039_places",
    "archive_0040_change_counters",
    "archive_0041_iso_times",
    "archive_0042_rich_text",
    "archive_0043_chat_usernames",
    "archive_0044_queue_numbers",
    "archive_0045_picture_originals",
    "archive_0046_files_by_content",
    "archive_0047_projections",
    "archive_0048_grok_projections",
    "archive_0049_ocr_projections",
    "archive_0050_speech_projections",
    "archive_0051_projection_history",
    "archive_0052_preview_projections",
    "archive_0053_mirror_projections",
    "archive_0054_article_projections",
    "archive_0055_thread_projections",
    "archive_0056_caption_projections",
    "archive_0057_video_projections",
    "archive_0058_fxembed_translation_projections",
    "archive_0059_x_post_projections",
    "archive_0060_linked_projections",
    "archive_0061_drop_grok_captures",
    "archive_0062_costly_projections",
    "archive_0063_telegram_speech",
    "archive_0064_unlinked_videos",
    "archive_0065_media_place",
    "archive_0066_costly_vectors_faces",
    "archive_0067_media_here_index",
    "archive_0068_player_thumbnails",
    "folders_levels",
]


def load() -> None:
    """Import every transition (each fills ARCHIVE, VAULT or FOLDERS)."""
    import importlib

    for name in MODULES:
        importlib.import_module(f"{__name__}.{name}")
