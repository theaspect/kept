"""Archive schema 51 -> 52: Telegram's link previews become their page's projections (45-TRANSLATION step 5c.2,
D252): each captured preview (`link_captures` of kind `link_preview`) is the page's `preview` by `telegram` (the page:
its cleaned URL), the newest answer kept, the earlier different ones in `projection_history`; "none" only for a page
never previewed. The log keeps every attempt, its `raw` emptied: the card reads the answer from the page, every
message linking it alike. 14,091 previews (52 MB) on the user's archive.

- From: schema 51. To: schema 52 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its link previews).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[str, dict[str, Any]] = {}  # page -> its answer so far: status, value, detail, made_at; earlier values
    for url, status, detail, raw, at in db.execute(
        "SELECT url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'link_preview' AND "
        "status IN ('ok', 'unavailable') ORDER BY id"
    ).fetchall():
        page = pages.setdefault(clean_url(url), {"status": "", "value": None, "detail": "", "at": at, "earlier": []})
        if status == "ok" and raw:
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at))
            page.update(status="ok", value=raw, detail="", at=at)
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, detail=detail or "", at=at)
    for key, page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'preview', '', 'telegram', 2, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, page["status"], page["detail"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at) VALUES ('page', ?, 'preview', '', 'telegram', '1', ?, ?, ?)",
                (key, value, made_at, replaced_at),
            )
    db.execute("UPDATE link_captures SET raw = NULL WHERE kind = 'link_preview' AND raw IS NOT NULL")


ARCHIVE[52] = _upgrade
