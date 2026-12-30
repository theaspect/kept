"""Archive schema 55 -> 56: a linked post's video captions become its page's projection (45-TRANSLATION step 5c.6,
D252): each answer (`link_captures` of kind `captions`, logged by its source's address, the post in `source_url`) is
the post's page `captions` by `x`, the newest kept, earlier different ones in the history; "none" only for a page
never answered. The log keeps every attempt, its `raw` emptied. 864 answers on the user's archive.

- From: schema 55. To: schema 56 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its captions).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[str, dict[str, Any]] = {}
    for number, source, status, detail, raw, at in db.execute(
        "SELECT id, source_url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'captions' AND "
        "status IN ('ok', 'unavailable') AND source_url IS NOT NULL ORDER BY id"
    ).fetchall():
        page = pages.setdefault(clean_url(source), {"status": "", "earlier": []})
        if status == "ok" and raw:
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at, page["said"]))
            page.update(status="ok", value=raw, at=at, said=f"capture {number}")
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, at=at, said=detail or "")
    for key, page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'captions', '', 'x', 2, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, page["status"], page["said"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at, said in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at, detail) VALUES ('page', ?, 'captions', '', 'x', '1', ?, ?, ?, ?)",
                (key, value, made_at, replaced_at, said),
            )
    db.execute(
        "UPDATE link_captures SET raw = NULL WHERE kind = 'captions' AND raw IS NOT NULL AND source_url IS NOT NULL"
    )


ARCHIVE[56] = _upgrade
