"""The TDLib client asked from several threads at once (a sync's reading and its downloads, 2026-12-16): td_receive
is never entered by two threads, and every answer reaches the thread that asked. A fake tdjson library: no TDLib."""

import json
import queue
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.sources.telegram import tdjson  # noqa: E402


class FakeLibrary:
    """Answers each request after its own delay (a download slower than a page of history), with an update between."""

    def __init__(self):
        self.out: queue.Queue = queue.Queue()
        self.inside = 0          # threads in td_receive now
        self.most_inside = 0
        self.guard = threading.Lock()

    def td_create_client_id(self):
        return 1

    def td_send(self, client_id, payload):
        request = json.loads(payload)
        delay = request.get("delay", 0)

        def answer():
            time.sleep(delay)
            self.out.put({"@type": "updateOption", "name": "x"})  # an update on the way, for receive()
            self.out.put({"@type": "ok", "asked": request["what"], "@extra": request["@extra"]})
        threading.Thread(target=answer, daemon=True).start()

    def td_receive(self, timeout):
        with self.guard:
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
        try:
            return json.dumps(self.out.get(timeout=timeout)).encode()
        except queue.Empty:
            return None
        finally:
            with self.guard:
                self.inside -= 1


class TdClientThreadsTest(unittest.TestCase):
    def test_answers_reach_the_thread_that_asked(self):
        library = FakeLibrary()
        with mock.patch.object(tdjson, "_load", return_value=library):
            td = tdjson.TdClient()
        got: dict[str, str] = {}

        def ask(what, delay):
            got[what] = td.request({"@type": "fake", "what": what, "delay": delay}, timeout=10)["asked"]
        threads = [threading.Thread(target=ask, args=(f"file {i}", 0.3)) for i in range(3)]
        threads += [threading.Thread(target=ask, args=(f"page {i}", 0.05 * i)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        self.assertEqual(got, {k: k for k in [*(f"file {i}" for i in range(3)), *(f"page {i}" for i in range(5))]})
        self.assertEqual(library.most_inside, 1)          # td_receive: one thread at a time
        updates = []
        while (event := td.receive(timeout=0.1)) is not None:
            updates.append(event["@type"])
        self.assertEqual(updates, ["updateOption"] * 8)  # the updates met on the way, kept for receive()

    def test_a_request_without_an_answer_times_out(self):
        library = FakeLibrary()
        library.td_send = lambda client_id, payload: None  # nothing ever answers
        with mock.patch.object(tdjson, "_load", return_value=library):
            td = tdjson.TdClient()
        with self.assertRaises(tdjson.TdError) as caught:  # a failed request like any other: the sync goes on
            td.request({"@type": "fake"}, timeout=1.5)
        self.assertEqual(caught.exception.code, 408)
        self.assertIn("timeout", caught.exception.message)  # links: twice timed out = the site does not answer

    def test_receiving_updates_while_a_request_waits(self):
        """A sync closing its session (receive) while a download still waits for its answer (request): TDLib
        aborts the process if both are in td_receive (2026-12-17)."""
        library = FakeLibrary()
        with mock.patch.object(tdjson, "_load", return_value=library):
            td = tdjson.TdClient()
        got = {}
        download = threading.Thread(target=lambda: got.update(
            td.request({"@type": "fake", "what": "file", "delay": 0.6}, timeout=10)))
        download.start()
        time.sleep(0.1)  # the download's thread is in td_receive now
        updates = []
        while (event := td.receive(timeout=1.5)) is not None:
            updates.append(event["@type"])
        download.join(5)
        self.assertEqual(library.most_inside, 1)
        self.assertEqual(got["asked"], "file")           # the answer still reached the thread that asked
        self.assertEqual(updates, ["updateOption"])      # and the update the one that receives


if __name__ == "__main__":
    unittest.main()
