"""What Telegram can add to an archived message besides its links: a shared story, a voice transcript.

- **Stories** (`messageStory`): the message holds only a reference; `getStory` gives the story (photo or video,
  caption, poster) while Telegram still has it. Recorded in `link_captures` (kind `story`, url `story:<chat>/<id>`),
  its media queued as `story.*`; a story Telegram no longer has is "unavailable" and never asked again.
- **Transcripts** (Telegram Premium): `recognizeSpeech` on a voice or round-video message; Telegram fills
  `speech_recognition_result` within seconds, and the message read again is archived as a new version
  ("transcript"). Asked once per message (kind `transcript`); refused (no Premium, no trial left) is not retried.
  The transcript is the voice file's `speech` by `telegram` (Q299 "a", 45-TRANSLATION 5c.10), stronger than Whisper:
  every copy of the file shows it, and Whisper hears only a file Telegram has none for (`keep_transcripts`, after a
  chat's downloads: the transcript and the file come in either order).
"""

import logging
import sqlite3
import time
from typing import Any

from kept.core.settings import LinkSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import links, raw_messages
from kept.sources.telegram.tdjson import TdClient, TdError
from kept.store import captures, projections
from kept.store.projections import FILE

log = logging.getLogger("kept.extras")

# Telegram as a producer of what is said in a file: stronger than Whisper (strength 1), which skips its files
SPEECH = projections.Producer("speech", "telegram", 2, "1", (FILE,), "Telegram")

# stored voice and round-video files whose message Telegram transcribed, the file not yet given its transcript
_UNKEPT = (
    "SELECT DISTINCT f.chat_id, f.message_id, f.sha256 FROM message_files f JOIN message_facts x ON x.chat_id = "
    "f.chat_id AND x.message_id = f.message_id WHERE f.status = 'stored' AND x.transcribed = 1 AND f.role IN "
    "('voice_note.voice', 'video_note.video') AND NOT EXISTS (SELECT 1 FROM projections s WHERE s.resource_kind = "
    "'file' AND s.resource_key = f.sha256 AND s.kind = 'speech' AND s.producer = 'telegram') {chat}"
)

TRANSCRIPT_WAIT_SECONDS = 30  # Telegram usually answers within a few seconds
TRANSCRIPT_POLL_SECONDS = 2


def capture(
    td: TdClient, db: sqlite3.Connection, message: dict[str, Any], throttle: Throttle, options: LinkSettings
) -> dict[str, int]:
    """Counters for progress. Caller commits."""
    kind = (message.get("content") or {}).get("@type")
    if kind == "messageStory" and options.stories:
        return story(td, db, message, throttle)
    if kind in ("messageVoiceNote", "messageVideoNote") and options.transcripts:
        return transcript(td, db, message, throttle)
    return {}


def story(td: TdClient, db: sqlite3.Connection, message: dict[str, Any], throttle: Throttle) -> dict[str, int]:
    content = message["content"]
    poster, story_id = int(content.get("story_poster_chat_id") or 0), int(content.get("story_id") or 0)
    key = f"story:{poster}/{story_id}"
    if not poster or captures.settled(db, key, "story"):
        return {}
    title = ""
    try:  # TDLib answers about a story only for a chat it has loaded
        title = throttle.request(td, {"@type": "getChat", "chat_id": poster}).get("title", "")
    except TdError as e:
        log.debug("getChat %s for a story: %s", poster, e.message)
    status, detail, found = links._ask(
        td, throttle, {"@type": "getStory", "story_poster_chat_id": poster, "story_id": story_id, "only_local": False}
    )
    if status == "error" and detail.startswith("400"):  # "Story not found": expired or deleted, for good
        status = "unavailable"
    if found:
        found["tgsync_chat_title"] = title
    captures.record(db, message, key, "story", key, status, detail, found)
    queued = links._queue_files(db, message, found.get("content"), "story") if found else 0
    db.commit()
    return {f"story_{status}": 1, "files_found": queued}


def _speech(message: dict[str, Any]) -> str:
    content = message.get("content") or {}
    holder = content.get("voice_note") or content.get("video_note") or {}
    return (holder.get("speech_recognition_result") or {}).get("@type", "")


def transcript(td: TdClient, db: sqlite3.Connection, message: dict[str, Any], throttle: Throttle) -> dict[str, int]:
    chat_id, message_id = message["chat_id"], message["id"]
    if _speech(message) in ("speechRecognitionResultText", "speechRecognitionResultError"):
        return {}  # transcribed already (by anyone, in any app), or Telegram could not
    key = f"speech:{chat_id}/{message_id}"
    if captures.settled(db, key, "transcript"):
        return {}
    try:
        throttle.request(
            td,
            {"@type": "recognizeSpeech", "chat_id": chat_id, "message_id": message_id},
            expected_errors=frozenset({400}),
        )
    except TdError as e:  # no Premium and no free trial left, or not allowed here: not retried
        captures.record(db, message, key, "transcript", key, "unavailable", f"{e.code} {e.message}")
        db.commit()
        return {"transcript_unavailable": 1}
    fresh, waited = message, 0.0
    while waited < TRANSCRIPT_WAIT_SECONDS and _speech(fresh) not in (
        "speechRecognitionResultText",
        "speechRecognitionResultError",
    ):
        time.sleep(TRANSCRIPT_POLL_SECONDS)
        waited += TRANSCRIPT_POLL_SECONDS
        try:
            fresh = throttle.request(td, {"@type": "getMessage", "chat_id": chat_id, "message_id": message_id})
        except TdError as e:
            log.debug("getMessage %s for its transcript: %s", message_id, e.message)
            break
    done = _speech(fresh)
    if done == "speechRecognitionResultText":
        raw_messages.record(db, fresh, "transcript")
        captures.record(db, message, key, "transcript", key, "ok")
    elif done == "speechRecognitionResultError":
        raw_messages.record(db, fresh, "transcript")
        captures.record(db, message, key, "transcript", key, "unavailable", "Telegram could not transcribe it")
    else:  # still pending: asked again on the next run
        captures.record(db, message, key, "transcript", key, "error", "no transcript yet")
    db.commit()
    return {f"transcript_{'ok' if done == 'speechRecognitionResultText' else 'not_yet'}": 1}


def transcript_text(message: dict[str, Any]) -> str:
    """Telegram's finished transcript of a voice or round-video message ("" when it has none)."""
    content = message.get("content") or {}
    result = (content.get("voice_note") or content.get("video_note") or {}).get("speech_recognition_result") or {}
    return (result.get("text") or "").strip() if result.get("@type") == "speechRecognitionResultText" else ""


def keep_transcripts(db: sqlite3.Connection, chat_id: int | None = None) -> int:
    """Each stored voice and round-video file whose message Telegram transcribed, given that transcript as its
    `speech` (Q299 "a"); how many. The caller commits."""
    import json

    chat, args = ("AND f.chat_id = ?", (chat_id,)) if chat_id is not None else ("", ())
    kept = 0
    for chat_of, message_id, sha256 in db.execute(_UNKEPT.format(chat=chat), args).fetchall():
        found = db.execute(
            "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat_of, message_id)
        ).fetchone()
        text = transcript_text(json.loads(found[0])) if found else ""
        if not text:
            continue
        projections.remember_text(db, text)
        projections.keep(db, SPEECH, FILE, sha256, projections.OK, text)
        kept += 1
    return kept
