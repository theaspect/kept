"""A helper ends with the process that started it (D089, D177): a job's model servers through the job's own tie, one
of serve's helpers (its search model) through end_with_this_process, while serve's other children stay. Made-up
processes: Python sleeping."""

import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kept.core import processes

PARENT = """
import subprocess, sys
sys.path.insert(0, {src!r})
from kept.core import children
sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # not our pipe
tied, left = subprocess.Popen(sleep, **quiet), subprocess.Popen(sleep, **quiet)
print(tied.pid, left.pid, children.end_with_this_process(tied), flush=True)
"""

JOB = """
import subprocess, sys
sys.path.insert(0, {src!r})
from kept.core import children
done = children.tie_to_this_process()
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(child.pid, done, flush=True)
"""


@unittest.skipUnless(sys.platform == "win32", "job objects are Windows'")
class ChildrenTest(unittest.TestCase):
    def test_a_tied_helper_ends_with_its_process_and_the_others_stay(self):
        out = subprocess.run([sys.executable, "-c", PARENT.format(src=str(ROOT / "src"))], capture_output=True,
                             text=True, timeout=60).stdout.split()
        tied, left, done = int(out[0]), int(out[1]), out[2] == "True"
        try:
            self.assertTrue(done)
            for _ in range(50):  # the parent is gone: Windows ends what its job held
                if not processes.running(tied):
                    break
                time.sleep(0.1)
            self.assertFalse(processes.running(tied))
            self.assertTrue(processes.running(left))  # not tied: as serve's jobs, it stops in its own time
        finally:
            for pid in (tied, left):
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)

    def test_a_jobs_helpers_end_with_the_job(self):  # D089: the job's whole process tied
        out = subprocess.run([sys.executable, "-c", JOB.format(src=str(ROOT / "src"))], capture_output=True,
                             text=True, timeout=60).stdout.split()
        child = int(out[0])
        try:
            self.assertEqual(out[1], "True")
            for _ in range(50):
                if not processes.running(child):
                    break
                time.sleep(0.1)
            self.assertFalse(processes.running(child))
        finally:
            subprocess.run(["taskkill", "/PID", str(child), "/F"], capture_output=True)


if __name__ == "__main__":
    unittest.main()
