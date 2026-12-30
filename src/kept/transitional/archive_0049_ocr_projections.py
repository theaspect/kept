"""Archive schema 48 -> 49: text in pictures and their descriptions become projections of their files (45-TRANSLATION
step 5, D249): each engine's reading (`media_text`, in the rebuildable derived.sqlite) is the file's `ocr` projection
by that engine, with its version and date, its text among the texts with the language it was read as; each vision
model's description (`media_description`) its `description` projection. They move into archive.sqlite, backed up:
reading them again takes days of the graphics card. derived.sqlite's two tables are dropped. 48,484 readings and
37,119 descriptions on the user's archive.

- From: schema 48. To: schema 49 (no table changes in archive.sqlite: rows of `texts` and `projections`; derived.sqlite
  loses media_text and media_description).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import hashlib
import sqlite3
import unicodedata

from kept.transitional import ARCHIVE

QUALITY = ("vision-4b", "vision-0.8b", "windows")  # readings.QUALITY as of 1.3.0: best first


def _key(text: str) -> str:
    """projections.text_key as of 1.3.0."""
    return hashlib.sha256(unicodedata.normalize("NFC", text).strip().encode("utf-8")).hexdigest()


def _exists(db: sqlite3.Connection, table: str) -> bool:
    return db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = ?", (table,)).fetchone() is not None


def _strength(engine: str, order: tuple[str, ...]) -> int:
    return len(order) - (order.index(engine) if engine in order else len(order))


def _order() -> tuple[str, ...]:
    """The engines, best first: Settings' order, then QUALITY (readings.order as of 1.3.0)."""
    from kept.core import settings

    configured = [e for e in settings.load().ocr.engines if isinstance(e, str)]
    return tuple(dict.fromkeys([*configured, *QUALITY]))


def _upgrade(db: sqlite3.Connection) -> None:
    order = _order()  # the user's engine order now: the strength (Q293)
    insert = (
        "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, status, "
        "detail, value, made_at) VALUES ('file', ?, ?, '', ?, ?, ?, 'ok', '', ?, ?) ON CONFLICT (resource_kind, "
        "resource_key, kind, language, producer) DO NOTHING"
    )
    if _exists(db, "media_text"):
        rows = db.execute("SELECT sha256, engine, version, language, text, read_at FROM derived.media_text").fetchall()
        for sha256, engine, version, language, text, read_at in rows:
            if (text or "").strip():
                db.execute(
                    "INSERT INTO texts (text_hash, text, language, first_seen) VALUES (?, ?, ?, ?) ON CONFLICT "
                    "(text_hash) DO UPDATE SET language = excluded.language WHERE texts.language = '' AND "
                    "excluded.language != ''",
                    (_key(text), unicodedata.normalize("NFC", text).strip(), language or "", read_at),
                )
            db.execute(insert, (sha256, "ocr", engine, _strength(engine, order), version, text or "", read_at))
        db.execute("DROP TABLE derived.media_text")
    if _exists(db, "media_description"):
        rows = db.execute("SELECT sha256, engine, version, text, made_at FROM derived.media_description").fetchall()
        for sha256, engine, version, text, made_at in rows:
            db.execute(insert, (sha256, "description", engine, _strength(engine, order), version, text or "", made_at))
        db.execute("DROP TABLE derived.media_description")


ARCHIVE[49] = _upgrade
