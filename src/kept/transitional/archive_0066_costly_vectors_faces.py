"""Archive schema 65 -> 66: the vectors and the faces leave derived.sqlite for files of their own in the costly level
(45-TRANSLATION step 5b.3, D254): what days of the graphics card made is not rebuildable in minutes, and derived.sqlite
is. `vector_docs`, the vec1 table `vector_index` with its trained buckets (its shadow tables, row for row: nothing is
trained again) and `vector_index_trained` move to costly/vectors.sqlite (attached as `vectors`); `faces`,
`faces_read` and `faces_meta` to costly/people.sqlite (`people`). derived.sqlite is made smaller afterwards
(upgrade._compact). On the user's archive about 2 GB of vectors and their index.

vec1 must be loaded to make or drop its table: without vec1.dll (a build without it) the vectors stay where they are,
unusable there as here, and the search by meaning makes them again in the new file.

- From: schema 65. To: schema 66 (the tables in their costly files, none in derived.sqlite).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import contextlib
import logging
import re
import sqlite3

from kept.transitional import ARCHIVE

log = logging.getLogger("kept.upgrade")

PEOPLE = ("faces", "faces_read", "faces_meta")
VECTORS = ("vector_docs", "vector_index_trained")  # plain tables beside the vec1 one
INDEX = "vector_index"


def _exists(db: sqlite3.Connection, schema: str, name: str) -> bool:
    return db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE name = ?", (name,)).fetchone() is not None


def _qualified(sql: str, kind: str, name: str, alias: str) -> str:
    """derived.sqlite's statement for a table or an index, made in `alias` (SQLite keeps it without its schema)."""
    made, count = re.subn(
        rf'^CREATE\s+{kind}\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:"?\w+"?\.)?"?{name}"?',
        f"CREATE {kind} IF NOT EXISTS {alias}.{name}",
        sql.strip(),
        flags=re.I,
    )
    if count != 1:
        raise ValueError(f"cannot read the statement of {name}: {sql[:80]}")
    return made


def _move(db: sqlite3.Connection, alias: str, table: str) -> None:
    """A plain table, with its indexes and rows, from derived.sqlite to `alias`; dropped there."""
    if not _exists(db, "derived", table):
        return
    (sql,) = db.execute("SELECT sql FROM derived.sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    db.execute(_qualified(sql, "TABLE", table, alias))
    for name, index in db.execute(
        "SELECT name, sql FROM derived.sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (table,),
    ).fetchall():
        db.execute(_qualified(index, "INDEX", name, alias))
    db.execute(f"DELETE FROM {alias}.{table}")  # a half-done earlier try's rows (files commit one by one in WAL)
    db.execute(f"INSERT INTO {alias}.{table} SELECT * FROM derived.{table}")
    db.execute(f"DROP TABLE derived.{table}")


def _vec1(db: sqlite3.Connection) -> bool:
    """vec1 in this connection: loaded already (loading it again would replace the module under its open tables), or
    loaded now; False without it."""
    from kept.core import config

    try:
        db.execute(f"SELECT rowid FROM derived.{INDEX} LIMIT 0").fetchall()
        return True
    except sqlite3.OperationalError:
        pass  # no such module: vec1
    dll = config.BIN_DIR / "vec1.dll"
    if not dll.exists():
        return False
    try:
        db.enable_load_extension(True)
        db.load_extension(str(dll))
    except (AttributeError, sqlite3.Error) as e:
        log.warning("upgrade: vec1 not loaded (%s): the vectors stay in derived.sqlite, made again", e)
        return False
    finally:
        with contextlib.suppress(AttributeError):
            db.enable_load_extension(False)
    return True


def _move_index(db: sqlite3.Connection) -> None:
    """The vec1 table: made empty in `vectors`, its shadow tables (vectors, buckets, its trained model) filled row for
    row from derived.sqlite's, then the old one dropped with its own."""
    shadows = [
        name
        for (name,) in db.execute(
            "SELECT name FROM derived.sqlite_master WHERE type = 'table' AND name LIKE ? ESCAPE '!' AND name != ?",
            (f"{INDEX}!_%", "vector_index_trained"),
        )
    ]
    for shadow in shadows:
        if not _exists(db, "vectors", shadow):
            raise ValueError(f"vec1 made no {shadow} in the new file: another vec1 than the one that made the index")
        db.execute(f"DELETE FROM vectors.{shadow}")
        db.execute(f"INSERT INTO vectors.{shadow} SELECT * FROM derived.{shadow}")
    db.execute(f"DROP TABLE derived.{INDEX}")


def _attached(db: sqlite3.Connection) -> None:
    """The two files are attached by the upgrade's connection (archive._attach, from the modules' manifests): a file
    cannot be attached inside the transaction this runs in."""
    have = {row[1] for row in db.execute("PRAGMA database_list")}
    missing = [alias for alias in ("vectors", "people") if alias not in have]
    if missing:
        raise RuntimeError(f"costly/{missing[0]}.sqlite is not attached: the module that owns it is not in this build")


def _upgrade(db: sqlite3.Connection) -> None:
    _attached(db)
    index = _exists(db, "derived", INDEX) and _vec1(db)
    if index:
        # vec1 made inside a transaction refuses the first write to its tables ("SQL logic error", the whole
        # transaction undone; tried 2027-01-01): made empty first, on its own, before the move's transaction goes on.
        # Nothing of the move was written yet; made again, it is left as it is
        db.execute("COMMIT")
        db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS vectors.{INDEX} USING vec1(vector)")
        db.execute("BEGIN IMMEDIATE")
    for table in PEOPLE:
        _move(db, "people", table)
    if _exists(db, "derived", INDEX):
        if not index:
            log.warning("upgrade: vec1 not loaded: the vectors stay in derived.sqlite, made again in the new file")
            return
        _move_index(db)
    for table in VECTORS:
        _move(db, "vectors", table)


ARCHIVE[66] = _upgrade
