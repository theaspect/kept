"""Components and conditions (D239, Q288): conditions as services by osgi.condition.id; a component satisfied,
unsatisfied with each reason (the chase through the providers of a service it requires), or failed until its step runs
again cleanly; one reason for its circle and the Doctor, a setting turned off never a fault. Made-up modules."""

import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import components, config, registry
from kept.core.components import CHAT, FAILED, HERE, SATISFIED, SETTING, UNSATISFIED, Component, Condition

ON = SimpleNamespace(enabled=True, model=True)


def settings(**changed: bool) -> SimpleNamespace:
    return SimpleNamespace(**{**vars(ON), **changed})


CONDITIONS = (
    Condition("made-up.enabled", SETTING, lambda s, chosen: "" if s.enabled else "off in Settings"),
    Condition("made-up.model", HERE, lambda s, chosen: "" if s.model else "its model is missing"),
    Condition(
        "made-up.chat", CHAT, lambda s, chosen: "off in this chat's settings" if chosen and chosen.get("off") else ""
    ),
)
TRANSLATE = Component(
    "made-up-translate", "Made-up translation", conditions=tuple(c.id for c in CONDITIONS), provides=("made-up-translator",),
    what="Texts not translated yet", unit="text",
)  # fmt: skip
CARDS = Component("made-up-cards", "Made-up tabs", requires=("made-up-translator",))
MINE = [TRANSLATE, CARDS]  # the Doctor asked about these alone: the build's modules read real settings
SERVICES = {
    components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
    "made-up-translator": registry.Service(lambda text: text),
}


class ComponentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.trial = registry.trial(
            registry.Plugin(
                "made-up-module", "Made up", services=SERVICES, contributes={"kept.components": (TRANSLATE, CARDS)}
            )
        )
        self.trial.__enter__()

    def tearDown(self):
        self.trial.__exit__(None, None, None)
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_satisfied_or_each_reason_in_its_order(self):
        self.assertEqual(components.state("made-up-translate", ON).state, SATISFIED)
        off = components.state("made-up-translate", settings(enabled=False, model=False))
        self.assertEqual(off.state, UNSATISFIED)
        self.assertEqual([(u.id, u.kind, u.why) for u in off.unmet],
                         [("made-up.enabled", SETTING, "off in Settings"), ("made-up.model", HERE, "its model is missing")])  # fmt: skip
        self.assertEqual(off.why, "off in Settings")  # the first, for a circle
        chat = components.state("made-up-translate", ON, {"off": True})
        self.assertEqual(chat.why, "off in this chat's settings")

    def test_a_condition_nobody_provides_does_not_hold_and_true_always_does(self):
        self.assertEqual(components.check("true", ON), (SETTING, ""))
        self.assertEqual(components.check("made-up.nothing", ON)[1], "nothing provides the condition made-up.nothing")

    def test_the_chase_tells_no_provider_from_a_provider_that_cannot(self):  # iPOPO's get_instances_providing
        self.assertEqual(components.state("made-up-cards", ON).state, SATISFIED)
        waits = components.state("made-up-cards", settings(model=False))
        self.assertEqual(waits.state, UNSATISFIED)
        self.assertEqual(waits.why, "Made-up translation provides made-up-translator and cannot: its model is missing")
        self.assertEqual(
            [(p["component"], p["state"]) for p in waits.unmet[0].providers], [("made-up-translate", UNSATISFIED)]
        )
        lonely = Component("made-up-lonely", "Lonely", requires=("made-up-nothing",))
        self.assertEqual(components.state(lonely, ON).why, "nothing provides made-up-nothing")

    def test_a_failed_step_until_it_runs_cleanly(self):  # iPOPO's ERRONEOUS
        components.record_failure("made-up-translate", "the server stopped")
        failed = components.state("made-up-translate", ON)
        self.assertEqual(failed.state, FAILED)
        self.assertIn("the server stopped", failed.why)
        self.assertEqual(components.state("made-up-translate", settings(enabled=False)).state, UNSATISFIED)  # off wins
        components.clear_failure("made-up-translate")
        self.assertEqual(components.state("made-up-translate", ON).state, SATISFIED)
        self.assertEqual(components.failures(), {})

    def test_a_circles_reason_and_the_doctors_line(self):
        off = components.off("made-up-translate", "made-up-cards")
        self.assertEqual(off(ON, None), "")  # one of them runs: its circle is a running one
        self.assertEqual(off(settings(model=False), None), "its model is missing")
        lines = components.doctor(settings(model=False), set(), MINE)
        self.assertIn(("made-up-translate", "Texts not translated yet", "text", "its model is missing"), lines)
        self.assertNotIn(
            "made-up-translate", [k for k, *_ in components.doctor(settings(enabled=False), set(), MINE)]
        )  # off: no fault
        self.assertNotIn(
            "made-up-translate", [k for k, *_ in components.doctor(settings(model=False), {"made-up-translate"}, MINE)]
        )
        components.record_failure("made-up-translate", "boom")
        self.assertIn("boom", dict((k, w) for k, _, _, w in components.doctor(ON, set(), MINE))["made-up-translate"])

    def test_quietly_hushes_this_thread_only(self):
        log, said = logging.getLogger("kept.made-up"), []

        class Keep(logging.Handler):
            def emit(self, record):
                said.append(record.getMessage())

        handler = Keep()
        log.addHandler(handler)
        try:
            other = threading.Thread(target=lambda: log.warning("from another thread"))

            def ask():
                log.warning("cannot run here")
                other.start()
                other.join()
                return 7

            self.assertEqual(components.quietly(log, ask), 7)
            log.warning("after")
        finally:
            log.removeHandler(handler)
        self.assertEqual(said, ["from another thread", "after"])


if __name__ == "__main__":
    unittest.main()
