"""Progress lines: rate, percent, time left, counters; reported every few seconds, not per item."""

import logging
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import space
from kept.core.progress import Progress


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


@mock.patch.object(space, "free", new=lambda: 10**15)  # whatever the disk running the tests has free (D247)
class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.capture = Capture()
        self.logger = logging.getLogger("test.progress")
        self.logger.handlers = [self.capture]
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

    def test_reports_every_few_seconds_with_rate_and_time_left(self):
        p = Progress("Saved Messages", total=100, every_seconds=5, clock=lambda: self.now, logger=self.logger)
        # (every_seconds given explicitly: the default is 2 s)
        for _ in range(10):
            self.now += 1
            p.update(2, new_versions=1)
        self.assertEqual(len(self.capture.lines), 2)  # at 5 s and 10 s, not 10 lines
        self.assertEqual(
            self.capture.lines[-1],
            "Saved Messages: 20 of 100 messages (20%) · 2.0/s · about 0:40 left · 10 new versions",
        )

    def test_the_pace_of_a_step_that_waited_for_the_card_is_its_work_alone(self):  # 0/min, 39 h left (2026-12-22)
        p = Progress("chat", total=100, unit="pictures", every_seconds=1, clock=lambda: self.now, logger=self.logger)
        self.now = 6 * 3600.0  # six hours waiting for the graphics card
        p.worked = 300.0  # then five minutes of reading: 20 pictures
        p.update(20)
        self.assertEqual(p.left_seconds(), 1200.0)  # 80 more at 4 a minute, not 80 more at 20 in six hours
        self.assertIn("· 4/min · about 20:00 left", self.capture.lines[-1])

    def test_the_log_counts_as_the_page_does(self):  # the whole chat, its bytes, one estimate (2026-12-17)
        from kept.viewer import viewer

        p = Progress(
            "Saved Messages",
            total=100,
            unit="files",
            phase="downloading files",
            clock=lambda: self.now,
            logger=self.logger,
            total_bytes=1000,
        )
        p.earlier = {"done": 300, "bytes": 3000, "of": "this chat"}  # stored by earlier runs
        self.now = 10
        p.update(10, bytes=100)
        line = p.line()
        self.assertIn("310 of 400 files of this chat", line)
        self.assertIn("3.1 KB of 4.0 KB", line)
        page = viewer.progress_view(
            {
                "phase": "downloading files",
                "done": 10,
                "total": 100,
                "unit": "files",
                "bytes": 100,
                "total_bytes": 1000,
                "earlier": p.earlier,
                "left_seconds": p.left_seconds(),
            }
        )["text"]
        self.assertIn("310 of 400 files of this chat", page)
        self.assertIn("about 1:30 left", line)  # by bytes: 900 left at 10 a second
        self.assertIn("about 1:30 left", page)  # the same estimate on the page

    def test_final_line_says_how_long_it_took(self):
        p = Progress("media", unit="files", clock=lambda: self.now, logger=self.logger)
        self.now = 125
        p.update(5)
        p.finish()
        self.assertIn("media: 5 files", self.capture.lines[-1])
        self.assertIn("took 2:05", self.capture.lines[-1])

    def test_counters_read_number_first_and_sizes_as_sizes(self):
        p = Progress("media", total=10, unit="files", clock=lambda: self.now, logger=self.logger)
        self.now = 10
        p.update(3, stored=2, failed=1, bytes=4_205_000_000)
        p.report()
        self.assertEqual(
            self.capture.lines[-1], "media: 3 of 10 files (30%) · 18/min · about 0:23 left · 2 stored, 1 failed, 4.2 GB"
        )

    def test_a_tracks_figures_and_mode_reach_its_circle(self):  # D197: the background run's tracks
        from kept.core import progress

        progress.pin(["reading messages", "downloading files", "making the search index"])
        try:
            progress.track("reading messages", mode="sleeping", left="done", why="reads the chats due every hour")
            progress.track("downloading files", done=5, total=10, unit="files", left="5 left")
            progress.mark_done("reading messages")  # one chat's reading: not the track's
            progress.plan(["checking links"])  # one chat's own plan: the pinned strip stays
            stages = {s["stage"]: s for s in progress.pipeline() or []}
            self.assertEqual(list(stages), ["reading messages", "downloading files", "making the search index"])
            self.assertEqual(stages["reading messages"]["state"], "sleeping")
            self.assertEqual(
                (stages["downloading files"]["state"], stages["downloading files"]["total"]), ("waiting", 10)
            )
            progress.mark_done("making the search index")  # an offline step's end: not a track's, so done
            self.assertEqual(progress.pipeline()[2]["state"], "done")
        finally:
            progress.unpin()
        self.assertIsNone(progress.pipeline())

    def test_the_runs_program_shows_each_stage_like_a_washing_machine(self):
        import tempfile
        from unittest import mock

        from kept.core import components, config, progress
        from kept.core.settings import Settings
        from kept.sources.telegram.sync import _program
        from kept.store.chat_settings import defaults

        # whether Whisper and llama.cpp can run on this PC (D239's `here` conditions) is the machine's, not the test's
        engines_here = mock.patch.object(components, "quietly", return_value=object())
        engines_here.start()
        self.addCleanup(engines_here.stop)
        from kept.extensions.translate import translate

        model_here = mock.patch.object(translate, "missing", return_value="")  # the translation's model: downloaded
        model_here.start()
        self.addCleanup(model_here.stop)
        steps, off = _program(Settings(), {**defaults(), "ocr": False}, "")
        self.assertEqual(
            steps,
            [
                "reading messages",
                "checking links",
                "downloading files",
                "transcribing",
                "making the search index",
                "translating on this PC",
                "translating X posts",
            ],
        )  # links: a stage of their own (Q103)
        self.assertEqual(  # each stage's reason its module's (D212); Tube's circle shown crossed out, not left out
            off,
            {
                "reading text in pictures": "off in this chat's settings",
                "downloading linked videos": "off: Settings, Tube videos turns it on",
                "moving files to the other disk": "no other disk: Settings, Media storage names one",  # D256
            },
        )
        no_files = _program(Settings(), defaults(), "no downloads asked for this run")
        self.assertEqual(no_files[1]["transcribing"], "no files this run")
        self.assertIn("making the search index", no_files[0])  # the messages' texts need no files
        no_links = _program(Settings(), defaults(), "", "off for this run (--no-links)")
        self.assertNotIn("checking links", no_links[0])
        self.assertEqual(no_links[1]["checking links"], "off for this run (--no-links)")
        saved = config.OUTPUT_DIR
        with tempfile.TemporaryDirectory() as tmp:
            config.OUTPUT_DIR = Path(tmp)
            try:
                progress.plan(steps, off)
                reading = Progress("chat", phase="reading messages", clock=lambda: self.now, logger=self.logger)
                states = {s["stage"]: s["state"] for s in progress.pipeline()}
                self.assertEqual(
                    states,
                    {
                        "reading messages": "running",
                        "checking links": "waiting",
                        "downloading files": "waiting",
                        "downloading linked videos": "off",
                        "reading text in pictures": "off",
                        "transcribing": "waiting",
                        "making the search index": "waiting",
                        "translating on this PC": "waiting",
                        "translating X posts": "waiting",
                        "moving files to the other disk": "off",  # no other disk chosen (D256)
                    },
                )
                reading.finish()
                files = Progress("chat media", phase="downloading files", clock=lambda: self.now, logger=self.logger)
                progress.mark_done("transcribing videos")  # a step that found nothing to do
                states = {s["stage"]: s["state"] for s in progress.pipeline()}
                self.assertEqual(
                    [states[s] for s in steps], ["done", "waiting", "running", "done", "waiting", "waiting", "waiting"]
                )
                files.finish()
                progress.drop("transcribing", "cannot run on this PC (Settings, This PC)")
                transcribing = next(s for s in progress.pipeline() if s["stage"] == "transcribing")
                self.assertEqual(transcribing["why"], "cannot run on this PC (Settings, This PC)")
                progress.plan([])
                self.assertIsNone(progress.pipeline())  # outside a run: no program
            finally:
                progress.plan([])
                config.OUTPUT_DIR = saved

    def test_a_modules_stage_takes_its_place_with_its_own_look(self):  # D212: modules provide the circles
        from kept.core import progress, registry

        stage = registry.Stage("weighing made-up things", "⚖", "Weights", 45, long="made-up weights")
        with registry.trial(registry.Plugin(name="made-up", title="Made up", contributes={"kept.stages": (stage,)})):
            names = progress.stages()
            self.assertEqual(names.index("weighing made-up things"), names.index("downloading linked videos") + 1)
            self.assertEqual(
                progress.stage_looks()["weighing made-up things"],
                {"icon": "⚖", "short": "Weights", "long": "made-up weights", "nudge": ""},
            )
        self.assertNotIn("weighing made-up things", progress.stages())
        self.assertEqual(  # the core names none: each from its module, in order
            progress.stages(),
            (
                "reading messages",
                "checking links",
                "downloading files",
                "downloading linked videos",
                "reading text in pictures",
                "transcribing",
                "making the search index",
                "translating on this PC",
                "translating X posts",
                "moving files to the other disk",
            ),
        )

    def test_a_phase_is_published_for_the_viewer_and_removed_at_the_end(self):
        import json
        import os
        import tempfile

        from kept.core import config

        saved = config.OUTPUT_DIR
        with tempfile.TemporaryDirectory() as tmp:
            config.OUTPUT_DIR = Path(tmp)
            try:
                p = Progress(
                    "media",
                    total=4,
                    unit="files",
                    clock=lambda: self.now,
                    logger=self.logger,
                    phase="downloading files",
                    chat_id=7,
                    total_bytes=4000,
                )
                live = Path(tmp) / "scratch" / "live" / f"{p.live_name}.json"  # one file per step (D061)
                self.assertTrue(p.live_name.startswith(f"{os.getpid()}-"))
                self.assertTrue(live.exists())  # at once: the bar shows before the first file
                self.now += 10
                p.update(1, stored=1, bytes=1000)
                self.now += 1
                p.current_file("a video, 3 KB", 1500, 3000)  # within 2 s of the last write: not yet
                self.assertIsNone(json.loads(live.read_text(encoding="utf-8"))["current"])
                self.now += 2
                p.current_file("a video, 3 KB", 1500, 3000)
                state = json.loads(live.read_text(encoding="utf-8"))
                self.assertEqual(
                    (state["chat_id"], state["phase"], state["done"], state["total"]), (7, "downloading files", 1, 4)
                )
                self.assertEqual((state["bytes"], state["total_bytes"], state["current"]["got"]), (1000, 4000, 1500))
                self.assertAlmostEqual(state["left_seconds"], 13 * 1500 / 2500)  # by bytes, the file part included
                p.finish()
                self.assertFalse(live.exists())
                Progress("plain", logger=self.logger).update(1)  # no phase: nothing written
                self.assertFalse((Path(tmp) / "live").exists() and any((Path(tmp) / "live").iterdir()))
            finally:
                config.OUTPUT_DIR = saved


if __name__ == "__main__":
    unittest.main()
