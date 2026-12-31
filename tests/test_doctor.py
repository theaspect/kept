"""The doctor (D083): what is missing, by kind and by chat; the fix makes the quick things and queues the rest."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, urls
from kept.core.settings import Settings
from kept.runs import doctor, jobs
from kept.sources.telegram import (
    links,
    raw_messages,
)
from kept.steps import speech, vectors
from kept.steps.ocr import ocr
from kept.store import archive, chat_settings

A, B = -1001111, -1002222


def message(chat_id: int, message_id: int, text: str, url: bool = False) -> dict:
    entities = [{"@type": "textEntity", "offset": 0, "length": len(text), "type": {"@type": "textEntityTypeUrl"}}]
    content = {
        "@type": "messageText",
        "text": {"@type": "formattedText", "text": text, "entities": entities if url else []},
    }
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": chat_id,
        "date": 1767225600 + message_id,
        "edit_date": 0,
        "is_outgoing": False,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
        "content": content,
    }


class FakeEmbedder:
    version = "fake:4"


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for chat, title in ((A, "Channel A"), (B, "Channel B")):
            self.db.execute(
                "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES "
                "(?, 'channel', ?, '[]', '{}', '2026-12-15')",
                (chat, title),
            )
        raw_messages.record(self.db, message(A, 1, "a cat in the garden"), "history")
        raw_messages.record(self.db, message(A, 2, "https://example.com/post", url=True), "history")
        raw_messages.record(self.db, message(B, 1, "nothing to see"), "history")
        # chat A was read to its start in one run; B only its newest part
        self.db.execute(
            "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, finished, "
            "started_at, updated_at) VALUES (?, 1, 2, 1, 1, 1, 'x', 'x'), (?, 1, 1, 0, 1, 1, 'x', 'x')",
            (A, B),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at) VALUES (?, 1, 'u1', 'photo', 2000000, 'image/jpeg', 1, 'pending', 'x'), "
            "(?, 1, 'u2', 'video', 90000000, 'video/mp4', 2, 'failed', 'x')",
            (A, B),
        )
        self.db.execute("DELETE FROM message_search WHERE chat_id = ?", (B,))  # B's entry lost
        self.db.commit()
        self.engines = [
            mock.patch.object(ocr, "engine_from", return_value=None),
            mock.patch.object(speech, "engine_from", return_value=None),
            mock.patch.object(vectors, "engine_from", return_value=FakeEmbedder()),
        ]
        for patch in self.engines:
            patch.start()

    def tearDown(self):
        for patch in self.engines:
            patch.stop()
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def check(self):
        return {f.key: f for f in doctor.check(self.db, Settings(), say=lambda line: None)}

    def test_counts_what_is_missing_by_chat(self):
        found = self.check()
        self.assertEqual(found["search"].chats, {B: 1})
        self.assertEqual(found["facts"].total, 0)  # written with each version
        self.assertEqual(found["embeddings"].chats, {A: 2, B: 1})  # nothing embedded yet
        self.assertEqual(found["downloads"].chats, {A: 1, B: 1})
        self.assertEqual(found["history"].chats, {B: 1})  # never read back to its start
        self.assertEqual(found["links"].chats, {A: 1})  # a link without a preview, never asked about
        self.assertEqual(found["ocr"].fix, doctor.NONE)  # on in Settings, but no engine here: said, not counted
        self.assertIn("can run on this PC", found["ocr"].note)
        self.assertNotIn("faces", found)  # finding people is off in Settings: not missing

    def test_each_module_says_what_cannot_run_and_the_doctor_names_no_step(self):  # lean core item 18 (D156)
        import re

        from kept.core import components, registry

        made = [(m.name, c.name) for m, c in registry.contributors(components.COMPONENTS)]
        self.assertEqual(
            sorted(c for _, c in made),
            ["embeddings", "ocr", "otherdisk", "people", "speech", "translate", "tube", "voice"],
        )
        self.assertEqual(
            {m for m, _ in made}, {"ocr", "whisper", "embeddings", "people", "translate", "tube", "otherdisk"}
        )  # D239
        source = Path(doctor.__file__).read_text(encoding="utf-8")
        for name in ("ocr", "speech", "voice", "embeddings", "faces", "whisper"):
            self.assertIsNone(re.search(rf'"{name}"', source), name)

    def test_chat_settings_count(self):
        chat_settings.change(self.db, B, "files", "small")  # up to files_max_mb: B's 90 MB file is not missing
        chat_settings.change(self.db, A, "in_all", False)  # A is not checked against Telegram
        self.db.commit()
        found = self.check()
        self.assertEqual(found["downloads"].chats, {})
        self.assertEqual(found["links"].chats, {})

    def test_a_link_asked_about_is_not_missing(self):
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
            "VALUES (?, 2, 'https://example.com/post', 'link_preview', 'https://example.com/post', 'x', "
            "'unavailable')",
            (A,),
        )
        self.assertEqual(self.check()["links"].chats, {})

    def test_a_second_link_beside_the_shown_preview_is_missing_until_asked(self):
        first, second = "https://example.com/one", "https://example.org/two"
        text = f"{first} {second}"
        m = message(B, 2, text)
        m["content"]["text"]["entities"] = [
            {"@type": "textEntity", "offset": text.index(u), "length": len(u), "type": {"@type": "textEntityTypeUrl"}}
            for u in (first, second)
        ]
        m["content"]["link_preview"] = {"url": first, "title": "shown by Telegram"}
        raw_messages.record(self.db, m, "history")
        self.db.commit()
        self.assertEqual(self.check()["links"].chats, {A: 1, B: 1})
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
            "VALUES (?, 2, ?, 'link_preview', ?, 'x', 'ok')",
            (B, second, second),
        )
        self.assertEqual(self.check()["links"].chats, {A: 1})

    def test_a_new_mirror_makes_older_links_missing_until_asked(self):  # the Thread Reader template (D098)
        page = "https://threadreaderapp.com/thread/1111111111111111111.html"
        raw_messages.record(self.db, message(B, 3, page, url=True), "history")

        def asked(url, kind, status):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, "
                "status) VALUES (?, 3, ?, ?, ?, 'x', ?)",
                (B, url, kind, page, status),
            )

        asked(page, "link_preview", "ok")
        asked("https://fixupx.com/i/status/1111111111111111111", "mirror_preview", "error")  # retried later
        self.db.commit()
        self.assertEqual(self.check()["links"].chats, {A: 1, B: 1})  # neither mirror settled
        template = [m for _, m in urls.mirrors_of(page, Settings().links.mirrors) if links.is_instant_view_link(m)]
        asked(template[0], "mirror_preview", "unavailable")  # no Instant View: the page is not deleted for that
        self.assertEqual(self.check()["links"].chats, {A: 1, B: 1})  # FixupX still to ask
        asked("https://fixupx.com/i/status/1111111111111111111", "mirror_preview", "ok")
        self.assertEqual(self.check()["links"].chats, {A: 1})

    def test_fix_makes_the_quick_things_and_queues_the_rest(self):
        found = list(self.check().values())
        fixed = doctor.fix(self.db, found, with_telegram=False, say=lambda line: None)
        self.assertEqual(fixed["made"], {"search": 1, "fingerprints": 3})  # sync makes these per page
        self.assertEqual(doctor.search(self.db).total, 0)
        self.assertEqual([q["job"] for q in fixed["queued"]], ["work"])  # no Telegram asked for

        self.db.execute("DELETE FROM job_queue")
        fixed = doctor.fix(self.db, found, with_telegram=True, say=lambda line: None)
        queue = {row["job"]: row["params"] for row in jobs.queued(self.db)}
        self.assertEqual(set(queue), {"sync", "links", "work"})
        self.assertEqual(queue["sync"], '{"chats": [-1002222, -1001111]}')
        self.assertEqual(queue["links"], '{"chats": [-1001111]}')
        again = doctor.fix(self.db, found, with_telegram=True, say=lambda line: None)  # not queued twice
        self.assertEqual(len(jobs.queued(self.db)), 3)
        self.assertTrue(all(q["wait"] == "already queued" for q in again["queued"]))

    def test_the_report_names_the_chats(self):
        found = list(self.check().values())
        doctor.save(self.db, found, None, 1.25)
        report = doctor.load()
        downloads = next(k for k in report["kinds"] if k["key"] == "downloads")
        self.assertTrue(downloads["telegram"])
        self.assertEqual({c["title"] for c in downloads["chats"]}, {"Channel A", "Channel B"})


if __name__ == "__main__":
    unittest.main()
