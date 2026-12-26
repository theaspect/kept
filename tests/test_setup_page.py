"""The setup guide (D085): its state on a fresh archive, a level setting what kept does with files, finishing."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept import guide
from kept.core import config
from kept.core import settings as settings_file
from kept.store import archive


class SetupPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR, config.TDLIB_DIR
        # the archive, the secret store, the settings and the login: all in the temporary folder
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        config.TDLIB_DIR = Path(self.tmp.name) / "telegram"
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR, config.TDLIB_DIR = self.saved
        self.tmp.cleanup()

    def test_a_fresh_archive_has_everything_ahead(self):
        state = guide.state_json(self.db)
        self.assertFalse(state["lock"]["exists"])
        self.assertFalse(state["telegram"]["login_stored"])
        self.assertEqual(state["messages"], 0)
        self.assertFalse(state["done"])
        self.assertGreater(state["folder"]["free"], 0)
        self.assertEqual(set(state["levels"]), {"light", "recommended", "best"})
        self.assertEqual(state["levels"]["light"]["models"], [])  # nothing to download
        self.assertEqual(
            [m["key"] for m in state["levels"]["best"]["models"]], ["whisper", "vision-4b", "embedding-4b"]
        )  # the modules' order (D215)
        self.assertIn("vision-4b", [m["key"] for m in state["levels"]["recommended"]["models"]])  # the default (D087)
        self.assertEqual(settings_file.load().ocr.engines, ("vision-4b", "windows"))
        self.assertFalse(state["chosen"])  # the defaults match a level, but nothing was chosen yet
        self.assertFalse(state["models_ready"])  # nor downloaded: the step is not ticked
        self.assertTrue(guide.needed())

    def test_a_level_sets_what_kept_does_and_names_its_downloads(self):
        missing = guide.choose_level(self.db, "light")
        self.db.commit()
        self.assertEqual(missing, [])
        now = settings_file.load()
        self.assertFalse(now.search.meaning)
        self.assertNotIn("whisper", now.transcripts.sources)
        self.assertEqual(guide.state_json(self.db)["level"], "light")
        guide.choose_level(self.db, "best")
        self.db.commit()
        now = settings_file.load()
        self.assertTrue(now.search.meaning)
        self.assertEqual(now.search.embedding_model, "4b")
        self.assertEqual(list(now.ocr.engines), ["vision-4b", "windows"])
        with self.assertRaises(ValueError):
            guide.choose_level(self.db, "everything")

    def test_the_levels_and_the_checks_are_the_modules(self):  # D215: each module its part
        from kept.core import registry

        every = guide.levels()
        self.assertEqual(every["light"]["models"], [])
        self.assertEqual(every["recommended"]["models"], ["whisper", "vision-4b", "embedding-0.6b"])  # build order
        self.assertEqual(every["best"]["settings"]["search.embedding_model"], "4b")
        checks = guide.checks()
        self.assertEqual(checks["Whisper model"], {"plain": "The transcription model", "models": True})
        self.assertEqual(checks["Telegram connection"]["plain"], "Reaching Telegram")  # the core's own
        self.assertIn("checks", guide.state_json(self.db))
        part = {"best": {"settings": {"made_up.on": True}, "models": ["made-up"]}}
        made_up = registry.Manifest(
            name="made-up",
            title="Made up",
            contributes={"kept.levels": (part,), "kept.guide-checks": ({"Made-up part": ("A made-up part", True)},)},
        )
        with registry.trial(made_up):
            self.assertEqual(guide.levels()["best"]["models"][-1], "made-up")
            self.assertTrue(guide.levels()["best"]["settings"]["made_up.on"])
            self.assertEqual(guide.checks()["Made-up part"], {"plain": "A made-up part", "models": True})

    def test_finding_people_is_offered_apart_and_off_until_asked(self):  # D169: faces are biometric data
        offers = {o["name"]: o for o in guide.state_json(self.db)["offers"]}
        self.assertFalse(offers["people"]["on"])
        self.assertEqual([m["key"] for m in offers["people"]["models"]], ["faces"])
        for level in guide.levels().values():  # no level turns it on
            self.assertFalse(any(name.startswith("faces.") for name in level["settings"]))
        self.assertEqual(guide.choose_offer(self.db, "people", True), ["faces"])  # its download, named
        self.db.commit()
        self.assertTrue(settings_file.load().faces.enabled)
        self.assertTrue({o["name"]: o for o in guide.state_json(self.db)["offers"]}["people"]["on"])
        self.assertEqual(guide.choose_offer(self.db, "people", False), [])
        self.db.commit()
        self.assertFalse(settings_file.load().faces.enabled)
        with self.assertRaises(ValueError):
            guide.choose_offer(self.db, "everything", True)

    def test_connected_means_the_login_finished_not_begun(self):
        from kept.sources.telegram import session

        config.TDLIB_DIR.mkdir(parents=True)
        (config.TDLIB_DIR / "td.binlog").write_bytes(b"made-up")  # a login under way leaves TDLib's files
        self.assertFalse(session.signed_in())
        session.mark_signed_in()  # TDLib said "ready"
        self.assertTrue(session.signed_in())
        (config.TDLIB_DIR / session.SIGNED_IN).unlink()
        self.db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES "
            "(1111, 'private', 'someone', '[\"main\"]', '{}', '2026-01-01T00:00:00')"
        )
        self.db.commit()
        self.assertTrue(session.signed_in())  # an archive from before the marker: its chat list says so
        self.assertEqual(guide.state_json(self.db)["chats"], 1)

    def test_the_hello_step_finds_an_earlier_key_and_uses_or_recreates_it(self):
        from unittest import mock

        from kept.keys import hello_key

        guide._hello_found.clear()
        self.addCleanup(guide._hello_found.clear)
        with (
            mock.patch.object(guide.sys, "platform", "win32"),
            mock.patch.object(hello_key, "is_supported", return_value=True),
            mock.patch.object(hello_key, "exists", return_value=True),
            mock.patch.object(hello_key, "delete") as delete,
        ):
            state = guide.state_json(self.db)["hello"]
            self.assertEqual((state["available"], state["exists"], state["choice"]), (True, True, ""))
            guide.choose_hello(self.db, "use")  # nothing deleted
            self.assertFalse(delete.called)
            guide.choose_hello(self.db, "recreate")  # the lock made next creates a new key
            delete.assert_called_once_with(hello_key.KEY_NAME)
            self.assertEqual(guide.state_json(self.db)["hello"]["choice"], "recreate")
            with self.assertRaises(ValueError):
                guide.choose_hello(self.db, "everything")

    def test_finished_stops_offering_the_guide(self):
        guide.finish(self.db)
        self.db.commit()
        self.assertTrue(guide.state_json(self.db)["done"])
        self.assertFalse(guide.needed())


if __name__ == "__main__":
    unittest.main()
