"""Archive schema 57 -> 58: FxEmbed's translations of linked X posts become the post's page projection (45-TRANSLATION
step 5c.8, D252): each one (`link_captures` of kind `translation`: Telegram's preview of `<post>/<language>`, the post
in `source_url`) is the post's page `translation` by `fxembed:<language>`, the newest kept, earlier different ones in
the history; "none" only for a page never translated into that language. The log keeps every attempt, its `raw`
emptied. 3,544 translations on the user's archive.

- From: schema 57. To: schema 58 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its translations).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3
from typing import Any
from urllib.parse import urlsplit

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    pages: dict[tuple[str, str], dict[str, Any]] = {}
    for number, url, source, status, detail, raw, at in db.execute(
        "SELECT id, url, source_url, status, detail, raw, captured_at FROM link_captures WHERE kind = 'translation' AND "
        "status IN ('ok', 'unavailable') AND source_url IS NOT NULL ORDER BY id"
    ).fetchall():
        language = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].lower() or "translation"
        page = pages.setdefault((clean_url(source), f"fxembed:{language}"), {"status": "", "earlier": []})
        if status == "ok" and raw:
            if page["status"] == "ok" and page["value"] != raw:
                page["earlier"].append((page["value"], page["at"], at, page["said"]))
            page.update(status="ok", value=raw, at=at, said=f"capture {number}")
        elif status == "unavailable" and page["status"] != "ok":
            page.update(status="unavailable", value=None, at=at, said=detail or "")
    for (key, producer), page in pages.items():
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('page', ?, 'translation', '', ?, 3, '1', ?, ?, ?, ?) "
            "ON CONFLICT (resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (key, producer, page["status"], page["said"], page["value"], page["at"]),
        )
        for value, made_at, replaced_at, said in page["earlier"]:
            db.execute(
                "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, "
                "value, made_at, replaced_at, detail) VALUES ('page', ?, 'translation', '', ?, '1', ?, ?, ?, ?)",
                (key, producer, value, made_at, replaced_at, said),
            )
    db.execute(
        "UPDATE link_captures SET raw = NULL WHERE kind = 'translation' AND raw IS NOT NULL AND source_url IS NOT NULL"
    )


ARCHIVE[58] = _upgrade
