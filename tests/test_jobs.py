"""Jobs (D065): the same commands from the page as from the command line; runs recorded; resources not shared.
No real process is started here: a child would run against the real archive."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.runs import jobs
from kept.store import archive
from kept.viewer import jobs_page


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
        self.assertEqual(
            sync.argv({"chats": ["-1001111", "7"], "from": "2026-01-01", "no-media": True}),
            ["telegram", "sync", "--chat", "-1001111", "--chat", "7", "--from", "2026-01-01", "--no-media"],
        )
        self.assertEqual(sync.argv({"chats": "loaded"}), ["telegram", "sync", "--loaded"])
        self.assertEqual(jobs.JOBS["rebalance"].argv({}), ["media", "rebalance"])
        self.assertEqual(jobs.JOBS["chats"].argv({"refresh": True}), ["telegram", "chats", "--refresh"])
        doctor = jobs.JOBS["doctor"]  # its action from the Fix box: check, or fix (D092)
        self.assertEqual(doctor.argv({}), ["doctor", "check"])
        self.assertEqual(doctor.argv({"fix": True, "telegram": True}), ["doctor", "fix", "--telegram"])
        with self.assertRaises(ValueError):
            sync.argv({})  # sync needs chats
        with self.assertRaises(ValueError):
            sync.argv({"chats": ["7; rm -rf /"]})  # only chat ids
        with self.assertRaises(ValueError):
            sync.argv({"chats": "loaded", "from": "yesterday"})
        move = jobs.JOBS["media-move-out"]  # the Jobs page's Move files by hand, as kept media move-out
        self.assertEqual(
            move.argv({"ext": ".pdf", "min-mb": 5}), ["media", "move-out", "--ext", ".pdf", "--min-mb", "5"]
        )
        for word in ("two words", "--all", ""):
            if word:
                with self.assertRaises(ValueError):
                    move.argv({"ext": word})  # one short word, never an option
        self.assertEqual(jobs.JOBS["models-check"].argv({}), ["models", "check"])

    def test_the_command_line_is_recognised_as_its_job(self):
        self.assertEqual(jobs.job_of(["kept", "media", "rebalance"]).name, "rebalance")
        self.assertEqual(jobs.job_of(["kept", "telegram", "sync", "--loaded"]).name, "sync")
        self.assertEqual(jobs.job_of(["kept", "doctor", "fix", "--telegram"]).name, "doctor")
        self.assertIsNone(jobs.job_of(["kept", "messages", "search", "cats"]))  # reading is not a job
        self.assertIsNone(jobs.job_of(["kept", "view"]))
        self.assertIsNone(jobs.job_of(["kept", "media", "stats"]))
        self.assertEqual(jobs.job_of(["kept", "media", "move-in", "--ext", ".pdf"]).name, "media-move-in")
        self.assertEqual(jobs.job_of(["kept", "models", "check"]).name, "models-check")

    def test_a_start_runs_the_same_command_and_is_recorded(self):
        with mock.patch("subprocess.Popen", return_value=FakeChild()) as popen:
            run = jobs.start(self.db, "work", {})
        command = popen.call_args.args[0]
        self.assertEqual(command[1:], ["-X", "utf8", "-m", "kept", "steps", "run"])
        self.assertEqual(popen.call_args.kwargs["env"][jobs.JOB_RUN_ENV], str(run))
        row = self.db.execute("SELECT * FROM job_runs WHERE id = ?", (run,)).fetchone()
        self.assertEqual((row["job"], row["how"], row["pid"]), ("work", "web page", 4242))
        self.assertTrue(row["log"].endswith(f"{run}.log"))

    def test_two_runs_never_share_a_source_session(self):
        with (
            mock.patch("subprocess.Popen", return_value=FakeChild()),
            mock.patch.object(jobs, "alive", return_value=True),
        ):
            jobs.start(self.db, "sync", {"chats": "loaded"})
            with self.assertRaises(ValueError) as caught:
                jobs.start(self.db, "links", {"chats": "loaded"})
            self.assertIn("Telegram's session", str(caught.exception))
            jobs.start(self.db, "work", {})  # offline: no session, runs alongside

    def test_a_dead_run_is_closed_and_the_page_shows_runs(self):
        run = jobs.record_start(
            self.db, jobs.JOBS["verify"], ["kept", "telegram", "verify-files"], "command line", pid=999999
        )
        with mock.patch.object(jobs, "alive", return_value=False):
            self.assertEqual(jobs.running(self.db), [])
            state = jobs_page.state_json(self.db)
        catalog = jobs_page.catalog_json(self.db)
        sync = next(j for j in catalog["jobs"] if j["name"] == "sync")
        self.assertEqual(sync["holds"], ["Telegram's session"])
        self.assertIn("chats", [p["name"] for p in sync["params"]])
        models = next(j for j in catalog["jobs"] if j["name"] == "models")
        self.assertIn("whisper", [value for value, _ in models["params"][0]["options"]])  # a choice's options
        self.assertEqual((state["runs"][0]["state"], state["running"]), ("ended", False))
        self.assertIn("<kept-jobs>", jobs_page.page_html(self.db))
        jobs.record_finish(self.db, run, 0)

    def test_a_run_that_died_says_so_in_its_log_with_its_crash_trace(self):
        from kept.core import log as logfile

        crashes = Path(self.tmp.name) / logfile.CRASH_FILE_NAME
        crashes.write_text(
            "--- 2026-12-17 00:13:40 process 999998: telegram sync --chat 1\n"
            "--- 2026-12-17 00:13:41 process 999999: telegram sync --chat 1111\n"
            'Windows fatal exception: code 0xc0000409\n  File "made-up.py", line 1 in close\n',
            encoding="utf-8",
        )
        run = jobs.record_start(
            self.db, jobs.JOBS["verify"], ["kept", "telegram", "verify-files"], "command line", pid=999999
        )
        run_log = Path(self.tmp.name) / f"{run}.log"
        run_log.write_text("00:13:49 Saved Messages making the search index: 413 of 413\n", encoding="utf-8")
        self.db.execute("UPDATE job_runs SET log = ? WHERE id = ?", (str(run_log), run))
        self.db.commit()
        with (
            mock.patch.object(jobs, "alive", return_value=False),
            mock.patch.object(logfile, "LOG_DIR", Path(self.tmp.name)),
        ):
            jobs.running(self.db)
        said = run_log.read_text(encoding="utf-8")
        self.assertIn("ended without recording how", said)
        self.assertIn("0xc0000409", said)  # its own process's trace
        self.assertNotIn("--chat 1\n", said)  # not another process's

    def test_stop_asks_politely_and_only_a_running_run(self):
        run = jobs.record_start(self.db, jobs.JOBS["work"], ["kept", "work"], "web page", pid=4242)
        with mock.patch.object(jobs, "alive", return_value=True), mock.patch("os.kill") as kill:
            self.assertIn("asked to stop", jobs.stop(self.db, run))
        self.assertTrue(kill.called)
        self.assertEqual(self.db.execute("SELECT stop_requested FROM job_runs WHERE id = ?", (run,)).fetchone()[0], 1)
        with mock.patch.object(jobs, "alive", return_value=False):
            self.assertEqual(jobs.stop(self.db, run), "not running")

    def test_serve_stopping_stops_its_own_jobs_with_a_grace_period(self):
        mine = jobs.record_start(self.db, jobs.JOBS["work"], ["kept", "work"], "web page", pid=4242)
        stubborn = jobs.record_start(self.db, jobs.JOBS["ocr"], ["kept", "steps", "ocr"], "schedule", pid=4343)
        typed = jobs.record_start(
            self.db, jobs.JOBS["verify"], ["kept", "telegram", "verify-files"], "command line", pid=4444
        )
        ended, killed = set(), []  # the first ends when asked; the second ignores the stop
        self.addCleanup(jobs.started_here.clear)
        jobs.started_here.update({mine, stubborn})  # serve started these two, not the one typed in a terminal

        def signal(pid, sig):
            return ended.add(pid) if pid == 4242 else None

        with (
            mock.patch.object(
                jobs, "alive", side_effect=lambda pid, started_at=None: pid not in ended and pid not in killed
            ),
            mock.patch("os.kill", side_effect=signal),
            mock.patch("os.killpg", side_effect=signal, create=True),
        ):
            asked = jobs.stop_with_serve(self.db, wait=0.2, sleep=lambda s: None, kill=killed.append)
        self.assertEqual(asked, [mine, stubborn])
        self.assertEqual(killed, [4343])  # only the one still running after it
        stop_of = dict(self.db.execute("SELECT id, stop_requested FROM job_runs").fetchall())
        self.assertEqual(stop_of[mine], jobs.STOP_SERVE)  # its log says kept was stopped
        self.assertEqual(stop_of[typed], 0)  # a terminal's run goes on
        forced = self.db.execute("SELECT exit_code FROM job_runs WHERE id = ?", (stubborn,)).fetchone()[0]
        self.assertEqual(forced, jobs.EXIT_FORCED)

    def test_turning_the_background_work_off_pauses_every_job_and_queues_it_first(self):
        waiting = jobs.enqueue(self.db, "ocr", {"chats": ["1111"]}, "web page")["queued"]
        sync = jobs.record_start(self.db, jobs.JOBS["sync"], ["kept", "telegram", "sync"], "web page", pid=4242)
        mend = jobs.record_start(self.db, jobs.JOBS["mend"], ["kept", "doctor", "mend"], "background", pid=4343)
        self.addCleanup(jobs.started_here.clear)
        self.addCleanup(jobs.started_with.clear)
        jobs.started_here.update({sync, mend})
        jobs.started_with.update({sync: ("sync", {"chats": ["1111"]}, "web page"), mend: ("mend", {}, "background")})
        off = mock.patch.object(jobs, "held", return_value="paused: the background work is off")  # Off: all held
        with mock.patch.object(jobs, "alive", return_value=True), mock.patch("os.kill"), off:
            self.assertEqual(jobs.pause(self.db), [sync, mend])
            self.assertEqual(jobs.pause(self.db), [])  # asked once: not again each tick
        stop_of = dict(self.db.execute("SELECT id, stop_requested FROM job_runs").fetchall())
        self.assertEqual((stop_of[sync], stop_of[mend]), (jobs.STOP_PAUSED, jobs.STOP_PAUSED))
        queue = [(row["job"], row["params"]) for row in jobs.queued(self.db)]
        self.assertEqual(queue[0], ("sync", '{"chats": ["1111"]}'))  # first, with its values
        self.assertEqual([row["id"] for row in jobs.queued(self.db)][1], waiting)
        self.assertGreater(jobs.queued(self.db)[0]["id"], waiting)  # first in line, its number the next all the same
        self.assertNotIn("mend", [job for job, _ in queue])  # it starts again by itself
        with off, mock.patch.object(jobs, "start") as start:
            answer = jobs.submit(self.db, "verify", {}, "web page")
        self.assertFalse(start.called)  # a job from a page waits while paused
        self.assertIn("paused", answer["why"])

    def test_a_double_click_gets_the_run_just_started_not_a_second_one(self):  # Run clicked twice (2026-12-27)
        job = jobs.JOBS["verify"]
        run = jobs.record_start(self.db, job, ["kept", *job.argv({})], "web page", pid=4242)
        with mock.patch.object(jobs, "alive", return_value=True), mock.patch.object(jobs, "start") as start, \
                mock.patch.object(jobs, "enqueue") as enqueue:  # fmt: skip
            answer = jobs.submit(self.db, "verify", {}, "web page")
        self.assertEqual(answer, {"run": run, "why": "just started"})
        self.assertFalse(start.called or enqueue.called)
        with mock.patch.object(jobs, "alive", return_value=False), mock.patch.object(jobs, "start", return_value=9):
            self.assertNotEqual(jobs.submit(self.db, "verify", {}, "web page").get("why"), "just started")  # ended

    def test_a_download_asked_on_a_card_goes_ahead_of_the_queued_syncs(self):  # download on demand
        download = jobs.JOBS["download"]
        self.assertEqual(download.argv({"files": ["-1001111:7:AbC_d-1", "7:8:X"]}),
                         ["telegram", "download", "--file", "-1001111:7:AbC_d-1", "--file", "7:8:X"])  # fmt: skip
        for bad in ("7:8", "7:8:a b", "x:8:y", "7:8:a/b"):
            with self.assertRaises(ValueError, msg=bad):
                download.argv({"files": [bad]})
        syncs = [jobs.enqueue(self.db, "sync", {"chats": [str(c)]}, "web page")["queued"] for c in (1111, 2222)]
        asked = jobs.enqueue(self.db, "download", {"files": ["7:8:X"]}, "web page")
        self.assertEqual(asked["position"], 1)
        self.assertEqual([row["id"] for row in jobs.queued(self.db)], [asked["queued"], *syncs])
        with mock.patch.object(jobs, "start", return_value=99) as start:  # Telegram's session free: at once,
            self.assertEqual(jobs.submit(self.db, "download", {"files": ["7:9:Y"]})["run"], 99)  # the syncs waiting
        start.assert_called_once()

    def test_a_queued_jobs_number_is_never_given_again(self):  # "job numbers should be continuous and permanent"
        first = jobs.enqueue(self.db, "ocr", {"chats": ["1111"]}, "web page")["queued"]
        second = jobs.enqueue(self.db, "ocr", {"chats": ["2222"]}, "web page")["queued"]
        jobs.cancel(self.db, second)
        jobs.cancel(self.db, first)  # the queue empty
        third = jobs.enqueue(self.db, "ocr", {"chats": ["3333"]}, "web page")["queued"]
        self.assertEqual((first, second, third), (first, first + 1, first + 2))


if __name__ == "__main__":
    unittest.main()
