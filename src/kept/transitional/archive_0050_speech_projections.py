"""Archive schema 49 -> 50: what is said in videos and voice messages becomes a projection of their files (45-TRANSLATION
step 5, D250): each transcript Whisper heard (`media_speech`, in the rebuildable derived.sqlite) is the file's `speech`
projection by that engine, with its model as its version and its date, its text among the texts with the language
heard. They move into archive.sqlite, backed up: hearing them again takes days. derived.sqlite's table is dropped.
13,909 transcripts on the user's archive.

- From: schema 49. To: schema 50 (no table changes in archive.sqlite: rows of `texts` and `projections`; derived.sqlite
  loses media_speech).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import hashlib
import sqlite3
import unicodedata

from kept.transitional import ARCHIVE


def _key(text: str) -> str:
    """projections.text_key as of 1.3.0."""
    return hashlib.sha256(unicodedata.normalize("NFC", text).strip().encode("utf-8")).hexdigest()


def _upgrade(db: sqlite3.Connection) -> None:
    if db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = 'media_speech'").fetchone() is None:
        return  # a derived.sqlite made again since: nothing to carry
    rows = db.execute("SELECT sha256, engine, version, language, text, read_at FROM derived.media_speech").fetchall()
    for sha256, engine, version, language, text, read_at in rows:
        if (text or "").strip():
            db.execute(
                "INSERT INTO texts (text_hash, text, language, first_seen) VALUES (?, ?, ?, ?) ON CONFLICT "
                "(text_hash) DO UPDATE SET language = excluded.language WHERE texts.language = '' AND "
                "excluded.language != ''",
                (_key(text), unicodedata.normalize("NFC", text).strip(), language or "", read_at),
            )
        db.execute(
            "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, detail, value, made_at) VALUES ('file', ?, 'speech', '', ?, 1, ?, 'ok', '', ?, ?) ON CONFLICT "
            "(resource_kind, resource_key, kind, language, producer) DO NOTHING",
            (sha256, engine, version, text or "", read_at),
        )
    db.execute("DROP TABLE derived.media_speech")


ARCHIVE[50] = _upgrade
