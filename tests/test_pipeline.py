"""The runner (D061): steps in parallel, resources limiting them, producers waking them, failures kept apart."""

import sqlite3
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.steps import pipeline
from kept.steps.pipeline import Done, Work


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
    def setUp(
        self,
    ):  # the steps' live progress files and the limits' record: a temporary data folder, never the real one
        import tempfile
        from unittest import mock

        from kept.core import config

        self.tmp = tempfile.TemporaryDirectory()
        self.data = [
            mock.patch.object(config, "OUTPUT_DIR", Path(self.tmp.name)),
            mock.patch.object(config, "DATA_DIR", Path(self.tmp.name)),
        ]
        for patch in self.data:
            patch.start()

    def tearDown(self):
        for patch in self.data:
            patch.stop()
        self.tmp.cleanup()

    def test_steps_run_at_once_but_the_gpu_takes_one(self):
        seen = Recorder()
        steps = [
            FakeStep("whisper", "abcd", uses=("gpu",), recorder=seen),
            FakeStep("embeddings", "efgh", uses=("gpu",), recorder=seen),
            FakeStep("ocr", "ijklmnop", uses=("cpu",), recorder=seen),
        ]
        report = pipeline.Runner(memory, pipeline.Resources(cpu_slots=2)).run(steps)
        self.assertEqual(report.kept, {"whisper": 4, "embeddings": 4, "ocr": 8})
        self.assertEqual(seen.most["gpu"], 1)  # never two GPU batches together
        self.assertLessEqual(seen.most["cpu"], 2)

    def test_a_lower_rank_goes_first(self):  # D176: the search index before text in pictures and faces
        order = []

        class Ranked(FakeStep):
            def process(self, db, batch):
                order.append(self.name)
                return super().process(db, batch)

        index, pictures = Ranked("index", "abcdef", batch=1, seconds=0.03), Ranked("ocr", "uvwxyz", batch=1)
        pictures.rank = 1
        report = pipeline.Runner(memory, pipeline.Resources(cpu_slots=2)).run([pictures, index])
        self.assertEqual((report.kept["index"], report.kept["ocr"]), (6, 6))
        last_index = max(i for i, name in enumerate(order) if name == "index")
        # pictures may slip in one batch before the index says it has work; none after that until the index is done
        self.assertLessEqual(order[:last_index].count("ocr"), 1, order)

    def test_a_step_waiting_for_a_lower_rank_says_so_with_its_figures(self):  # D197: OCR's circle was blank
        from kept.core import progress

        said = []

        class Seen(progress.Progress):
            def publish(self):
                if self.phase == "ocr":
                    said.append((self.mode, self.total, self.activity))
                super().publish()

        index, pictures = FakeStep("index", "abcdef", batch=1, seconds=0.03), FakeStep("ocr", "uvwxyz", batch=1)
        pictures.rank = 1
        runner = pipeline.Runner(memory, pipeline.Resources(cpu_slots=2))
        runner.IDLE_WAIT = 0.02
        with mock.patch.object(progress, "Progress", Seen):
            runner.run([pictures, index])
        self.assertIn(("blocked", 6, "waits for index, which goes first"), said)  # how much waits, and why
        self.assertEqual(said[-1][0], "")  # at work in the end: no longer blocked

    def test_a_blocked_step_names_the_one_it_waits_for_now(self):  # "why ocr blocked not transcripts running"
        published = []
        progress = mock.Mock(mode="", activity="", publish=lambda: published.append(progress.activity))
        pipeline.Runner._behind(progress, "speech")
        pipeline.Runner._behind(progress, "speech")  # the same: said once
        pipeline.Runner._behind(progress, "embeddings")  # another goes first now: said again
        self.assertEqual(published, ["waits for speech, which goes first", "waits for embeddings, which goes first"])
        self.assertEqual(progress.mode, "blocked")

    def test_the_card_goes_to_the_lower_rank_first(self):  # D176, across kept's processes
        from kept.steps import gpu

        index = {"rank": 0, "expected": 3600.0, "since": 2.0}  # hours of indexing, asked later
        pictures = {"rank": 1, "expected": 60.0, "since": 1.0}  # a minute of pictures, asked first
        self.assertTrue(gpu._ahead(index, pictures))
        self.assertFalse(gpu._ahead(pictures, index))
        self.assertTrue(gpu._ahead({**pictures, "rank": 0}, index))  # the same rank: the shortest work first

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

    def test_a_step_over_every_chat_says_each_chats_part(self):  # D201: each chat's card says its own
        from kept.core import progress
        from kept.store import chat_settings

        said = []

        class Seen(progress.Progress):
            def publish(self):
                said.append((list(self.on), {c: n for c, n in (self.chats or {}).items() if n > 0}))
                super().publish()

        step = FakeStep("ocr", ["1:a", "1:b", "2:c"], batch=2)
        step.chat_of = lambda db: lambda work: int(work.key.split(":")[0])
        with (
            mock.patch.object(progress, "Progress", Seen),
            mock.patch.object(chat_settings, "home_rank", lambda db: {}),
        ):
            pipeline.Runner(memory).run([step])
        self.assertIn(([1], {1: 2, 2: 1}), said)  # the first batch, the first chat's two
        self.assertIn(([2], {2: 1}), said)  # the second: the first chat's done
        self.assertEqual(said[-1][0], [])  # its work done: on no chat

        mine, said[:] = FakeStep("ocr", ["1:a"]), []  # a step of one chat's sync: its card has it all
        mine.chat_of = step.chat_of
        with (
            mock.patch.object(progress, "Progress", Seen),
            mock.patch.object(chat_settings, "home_rank", lambda db: {}),
        ):
            pipeline.Runner(memory, chat_id=1).run([mine])
        self.assertTrue(said)
        self.assertEqual({tuple(on) for on, _ in said}, {()})  # nor which chat

    def leased(self, chat_id=None):
        """A runner as in a job's process (D150: its steps take turns across processes), the card's lease granted."""
        runner = pipeline.Runner(memory, chat_id=chat_id)
        runner.leases = True
        lease = mock.Mock(others_waiting=lambda: False, turn_over=lambda: False, within_turn=lambda: False)
        lease.on_card, lease.turn = False, 0.0
        runner._take = lambda *a, **k: lease
        return runner

    def test_a_step_alongside_neither_waits_nor_holds_back(self):  # D256: the move ("waits for speech")
        runner = pipeline.Runner(memory)
        move, pictures = FakeStep("other-disk", "ab"), FakeStep("ocr", "ab")
        move.alongside = True
        runner._states = {
            "other-disk": pipeline._State(left=3),
            "ocr": pipeline._State(left=3),
            "speech": pipeline._State(left=3),
        }
        runner._ranks = {"other-disk": 0, "ocr": 1, "speech": 0}
        runner._alongside = {"other-disk"}
        self.assertEqual(runner._outranked(move), "")  # never behind speech
        self.assertEqual(runner._outranked(pictures), "speech")  # the pictures wait for speech, not for the move
        runner._states["speech"].left = 0
        self.assertEqual(runner._outranked(pictures), "")

    def test_a_model_within_its_turn_keeps_the_card(self):  # D194: not swapped for a few seconds of the index
        runner = pipeline.Runner(memory)
        pictures = FakeStep("ocr", "ab")
        runner._states = {"ocr": pipeline._State(), "index": pipeline._State(left=3)}
        runner._ranks = {"ocr": 1, "index": 0}
        self.assertEqual(runner._outranked(pictures), "index")  # the index goes first when the card changes hands
        turn = mock.Mock(within_turn=lambda: True)
        self.assertEqual(runner._outranked(pictures, turn), "")  # not within the pictures' turn
        runner._states["index"].resting = True
        self.assertEqual(runner._outranked(pictures), "")  # nor while it rests

    def test_a_model_that_gave_the_card_away_rests_a_turn(self):  # D194: "if no work then stop and wait"
        runner = self.leased()
        runner.IDLE_WAIT = 0.02
        lease = runner._take()
        lease.on_card, lease.turn, lease.others_waiting = True, 3600.0, lambda: True  # another model waits
        runner.producer("ocr")
        index = FakeStep("index", "ab", after=("ocr",))
        took, resting = [], []
        runner._take = lambda *a, **k: took.append(1) or lease

        def pictures_read():
            time.sleep(0.1)  # its first work done and given away: it rests
            with index.lock:
                index.items += ["c", "d"]  # new passages: it does not come back for them
            runner.produced("ocr")
            time.sleep(0.1)
            resting.append(sorted(index.kept))
            runner.finished("ocr")  # what feeds it ended: its last round at once, not an hour later

        feeder = threading.Thread(target=pictures_read)
        feeder.start()
        runner.run([index])
        feeder.join()
        self.assertEqual(resting, [["a", "b"]])
        self.assertEqual(sorted(index.kept), ["a", "b", "c", "d"])
        self.assertEqual(len(took), 2)  # the card asked for twice: its first work, then its last round

    def test_a_round_gives_each_step_its_turn_at_most(self):  # D194: the background run's rounds
        step = FakeStep("ocr", "abcdefgh", batch=1, seconds=0.03)
        report = pipeline.Runner(memory, step_limit=0.07).run([step])
        self.assertLess(report.kept["ocr"], 8)  # stopped after its turn
        self.assertGreater(report.kept["ocr"], 0)
        pipeline.Runner(memory).run([step])  # the next round goes on
        self.assertEqual(sorted(step.kept), list("abcdefgh"))

    def test_a_step_leaves_what_another_run_writes_to_it(self):  # D150: one run makes the search index
        from kept.core import limits

        runner = self.leased()
        step = FakeStep("embeddings", "abc")
        step.locks = (("index", "write"),)
        with mock.patch.dict("os.environ", {limits.RUN_ENV: "53"}):
            other = limits.take("index", "run 53 (making the search index)", wait=0)
        try:
            report = runner.run([step])
        finally:
            other.release()
        self.assertEqual((step.kept, report.errors), ([], {}))  # left to run 53, not an error
        report = self.leased().run([step])
        self.assertEqual(sorted(step.kept), ["a", "b", "c"])
        self.assertEqual([e for e in limits.users()], [])  # let go when it ended

    def test_a_step_of_one_chat_reads_it_and_leaves_it_to_a_sync_writing_it(self):  # D150
        from kept.core import limits

        step = FakeStep("ocr", "abc")
        step.scope = "this chat"
        with mock.patch.dict("os.environ", {limits.RUN_ENV: "54"}):
            sync = limits.take("chat:5", "run 54 (syncing)", wait=0)
        try:
            self.leased(chat_id=6).run([step])  # another chat: works
            self.assertEqual(sorted(step.kept), ["a", "b", "c"])
            step.kept.clear()
            report = self.leased(chat_id=5).run([step])
        finally:
            sync.release()
        self.assertEqual((step.kept, report.errors), ([], {}))  # run 54's own steps read what it stores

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
        from kept.core import components

        self.assertEqual(components.failures()["bad"]["message"], "boom")  # its component failed (D239)
        self.assertNotIn("good", components.failures())
        pipeline.Runner(memory).run([FakeStep("bad", "x")])  # runs to its end without an error
        self.assertEqual(components.failures(), {})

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
