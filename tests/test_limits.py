"""One registry of limits (D118): slots from the modules' declarations and settings within a cap, a turn taken and
given back across processes, refused after a bounded wait naming who holds it (Q134), the running jobs counted once,
and Telegram's session taking its turn wherever it is opened."""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, limits, registry
from kept.runs import jobs
from kept.store import archive


class LimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.DATA_DIR = Path(self.tmp.name)
        config.OUTPUT_DIR = Path(self.tmp.name) / "output"
        self.quick = [mock.patch.object(limits, "POLL", 0.01), mock.patch.object(limits, "ACTION_WAIT", 0.05)]
        for patch in self.quick:
            patch.start()

    def tearDown(self):
        for patch in self.quick:
            patch.stop()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_the_jobs_page_and_the_command_say_who_holds_what(self):  # D164
        writer = limits.take("chat:-1005550001", "syncing Made-up", wait=0)
        reader = limits.take("index", "making the search index", wait=0, mode=limits.READ)
        try:
            found = [(t["state"], t["name"], t["mode"], t["what"]) for t in jobs.turns({-1005550001: "Made-up"}.get)]
            self.assertEqual(
                found,
                [
                    ("holds", "the chat Made-up", "writes", "syncing Made-up"),
                    ("holds", "the search index", "reads", "making the search index"),
                ],
            )
            from kept.cli import runs

            db = archive.connect()
            try:
                import contextlib
                import io

                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    runs._list(db)
            finally:
                db.close()
            self.assertIn("holds  the search index (reading)  making the search index  (process", out.getvalue())
        finally:
            reader.release()
            writer.release()

    def declaring(self, **declared):
        module = registry.Plugin(
            "someone",
            "Someone",
            contributes={"kept.limits": (declared,)},
        )
        return mock.patch.object(registry, "modules", return_value=[module])

    def test_slots_come_from_the_declaration_the_setting_and_the_cap(self):
        rules = mock.Mock()
        rules.ocr.windows_at_once = 5
        with self.declaring(
            **{
                "net:a": limits.Limit(2),
                "cpu": limits.Limit(2, setting="ocr.windows_at_once"),
                "session": limits.Limit(1, most=1, setting="ocr.windows_at_once"),
            }
        ):
            self.assertEqual(limits.slots("net:a", rules), 2)
            self.assertEqual(limits.slots("cpu", rules), 5)  # the module's setting (Q135)
            self.assertEqual(limits.slots("session", rules), 1)  # no setting passes the cap
            self.assertEqual(limits.slots("nobody-declares-it", rules), 1)
            self.assertEqual(limits.sized(rules)["cpu"].slots, 5)

    def test_a_turn_is_given_back_and_a_full_limit_refuses_naming_the_holder(self):
        with self.declaring(**{"net:a": limits.Limit(2)}):
            first = limits.take("net:a", "the first", wait=0)
            second = limits.take("net:a", "the second", wait=0)  # two slots
            with self.assertRaises(limits.Busy) as caught:
                limits.take("net:a", "the third", wait=0.05)
            self.assertIn("the first holds net:a", str(caught.exception))
            self.assertEqual(len(limits.users()), 2)  # the refused one left no waiting entry
            first.release()
            with limits.take("net:a", "the third", wait=0):
                self.assertEqual(sorted(e["what"] for e in limits.holders("net:a")), ["the second", "the third"])
            second.release()
            self.assertEqual(limits.users(), [])

    def test_first_come_first_served(self):
        held = limits.take("one", "the holder", wait=0)
        order = []

        def later(name: str, delay: float):
            threading.Event().wait(delay)
            with limits.take("one", name, wait=5):
                order.append(name)
                threading.Event().wait(0.05)

        threads = [
            threading.Thread(target=later, args=("early", 0.0)),
            threading.Thread(target=later, args=("late", 0.1)),
        ]
        for t in threads:
            t.start()
        threading.Event().wait(0.3)
        self.assertEqual([e["what"] for e in limits.users() if e["state"] == "waits"], ["early", "late"])
        held.release()
        for t in threads:
            t.join(10)
        self.assertEqual(order, ["early", "late"])

    def test_a_holder_whose_process_is_gone_is_dropped(self):
        path = config.DATA_DIR / "rebuildable" / "limits.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                [
                    {
                        "id": "x",
                        "pid": 999_999_999,
                        "run": None,
                        "name": "one",
                        "what": "a dead one",
                        "state": "holds",
                        "since": 0,
                    }
                ]
            ),
            encoding="utf-8",
        )
        with mock.patch("kept.core.processes.running", return_value=False):  # what limits asks (lean core 9)
            limits.take("one", "the living", wait=0).release()

    def test_a_process_started_after_a_lease_is_not_its_holder(self):
        """Windows gives a process's number again: a dead run's lease held Telegram's session for two days under
        Steam's number (2027-01-01). The holder is the process only if it started before it held."""
        import subprocess
        import time

        from kept.core import processes

        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            time.sleep(0.5)
            self.assertTrue(processes.running(child.pid))
            self.assertTrue(processes.running(child.pid, time.time()))  # started before now: it holds
            self.assertFalse(processes.running(child.pid, time.time() - 3600))  # started after: another process
            lease = {"id": "a", "name": "one", "what": "a dead run", "state": "holds", "mode": "write"}
            path = config.DATA_DIR / "scratch" / "limits.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps([{**lease, "pid": child.pid, "since": time.time() - 3600}]), encoding="utf-8")
            limits.take("one", "the living", wait=0).release()  # the old lease is not the child's
            path.write_text(json.dumps([{**lease, "pid": child.pid, "since": time.time()}]), encoding="utf-8")
            with self.assertRaises(limits.Busy):
                limits.take("one", "another", wait=0)  # the child's own lease: it holds
        finally:
            child.kill()
            child.wait(10)

    def test_running_jobs_hold_their_names_once_and_not_against_themselves(self):
        db = archive.connect()
        try:
            run = jobs.record_start(db, jobs.JOBS["sync"], ["kept"], "test", pid=os.getpid())
        finally:
            db.close()
        self.assertEqual([h["what"] for h in limits.holders("source:telegram")], [f"run {run} (Sync)"])
        with self.assertRaises(limits.Busy) as caught:
            limits.take("source:telegram", "a mirror Test", wait=0)
        self.assertIn(f"run {run} (Sync) holds", str(caught.exception))
        db = archive.connect()
        try:
            self.assertIn("holds Telegram's session", jobs._busy(db, jobs.JOBS["links"]))  # before it takes it
            with mock.patch.dict(os.environ, {limits.RUN_ENV: str(run)}):  # the run's own process takes it
                with limits.take("source:telegram", f"run {run}", wait=0):
                    self.assertEqual(len(limits.holders("source:telegram")), 1)  # counted once
                    self.assertIn("holds Telegram's session", jobs._busy(db, jobs.JOBS["links"]))
            # it let go (Telegram's part done, its offline steps going on): it holds it no more (D150)
            self.assertEqual(limits.holders("source:telegram"), [])
            self.assertEqual(jobs._busy(db, jobs.JOBS["links"]), "")
            self.assertEqual(limits.users(), [])  # the mark that it let go is not a user
        finally:
            db.close()

    @staticmethod
    def as_run(run: int, name: str, what: str, mode: str = limits.WRITE, wait: float = 0):
        """`name` taken by another job's run (a test's takes share one process: a run apiece tells them apart)."""
        with mock.patch.object(limits, "_run", return_value=run):
            return limits.take(name, what, wait=wait, mode=mode)

    def test_readers_share_a_writer_is_alone_and_waits_for_them(self):
        # D150: "let's distinguish read and write locks"
        first = self.as_run(1, "chat:1", "run 1 (reading text in pictures)", limits.READ)
        second = self.as_run(2, "chat:1", "run 2 (transcribing)", limits.READ)  # readers share
        with self.assertRaises(limits.Busy) as caught:
            self.as_run(3, "chat:1", "run 3 (syncing)")
        self.assertIn("holds chat:1 (reading it)", str(caught.exception))
        first.release()
        second.release()
        with self.as_run(3, "chat:1", "run 3 (syncing)"):
            with self.assertRaises(limits.Busy) as caught:
                self.as_run(1, "chat:1", "run 1 (reading text in pictures)", limits.READ)
            self.assertIn("run 3 (syncing) holds chat:1", str(caught.exception))
            with self.as_run(1, "chat:2", "run 1 (reading text in pictures)", limits.READ):
                pass  # another chat: free
        with self.assertRaises(ValueError):
            limits.take("chat:1", "someone", wait=0, mode="peek")

    def test_a_reader_waits_behind_a_writer_waiting_ahead(self):
        reader = self.as_run(1, "index", "a reader", limits.READ)
        took = []
        writer = threading.Thread(target=lambda: took.append(self.as_run(2, "index", "a writer", wait=5)))
        writer.start()
        threading.Event().wait(0.3)
        with self.assertRaises(limits.Busy) as caught:  # a writer waits ahead: a new reader does not pass it
            self.as_run(3, "index", "a second reader", limits.READ)
        self.assertIn("a writer is ahead for index", str(caught.exception))
        reader.release()
        writer.join(10)
        self.assertEqual(len(took), 1)
        took[0].release()

    def test_one_run_reads_what_it_writes_but_never_writes_it_twice(self):
        with mock.patch.dict(os.environ, {limits.RUN_ENV: "7"}):
            with limits.take("chat:1", "run 7 (syncing)", wait=0):
                with limits.take("chat:1", "run 7 (reading text in pictures)", wait=0, mode=limits.READ):
                    pass  # its steps read what its downloads store
                with self.assertRaises(limits.Busy):
                    limits.take("chat:1", "run 7 (a second sync)", wait=0)
        with limits.take("chat:1", "kept telegram sync", wait=0):  # outside a job: one process
            with limits.take("chat:1", "kept telegram sync (transcribing)", wait=0, mode=limits.READ):
                pass

    def test_an_action_holding_a_name_queues_the_jobs_that_need_it(self):
        db = archive.connect()
        try:
            with limits.take("source:telegram", "the login on the Secrets page", wait=0):
                self.assertIn("the login on the Secrets page", jobs._busy(db, jobs.JOBS["sync"]))
            self.assertEqual(jobs._busy(db, jobs.JOBS["sync"]), "")
        finally:
            db.close()

    def test_telegrams_session_takes_its_turn_until_closed(self):
        from kept.sources.telegram import session

        class Td:
            def send(self, request):
                pass

            def receive(self, timeout=0):
                return None

        with mock.patch.object(session, "_open", return_value=Td()):
            td = session.open_session(secrets=object(), who="a test")
            self.assertEqual([e["what"] for e in limits.users()], ["a test"])
            with self.assertRaises(limits.Busy):
                session.open_session(secrets=object(), who="a second one")  # one session: refused in time
            session.close(td)
            self.assertEqual(limits.users(), [])
        with mock.patch.object(session, "_open", side_effect=RuntimeError("no network")):
            with self.assertRaises(RuntimeError):
                session.open_session(secrets=object(), who="a failing one")
            self.assertEqual(limits.users(), [])  # a session that did not open holds nothing


class BusyTest(unittest.TestCase):
    def test_the_background_run_skips_telegram_when_its_session_stays_taken(self):
        from kept.runs import mend

        said = []
        busy = mock.Mock(side_effect=limits.Busy("run 7 (Sync) holds source:telegram"))
        with mock.patch.object(registry, "service", return_value=busy):
            mend._telegram(None, None, {"messages": [1], "links": [], "downloads": []}, said.append, lambda own: [])
        self.assertEqual(said, ["Telegram's part skipped: run 7 (Sync) holds source:telegram"])

    def test_a_command_says_who_holds_what_it_needs(self):
        import io
        from contextlib import redirect_stdout

        import kept.__main__ as entry
        from kept.cli import tree

        out = io.StringIO()
        with (
            mock.patch.object(tree, "dispatch", side_effect=limits.Busy("run 7 (Sync) holds source:telegram")),
            redirect_stdout(out),
        ):
            self.assertEqual(entry._dispatch(["kept", "telegram", "whoami"]), 5)
        self.assertIn("Not started: run 7 (Sync) holds source:telegram", out.getvalue())


if __name__ == "__main__":
    unittest.main()
