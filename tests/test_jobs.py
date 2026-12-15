"""Jobs (D065): the same commands from the page as from the command line; runs recorded; resources not shared.
No real process is started here: a child would run against the real archive."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import archive, config, jobs, jobs_page  # noqa: E402


class FakeChild:
    pid = 4242


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_output, self.saved_root = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        config.DATA_DIR = Path(self.tmp.name)  # logs/jobs/ goes here too
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved_output, self.saved_root
        self.tmp.cleanup()

    def test_parameters_become_the_command_line(self):
        sync = jobs.JOBS["sync"]
        self.assertEqual(sync.argv({"chats": ["-1001111", "7"], "from": "2026-01-01", "no-media": True}),
                         ["sync", "--chat", "-1001111", "--chat", "7", "--from", "2026-01-01", "--no-media"])
        self.assertEqual(sync.argv({"chats": "loaded"}), ["sync", "--loaded"])
        self.assertEqual(jobs.JOBS["rebalance"].argv({}), ["media", "rebalance"])
        self.assertEqual(jobs.JOBS["chats"].argv({"refresh": True}), ["chats", "--refresh"])
        with self.assertRaises(ValueError):
            sync.argv({})                                         # sync needs chats
        with self.assertRaises(ValueError):
            sync.argv({"chats": ["7; rm -rf /"]})                 # only chat ids
        with self.assertRaises(ValueError):
            sync.argv({"chats": "loaded", "from": "yesterday"})

    def test_the_command_line_is_recognised_as_its_job(self):
        self.assertEqual(jobs.job_of(["tg_sync", "media", "rebalance"]).name, "rebalance")
        self.assertEqual(jobs.job_of(["tg_sync", "sync", "--loaded"]).name, "sync")
        self.assertIsNone(jobs.job_of(["tg_sync", "view"]))
        self.assertIsNone(jobs.job_of(["tg_sync", "media", "stats"]))

    def test_a_start_runs_the_same_command_and_is_recorded(self):
        with mock.patch("subprocess.Popen", return_value=FakeChild()) as popen:
            run = jobs.start(self.db, "work", {})
        command = popen.call_args.args[0]
        self.assertEqual(command[1:], ["-X", "utf8", "-m", "tg_sync", "work"])
        self.assertEqual(popen.call_args.kwargs["env"][jobs.JOB_RUN_ENV], str(run))
        row = self.db.execute("SELECT * FROM job_runs WHERE id = ?", (run,)).fetchone()
        self.assertEqual((row["job"], row["how"], row["pid"]), ("work", "web page", 4242))
        self.assertTrue(row["log"].endswith(f"{run}.log"))

    def test_two_runs_never_share_a_source_session(self):
        with mock.patch("subprocess.Popen", return_value=FakeChild()), \
                mock.patch.object(jobs, "alive", return_value=True):
            jobs.start(self.db, "sync", {"chats": "loaded"})
            with self.assertRaises(ValueError) as caught:
                jobs.start(self.db, "links", {"chats": "loaded"})
            self.assertIn("Telegram's session", str(caught.exception))
            jobs.start(self.db, "work", {})                       # offline: no session, runs alongside

    def test_a_dead_run_is_closed_and_the_page_shows_runs(self):
        run = jobs.record_start(self.db, jobs.JOBS["verify"], ["tg_sync", "verify"], "command line", pid=999999)
        with mock.patch.object(jobs, "alive", return_value=False):
            self.assertEqual(jobs.running(self.db), [])
            html = jobs_page.page_html(self.db)
        self.assertIn('data-job="sync"', html)
        self.assertIn("ended without saying", html)
        self.assertIn("Telegram&#x27;s session", html)
        jobs.record_finish(self.db, run, 0)

    def test_stop_asks_politely_and_only_a_running_run(self):
        run = jobs.record_start(self.db, jobs.JOBS["work"], ["tg_sync", "work"], "web page", pid=4242)
        with mock.patch.object(jobs, "alive", return_value=True), mock.patch("os.kill") as kill:
            self.assertIn("asked to stop", jobs.stop(self.db, run))
        self.assertTrue(kill.called)
        self.assertEqual(self.db.execute("SELECT stop_requested FROM job_runs WHERE id = ?", (run,)).fetchone()[0], 1)
        with mock.patch.object(jobs, "alive", return_value=False):
            self.assertEqual(jobs.stop(self.db, run), "not running")


if __name__ == "__main__":
    unittest.main()
