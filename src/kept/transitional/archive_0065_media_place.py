"""Archive schema 64 -> 65: each stored file's place (D256): `media.place`, '' for this PC, else the folder on the other
disk holding it (a NAS), so kept knows where a file is without looking; every file is here until the move begins.
Added only when missing (a media.sqlite made since has it).

- From: schema 64. To: schema 65 (media.sqlite: the column `place`, the index `media_by_place`).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    columns = {r[1] for r in db.execute("PRAGMA media_db.table_info(media)")}
    if "place" not in columns:
        db.execute("ALTER TABLE media_db.media ADD COLUMN place TEXT NOT NULL DEFAULT ''")
    db.execute("CREATE INDEX IF NOT EXISTS media_db.media_by_place ON media (place) WHERE place != ''")


ARCHIVE[65] = _upgrade
