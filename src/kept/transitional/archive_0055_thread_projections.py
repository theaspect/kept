"""Archive schema 54 -> 55: X threads become their posts' page projections (45-TRANSLATION step 5c.5, D252, Q298):
each thread FxEmbed gave (`link_captures` of kind `thread`, logged by FxEmbed's address) is the `thread` by `fxembed`
of the linked post's page and of each of its posts' (a message linking any of them shows the whole thread); each
other post's preview (kind `thread_post`, FixupX's through Telegram) is that post's page `preview` by
`mirror:fixupx.com` (its x.com address), as a separate link to it is. The newest answer kept, earlier different ones
in the history; the log keeps every attempt, its `raw` emptied. 4,677 threads and 3,881 posts on the user's archive.

- From: schema 54. To: schema 55 (no table changes: rows of `projections`, `projection_history`; `link_captures.raw`
  emptied for its threads and their posts).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import sqlite3
from typing import Any
from urllib.parse import urlsplit

from kept.transitional import ARCHIVE

POST_HOSTS = ("fixupx.com", "fxtwitter.com", "vxtwitter.com", "twitter.com", "mobile.twitter.com")


def _keep(db: sqlite3.Connection, page: str, kind: str, producer: str, value: str, at: str, said: str) -> None:
    """The answer, the one it replaces in the history when it differs (projections.keep as of this release)."""
    before = db.execute(
        "SELECT value, made_at, detail FROM projections WHERE resource_kind = 'page' AND resource_key = ? AND kind = ? "
        "AND producer = ? AND status = 'ok'",
        (page, kind, producer),
    ).fetchone()
    if before is not None and before[0] == value:
        return
    if before is not None:
        db.execute(
            "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, value, "
            "made_at, replaced_at, detail) VALUES ('page', ?, ?, '', ?, '1', ?, ?, ?, ?)",
            (page, kind, producer, before[0], before[1], at, before[2]),
        )
    db.execute(
        "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, status, "
        "detail, value, made_at) VALUES ('page', ?, ?, '', ?, ?, '1', 'ok', ?, ?, ?) ON CONFLICT (resource_kind, "
        "resource_key, kind, language, producer) DO UPDATE SET status = 'ok', detail = excluded.detail, value = "
        "excluded.value, made_at = excluded.made_at",
        (page, kind, producer, 2 if producer == "fxembed" else 1, said, value, at),
    )


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.core.urls import clean_url

    def post_page(url: str) -> str:
        parts = urlsplit(url)
        if (parts.hostname or "").lower().removeprefix("www.") in POST_HOSTS:
            url = parts._replace(netloc="x.com").geturl()
        return clean_url(url)

    rows = db.execute(
        "SELECT id, kind, url, source_url, raw, captured_at FROM link_captures WHERE kind IN ('thread', 'thread_post') "
        "AND status = 'ok' AND raw IS NOT NULL ORDER BY id"
    ).fetchall()
    for number, kind, url, source, raw, at in rows:
        said = f"capture {number}"
        if kind == "thread_post":
            _keep(db, post_page(url), "preview", "mirror:fixupx.com", raw, at, said)
            continue
        posts: list[Any] = (json.loads(raw) or {}).get("posts") or []
        pages = {clean_url(source)} if source else set()
        if len(posts) > 1:
            pages |= {clean_url(f"https://x.com/{p['author']['screen_name']}/status/{p['id']}")
                      for p in posts if (p.get("author") or {}).get("screen_name") and p.get("id")}  # fmt: skip
        for page in sorted(pages):
            _keep(db, page, "thread", "fxembed", raw, at, said)
    db.execute("UPDATE link_captures SET raw = NULL WHERE kind IN ('thread', 'thread_post') AND raw IS NOT NULL")


ARCHIVE[55] = _upgrade
