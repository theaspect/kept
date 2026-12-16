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

from kept.cli import runs  # noqa: E402
from kept.core import config  # noqa: E402
from kept.runs import jobs  # noqa: E402
from kept.steps import gpu  # noqa: E402
from kept.store import archive  # noqa: E402


class JobsCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR, gpu._devices
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        gpu._devices = [{"name": "Made-up Card", "type": "dedicated", "bytes": 4 << 30}]
        db = archive.connect()
        self.run = jobs.record_start(db, jobs.JOBS["work"], ["kept", "work"], "doctor, queued", os.getpid())
        db.execute("INSERT INTO job_queue (job, params, how, queued_at) VALUES ('sync', ?, 'web page', "
                   "'2026-12-16T02:15:57+00:00')", (json.dumps({"chats": ["-1001111"]}),))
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
            self.assertIn("● running: follows the log", page)
            self.assertIn('fetch(location.pathname + ".json")', page)
            self.assertEqual(jobs_page.log_json(db, self.run),
                             {"text": "10:09:13 work\n10:09:14 all chats: made-up line", "running": True})
            jobs.record_finish(db, self.run, 0)
            self.assertNotIn("<script>", jobs_page.log_html(db, self.run))  # ended: a plain page
            self.assertFalse(jobs_page.log_json(db, self.run)["running"])
        finally:
            db.close()

    def test_stop_asks_the_run_by_its_number(self):
        with mock.patch.object(jobs.os, "kill") as kill:  # this test's own process: nothing is signalled
            code, out = self.said("stop", str(self.run))
        self.assertEqual(code, 0)
        self.assertIn(f"run {self.run}: asked to stop", out)
        kill.assert_called_once()
        db = archive.connect()
        try:
            self.assertEqual(db.execute("SELECT stop_requested FROM job_runs WHERE id = ?", (self.run,)).fetchone()[0], 1)
        finally:
            db.close()
        self.assertEqual(self.said("stop")[0], 2)
        self.assertEqual(self.said("restart")[0], 2)


if __name__ == "__main__":
    unittest.main()
