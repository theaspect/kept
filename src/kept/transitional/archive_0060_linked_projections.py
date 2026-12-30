"""Archive schema 59 -> 60: Telegram posts a message links, and stories, become their page's projection
(45-TRANSLATION step 5c.11, D252): each one (`link_captures` of kind `message_link`, its post address in `url`; of kind
`story`, `story:<chat>/<id>`) is that address's `linked-message` or `story` by `telegram`, the newest kept; "none" only
for one never had. The log keeps every attempt, its `raw` emptied. 2,644 linked posts and 25 stories on the user's
archive.

- From: schema 59. To: schema 60 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its linked posts and stories).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any

from kept.transitional import ARCHIVE

KINDS = {"message_link": "linked-message", "story": "story"}


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    for kind, projection in KINDS.items():
        pages: dict[str, dict[str, Any]] = {}
        for url, status, detail, raw, at in db.execute(
            "SELECT url, status, detail, raw, captured_at FROM link_captures WHERE kind = ? AND status IN ('ok', "
            "'unavailable') ORDER BY id",
            (kind,),
        ).fetchall():
            page = pages.setdefault(clean_url(url), {"status": "", "earlier": []})
            if status == "ok" and raw:
                if page["status"] == "ok" and page["value"] != raw:
                    page["earlier"].append((page["value"], page["at"], at))
                page.update(status="ok", value=raw, at=at, detail="")
            elif status == "unavailable" and page["status"] != "ok":
                page.update(status="unavailable", value=None, at=at, detail=detail or "")
        for key, page in pages.items():
            db.execute(
                "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
                "status, detail, value, made_at) VALUES ('page', ?, ?, '', 'telegram', 2, '1', ?, ?, ?, ?) "
                "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
                (key, projection, page["status"], page["detail"], page["value"], page["at"]),
            )
            for value, made_at, replaced_at in page["earlier"]:
                db.execute(
                    "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                    "value, made_at, replaced_at) VALUES ('page', ?, ?, '', 'telegram', '1', ?, ?, ?)",
                    (key, projection, value, made_at, replaced_at),
                )
        db.execute("UPDATE link_captures SET raw = NULL WHERE kind = ? AND raw IS NOT NULL", (kind,))


ARCHIVE[60] = _upgrade
