"""Archive schema 62 -> 63: Telegram's voice transcripts become the voice file's projection (45-TRANSLATION step
5c.10, Q299 "a", D252): each stored voice or round-video file whose message Telegram transcribed (Premium's
"transcribe", in kept or any app) gets that transcript as its `speech` by `telegram`, stronger than Whisper, so every
copy of the file shows it and Whisper does not hear it again. A file Telegram has none for is still Whisper's. 564
files on the user's archive (45 round videos Whisper had heard as well: Telegram's shown). As the Telegram module's
`extras.keep_transcripts` did it then, kept here as it was (the core imports no module's code).

- From: schema 62. To: schema 63 (no table changes: rows of `projections`, `texts`).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import sqlite3

from kept.transitional import ARCHIVE

UNKEPT = (
    "SELECT DISTINCT f.message_id, f.chat_id, f.sha256, l.raw FROM message_files f JOIN message_facts x ON x.chat_id = "
    "f.chat_id AND x.message_id = f.message_id JOIN latest_versions l ON l.chat_id = f.chat_id AND l.message_id = "
    "f.message_id WHERE f.status = 'stored' AND x.transcribed = 1 AND f.role IN ('voice_note.voice', "
    "'video_note.video') AND NOT EXISTS (SELECT 1 FROM projections s WHERE s.resource_kind = 'file' AND "
    "s.resource_key = f.sha256 AND s.kind = 'speech' AND s.producer = 'telegram')"
)


def _upgrade(db: sqlite3.Connection) -> None:
    from kept.store import items, projections

    if db.execute("SELECT 1 FROM derived.sqlite_master WHERE name = 'message_facts'").fetchone() is None:
        return  # derived.sqlite made again since: the sweep after each chat's downloads does it as the facts come
    telegram = projections.Producer("speech", "telegram", 2, "1", (projections.FILE,), "Telegram")
    for _, _, sha256, raw in db.execute(UNKEPT).fetchall():
        text = (items.search_text(json.loads(raw))[1] or "").strip()  # its source's own transcript
        if (
            text
            and not db.execute(  # one file in two transcribed messages: once
                "SELECT 1 FROM projections WHERE resource_kind = 'file' AND resource_key = ? AND kind = 'speech' AND "
                "producer = 'telegram'",
                (sha256,),
            ).fetchone()
        ):
            projections.remember_text(db, text)
            projections.keep(db, telegram, projections.FILE, sha256, projections.OK, text)


ARCHIVE[63] = _upgrade
