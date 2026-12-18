"""The setup guide (D085): its state on a fresh archive, a level setting what kept does with files, finishing."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings as settings_file  # noqa: E402
from kept.store import archive  # noqa: E402
from kept.viewer import setup_page  # noqa: E402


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
        state = setup_page.state_json(self.db)
        self.assertFalse(state["lock"]["exists"])
        self.assertFalse(state["telegram"]["login_stored"])
        self.assertEqual(state["messages"], 0)
        self.assertFalse(state["done"])
        self.assertGreater(state["folder"]["free"], 0)
        self.assertEqual(set(state["levels"]), {"light", "recommended", "best"})
        self.assertEqual(state["levels"]["light"]["models"], [])          # nothing to download
        self.assertEqual([m["key"] for m in state["levels"]["best"]["models"]], ["whisper", "embedding-4b", "vision-4b"])
        self.assertIn("vision-4b", [m["key"] for m in state["levels"]["recommended"]["models"]])  # the default (D087)
        self.assertEqual(settings_file.load().ocr.engines, ("vision-4b", "windows"))
        self.assertFalse(state["chosen"])           # the defaults match a level, but nothing was chosen yet
        self.assertFalse(state["models_ready"])     # nor downloaded: the step is not ticked
        self.assertTrue(setup_page.needed())

    def test_a_level_sets_what_kept_does_and_names_its_downloads(self):
        missing = setup_page.choose_level(self.db, "light")
        self.db.commit()
        self.assertEqual(missing, [])
        now = settings_file.load()
        self.assertFalse(now.search.meaning)
        self.assertNotIn("whisper", now.transcripts.sources)
        self.assertEqual(setup_page.state_json(self.db)["level"], "light")
        setup_page.choose_level(self.db, "best")
        self.db.commit()
        now = settings_file.load()
        self.assertTrue(now.search.meaning)
        self.assertEqual(now.search.embedding_model, "4b")
        self.assertEqual(list(now.ocr.engines), ["vision-4b", "windows"])
        with self.assertRaises(ValueError):
            setup_page.choose_level(self.db, "everything")

    def test_connected_means_the_login_finished_not_begun(self):
        from kept.sources.telegram import session
        config.TDLIB_DIR.mkdir(parents=True)
        (config.TDLIB_DIR / "td.binlog").write_bytes(b"made-up")  # a login under way leaves TDLib's files
        self.assertFalse(session.signed_in())
        session.mark_signed_in()                                    # TDLib said "ready"
        self.assertTrue(session.signed_in())
        (config.TDLIB_DIR / session.SIGNED_IN).unlink()
        self.db.execute("INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES "
                        "(1111, 'private', 'someone', '[\"main\"]', '{}', '2026-01-01T00:00:00')")
        self.db.commit()
        self.assertTrue(session.signed_in())    # an archive from before the marker: its chat list says so
        self.assertEqual(setup_page.state_json(self.db)["chats"], 1)

    def test_the_hello_step_finds_an_earlier_key_and_uses_or_recreates_it(self):
        from unittest import mock
        from kept.keys import hello_key
        setup_page._hello_found.clear()
        self.addCleanup(setup_page._hello_found.clear)
        with mock.patch.object(setup_page.sys, "platform", "win32"), \
                mock.patch.object(hello_key, "is_supported", return_value=True), \
                mock.patch.object(hello_key, "exists", return_value=True), \
                mock.patch.object(hello_key, "delete") as delete:
            state = setup_page.state_json(self.db)["hello"]
            self.assertEqual((state["available"], state["exists"], state["choice"]), (True, True, ""))
            setup_page.choose_hello(self.db, "use")                  # nothing deleted
            self.assertFalse(delete.called)
            setup_page.choose_hello(self.db, "recreate")             # the lock made next creates a new key
            delete.assert_called_once_with(hello_key.KEY_NAME)
            self.assertEqual(setup_page.state_json(self.db)["hello"]["choice"], "recreate")
            with self.assertRaises(ValueError):
                setup_page.choose_hello(self.db, "everything")

    def test_finished_stops_offering_the_guide(self):
        setup_page.finish(self.db)
        self.db.commit()
        self.assertTrue(setup_page.state_json(self.db)["done"])
        self.assertFalse(setup_page.needed())


if __name__ == "__main__":
    unittest.main()
