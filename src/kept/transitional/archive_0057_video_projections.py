"""Archive schema 56 -> 57: linked videos become their page's projection (45-TRANSLATION step 5c.7, D252): each
answer Tube kept (`link_captures` of kinds `youtube` and `tube`, the video's canonical address in `url`) is the
video's page `video` by `yt-dlp` (its facts: title, channel, length), the newest kept; "none" only for a page never
had; the log keeps every attempt, its `raw` emptied. The files stay each message's; a card finds one by its id.
783 answers on the user's archive.

- From: schema 56. To: schema 57 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its videos).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[str, dict[str, Any]] = {}
    for url, status, detail, raw, at in db.execute(
        "SELECT url, status, detail, raw, captured_at FROM link_captures WHERE kind IN ('youtube', 'tube') AND "
        "status IN ('ok', 'unavailable') ORDER BY id"
    ).fetchall():
        page = pages.setdefault(clean_url(url), {"status": "", "earlier": []})
        if status == "ok":
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at))
            page.update(status="ok", value=raw, at=at, detail="")
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, at=at, detail=detail or "")
    for key, page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'video', '', 'yt-dlp', 2, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, page["status"], page["detail"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at) VALUES ('page', ?, 'video', '', 'yt-dlp', '1', ?, ?, ?)",
                (key, value, made_at, replaced_at),
            )
    db.execute("UPDATE link_captures SET raw = NULL WHERE kind IN ('youtube', 'tube') AND raw IS NOT NULL")


ARCHIVE[57] = _upgrade
