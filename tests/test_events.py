"""The event bus between kept's processes (Q315, Q316, D262): posted into a small SQLite file, read by serve and handed
to its handlers and to the pages' stream (/api/events), a page coming back getting what it missed or a gap. Made-up
events only."""

import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, events
from kept.store import archive
from kept.viewer import live, viewer


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.got = []
        self.stop = events.EVENTS.subscribe("kept/*", self.got.append)

    def tearDown(self):
        self.stop()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_posted_then_handed_on_by_serve(self):
        reader = events.Reader()
        db = events._open()
        self.assertEqual(reader.look(db), 0)  # nothing yet
        first = events.post("kept/chat/changed", chat=7, what="hidden")
        events.post("kept/run/ended", run=3, exit_code=0)
        self.assertEqual(reader.look(db), 2)
        self.assertEqual(reader.look(db), 0)  # told once
        db.close()
        self.assertEqual([(e.topic, e.properties.get("chat")) for e in self.got],
                         [("kept/chat/changed", 7), ("kept/run/ended", None)])  # fmt: skip
        self.assertEqual(self.got[0].properties[events.ID], first)
        self.assertTrue(self.got[0].properties[events.AT].endswith("Z"))

    def test_a_number_is_never_given_twice(self):
        first = events.post("kept/chat/changed", chat=7)
        db = events._open()
        db.execute("DELETE FROM events")  # the trim took everything
        db.close()
        self.assertGreater(events.post("kept/chat/changed", chat=8), first)
        self.assertEqual(events.bounds()[1], first + 1)

    def test_a_full_batch_is_read_again_at_once(self):
        with mock.patch.object(events, "BATCH", 2):
            reader, db = events.Reader(), events._open()  # from now
            for chat in range(5):
                events.post("kept/chat/changed", chat=chat)
            told = [reader.look(db), reader.look(db), reader.look(db), reader.look(db)]
            db.close()
        self.assertEqual(told, [2, 2, 1, 0])  # no new write between: data_version alone would have stopped at 2

    def test_a_failed_write_never_stops_the_poster(self):
        with mock.patch.object(events, "_open", side_effect=sqlite3.OperationalError("made-up: disk I/O error")):
            with self.assertLogs("kept.core.events", "WARNING"):
                self.assertIsNone(events.post("kept/chat/changed", chat=7))
        self.assertIsNotNone(events.post("kept/chat/changed", chat=7))  # and the next one is written

    def test_serve_tells_nothing_posted_before_it_started(self):
        events.post("kept/chat/changed", chat=7)
        reader, db = events.Reader(), events._open()
        self.assertEqual(reader.look(db), 0)
        db.close()

    def test_a_file_locked_while_opening_is_closed_and_opened_again(self):  # it held the file until collected
        class Locked:  # another process is setting the file up
            closed = False

            def execute(self, *args):
                raise sqlite3.OperationalError("database is locked")

            def close(self):
                self.closed = True

        locked, real = Locked(), sqlite3.connect
        answers = iter([locked])
        with mock.patch.object(
            events.sqlite3, "connect", side_effect=lambda *a, **k: next(answers, None) or real(*a, **k)
        ):
            db = events._open()
        db.close()
        self.assertTrue(locked.closed)

    def test_a_malformed_topic_is_a_mistake_said_at_once(self):
        with self.assertRaises(ValueError):
            events.post("kept//changed")

    def test_the_reader_stops_when_asked(self):
        reader = events.Reader()
        reader.start()
        try:
            events.post("kept/chat/changed", chat=7)
            deadline = time.monotonic() + 10
            while not self.got and time.monotonic() < deadline:
                time.sleep(0.05)
        finally:
            reader.stop()
        self.assertFalse(reader.is_alive())
        self.assertEqual(self.got[0].properties["chat"], 7)


class StreamTest(unittest.TestCase):
    """/api/events as a browser reads it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        archive.connect().close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.reader = live.start()

    def tearDown(self):
        live.stop(self.reader)
        self.server.shutdown()
        self.server.server_close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def listen(self, headers=None, query=""):
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", "/api/events" + query, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
        response = connection.getresponse()
        self.assertEqual(response.getheader("Content-Type"), "text/event-stream; charset=utf-8")
        return connection, response

    def read_event(self, response):
        """The next event: (id, data), pings and the retry line passed over."""
        lines = []
        while True:
            line = response.fp.readline().decode().rstrip("\n")
            if line:
                lines.append(line)
                continue
            fields = dict(item.split(": ", 1) for item in lines if not item.startswith(":") and ": " in item)
            lines = []
            if "data" in fields:
                return int(fields["id"]), json.loads(fields["data"])

    def test_a_page_hears_what_changed_then_comes_back_for_what_it_missed(self):
        before = events.post("kept/chat/changed", chat=1)
        connection, response = self.listen()
        number, hello = self.read_event(response)
        self.assertEqual((number, hello["topic"]), (before, live.HELLO))  # where the stream stands
        events.post("kept/chat/changed", chat=7, what="hidden")
        number, data = self.read_event(response)
        self.assertEqual((data["topic"], data["properties"]), ("kept/chat/changed", {"chat": 7, "what": "hidden"}))
        connection.close()
        events.post("kept/run/ended", run=3)  # while the page was away
        connection, response = self.listen({"Last-Event-ID": str(number)})
        self.assertEqual(self.read_event(response)[1]["topic"], "kept/run/ended")
        connection.close()

    def test_a_page_away_longer_than_what_is_kept_reads_everything_again(self):
        for chat in range(3):
            events.post("kept/chat/changed", chat=chat)
        db = events._open()
        db.execute("DELETE FROM events WHERE id < 3")  # trimmed
        db.close()
        connection, response = self.listen(query="?since=1")
        self.assertEqual(self.read_event(response)[1]["topic"], live.GAP)
        connection.close()

    def test_the_stream_ends_when_serve_stops(self):
        connection, response = self.listen()
        self.read_event(response)
        live.stop(None)
        self.assertEqual(response.fp.readline(), b"")  # closed, not left hanging
        connection.close()


class PostedWhereChangedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_a_run_tells_when_it_ends(self):
        from kept.runs import jobs

        run = self.db.execute(
            "INSERT INTO job_runs (job, argv, how, pid, started_at) VALUES ('sync', '[]', 'test', 1, 'now')"
        ).lastrowid
        self.db.commit()
        jobs.record_finish(self.db, run, 0)
        told = events.since(0)
        self.assertEqual([(e.topic, e.properties["run"], e.properties["exit_code"]) for e in told],
                         [("kept/run/ended", run, 0)])  # fmt: skip

    def test_a_command_changing_a_chat_tells_once_committed(self):
        import contextlib
        import io

        from kept.cli import tree

        self.db.execute("INSERT INTO chats VALUES (7, 'channel', 'Made-up channel', '[]', '{}', 'now')")
        self.db.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tree.dispatch(["chats", "star", "7"]), 0)
            self.assertEqual(tree.dispatch(["chats", "star", "12345"]), 1)  # refused: nothing changed, nothing told
        told = events.since(0)
        self.assertEqual([(e.topic, e.properties["chat"], e.properties["what"]) for e in told],
                         [("kept/chat/changed", 7, "kept chats star")])  # fmt: skip


if __name__ == "__main__":
    unittest.main()
