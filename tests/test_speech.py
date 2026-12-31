"""Speech in videos: heard once per video, not when X's captions cover it, not GIFs; searchable and shown."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # cards.py
from cards import cards, flat
from kept.core import config
from kept.sources.telegram import raw_messages
from kept.steps import speech
from kept.store import archive, media, projections
from kept.store.projections import FILE
from kept.viewer import viewer


class FakeEngine:
    name, title, version, max_minutes, threads, workers, batch = (
        "whisper",
        "Whisper",
        "test-model",
        30,
        1,
        2,
        16,
    )  # two at once

    def __init__(self, said):
        self.said, self.heard, self.runs = said, [], 0

    def transcribe_many(self, paths):
        self.runs += 1  # one whisper-cli run, one model load, for the whole batch
        self.heard += [p.name for p in paths]
        return [(self.said.get(p.stem, ""), "en") for p in paths]


def video_message(message_id):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600 + message_id,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messageVideo",
            "caption": {"@type": "formattedText", "text": "", "entities": []},
            "video": {
                "@type": "video",
                "video": {"@type": "file", "id": 1, "size": 3, "remote": {"id": "R", "unique_id": f"U{message_id}"}},
            },
        },
    }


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
        raw_messages.record(self.db, video_message(message_id), "history")
        path = media.external_path(sha, ".mp4")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not really a video")
        self.db.execute(
            "INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, data, created_at) "
            "VALUES (?, 18, 'video/mp4', '.mp4', 'file', NULL, 'now')",
            (sha,),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, ?, ?, 18, 'video/mp4', 1, 'stored', ?, 'now')",
            (message_id, f"U{message_id}", role, sha),
        )
        self.db.commit()

    def test_videos_are_heard_once_and_searchable(self):
        talk, gif, covered = "a" * 64, "b" * 64, "c" * 64
        self.stored(1 << 20, talk)
        self.stored(2 << 20, gif, role="animation.animation")  # a GIF: no sound
        self.stored(3 << 20, covered)  # X's captions cover it
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, "
            "detail, raw) VALUES (7, ?, 'k', 'captions', 'u', 'now', 'ok', '', ?)",
            (3 << 20, json.dumps({"videos": []})),
        )
        self.db.commit()
        engine = FakeEngine({talk: "a made-up sentence about the weather"})
        self.assertEqual(speech.read_pending(self.db, engine, 7), 1)
        self.assertEqual(engine.heard, [f"{talk}.mp4"])
        self.assertEqual(engine.runs, 1)
        self.assertEqual(speech.read_pending(self.db, engine, 7), 0)  # heard already
        found = self.db.execute("SELECT count(*) FROM message_search WHERE message_search MATCH 'weather'").fetchone()
        self.assertEqual(found[0], 1)
        a = viewer.Archive(archive.path())
        try:
            card = cards(flat(viewer.chat_list(a, 7, {})["items"]))[1 << 20]
        finally:
            a.close()
        self.assertEqual(card["heard"], [{"language": "en", "text": "a made-up sentence about the weather"}])

    def test_many_videos_share_one_run_and_voice_waits_for_telegram(self):
        for i in range(5):
            self.stored((10 + i) << 20, f"{i}" * 64)
        engine = FakeEngine({})
        engine.batch = 2
        self.assertEqual(speech.read_pending(self.db, engine, 7), 5)
        self.assertEqual(engine.runs, 3)  # batches of 2, 2 and 1: three loads
        voice = {
            "@type": "message",
            "id": 30 << 20,
            "chat_id": 7,
            "date": 1767225600,
            "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {
                "@type": "messageVoiceNote",
                "caption": {"@type": "formattedText", "text": ""},
                "voice_note": {
                    "@type": "voiceNote",
                    "voice": {"@type": "file", "id": 2, "size": 3, "remote": {"id": "R", "unique_id": "V30"}},
                },
            },
        }
        raw_messages.record(self.db, voice, "history")
        self.db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) VALUES "
            "(?, 3, 'audio/ogg', '.ogg', 'inline', x'000102', 'now')",
            ("v" * 64,),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, 'V30', 'voice_note.voice', 3, 'audio/ogg', 2, "
            "'stored', ?, 'now')",
            (30 << 20, "v" * 64),
        )
        self.db.commit()
        voices = FakeEngine({})
        self.assertEqual(speech.read_pending(self.db, voices, 7, voice=True), 0)  # Telegram not refused yet
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
            "VALUES (7, ?, 'k', 'transcript', 'k', 'now', 'unavailable')",
            (30 << 20,),
        )
        self.db.commit()
        self.assertEqual(speech.read_pending(self.db, voices, 7, voice=True), 1)  # no Premium: Whisper hears it
        self.assertEqual(voices.heard, [f"{'v' * 64}.ogg"])

    def voice(self, message_id, sha, said=None):
        """A stored voice message (inline), Telegram's transcript in it when `said`."""
        note = {
            "@type": "voiceNote",
            "voice": {"@type": "file", "id": 2, "size": 3, "remote": {"id": "R", "unique_id": f"V{message_id}"}},
        }
        if said:
            note["speech_recognition_result"] = {"@type": "speechRecognitionResultText", "text": said}
        raw_messages.record(
            self.db,
            {
                "@type": "message",
                "id": message_id,
                "chat_id": 7,
                "date": 1767225600,
                "is_outgoing": True,
                "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                "content": {"@type": "messageVoiceNote", "caption": {"@type": "formattedText", "text": ""},
                            "voice_note": note},
            },
            "history",
        )  # fmt: skip
        self.db.execute(
            "INSERT OR IGNORE INTO media (sha256, size, mime, extension, storage, data, created_at) VALUES "
            "(?, 3, 'audio/ogg', '.ogg', 'inline', x'000102', 'now')",
            (sha,),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (7, ?, ?, 'voice_note.voice', 3, 'audio/ogg', 2, 'stored', ?, 'now')",
            (message_id, f"V{message_id}", sha),
        )
        self.db.execute(  # Telegram asked for each: the transcribed one answered, the others refused (no Premium)
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
            "VALUES (7, ?, 'k', 'transcript', 'k', 'now', ?)",
            (message_id, "ok" if said else "unavailable"),
        )
        self.db.commit()

    def test_telegrams_transcript_is_the_voice_files_and_whisper_hears_the_rest(self):
        """Q299 "a": Telegram's transcript is the file's `speech`, stronger than Whisper: a forwarded copy shows it,
        and Whisper skips the file; a file Telegram has none for is still heard (the user: "but you should allow
        whisper too if transcript isn't available")."""
        from kept.sources.telegram import extras

        shared, other = "v" * 64, "w" * 64
        said = "a made-up voice note about the weather"
        self.voice(31 << 20, shared, said)  # transcribed by Telegram
        self.voice(32 << 20, shared)  # its forwarded copy: the same file, no transcript of its own
        self.voice(33 << 20, other)  # Telegram refused: no transcript anywhere
        self.assertEqual(extras.keep_transcripts(self.db, 7), 1)
        self.db.commit()
        self.assertEqual(extras.keep_transcripts(self.db, 7), 0)  # once
        voices = FakeEngine({other: "another made-up sentence"})
        self.assertEqual(speech.read_pending(self.db, voices, 7, voice=True), 1)
        self.assertEqual(voices.heard, [f"{other}.ogg"])  # not the transcribed file, not even for its copy
        heard = speech.texts_of(self.db, 7, [31 << 20, 32 << 20, 33 << 20])
        self.assertNotIn(31 << 20, heard)  # its own text shows Telegram's transcript: not twice
        self.assertEqual([text for _, text in heard[32 << 20]], [said])  # the copy: Telegram's, by its file
        self.assertEqual([text for _, text in heard[33 << 20]], ["another made-up sentence"])
        self.assertEqual(speech.documents(self.db, shared), [("transcript", shared, said)])

    def test_whispers_earlier_hearing_gives_way_to_telegrams(self):
        """A round video Whisper heard before Telegram's transcript came: both kept, Telegram's shown."""
        from kept.sources.telegram import extras

        sha = "r" * 64
        self.voice(34 << 20, sha)
        self.voice(35 << 20, sha, "what Telegram heard")
        projections.remember_text(self.db, "what Whisper heard", "en")
        projections.keep(self.db, speech.producer(FakeEngine({})), FILE, sha, projections.OK, "what Whisper heard")
        extras.keep_transcripts(self.db, 7)
        self.db.commit()
        self.assertEqual(
            [text for _, text in speech.texts_of(self.db, 7, [34 << 20])[34 << 20]], ["what Telegram heard"]
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM projections WHERE resource_key = ?", (sha,)).fetchone()[0], 2
        )

    def test_transcripts_kept_in_derived_become_projections(self):
        """Schema 50 (D250): each transcript, kept in derived.sqlite by 1.3.0, becomes its file's `speech` projection
        in the archive, with its model and date, its language with its text; derived's table is dropped."""
        from kept.store import projections
        from kept.transitional import archive_0050_speech_projections as upgrade

        self.db.executescript(
            "CREATE TABLE derived.media_speech (sha256 TEXT, engine TEXT, version TEXT, language TEXT, text TEXT, "
            "read_at TEXT, PRIMARY KEY (sha256, engine));"
            "INSERT INTO derived.media_speech VALUES ('aa', 'whisper', 'made-up-model', 'en', 'A made-up talk', "
            "'2026-01-02');"
            "INSERT INTO derived.media_speech VALUES ('bb', 'whisper', 'made-up-model', '', '', '2026-01-02');"
        )
        upgrade._upgrade(self.db)
        self.db.commit()
        kept = [tuple(r) for r in self.db.execute(
            "SELECT resource_key, kind, producer, version, value, made_at FROM projections ORDER BY 1")]  # fmt: skip
        self.assertEqual(kept, [
            ("aa", "speech", "whisper", "made-up-model", "A made-up talk", "2026-01-02"),
            ("bb", "speech", "whisper", "made-up-model", "", "2026-01-02"),  # nothing said: still heard
        ])  # fmt: skip
        self.assertEqual(projections.languages_of(self.db, ["A made-up talk"]), {"A made-up talk": "en"})
        tables = {r[0] for r in self.db.execute("SELECT name FROM derived.sqlite_master")}
        self.assertNotIn("media_speech", tables)

    def test_the_dedicated_card_is_picked_not_the_integrated_one(self):  # through gpu.py's one list (item 6)
        from unittest import mock

        from kept.core.settings import Settings
        from kept.steps import gpu

        if not all((config.BIN_DIR / name).exists() for name in ("whisper-cli-vulkan.exe", "win_audio.dll")):
            self.skipTest("whisper-cli-vulkan.exe and win_audio.dll are not built")
        cards = [
            {"name": "Made-up iGPU", "type": "built-in", "bytes": None},
            {"name": "Made-up dGPU", "type": "dedicated", "bytes": None},
        ]
        model = Path(self.tmp.name) / "model.bin"
        model.write_bytes(b"made-up")
        with (
            mock.patch.object(gpu, "devices", return_value=cards),
            mock.patch.object(speech.config, "model_path", return_value=model),
        ):
            engine = speech.engine_from(Settings())
        self.assertEqual((engine.gpu_device, engine.runs_on), (1, "Made-up dGPU"))

    def test_whisper_is_a_source_to_choose(self):
        from kept.core.settings import Settings
        from kept.steps.speech import TranscriptSettings

        self.assertIsNone(speech.engine_from(Settings(transcripts=TranscriptSettings(sources=("x",)))))
        missing = Settings(transcripts=TranscriptSettings(whisper_cli="no/such/whisper-cli.exe"))
        self.assertIsNone(speech.engine_from(missing))  # cannot run: off, with a warning


if __name__ == "__main__":
    unittest.main()
