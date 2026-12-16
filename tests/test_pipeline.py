"""The runner (D061): steps in parallel, resources limiting them, producers waking them, failures kept apart."""

import sqlite3
import sys
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.steps import pipeline  # noqa: E402
from kept.steps.pipeline import Done, Work  # noqa: E402


def memory() -> sqlite3.Connection:
    return sqlite3.connect(":memory:")


class Recorder:
    """Who held a resource when: the most at once, per resource."""

    def __init__(self):
        self.lock, self.now, self.most = threading.Lock(), {}, {}

    def enter(self, name):
        with self.lock:
            self.now[name] = self.now.get(name, 0) + 1
            self.most[name] = max(self.most.get(name, 0), self.now[name])

    def leave(self, name):
        with self.lock:
            self.now[name] -= 1


class FakeStep:
    def __init__(self, name, items, uses=("cpu",), after=(), batch=2, seconds=0.02, recorder=None, fail=()):
        self.name, self.phase, self.unit = name, name, "items"
        self.uses, self.after, self.batch = uses, after, batch
        self.items, self.kept, self.seconds, self.recorder, self.fail = list(items), [], seconds, recorder, set(fail)
        self.lock = threading.Lock()

    def pending(self, db):
        with self.lock:
            return [Work(k) for k in self.items if k not in self.kept]

    def process(self, db, batch):
        for name in self.uses:
            if self.recorder:
                self.recorder.enter(name)
        time.sleep(self.seconds)
        for name in self.uses:
            if self.recorder:
                self.recorder.leave(name)
        return [Done(w.key, error="broken" if w.key in self.fail else "") for w in batch]

    def keep(self, db, done):
        with self.lock:
            self.kept += [d.key for d in done]


class RunnerTest(unittest.TestCase):
    def setUp(self):  # the steps' live progress files go to a temporary data folder, never the real one
        import tempfile
        from unittest import mock
        from kept.core import config
        self.tmp = tempfile.TemporaryDirectory()
        self.data = mock.patch.object(config, "OUTPUT_DIR", Path(self.tmp.name))
        self.data.start()

    def tearDown(self):
        self.data.stop()
        self.tmp.cleanup()

    def test_steps_run_at_once_but_the_gpu_takes_one(self):
        seen = Recorder()
        steps = [FakeStep("whisper", "abcd", uses=("gpu",), recorder=seen),
                 FakeStep("embeddings", "efgh", uses=("gpu",), recorder=seen),
                 FakeStep("ocr", "ijklmnop", uses=("cpu",), recorder=seen)]
        report = pipeline.Runner(memory, pipeline.Resources(cpu_slots=2)).run(steps)
        self.assertEqual(report.kept, {"whisper": 4, "embeddings": 4, "ocr": 8})
        self.assertEqual(seen.most["gpu"], 1)                # never two GPU batches together
        self.assertLessEqual(seen.most["cpu"], 2)

    def test_a_step_after_a_producer_waits_for_its_work(self):
        runner = pipeline.Runner(memory)
        runner.IDLE_WAIT = 0.05
        runner.producer("downloads")
        step = FakeStep("ocr", [], after=("downloads",))

        def produce():
            for key in "xyz":
                time.sleep(0.03)
                with step.lock:
                    step.items.append(key)
                runner.produced("downloads")
            runner.finished("downloads")
        threading.Thread(target=produce).start()
        report = runner.run([step])
        self.assertEqual(sorted(step.kept), ["x", "y", "z"])  # it waited until the producer finished
        self.assertEqual(report.kept["ocr"], 3)

    def test_a_steps_bar_counts_what_it_did_before(self):  # against the whole chat, not this run alone (2026-12-16)
        made = []

        from kept.core import progress

        class Seen(progress.Progress):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                made.append(self)
        step = FakeStep("ocr", "abc")
        step.done_count, step.scope = (lambda db: 40), "this chat"
        with mock.patch.object(progress, "Progress", Seen):
            pipeline.Runner(memory).run([step])
        self.assertEqual((made[0].total, made[0].earlier), (3, {"done": 40, "of": "this chat"}))

    def test_failures_are_not_kept_nor_retried_in_the_same_run(self):
        step = FakeStep("ocr", "abc", fail="b")
        report = pipeline.Runner(memory).run([step])
        self.assertEqual((sorted(step.kept), report.kept["ocr"], report.failed["ocr"]), (["a", "c"], 2, 1))

    def test_a_crashing_step_stops_alone(self):
        class Crash(FakeStep):
            def process(self, db, batch):
                raise RuntimeError("boom")
        steps = [Crash("bad", "ab"), FakeStep("good", "cd")]
        report = pipeline.Runner(memory).run(steps)
        self.assertEqual(report.errors, {"bad": "boom"})
        self.assertEqual(report.kept["good"], 2)

    def test_resources_are_taken_in_one_order(self):
        resources = pipeline.Resources(cpu_slots=1)
        with resources.hold(["gpu", "cpu"]):
            pass  # sorted: cpu then gpu; a second holder of ["cpu", "gpu"] cannot deadlock with it
        with resources.hold(["cpu", "gpu"]):
            pass

    def test_a_slot_never_freed_is_given_up_not_waited_for_forever(self):  # D110
        resources = pipeline.Resources(cpu_slots=1)
        resources.LOOK, resources.SAY, resources.GIVE_UP = 0.05, 0.1, 0.4
        held = threading.Event()

        def stuck():
            with resources.hold(["gpu"]):
                held.set()
                time.sleep(2)
        threading.Thread(target=stuck, daemon=True).start()
        held.wait(5)
        started = time.monotonic()
        with self.assertLogs("kept.pipeline", "WARNING"), self.assertRaises(TimeoutError):
            with resources.hold(["gpu"]):
                pass
        self.assertLess(time.monotonic() - started, 1.5)


if __name__ == "__main__":
    unittest.main()
