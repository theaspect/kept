"""Archive schema 58 -> 59: FxEmbed's records of the X posts you liked become the post's page projection
(45-TRANSLATION step 5c.9, D252): each one (`link_captures` of kind `x_post`, the post in `source_url`,
x.com/i/web/status/<id>) is the post's page `x-post` by `fxembed`, the newest kept; "none" only for a post never had.
The like's own version keeps its preview, as the card draws it; the log keeps every attempt, its `raw` emptied.
52,341 records (19 MB) on the user's archive.

- From: schema 58. To: schema 59 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its X posts).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[str, dict[str, Any]] = {}
    for source, status, detail, raw, at in db.execute(
        "SELECT source_url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'x_post' AND "
        "status IN ('ok', 'unavailable') AND source_url IS NOT NULL ORDER BY id"
    ).fetchall():
        page = pages.setdefault(clean_url(source), {"status": "", "earlier": []})
        if status == "ok" and raw:
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at))
            page.update(status="ok", value=raw, at=at, detail="")
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, at=at, detail=detail or "")
    for key, page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'x-post', '', 'fxembed', 2, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, page["status"], page["detail"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at) VALUES ('page', ?, 'x-post', '', 'fxembed', '1', ?, ?, ?)",
                (key, value, made_at, replaced_at),
            )
    db.execute(
        "UPDATE link_captures SET raw = NULL WHERE kind = 'x_post' AND raw IS NOT NULL AND source_url IS NOT NULL"
    )


ARCHIVE[59] = _upgrade
