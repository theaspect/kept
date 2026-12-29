"""What a user waits for stays as cheap as it was (D170): every operation of scripts/benchmark.py (the pages, the
rail, tags, copies, search) run on a made-up archive of about 40,000 messages (made_up_archive.py), its cost
compared with tests/speed_baseline.json.

Measured: SQLite's work (its virtual machine's instructions, in thousands: the same on every PC and every run, so a
full scan, a sort or a query per message shows at once), the statements run, the answer's size, and the time (a
loose backstop: machines and loads differ). Each operation runs twice: first (it makes its derived results, as the
first visit after a change does) and again (as a visit after). A cost above the baseline by more than its margin
fails, saying what grew.

After a change that makes something cheaper, or a deliberate one that costs more, write the baseline again and
commit it with the change:

    set KEPT_SPEED_BASELINE=write& python -m unittest tests.test_speed
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kept.core import config

BASELINE = Path(__file__).resolve().parent / "speed_baseline.json"
STEP = 1000  # SQLite instructions a count of work stands for
# What may grow before a test fails: a share of the baseline, and a floor for small numbers
MARGINS = {"kilosteps": (0.10, 50), "statements": (0.10, 5), "bytes": (0.10, 2000), "ms": (3.0, 150)}
# A shared CI runner's time says nothing: the timeline's first page took 17.5 s there against 3 s (2026-12-21), its
# work the same. There the counts alone are compared; they catch what time would, the same on every machine.
TIMED = not os.environ.get("GITHUB_ACTIONS")


def _size(found) -> int:
    if isinstance(found, bytes):
        return len(found)
    if isinstance(found, str):
        return len(found.encode("utf-8"))
    return len(json.dumps(found, ensure_ascii=False, default=str).encode("utf-8"))


def measure(fn) -> dict[str, float]:
    """One run of an operation on a fresh reader: its SQLite work, statements, answer size and time."""
    from kept.store import archive
    from kept.viewer import viewer

    a = viewer.Archive(archive.path())
    steps, statements = [0], [0]

    def counted() -> int:
        steps[0] += 1
        return 0

    a.db.set_progress_handler(counted, STEP)
    a.db.set_trace_callback(lambda _: statements.__setitem__(0, statements[0] + 1))
    started = time.perf_counter()
    try:
        found = fn(a)
    finally:
        ms = (time.perf_counter() - started) * 1000
        a.db.set_progress_handler(None, 0)
        a.db.set_trace_callback(None)
        a.close()
    return {"kilosteps": steps[0], "statements": statements[0], "bytes": _size(found), "ms": round(ms, 1)}


class SpeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import made_up_archive

        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)
        made_up_archive.build(Path(cls.tmp.name))
        from kept.store import archive

        db = archive.connect()  # upgraded if need be, and its statistics gathered as serve does (D167)
        archive.optimize(db)
        # the word index in one segment: SQLite's reads inside it (most of a search's statements) follow how it was
        # built, filled message by message or copied whole (D240): 19,371 statements alone, 35,387 in CI's full run
        db.execute("INSERT INTO message_search (message_search) VALUES ('optimize')")
        db.commit()
        db.close()
        import benchmark
        from kept.viewer import viewer

        first = viewer.Archive(archive.path())
        ops = benchmark.operations(first)
        first.close()
        cls.found: dict[str, dict[str, dict[str, float]]] = {}
        cls.unavailable: dict[str, str] = {}
        for name, fn in ops:
            try:
                cls.found[name] = {"first": measure(fn), "again": measure(fn)}
            except Exception as e:  # what needs a model this PC has not downloaded (search by meaning) and only that
                if type(e).__name__ != "Unavailable":
                    raise
                cls.unavailable[name] = str(e)
        if os.environ.get("KEPT_SPEED_BASELINE") == "write":
            BASELINE.write_text(
                json.dumps(cls.found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
            )

    @classmethod
    def tearDownClass(cls):
        from kept.store import reader

        reader.close_all()
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def test_nothing_costs_more_than_its_baseline(self):
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        grew = []
        for name, runs in self.found.items():
            if name not in baseline:
                grew.append(f"{name}: not in the baseline (write it: see this file's docstring)")
                continue
            for run, now in runs.items():
                for measure_name, (share, floor) in MARGINS.items():
                    if measure_name == "ms" and not TIMED:
                        continue
                    was = baseline[name][run][measure_name]
                    if now[measure_name] > was * (1 + share) + floor:
                        grew.append(f"{name}, {run}: {measure_name} {was:,} -> {now[measure_name]:,}")
        missing = set(baseline) - set(self.found) - set(self.unavailable)
        self.assertFalse(missing, f"operations gone from the benchmark: {sorted(missing)}")
        self.assertFalse(grew, "costlier than the baseline:\n" + "\n".join(grew))

    def test_a_chats_page_costs_the_same_in_a_big_chat_as_in_a_smaller_one(self):
        """A page is 50 messages whatever the chat's size: 20,000 messages may not cost much more than 10,000."""
        for what in ("newest page", "a page in the middle"):
            big, smaller = (
                next(
                    v["again"]["kilosteps"]
                    for k, v in self.found.items()
                    if k.startswith(f"chat {n} ") and k.endswith(what)
                )
                for n in (1, 2)
            )
            self.assertLessEqual(
                big,
                smaller * 1.5 + 50,
                f"{what}: {big:,} thousand steps in the big chat, {smaller:,} in the one half its size",
            )


if __name__ == "__main__":
    unittest.main()
