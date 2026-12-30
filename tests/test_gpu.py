"""Steps across processes (D089): a card's memory from vulkaninfo, who waits for whom, and two runners of one step
doing each item once. The record lives in a temporary data folder; nothing runs on a real card."""

import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.steps import gpu, pipeline

LISTING = """
GPU0:
VkPhysicalDeviceProperties:
	deviceType        = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
	deviceName        = Made-up Graphics
VkPhysicalDeviceMemoryProperties:
	memoryHeaps[0]:
		size   = 34212845568 (0x7f73e9800) (31.86 GiB)
		flags:
			MEMORY_HEAP_DEVICE_LOCAL_BIT
GPU1:
	deviceType        = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
	deviceName        = Made-up Card 4 GB
	memoryHeaps[0]:
		size   = 4157603840 (0xf7d00000) (3.87 GiB)
		flags:
			MEMORY_HEAP_DEVICE_LOCAL_BIT
	memoryHeaps[1]:
		size   = 34212843520 (0x7f73e9000) (31.86 GiB)
		flags:
			None
"""
GB = 1 << 30


class CardsTest(unittest.TestCase):
    def test_each_cards_own_memory(self):
        found = gpu.parse_vulkaninfo(LISTING)
        self.assertEqual(
            [(d["name"], d["type"], d["bytes"]) for d in found],
            [("Made-up Graphics", "built-in", 34212845568), ("Made-up Card 4 GB", "dedicated", 4157603840)],
        )


class LeaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR, gpu._devices, gpu.POLL
        config.DATA_DIR = Path(self.tmp.name)
        gpu._devices = gpu.parse_vulkaninfo(LISTING)  # card 1: 3.87 GB, 3.56 GB for models
        gpu.POLL = 0.05

    def tearDown(self):
        config.DATA_DIR, gpu._devices, gpu.POLL = self.saved
        self.tmp.cleanup()

    def stopped(self):
        stop = threading.Event()
        stop.set()
        return stop

    def test_one_holder_per_step(self):
        first = gpu.take(gpu.Need("ocr:windows", "Windows OCR"))
        self.assertIsNotNone(first)
        self.assertIsNone(gpu.take(gpu.Need("ocr:windows", "Windows OCR"), stop=self.stopped()))  # waits: stopped
        self.assertIsNotNone(gpu.take(gpu.Need("speech:whisper", "Whisper")))  # another step: no wait
        first.release()
        self.assertIsNotNone(gpu.take(gpu.Need("ocr:windows", "Windows OCR")))

    def test_models_that_fit_together_run_together(self):
        whisper = gpu.take(gpu.Need("speech:whisper", "Whisper", 1, int(1.2 * GB)))
        embedding = gpu.take(gpu.Need("embeddings:0.6b", "embedding 0.6B", 1, int(1.3 * GB)), stop=self.stopped())
        self.assertIsNotNone(whisper)
        self.assertIsNotNone(embedding)  # 2.5 GB of 3.56: together

    def test_models_that_do_not_fit_take_turns(self):
        vision = gpu.take(gpu.Need("ocr:vision-4b", "Qwen3.5-4B", 1, int(4.6 * GB)))  # bigger than the card: alone
        self.assertIsNotNone(vision)
        self.assertIsNone(gpu.take(gpu.Need("speech:whisper", "Whisper", 1, int(1.2 * GB)), stop=self.stopped()))
        other_card = gpu.take(gpu.Need("embeddings:0.6b", "embedding 0.6B", 0, int(1.3 * GB)))  # another card: free
        self.assertIsNotNone(other_card)
        vision.release()
        self.assertIsNotNone(gpu.take(gpu.Need("speech:whisper", "Whisper", 1, int(1.2 * GB))))

    def test_a_shared_servers_model_is_loaded_once_in_a_process(self):  # steps/llama.py: OCR and translation
        qwen = "C:/models/Qwen3.5-4B-Q4_K_M.gguf"
        vision = gpu.take(gpu.Need("ocr:vision-4b", "Qwen3.5-4B", 1, int(4.6 * GB), model=qwen))
        self.assertIsNotNone(vision)
        translate = gpu.take(
            gpu.Need("translate:qwen-4b", "Qwen3.5-4B", 1, int(4.6 * GB), model=qwen), stop=self.stopped()
        )
        self.assertIsNotNone(translate)  # the same model in this process: no more memory
        self.assertIsNone(gpu.take(gpu.Need("speech:whisper", "Whisper", 1, int(1.2 * GB)), stop=self.stopped()))

    def test_a_model_keeps_the_card_for_its_turn_only_when_another_waits(self):  # D194: "only if models doesn't fit"
        from kept.core import settings
        from kept.core.settings import BackgroundSettings, Settings

        with mock.patch.object(
            settings, "load", return_value=Settings(background=BackgroundSettings(card_turn_minutes=1))
        ):
            vision = gpu.take(gpu.Need("ocr:vision-4b", "Qwen3.5-4B", 1, int(3 * GB)))
        self.assertEqual(vision.turn, 60.0)
        self.assertTrue(vision.within_turn())
        vision.since -= 61
        self.assertFalse(vision.within_turn())
        self.assertFalse(vision.turn_over())  # its turn is over, but nothing waits: it keeps the card
        whisper = gpu.take(gpu.Need("speech:whisper", "Whisper", 0, int(1.2 * GB)))  # the other card: no turn needed
        self.assertFalse(vision.turn_over())
        whisper.release()
        index = gpu.Need("embeddings:4b", "embedding 4B", 1, int(2.5 * GB))  # does not fit beside it: waits
        waiting = threading.Thread(target=gpu.take, args=(index,), kwargs={"stop": threading.Event()}, daemon=True)
        waiting.start()
        deadline = time.monotonic() + 5
        while not vision.others_waiting() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(vision.turn_over())  # its turn over and a model waits: it hands the card over
        vision.release()
        waiting.join(5)
        self.assertFalse(waiting.is_alive())  # the index got the card

    def test_the_shortest_work_waiting_goes_first(self):  # "transcripts much faster and could go first", 2026-12-16
        long = {"id": "a", "key": "ocr:vision-4b", "device": 1, "state": "waits", "since": 1.0, "expected": 25000.0}
        short = {"id": "b", "key": "speech:whisper", "device": 1, "state": "waits", "since": 2.0, "expected": 300.0}
        self.assertEqual(gpu._blocker([long, short], short), None)  # came later, but its work is shorter
        self.assertEqual(gpu._blocker([long, short], long), short)
        tie = {**short, "id": "c", "since": 3.0}
        self.assertEqual(gpu._blocker([short, tie], tie), short)  # the same length: first come, first served

    def test_the_users_own_work_goes_first_and_the_holder_gives_the_card_up(self):
        """Q292 "a": an article's Translate waited 26 minutes behind Whisper and the search index (2026-12-30): asked
        for, it goes before any waiter, whatever its rank, and a holder not asked for gives the card up after its
        batch, its turn not over."""
        index = {"id": "a", "key": "embeddings:4b", "device": 1, "state": "waits", "since": 1.0, "rank": 0}
        asked = {"id": "b", "key": "translate:qwen-4b", "device": 1, "state": "waits", "since": 2.0, "rank": 1,
                 "expected": 9000.0, "asked": True}  # fmt: skip
        self.assertEqual(gpu._blocker([index, asked], asked), None)
        self.assertEqual(gpu._blocker([index, asked], index), asked)

        whisper = gpu.take(gpu.Need("speech:whisper", "Whisper", 1, int(3.5 * GB)))
        self.assertTrue(whisper.within_turn())
        self.assertFalse(whisper.turn_over())
        mine = gpu.Need("translate:qwen-4b", "Qwen3.5-4B", 1, int(3.5 * GB), rank=1, asked=True)
        waiting = threading.Thread(target=gpu.take, args=(mine,), kwargs={"stop": threading.Event()}, daemon=True)
        waiting.start()
        deadline = time.monotonic() + 5
        while not whisper.asked_waiting() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(whisper.turn_over())  # within its turn, yet the user's work waits: it gives the card up
        whisper.release()
        waiting.join(5)
        self.assertFalse(waiting.is_alive())

    def test_a_card_whose_memory_is_unknown_takes_one_model(self):
        gpu._devices = []
        self.assertIsNotNone(gpu.take(gpu.Need("speech:whisper", "Whisper", 1, 1)))
        self.assertIsNone(gpu.take(gpu.Need("embeddings:0.6b", "embedding", 1, 1), stop=self.stopped()))

    def test_a_step_of_one_chat_leaves_its_work_to_a_run_of_every_chat(self):
        gpu.take(gpu.Need("ocr:vision-4b", "Qwen3.5-4B", 1, GB), scope="all")
        seen = []
        left = gpu.take(
            gpu.Need("ocr:vision-4b", "Qwen3.5-4B", 1, GB),
            scope="-1001111",
            leave=lambda holder: seen.append(holder["scope"]) or True,
        )
        self.assertIsNone(left)
        self.assertEqual(seen, ["all"])
        self.assertEqual([e["state"] for e in gpu.users()], ["holds"])  # the one that left is not in the record

    def test_a_locked_record_is_waited_for_a_while_not_forever(self):  # D110
        gpu._path().parent.mkdir(parents=True, exist_ok=True)
        saved, gpu.RECORD_WAIT = gpu.RECORD_WAIT, 0.3
        self.addCleanup(setattr, gpu, "RECORD_WAIT", saved)
        with open(gpu._path().parent / "users.lock", "a+b") as other:  # another process's handle, holding it
            other.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(other.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            started = time.monotonic()
            with self.assertRaises(TimeoutError), gpu._locked():
                pass
            self.assertLess(time.monotonic() - started, 3)
            other.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(other.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(other.fileno(), fcntl.LOCK_UN)

    def test_a_holder_whose_process_is_gone_is_dropped(self):
        lease = gpu.take(gpu.Need("ocr:windows", "Windows OCR"))
        entries = gpu.users()
        entries[0]["pid"] = 999999999  # a process that does not exist
        with gpu._locked():
            gpu._save(entries)
        self.assertIsNotNone(gpu.take(gpu.Need("ocr:windows", "Windows OCR")))
        lease.release()


class Step:
    """One step whose items are shared by two runners, as two processes share the archive."""

    name, phase, unit, uses, after, batch = "ocr", "reading text in pictures", "pictures", ("cpu",), (), 2

    def __init__(self, done: set, calls: list):
        self.done, self.calls = done, calls

    def pending(self, db):
        return [pipeline.Work(str(i)) for i in range(6) if str(i) not in self.done]

    def process(self, db, batch):
        self.calls.extend(w.key for w in batch)
        time.sleep(0.02)
        return [pipeline.Done(w.key) for w in batch]

    def keep(self, db, done):
        self.done.update(d.key for d in done)


class RunnersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR, config.OUTPUT_DIR, gpu.POLL, pipeline.LEASES
        config.DATA_DIR = config.OUTPUT_DIR = Path(self.tmp.name)  # the live states too: this test's own
        gpu.POLL = 0.05
        pipeline.LEASES = True

    def tearDown(self):
        config.DATA_DIR, config.OUTPUT_DIR, gpu.POLL, pipeline.LEASES = self.saved
        self.tmp.cleanup()

    def test_two_runners_of_one_step_do_each_item_once(self):
        done, calls = set(), []
        runners = [
            pipeline.Runner(
                lambda: sqlite3.connect(":memory:", check_same_thread=False),
                pipeline.Resources(cpu_slots=2),
                label=f"run {i}",
            )
            for i in range(2)
        ]
        threads = [threading.Thread(target=r.run, args=([Step(done, calls)],)) for r in runners]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sorted(calls), [str(i) for i in range(6)])  # before leases: up to twice each
        self.assertEqual(gpu.users(), [])  # both leases given back

    def test_a_step_waiting_for_another_gives_it_the_card(self):
        """The search index, done with what it had, waited for the picture reader's text holding the card the
        reader needed: neither moved for 46 minutes (2026-12-17)."""
        from types import SimpleNamespace

        saved, gpu._devices = gpu._devices, []  # a card whose memory is unknown: one model at a time
        self.addCleanup(setattr, gpu, "_devices", saved)
        read, indexed = [], []

        class Reader:
            name, phase, unit, uses, after, batch = "ocr", "reading text in pictures", "pictures", ("gpu",), (), 1
            engine = SimpleNamespace(name="vision", gpu_device=1)

            def __init__(self):
                self.first = True

            def pending(self, db):
                if self.first:  # the index takes the card first
                    self.first = False
                    time.sleep(0.3)
                return [pipeline.Work(k) for k in ("p1", "p2") if k not in read]

            def process(self, db, batch):
                return [pipeline.Done(w.key) for w in batch]

            def keep(self, db, done):
                read.extend(d.key for d in done)

        class Index:
            name, phase, unit, uses, after, batch = (
                "embeddings",
                "making the search index",
                "passages",
                ("gpu",),
                ("ocr",),
                4,
            )
            engine = SimpleNamespace(name="embedding", gpu_device=1)

            def pending(self, db):
                return [pipeline.Work(k) for k in ("old", *read) if k not in indexed]

            def process(self, db, batch):
                return [pipeline.Done(w.key) for w in batch]

            def keep(self, db, done):
                indexed.extend(d.key for d in done)

        runner = pipeline.Runner(
            lambda: sqlite3.connect(":memory:", check_same_thread=False), pipeline.Resources(cpu_slots=2)
        )
        thread = threading.Thread(target=runner.run, args=([Reader(), Index()],), daemon=True)
        thread.start()
        thread.join(15)
        runner.stop()
        self.assertFalse(thread.is_alive())
        self.assertEqual(sorted(indexed), ["old", "p1", "p2"])
        self.assertEqual(gpu.users(), [])

    def test_a_step_waiting_for_the_card_says_so_on_its_bar(self):  # it showed nothing, 2026-12-17
        from types import SimpleNamespace

        from kept.core import progress
        from kept.viewer import viewer

        saved, gpu._devices = gpu._devices, []  # a card whose memory is unknown: one model at a time
        self.addCleanup(setattr, gpu, "_devices", saved)
        holder = gpu.take(gpu.Need("speech:whisper", "Whisper", 1, 1))
        done, calls = set(), []

        class OnCard(Step):
            uses = ("gpu",)
            engine = SimpleNamespace(name="vision", gpu_device=1)

        runner = pipeline.Runner(
            lambda: sqlite3.connect(":memory:", check_same_thread=False),
            pipeline.Resources(cpu_slots=2),
            label="background",
        )
        thread = threading.Thread(target=runner.run, args=([OnCard(done, calls)],), daemon=True)
        thread.start()
        said = ""
        for _ in range(100):
            state = progress.live_states().get(None)
            said = viewer.progress_view(state)["text"] if state else ""
            if "waits for the card" in said:
                break
            time.sleep(0.05)
        self.assertIn("now waits for the card: Whisper holds the card", said)
        holder.release()
        thread.join(15)
        self.assertEqual(sorted(done), [str(i) for i in range(6)])  # its turn came: the work done
        self.assertEqual(gpu.users(), [])

    def test_a_failing_wait_leaves_no_entry(self):
        holder = gpu.take(gpu.Need("speech:whisper", "Whisper", 1, 1))
        saved, gpu._devices = gpu._devices, []
        self.addCleanup(setattr, gpu, "_devices", saved)

        def broken(why):
            raise RuntimeError("made-up")

        with self.assertRaises(RuntimeError):
            gpu.take(gpu.Need("ocr:vision", "Qwen", 1, 1), on_wait=broken)
        self.assertEqual([e["key"] for e in gpu.users()], ["speech:whisper"])  # only the holder's
        holder.release()

    def test_stop_reaches_a_runner_whose_steps_are_busy(self):
        import _thread

        class Slow(Step):
            def process(self, db, batch):
                time.sleep(30)  # a vision model on a busy card
                return []

        runner = pipeline.Runner(
            lambda: sqlite3.connect(":memory:", check_same_thread=False), pipeline.Resources(cpu_slots=2)
        )
        threading.Timer(0.5, _thread.interrupt_main).start()  # what jobs.watch_stop does on Stop
        started = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            runner.run([Slow(set(), [])])
        self.assertLess(time.monotonic() - started, 5)  # before: when the step's batch ended


@unittest.skipUnless(sys.platform == "win32", "a Windows job object")
class ChildrenTest(unittest.TestCase):
    def test_a_jobs_helper_ends_with_it(self):
        import subprocess

        src = Path(__file__).resolve().parents[1] / "src"
        parent = subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import sys, subprocess, time; sys.path.insert(0, sys.argv[1])\n"
                    "from kept.core import children\n"
                    "assert children.tie_to_this_process()\n"
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    "print(child.pid, flush=True)\n"
                    "time.sleep(60)"
                ),
                str(src),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        helper = int(parent.stdout.readline())
        from kept.core.processes import running as _running

        self.assertTrue(_running(helper))
        parent.kill()  # as Task Manager would: no clean-up code runs
        parent.wait(10)
        for _ in range(50):
            if not _running(helper):
                break
            time.sleep(0.1)
        self.assertFalse(_running(helper))


if __name__ == "__main__":
    unittest.main()
