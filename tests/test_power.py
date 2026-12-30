"""Power levels (D132): Off, Low and Full power; which jobs wait in the queue, which steps wait inside a run, and the
user's own jobs following the level unless Settings says otherwise."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import power, settings
from kept.core.settings import BackgroundSettings, Settings
from kept.runs import jobs


def at(**given) -> Settings:
    return Settings(background=BackgroundSettings(**given))


class PowerTest(unittest.TestCase):
    def test_the_level_follows_the_switch_and_the_choice(self):
        self.assertEqual(power.level(at()), "full")  # the default (Q155)
        self.assertEqual(power.level(at(power="low")), "low")
        self.assertEqual(power.level(at(enabled=False, power="full")), "off")
        with self.assertRaises(ValueError):
            settings.parse({"background": {"power": "turbo"}})
        self.assertEqual(settings.parse({"background": {"power": "low"}}).background.power, "low")

    def test_high_work_runs_at_full_power_and_for_the_user_when_settings_say(self):
        self.assertTrue(power.high_allowed("background", at()))
        self.assertFalse(power.high_allowed("background", at(power="low")))
        self.assertFalse(power.high_allowed("web page", at(power="low")))  # the user's own follows (Q154)
        self.assertTrue(power.high_allowed("web page", at(power="low", own_jobs=False)))
        self.assertTrue(power.high_allowed("command line", at(power="low", own_jobs=False)))
        self.assertFalse(power.high_allowed("schedule", at(power="low", own_jobs=False)))  # kept's own: never

    def test_a_job_that_is_only_high_waits_at_low_power(self):
        with mock.patch.object(settings, "load", return_value=at(power="low")):
            self.assertIn("Full power", jobs.held(jobs.JOBS["ocr"], "background"))
            self.assertEqual(jobs.held(jobs.JOBS["sync"], "background"), "")  # its low part runs
            self.assertEqual(jobs.held(jobs.JOBS["verify"], "web page"), "")
        with mock.patch.object(settings, "load", return_value=at(enabled=False)):
            self.assertIn("paused", jobs.held(jobs.JOBS["verify"], "web page"))  # Off: everything (D131)
        with mock.patch.object(settings, "load", return_value=at()):
            self.assertEqual(jobs.held(jobs.JOBS["ocr"], "background"), "")

    def test_every_job_is_marked(self):
        self.assertEqual({j.power for j in jobs.JOBS.values()} - {"low", "high", "low+high"}, set())
        self.assertEqual(
            {j.name for j in jobs.JOBS.values() if j.power == "high"},
            {"work", "ocr", "transcribe", "translate-article"},
        )
        self.assertEqual(jobs.JOBS["sync"].power, "low+high")
        self.assertEqual(power.mark("low+high"), "⚡ low, then ⚡⚡ high power")

    def test_the_runner_leaves_a_high_step_waiting_at_low_power(self):
        import sqlite3

        from kept.steps import pipeline

        class Step:
            name, phase, unit, uses, batch, accepts, produces = (
                "made-up",
                "reading made-up things",
                "things",
                (),
                1,
                (),
                (),
            )

            def __init__(self, power_):
                self.power, self.kept = power_, []

            def pending(self, db):
                return [] if self.kept else [pipeline.Work("a", None)]

            def process(self, db, batch):
                return [pipeline.Done(w.key) for w in batch]

            def keep(self, db, done):
                self.kept += done

        low, high = Step("low"), Step("high")
        runner = pipeline.Runner(lambda: sqlite3.connect(":memory:"), label="test")
        with mock.patch.object(power, "high_allowed", return_value=False), mock.patch("builtins.print"):
            runner.run([low, high])
        self.assertEqual((len(low.kept), len(high.kept)), (1, 0))  # the high one waits for Full power


if __name__ == "__main__":
    unittest.main()
