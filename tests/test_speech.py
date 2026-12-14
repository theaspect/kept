"""Speech in videos: heard once per video, not when X's captions cover it, not GIFs; searchable and shown."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import archive, config, media, speech, versions, viewer  # noqa: E402


class FakeEngine:
    name, version, max_minutes, threads, workers = "whisper", "test-model", 30, 1, 2  # two at once

    def __init__(self, said):
        self.said, self.heard = said, []

    def transcribe(self, path):
        self.heard.append(path.name)
        return self.said.get(path.stem, ""), "en"


def video_message(message_id):
    return {"@type": "message", "id": message_id, "chat_id": 7, "date": 1767225600 + message_id, "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageVideo", "caption": {"@type": "formattedText", "text": "", "entities": []},
                        "video": {"@type": "video", "video": {"@type": "file", "id": 1, "size": 3,
                                                              "remote": {"id": "R", "unique_id": f"U{message_id}"}}}}}


class SpeechTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def stored(self, message_id, sha, role="video.video"):
        versions.record(self.db, video_message(message_id), "history")
        path = media.external_path(sha, ".mp4")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not really a video")
        self.db.execute("INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, data, created_at) "
                        "VALUES (?, 18, 'video/mp4', '.mp4', 'file', NULL, 'now')", (sha,))
        self.db.execute("INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                        "status, sha256, updated_at) VALUES (7, ?, ?, ?, 18, 'video/mp4', 1, 'stored', ?, 'now')",
                        (message_id, f"U{message_id}", role, sha))
        self.db.commit()

    def test_videos_are_heard_once_and_searchable(self):
        talk, gif, covered = "a" * 64, "b" * 64, "c" * 64
        self.stored(1 << 20, talk)
        self.stored(2 << 20, gif, role="animation.animation")          # a GIF: no sound
        self.stored(3 << 20, covered)                                     # X's captions cover it
        self.db.execute("INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, "
                        "detail, raw) VALUES (7, ?, 'k', 'captions', 'u', 'now', 'ok', '', ?)",
                        (3 << 20, json.dumps({"videos": []})))
        self.db.commit()
        engine = FakeEngine({talk: "a made-up sentence about the weather"})
        self.assertEqual(speech.read_pending(self.db, engine, 7), 1)
        self.assertEqual(engine.heard, [f"{talk}.mp4"])
        self.assertEqual(speech.read_pending(self.db, engine, 7), 0)      # heard already
        found = self.db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'weather'").fetchone()
        self.assertEqual(found[0], 1)
        a = viewer.Archive(archive.path())
        try:
            body = viewer.chat(a, 7, {}).decode()
        finally:
            a.close()
        self.assertIn("🗣 What is said · en (Whisper)", body)
        self.assertIn("a made-up sentence about the weather", body)

    def test_whisper_is_a_source_to_choose(self):
        from tg_sync.settings import Settings, TranscriptSettings
        self.assertIsNone(speech.engine_from(Settings(transcripts=TranscriptSettings(sources=("x",)))))
        missing = Settings(transcripts=TranscriptSettings(whisper_cli="no/such/whisper-cli.exe"))
        self.assertIsNone(speech.engine_from(missing))                    # cannot run: off, with a warning


if __name__ == "__main__":
    unittest.main()
