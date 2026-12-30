"""The disk's floor (Q294, D247): downloads wait while less than [throttle] min_free_gb would be left free on the data
folder's disk, never failed; Tube gives yt-dlp the room left; the circles draw a stage held by it apart from one
waiting its turn and from one switched off; the Doctor says ahead how far what waits is short. No real disk is
filled: its free space is made up."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import components, config, progress, space
from kept.core.settings import Settings, ThrottleSettings
from kept.extensions.tube import tube
from kept.extensions.tube.module import TubeSettings

GB = 10**9  # as units.size counts: 50 GB is 50,000,000,000 bytes
TOOLS = tube.Tools(Path("C:/kept/yt-dlp.exe"), Path("C:/kept/deno.exe"), Path("C:/kept/ffmpeg.exe"))


def floor_of(gb: int) -> Settings:
    return Settings(throttle=ThrottleSettings(min_free_gb=gb))


class SpaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_a_file_that_would_go_below_the_floor_waits(self):
        with mock.patch.object(space, "free", return_value=56 * GB):
            self.assertEqual(space.short_of(5 * GB, floor_of(50)), "")
            why = space.short_of(7 * GB, floor_of(50))
            self.assertIn("56.0 GB free on", why)
            self.assertIn("50.0 GB kept free", why)
            self.assertEqual(space.room(floor_of(50)), 6 * GB)
            self.assertEqual(space.short_of(100 * GB, floor_of(0)), "")  # 0: no floor
        with mock.patch.object(space, "free", return_value=48 * GB):
            self.assertEqual(space.room(floor_of(50)), 0)

    def test_tube_gives_yt_dlp_the_room_and_a_bigger_video_waits(self):
        said = []

        def run(words, timeout):
            said.append(words)
            return 1, "", "ERROR: [download] File is larger than max-filesize (3000000000 bytes > 2147483648 bytes)."

        rules = TubeSettings()
        status, detail, facts, path = tube.fetch(TOOLS, "https://example.com/v", rules, run, max_bytes=2 * GB)
        self.assertEqual(said[0][said[0].index("--max-filesize") + 1], str(2 * GB))
        self.assertEqual((status, facts, path), (tube.SPACE, None, None))
        step = tube.VideoStep(TOOLS, rules, run=run, room=lambda: GB // 2)
        self.assertEqual(step.pending(None), [])  # less than a gigabyte above the floor: none is started

    def test_a_stage_held_by_the_disk_is_drawn_apart(self):
        """The user: "render bubble differently so you can see that it has a job but something prevents it and it's
        not contention await with other job": held (the disk, a model, the store), off (the user's switch), waiting
        its turn (blocked)."""
        progress.plan(["reading messages", "downloading files"], {"transcribing": "off in Settings"},
                      {"downloading files": "48.0 GB free on C:, 50.0 GB kept free"})  # fmt: skip
        try:
            states = {s["stage"]: (s["state"], s.get("why")) for s in progress.pipeline() or []}
        finally:
            progress.plan([])
        self.assertEqual(states["downloading files"], ("held", "48.0 GB free on C:, 50.0 GB kept free"))
        self.assertEqual(states["transcribing"][0], "off")
        self.assertEqual(states["reading messages"][0], "waiting")

    def test_held_is_this_pcs_reason_off_is_the_users(self):
        here = components.Condition("made-up.disk", components.HERE, lambda s, c: "the disk is at its floor")
        mine = components.Condition("made-up.on", components.SETTING, lambda s, c: "off in Settings")
        for first, held, off in ((here, "the disk is at its floor", "the disk is at its floor"), (mine, "", "off in Settings")):  # fmt: skip
            made = components.Component("made-up", "Made up", conditions=(first.id,))
            with (
                mock.patch.object(components, "component", return_value=made),
                mock.patch.object(components, "check", return_value=(first.kind, first.check(None, None))),
            ):
                self.assertEqual(components.held("made-up")(None), held)
                self.assertEqual(components.off("made-up")(None), off)

    def test_the_doctor_says_ahead_how_far_what_waits_is_short(self):
        from kept.runs import doctor

        with (
            mock.patch.object(space, "free", return_value=56 * GB),
            mock.patch("kept.core.settings.load", return_value=floor_of(50)),
        ):
            self.assertEqual(doctor._space_note(5 * GB), "")
            self.assertEqual(
                doctor._space_note(41 * GB),
                "41.0 GB waits, 56.0 GB free: 35.0 GB short of keeping 50.0 GB free (Settings, Pace and limits)",
            )


if __name__ == "__main__":
    unittest.main()
