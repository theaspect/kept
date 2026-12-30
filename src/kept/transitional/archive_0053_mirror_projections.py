"""Archive schema 52 -> 53: mirrors' previews become the linked page's projections (45-TRANSLATION step 5c.3, D252):
each mirror's preview of a post (`link_captures` of kind `mirror_preview`: FixupX's of an x.com post) is the post's page
`preview` by that mirror (`mirror:<its host>`, under Telegram's), the newest answer kept, the earlier different ones
in `projection_history`; "none" only for a page that mirror never previewed. The log keeps every attempt, its `raw`
emptied. 2,534 previews on the user's archive.

- From: schema 52. To: schema 53 (rows of `projections`, `projection_history`; `link_captures.raw` emptied for its
  mirrors' previews; the index `link_captures_by_source`).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any
from urllib.parse import urlsplit

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[tuple[str, str], dict[str, Any]] = {}  # (page, producer) -> its answer so far
    for url, source, status, detail, raw, at in db.execute(
        "SELECT url, source_url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'mirror_preview' "
        "AND status IN ('ok', 'unavailable') AND source_url IS NOT NULL ORDER BY id"
    ).fetchall():
        host = (urlsplit(url).hostname or "mirror").lower().removeprefix("www.")
        page = pages.setdefault(
            (clean_url(source), f"mirror:{host}"),
            {"status": "", "value": None, "detail": "", "at": at, "earlier": []},
        )
        if status == "ok" and raw:
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at))
            page.update(status="ok", value=raw, detail="", at=at)
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, detail=detail or "", at=at)
    for (key, producer), page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'preview', '', ?, 1, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, producer, page["status"], page["detail"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at) VALUES ('page', ?, 'preview', '', ?, '1', ?, ?, ?)",
                (key, producer, value, made_at, replaced_at),
            )
    db.execute(
        "UPDATE link_captures SET raw = NULL WHERE kind = 'mirror_preview' AND raw IS NOT NULL AND source_url IS NOT NULL"
    )
    # a card finds the mirrors' rows of its links by the post linked (captures.for_messages): 330 ms a page unindexed
    db.execute("CREATE INDEX IF NOT EXISTS link_captures_by_source ON link_captures (source_url, kind)")


ARCHIVE[53] = _upgrade
