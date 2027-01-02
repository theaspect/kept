"""Archive schema 67 -> 68: an embedded player's picture in a link preview becomes one of the message's files (D267).
Telegram's preview of a YouTube or Spotify link is an embedded player (`linkPreviewTypeEmbeddedVideoPlayer`,
`...AudioPlayer`, `...AnimationPlayer`) whose picture is a whole photo under the name `thumbnail`; kept skipped every
`thumbnail` as a small helper image, so none was downloaded and the card showed no picture (3,197 previews of the
user's archive, 2027-01-02). Each such picture of a message's newest version is recorded as pending, as a sync
records a file it finds; the background downloads it at its own pace, and one Telegram no longer has fails as any.

- From: schema 67. To: schema 68 (no table changes: rows added to `message_files`).
- Introduced in: the release after 1.4.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import sqlite3
from datetime import UTC, datetime

from kept.transitional import ARCHIVE

ROLE = "link_preview.type.thumbnail"  # as files.files_of names it now


def _largest(photo: dict) -> dict | None:
    sizes = photo.get("sizes") or []
    best = max(
        sizes, key=lambda s: (s.get("width", 0) * s.get("height", 0), s.get("photo", {}).get("size", 0)), default=None
    )
    return best.get("photo") if best else None


def _upgrade(db: sqlite3.Connection) -> None:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    rows = db.execute(
        "SELECT chat_id, message_id, raw FROM message_versions v WHERE raw LIKE '%linkPreviewTypeEmbedded%' "
        "AND version_no = (SELECT max(version_no) FROM message_versions WHERE chat_id = v.chat_id "
        "AND message_id = v.message_id)"
    ).fetchall()
    for chat, message, raw in rows:
        kind = ((json.loads(raw).get("content") or {}).get("link_preview") or {}).get("type") or {}
        thumbnail = kind.get("thumbnail") or {}
        file = _largest(thumbnail) if thumbnail.get("@type") == "photo" else None
        remote = (file or {}).get("remote") or {}
        if file is None or not remote.get("unique_id"):
            continue
        db.execute(
            "INSERT OR IGNORE INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at, remote_id) VALUES (?, ?, ?, ?, ?, 'image/jpeg', ?, 'pending', ?, ?)",
            (chat, message, remote["unique_id"], ROLE, file.get("size") or file.get("expected_size") or 0,
             file.get("id") or 0, now, remote.get("id", "")),
        )  # fmt: skip


ARCHIVE[68] = _upgrade
