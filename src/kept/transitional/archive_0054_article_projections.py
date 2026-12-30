"""Archive schema 53 -> 54: Instant View articles become their page's projections (45-TRANSLATION step 5c.4, D252):
each article captured (`link_captures` of kind `instant_view`) is the page's `article` by `telegram`, its newest
version kept, each earlier version in `projection_history`, every version made at the time of the first capture that
brought it (so /iv/N shows the version capture N had: captures.article). "None" only for a page never had. The log
keeps every attempt, its `raw` emptied. 5,445 articles (116 MB) on the user's archive.

- From: schema 53. To: schema 54 (`projection_history` gets `detail`; rows of `projections`, `projection_history`;
  `link_captures.raw` emptied for its articles).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from itertools import pairwise
from typing import Any

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    columns = [r[1] for r in db.execute("PRAGMA table_info(projection_history)")]
    if "detail" not in columns:  # a page's answer names its capture (`captures.article`)
        db.execute("ALTER TABLE projection_history ADD COLUMN detail TEXT NOT NULL DEFAULT ''")
    pages: dict[str, dict[str, Any]] = {}  # page -> its versions [(value, first captured at, capture)], or why none
    for number, url, status, detail, raw, at in db.execute(
        "SELECT id, url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'instant_view' AND "
        "status IN ('ok', 'unavailable') ORDER BY id"
    ).fetchall():
        page = pages.setdefault(clean_url(url), {"versions": [], "none": None})
        if status == "ok" and raw:
            if not page["versions"] or page["versions"][-1][0] != raw:
                page["versions"].append((raw, at, f"capture {number}"))
        elif status == "unavailable" and page["none"] is None:
            page["none"] = (detail or "", at)
    for key, page in pages.items():
        versions = page["versions"]
        if versions:
            value, at, said = versions[-1]
            row = ("ok", said, value, at)
        else:
            row = ("unavailable", page["none"][0], None, page["none"][1])
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'article', '', 'telegram', 2, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, *row),
        )
        for (value, made_at, said), (_, replaced_at, _) in pairwise(versions):
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at, detail) VALUES ('page', ?, 'article', '', 'telegram', '1', ?, ?, ?, ?)",
                (key, value, made_at, replaced_at, said),
            )
    db.execute("UPDATE link_captures SET raw = NULL WHERE kind = 'instant_view' AND raw IS NOT NULL")


ARCHIVE[54] = _upgrade
