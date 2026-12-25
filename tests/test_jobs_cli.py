"""`kept jobs` (D089): what runs, what is queued, which steps hold their turn, and Stop by number; on made-up runs in a
temporary data folder (the "running" one is this test's own process, nothing is signalled)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import runs
from kept.core import config
from kept.runs import jobs
from kept.steps import gpu
from kept.store import archive


class JobsCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR, gpu._devices
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        gpu._devices = [{"name": "Made-up Card", "type": "dedicated", "bytes": 4 << 30}]
        db = archive.connect()
        self.run = jobs.record_start(db, jobs.JOBS["work"], ["kept", "work"], "doctor, queued", os.getpid())
        db.execute(
            "INSERT INTO job_queue (place, job, params, how, queued_at) VALUES (1, 'sync', ?, 'web page', "
            "'2026-12-16T02:15:57+00:00')",
            (json.dumps({"chats": ["-1001111"]}),),
        )
        db.commit()
        db.close()
        os.environ[jobs.JOB_RUN_ENV] = str(self.run)
        self.lease = gpu.take(gpu.Need("ocr:vision-4b", "Qwen3.5-4B (reading text in pictures)", 0, 3 << 30))

    def tearDown(self):
        self.lease.release()
        os.environ.pop(jobs.JOB_RUN_ENV, None)
        config.OUTPUT_DIR, config.DATA_DIR, gpu._devices = self.saved
        self.tmp.cleanup()

    def said(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = runs.jobs(list(argv))
        return code, out.getvalue()

    def test_the_list_says_what_runs_waits_and_holds(self):
        code, out = self.said()
        self.assertEqual(code, 0)
        self.assertIn(f"run {self.run}  Offline steps", out)
        self.assertIn("kept work", out)
        self.assertIn("1. Sync", out)
        self.assertIn(f"holds  Qwen3.5-4B (reading text in pictures)  (run {self.run}, 3.2 GB on Made-up Card)", out)

    def test_a_running_runs_log_page_follows_it(self):
        from kept.viewer import jobs_page

        log = Path(self.tmp.name) / "run.log"
        log.write_text("10:09:13 work\n10:09:14 all chats: made-up line\n", encoding="utf-8")
        db = archive.connect()
        try:
            db.execute("UPDATE job_runs SET log = ? WHERE id = ?", (str(log), self.run))
            db.commit()
            page = jobs_page.log_html(db, self.run)
            self.assertIn(f'<kept-run-log run="{self.run}"', page)  # it follows the log (run-log.js)
            self.assertIn("&quot;running&quot;: true", page)
            self.assertEqual(
                jobs_page.log_json(db, self.run),
                {"text": "10:09:13 work\n10:09:14 all chats: made-up line", "running": True},
            )
            jobs.record_finish(db, self.run, 0)
            self.assertIn("&quot;running&quot;: false", jobs_page.log_html(db, self.run))  # ended: it stays
            self.assertFalse(jobs_page.log_json(db, self.run)["running"])
        finally:
            db.close()

    def test_a_job_starts_from_its_options_as_from_the_page(self):
        from kept.cli import runs as cli_runs

        sync = jobs.JOBS["sync"]
        self.assertEqual(
            cli_runs.values_of(sync, ["--chat", "-1001111", "--chat", "7", "--full", "--from", "2026-01-01"]),
            {"chats": ["-1001111", "7"], "full": True, "from": "2026-01-01"},
        )
        self.assertEqual(cli_runs.values_of(sync, ["--loaded"]), {"chats": "loaded"})
        with mock.patch.object(jobs, "submit", return_value={"run": 42}) as submit:  # nothing really starts
            code, out = self.said("start", "sync", "--chat", "-1001111", "--full")
        self.assertEqual(code, 0)
        submit.assert_called_once()
        self.assertEqual(submit.call_args.args[1:], ("sync", {"chats": ["-1001111"], "full": True}))
        self.assertEqual(submit.call_args.kwargs, {"how": "command line"})
        self.assertIn("run 42: Sync started", out)
        self.assertEqual(self.said("start", "sync", "--frm", "x")[0], 2)  # a wrong option says the right ones
        self.assertEqual(self.said("start", "nonsense")[0], 2)
        self.assertIn("The jobs", self.said("start")[1])

    def test_the_queue_and_the_schedules(self):
        self.assertIn("taken out of the queue", self.said("cancel", "1")[1])  # the Sync queued in setUp
        self.assertEqual(self.said("cancel", "1")[0], 1)  # no longer queued
        code, out = self.said("schedule", "sync", "--loaded", "--every", "60")
        self.assertEqual(code, 0)
        entry = int(out.split()[1].rstrip(":"))
        self.assertIn("every 60 minutes", self.said("schedules")[1])
        self.assertIn("disabled", self.said("disable", str(entry))[1])
        self.assertIn("  off  ", self.said("schedules")[1])
        self.assertIn("enabled", self.said("enable", str(entry))[1])
        self.assertIn("removed", self.said("unschedule", str(entry))[1])
        self.assertIn("No schedules", self.said("schedules")[1])
        self.assertEqual(self.said("schedule", "sync", "--loaded")[0], 2)  # how often: required

    def test_stop_asks_the_run_by_its_number(self):
        with mock.patch.object(jobs.os, "kill") as kill:  # this test's own process: nothing is signalled
            code, out = self.said("stop", str(self.run))
        self.assertEqual(code, 0)
        self.assertIn(f"run {self.run}: asked to stop", out)
        kill.assert_called_once()
        db = archive.connect()
        try:
            self.assertEqual(
                db.execute("SELECT stop_requested FROM job_runs WHERE id = ?", (self.run,)).fetchone()[0], 1
            )
        finally:
            db.close()
        self.assertEqual(self.said("stop")[0], 2)
        self.assertEqual(self.said("restart")[0], 2)

    def test_wait_returns_when_the_run_ends(self):  # the user: "so you can easily wait without checking"
        db = archive.connect()
        try:
            now = [0.0]
            looks = []

            def sleep(seconds):  # the run ends while it waits
                looks.append(seconds)
                now[0] += seconds
                jobs.record_finish(db, self.run, 0)

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = runs._wait(db, [str(self.run)], clock=lambda: now[0], sleep=sleep)
            self.assertEqual(code, runs.WAITED)
            self.assertEqual(len(looks), 1)  # one wait, then it saw the end
            self.assertRegex(out.getvalue(), rf"run {self.run} \(Offline steps\) ended at .+: done")

            # "it should return clearly if already completed": at once, saying so
            code, out = self.said("wait", str(self.run))
            self.assertEqual(code, runs.WAITED)
            self.assertRegex(out, rf"run {self.run} \(Offline steps\) already ended at .+: done")
            db.execute("UPDATE job_runs SET stop_requested = 'asked', exit_code = 130 WHERE id = ?", (self.run,))
            db.commit()  # stopped on request: an end as asked, not a failure
            code, out = self.said("wait", str(self.run))
            self.assertEqual(code, runs.WAITED)
            self.assertIn("stopped, as asked", out)
            code, out = self.said("wait", "999")
            self.assertEqual((code, out.strip()), (runs.FAILED, "run 999: no such run"))

            def long_sleep(seconds):
                now[0] += 4000

            out = io.StringIO()
            with contextlib.redirect_stdout(out):  # nothing runs, but a job waits in the queue: the timeout comes
                code = runs._wait(db, ["--timeout", "60"], clock=lambda: now[0], sleep=long_sleep)
            self.assertEqual(
                (code, out.getvalue().strip()), (runs.TIMED_OUT, "timed out after 60 minutes, still running: the queue")
            )
            self.assertEqual(self.said("wait", "x")[0], 2)
            self.assertEqual(self.said("wait", "--timeout", "soon")[0], 2)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
