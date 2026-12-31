"""Archive schema 61 -> 62: the projections leave the archive for the costly level (45-TRANSLATION step 5b.2, Q296,
D254): `texts`, `projections` and `projection_history` move to costly/projections.sqlite, attached as `costly`, ids
and all; the queries name them alone and SQLite finds them there. The archive's file is made smaller afterwards
(upgrade._compact). 250,236 projections, 2,310 earlier answers and 71,857 texts on the user's archive, about 340 MB.

- From: schema 61. To: schema 62 (the three tables in costly/projections.sqlite, none in the archive).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3

from kept.transitional import ARCHIVE

TABLES = ("texts", "projections", "projection_history")


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.store import archive, projections

    for statement in archive._statements(projections.SCHEMA):  # the costly file's tables, empty
        db.execute(statement)
    for table in TABLES:
        if not db.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone():
            continue
        columns = ", ".join(r[1] for r in db.execute(f"PRAGMA costly.table_info({table})"))  # by name, not order
        db.execute(f"INSERT INTO costly.{table} ({columns}) SELECT {columns} FROM main.{table}")
        db.execute(f"DROP TABLE main.{table}")  # its indexes with it


ARCHIVE[62] = _upgrade
