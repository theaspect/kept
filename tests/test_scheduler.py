"""The scheduler (D069): due schedules start like the page's Run; a missed run runs once; a busy source waits."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept import archive, config, jobs_page, scheduler  # noqa: E402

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

    def test_a_due_schedule_starts_and_counts_on(self):
        found = scheduler.add(self.db, "work", {}, 60)
        self.db.execute("UPDATE job_schedules SET next_run_at = ? WHERE id = ?", (NOW.isoformat(), found))
        self.assertEqual(scheduler.tick(self.db, NOW, start=self.start), [1])
        self.assertEqual(self.started, [("work", {}, "schedule")])
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=30), start=self.start), [])  # not yet
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=61), start=self.start), [2])

    def test_runs_missed_while_off_run_once(self):
        found = scheduler.add(self.db, "work", {}, 60)
        self.db.execute("UPDATE job_schedules SET next_run_at = ? WHERE id = ?",
                        ((NOW - timedelta(days=3)).isoformat(), found))  # three days of missed hourly runs
        scheduler.tick(self.db, NOW, start=self.start)
        scheduler.tick(self.db, NOW + timedelta(seconds=30), start=self.start)
        self.assertEqual(len(self.started), 1)

    def test_a_busy_source_is_tried_again_not_skipped(self):
        scheduler.add(self.db, "sync", {"chats": "loaded"}, 360)

        def busy(db, job, values, how):
            raise ValueError("run 1 (sync) holds Telegram's session")
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=1), start=busy), [])
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(minutes=2), start=self.start), [1])

    def test_bad_schedules_are_refused_and_off_ones_wait(self):
        with self.assertRaises(ValueError):
            scheduler.add(self.db, "sync", {}, 60)                  # sync needs chats
        with self.assertRaises(ValueError):
            scheduler.add(self.db, "work", {}, 1)                   # too often
        found = scheduler.add(self.db, "work", {}, 60)
        scheduler.set_enabled(self.db, found, False)
        self.assertEqual(scheduler.tick(self.db, NOW + timedelta(days=1), start=self.start), [])
        listed = jobs_page.state_json(self.db)["schedules"]
        self.assertEqual([(s["enabled"], s["next"], s["every"]) for s in listed], [(False, "off", "every 1 h")])


if __name__ == "__main__":
    unittest.main()
