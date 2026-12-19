"""The scheduler (D069) and the queue (D081): due schedules start like the page's Run; a missed run runs once; a job
needing a held session waits in the queue, oldest first, and starts when it is free; Cancel takes it out."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive
from kept.runs import jobs, scheduler
from kept.viewer import jobs_page
from kept.core import config  # noqa: E402

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.started = []
        # the schedules' own clock at the test's NOW (it failed every afternoon: added at the real time, ticked at 12:00)
        self.clock = mock.patch.object(scheduler, "_now", return_value=NOW)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def start(self, db, job, values, how):
        self.started.append((job, values, how))
        return len(self.started)

    def submit(self, db, job, values, how):
        return {"run": self.start(db, job, values, how)}

    def test_stop_reaches_a_run_through_its_flag(self):
        """A run started before serve was restarted gets no Ctrl+Break on Windows: it watches its own row."""
        import time
        run = jobs.record_start(self.db, jobs.JOBS["work"], ["kept", "work"], "command line", 1)
        with mock.patch.object(jobs, "STOP_POLL", 0.05):
            jobs.watch_stop(run)
            self.db.execute("UPDATE job_runs SET stop_requested = 1 WHERE id = ?", (run,))
            self.db.commit()
            with self.assertRaises(KeyboardInterrupt):
                for _ in range(100):
                    time.sleep(0.02)

    def test_a_due_schedule_starts_and_counts_on(self):
        found = scheduler.add(self.db, "work", {}, 60)
        self.db.execute("UPDATE job_schedules SET next_run_at = ? WHERE id = ?", (NOW.isoformat(), found))
        self.assertEqual(scheduler.tick(self.db, NOW, submit=self.submit), [{"run": 1}])
        self.assertEqual(self.started, [("work", {}, "schedule")])
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=30), submit=self.submit), [])  # not yet
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=61), submit=self.submit), [{"run": 2}])

    def test_runs_missed_while_off_run_once(self):
        found = scheduler.add(self.db, "work", {}, 60)
        self.db.execute("UPDATE job_schedules SET next_run_at = ? WHERE id = ?",
                        ((NOW - timedelta(days=3)).isoformat(), found))  # three days of missed hourly runs
        scheduler.tick(self.db, NOW, submit=self.submit)
        scheduler.tick(self.db, NOW + timedelta(seconds=30), submit=self.submit)
        self.assertEqual(len(self.started), 1)

    def test_a_busy_source_queues_the_schedule_once(self):
        scheduler.add(self.db, "sync", {"chats": "loaded"}, 360)
        with mock.patch.object(jobs, "_busy", return_value="run 1 (sync) holds Telegram's session"),                 mock.patch.object(jobs, "start", self.start):
            answers = scheduler.tick(self.db, NOW + timedelta(minutes=1))
            self.assertEqual(answers[0]["position"], 1)
            self.db.execute("UPDATE job_schedules SET next_run_at = ?", (NOW.isoformat(),))
            scheduler.tick(self.db, NOW + timedelta(minutes=2))                  # due again while still queued
            self.assertEqual(len(jobs.queued(self.db)), 1)                       # not queued twice
            self.assertEqual(jobs.dispatch(self.db, self.start), [])             # still held
        self.assertEqual(jobs.dispatch(self.db, self.start), [1])                # free: it starts
        self.assertEqual(self.started, [("sync", {"chats": "loaded"}, "schedule, queued")])
        self.assertEqual(jobs.queued(self.db), [])

    def test_the_queue_keeps_its_order_and_cancel_takes_one_out(self):
        held = mock.patch.object(jobs, "_busy", return_value="run 1 (sync) holds Telegram's session")
        with held, mock.patch.object(jobs, "start", self.start):
            first = jobs.submit(self.db, "sync", {"chats": ["-1001111"]})
            second = jobs.submit(self.db, "sync", {"chats": ["-1002222"], "full": True})
            third = jobs.submit(self.db, "links", {"chats": ["-1003333"]})
            self.assertEqual([a["position"] for a in (first, second, third)], [1, 2, 3])
            self.assertEqual(jobs.submit(self.db, "sync", {"chats": ["-1001111"]})["why"], "already queued")
        with mock.patch.object(jobs, "start", self.start):
            self.assertEqual(jobs.submit(self.db, "work", {}), {"run": 1})       # holds nothing: no queue for it
        self.assertTrue(jobs.cancel(self.db, second["queued"]))
        busy_after_one = iter(["", "run 2 (sync) holds Telegram's session"])
        with mock.patch.object(jobs, "_busy", side_effect=lambda db, job: next(busy_after_one, "held")):
            self.assertEqual(jobs.dispatch(self.db, self.start), [2])            # the first; links waits behind it
        self.assertEqual([r["job"] for r in jobs.queued(self.db)], ["links"])
        with self.assertRaises(ValueError):
            jobs.submit(self.db, "sync", {})                                     # refused at once, not when due

    def test_bad_schedules_are_refused_and_off_ones_wait(self):
        with self.assertRaises(ValueError):
            scheduler.add(self.db, "sync", {}, 60)                  # sync needs chats
        with self.assertRaises(ValueError):
            scheduler.add(self.db, "work", {}, 1)                   # too often
        found = scheduler.add(self.db, "work", {}, 60)
        scheduler.set_enabled(self.db, found, False)
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(days=1), submit=self.submit), [])
        listed = jobs_page.state_json(self.db)["schedules"]
        self.assertEqual([(s["enabled"], s["next"], s["every"]) for s in listed], [(False, "off", "every 1 h")])



class SchedulerLoopTest(unittest.TestCase):
    def test_every_turn_waits_also_with_background_work_off(self):
        """Background work off made the loop `continue` past its wait: serve spun a whole core (2026-12-19)."""
        loop = scheduler.Scheduler()
        opened, waits = [], []

        class Db:
            def close(self):
                pass

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                loop.stop()
            return False
        def connect():
            opened.append(1)
            if len(opened) > 10:  # the old loop never waited: stopped here, so the test fails instead of hanging
                loop.stop()
            return Db()
        with mock.patch.object(scheduler.archive, "connect", side_effect=connect), \
                mock.patch.object(scheduler.jobs, "pause"), mock.patch.object(scheduler.jobs, "paused", return_value=True), \
                mock.patch.object(scheduler.jobs, "dispatch") as dispatch, \
                mock.patch.object(loop._stop_event, "wait", side_effect=wait):
            loop.run()
        self.assertEqual((len(opened), waits), (3, [scheduler.QUEUE_TICK] * 3))  # one look per wait, no spinning
        dispatch.assert_not_called()                                              # off: nothing started


if __name__ == "__main__":
    unittest.main()
