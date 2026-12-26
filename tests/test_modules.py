"""Modules (D068): their checks (no site asked unless live), their declared limits, the runner's pace between starts."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import web
from kept.steps import modules, pipeline


class ModulesTest(unittest.TestCase):
    def test_every_ordered_setting_option_is_a_module(self):
        from kept.viewer import settings_page

        for name, spec in settings_page.SETTINGS.items():
            if spec.get("kind") == "order":
                for key in spec["options"]:
                    self.assertIsNotNone(modules.find(name, key), f"{name}: {key} has no module")

    def test_a_check_asks_no_site_unless_live(self):
        with mock.patch.object(web, "get", side_effect=AssertionError("asked a site")):
            found = modules.check("transcripts.sources", "fxembed")
        self.assertEqual(found["state"], "off")
        with mock.patch.object(web, "get", return_value=b'{"status": {"media": {"videos": [{"captions": []}]}}}'):
            self.assertEqual(modules.check("transcripts.sources", "fxembed", live=True)["state"], "ok")
        with mock.patch.object(web, "get", side_effect=OSError("no route")):
            self.assertEqual(modules.check("transcripts.sources", "fxembed", live=True)["state"], "warn")

    def test_an_unknown_module_and_a_failing_check_never_raise(self):
        self.assertEqual(modules.check("nope", "x")["state"], "warn")
        broken = modules.Module("p", "k", "Broken", lambda s, live: 1 / 0)
        with mock.patch.object(modules, "all_engines", return_value=[broken]):
            self.assertIn("failed", modules.check("p", "k")["detail"])

    def test_declared_limits_keep_the_strictest(self):
        two = [
            modules.Module("p", "a", "A", lambda _settings, _limits: {}, {"net:h": modules.Limit(2, 0.5)}),
            modules.Module("p", "b", "B", lambda _settings, _limits: {}, {"net:h": modules.Limit(1, 2.0)}),
        ]
        from kept.core import registry

        module = registry.Manifest(
            "p",
            "P",
            contributes={"kept.engines": tuple(two)},
        )
        with mock.patch.object(registry, "modules", return_value=[module]):  # one registry of limits (D118)
            self.assertEqual(modules.limits()["net:h"], modules.Limit(1, 2.0))

    def test_the_runner_pauses_between_starts_as_declared(self):
        now, slept = [100.0], []

        def sleep(seconds):
            slept.append(round(seconds, 2))
            now[0] += seconds

        resources = pipeline.Resources(limits={"net:h": modules.Limit(1, 1.5)}, clock=lambda: now[0], sleep=sleep)
        for _ in range(3):
            with resources.hold(["net:h"]):
                now[0] += 0.5  # the request itself
        self.assertEqual(slept, [1.0, 1.0])  # 1.5 s between starts, 0.5 s already spent each time


if __name__ == "__main__":
    unittest.main()
