"""Stories shared into a chat, and Telegram's transcripts of voice messages."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import LinkSettings, ThrottleSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import (
    extras,
    raw_messages,
)
from kept.sources.telegram.tdjson import TdError
from kept.store import archive


class FakeTd:
    def __init__(self):
        self.calls, self.stories, self.recognized, self.refuse = [], {}, {}, False

    def request(self, request, timeout=None, expected_errors=frozenset()):
        kind = request["@type"]
        self.calls.append(kind)
        if kind == "getChat":
            return {"@type": "chat", "id": request["chat_id"], "title": "Example channel"}
        if kind == "getStory":
            found = self.stories.get((request["story_poster_chat_id"], request["story_id"]))
            if found is None:
                raise TdError(400, "Story not found")
            return found
        if kind == "recognizeSpeech":
            if self.refuse:
                raise TdError(400, "PREMIUM_ACCOUNT_REQUIRED")
            return {"@type": "ok"}
        if kind == "getMessage":
            return self.recognized[request["message_id"]]
        raise AssertionError(kind)


def voice(message_id, result=None):
    note = {
        "@type": "voiceNote",
        "duration": 3,
        "voice": {"@type": "file", "id": 5, "size": 10, "remote": {"id": "R", "unique_id": f"V{message_id}"}},
    }
    if result:
        note["speech_recognition_result"] = result
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messageVoiceNote",
            "voice_note": note,
            "caption": {"@type": "formattedText", "text": "", "entities": []},
        },
    }


class ExtrasTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.td = FakeTd()
        self.throttle = Throttle(ThrottleSettings(), clock=lambda: 0.0, sleep=lambda s: None)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def kinds(self):
        return [tuple(r) for r in self.db.execute("SELECT kind, status FROM link_captures ORDER BY id")]

    def test_a_shared_story_is_loaded_and_a_gone_one_marked_once(self):
        shared = {
            "@type": "message",
            "id": 3 << 20,
            "chat_id": 7,
            "date": 1767225600,
            "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageStory", "story_poster_chat_id": -100111, "story_id": 9},
        }
        raw_messages.record(self.db, shared, "history")
        self.td.stories[(-100111, 9)] = {
            "@type": "story",
            "id": 9,
            "date": 1767225600,
            "content": {
                "@type": "storyContentPhoto",
                "photo": {
                    "@type": "photo",
                    "sizes": [
                        {
                            "@type": "photoSize",
                            "width": 2,
                            "height": 2,
                            "photo": {"@type": "file", "id": 8, "size": 4, "remote": {"id": "R", "unique_id": "S9"}},
                        }
                    ],
                },
            },
        }
        extras.capture(self.td, self.db, shared, self.throttle, LinkSettings())
        self.assertEqual(self.kinds(), [("story", "ok")])
        self.assertEqual(self.db.execute("SELECT role FROM message_files").fetchone()[0], "story.photo")
        gone = {**shared, "id": 4 << 20, "content": {**shared["content"], "story_id": 10}}
        raw_messages.record(self.db, gone, "history")
        extras.capture(self.td, self.db, gone, self.throttle, LinkSettings())
        self.assertEqual(self.kinds()[-1], ("story", "unavailable"))  # expired: gone, for good
        self.td.calls.clear()
        extras.capture(self.td, self.db, gone, self.throttle, LinkSettings())
        self.assertEqual(self.td.calls, [])  # not asked again

    def test_a_transcript_is_asked_once_and_archived_as_a_version(self):
        message = voice(5 << 20)
        raw_messages.record(self.db, message, "history")
        self.td.recognized[5 << 20] = voice(5 << 20, {"@type": "speechRecognitionResultText", "text": "hello there"})
        with mock.patch.object(extras.time, "sleep"):
            extras.capture(self.td, self.db, message, self.throttle, LinkSettings())
        self.assertEqual(self.kinds(), [("transcript", "ok")])
        latest = self.db.execute("SELECT version_no FROM latest_versions WHERE message_id = ?", (5 << 20,)).fetchone()
        self.assertEqual(latest[0], 2)
        found = self.db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'hello'").fetchone()
        self.assertEqual(found[0], 1)  # the transcript is searchable

    def test_no_premium_is_not_asked_again(self):
        message = voice(6 << 20)
        raw_messages.record(self.db, message, "history")
        self.td.refuse = True
        extras.capture(self.td, self.db, message, self.throttle, LinkSettings())
        self.assertEqual(self.kinds(), [("transcript", "unavailable")])
        self.td.calls.clear()
        extras.capture(self.td, self.db, message, self.throttle, LinkSettings())
        self.assertEqual(self.td.calls, [])
        done = voice(7 << 20, {"@type": "speechRecognitionResultText", "text": "already"})
        extras.capture(self.td, self.db, done, self.throttle, LinkSettings())
        self.assertEqual(self.td.calls, [])  # transcribed already: nothing to ask


if __name__ == "__main__":
    unittest.main()
