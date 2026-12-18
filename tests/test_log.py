"""The log masks secrets at any depth."""

import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core.log import redact  # noqa: E402
import logging  # noqa: E402
import tempfile  # noqa: E402
from kept.core import log  # noqa: E402


class RedactTest(unittest.TestCase):
    def test_masks_secret_fields_at_any_depth(self):
        request = {"@type": "setTdlibParameters", "api_id": 123, "api_hash": "ab" * 16,
                   "database_encryption_key": "c2VjcmV0", "nested": [{"phone_number": "+100", "code": "12345"}],
                   "use_test_dc": False}
        masked = redact(request)
        self.assertEqual(masked["api_hash"], "***")
        self.assertEqual(masked["api_id"], "***")
        self.assertEqual(masked["database_encryption_key"], "***")
        self.assertEqual(masked["nested"][0], {"phone_number": "***", "code": "***"})
        self.assertEqual(masked["use_test_dc"], False)
        self.assertEqual(request["api_hash"], "ab" * 16, "the original must not change")


class LiveLineTest(unittest.TestCase):
    def emit(self, handler, message, live=False):
        import logging
        record = logging.LogRecord("kept.progress", logging.INFO, __file__, 1, message, None, None)
        if live:
            record.live = True
        handler.emit(record)

    def make(self, tty: bool):
        import io
        from kept.core import log

        class Stream(io.StringIO):
            def isatty(self):
                return tty

        handler = log._ConsoleHandler()
        handler.setStream(Stream())
        handler.setFormatter(log._ConsoleFormatter())
        return handler

    def test_terminal_rewrites_progress_in_place(self):
        handler = self.make(tty=True)
        self.emit(handler, "10 messages", live=True)
        self.emit(handler, "20 messages", live=True)
        self.emit(handler, "done: 20 messages")
        out = handler.stream.getvalue()
        self.assertEqual(out.count("\n"), 2)              # the live line ended once, then the final line
        self.assertIn("\r", out)
        self.assertTrue(out.rstrip("\n").endswith("done: 20 messages"))

    def test_spinner_turns_on_its_own_and_stops_with_the_line(self):
        import time
        handler = self.make(tty=True)
        handler.TURN_SECONDS = 0.01
        self.emit(handler, "working", live=True)
        time.sleep(0.2)
        turned = handler.stream.getvalue().count("\r")
        self.assertGreater(turned, 3)                       # redrawn by the spinner thread, not by new records
        self.emit(handler, "done")
        time.sleep(0.05)
        settled = handler.stream.getvalue()
        time.sleep(0.05)
        self.assertEqual(handler.stream.getvalue(), settled)  # stopped with the line
        self.assertTrue(settled.endswith("done\n"))

    def test_live_line_fits_the_terminal_without_timestamp(self):
        import shutil
        from unittest import mock
        handler = self.make(tty=True)
        with mock.patch.object(shutil, "get_terminal_size", return_value=__import__("os").terminal_size((40, 20))):
            self.emit(handler, "x" * 100, live=True)
            self.emit(handler, "short", live=True)
        lines = handler.stream.getvalue().split(chr(13))[1:]
        self.assertTrue(all(len(line) <= 38 for line in lines), [len(l) for l in lines])  # 40 columns - 2
        self.assertTrue(lines[0].endswith("…"))
        self.assertTrue(lines[1].startswith(handler._frames()[2] + " short"))           # no timestamp
        self.assertEqual(len(lines[1]), len(lines[0]))                                   # blanks the longer line

    def test_redirected_output_keeps_every_line(self):
        handler = self.make(tty=False)
        self.emit(handler, "10 messages", live=True)
        self.emit(handler, "20 messages", live=True)
        self.assertEqual(handler.stream.getvalue().count("\n"), 2)
        self.assertNotIn("\r", handler.stream.getvalue())


class ThinLiveRecordsTest(unittest.TestCase):
    def test_file_keeps_one_live_update_per_ten_seconds_and_every_other_record(self):
        import logging
        from kept.core import log
        thin = log._ThinLiveRecords()

        def record(t, live):
            r = logging.LogRecord("kept.progress", logging.INFO, __file__, 1, "x", None, None)
            r.created = t
            if live:
                r.live = True
            return r
        kept = [t for t in range(0, 25) if thin.filter(record(1000.0 + t, live=True))]
        self.assertEqual(kept, [0, 10, 20])
        self.assertTrue(thin.filter(record(1001.0, live=False)))


class SetupTest(unittest.TestCase):
    def test_setup_adds_real_handlers_despite_the_package_null_handler(self):
        import logging
        import tempfile
        from kept.core import log
        saved = (log.LOG_DIR, log.LOG_FILE, list(log.logger.handlers), log.TDLIB_LOG_FILE)
        with tempfile.TemporaryDirectory() as tmp:
            # the folder as the data folder says when setup runs (a data move at the start came after the import)
            moved = mock.patch.object(log.config, "logs_dir", return_value=Path(tmp))
            moved.start()
            log.logger.handlers = [logging.NullHandler()]
            try:
                log.setup("DEBUG", "CRITICAL")
                self.assertEqual((log.LOG_DIR, log.LOG_FILE), (Path(tmp), Path(tmp) / "kept.log"))
                log.logger.info("hello")
                import threading

                def breaks():
                    raise RuntimeError("made-up")
                thread = threading.Thread(target=breaks, name="made-up-thread")
                thread.start()
                thread.join()                                       # its traceback in the log, not only on stderr
                self.assertTrue((Path(tmp) / log.CRASH_FILE_NAME).exists())  # where a native crash would go
                kinds = {type(h).__name__ for h in log.logger.handlers}
                self.assertIn("_SharedRotatingFileHandler", kinds)
                for h in log.logger.handlers:
                    h.flush()
                written = log.LOG_FILE.read_text(encoding="utf-8")
                self.assertIn("hello", written)
                self.assertIn("made-up-thread stopped: made-up", written)
                self.assertIn("Traceback", written)
            finally:
                import faulthandler
                import threading
                faulthandler.disable()
                threading.excepthook = threading.__excepthook__
                if log._crash_file is not None:
                    log._crash_file.close()
                    log._crash_file = None
                for h in log.logger.handlers:
                    h.close()
                moved.stop()
                log.LOG_DIR, log.LOG_FILE, log.TDLIB_LOG_FILE = saved[0], saved[1], saved[3]
                log.logger.handlers = saved[2]



class SharedRotationTest(unittest.TestCase):
    def test_rotation_refused_by_another_process_keeps_writing(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            handler = log._SharedRotatingFileHandler(Path(tmp) / "t.log", maxBytes=10, backupCount=2, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(message)s"))
            refused = PermissionError(32, "the file is used by another process")
            with mock.patch.object(handler, "rotate", side_effect=refused), \
                    mock.patch.object(handler, "handleError") as error:
                for n in range(3):
                    handler.emit(logging.LogRecord("t", logging.INFO, __file__, 1, f"line {n} long enough", None, None))
            handler.close()
            error.assert_not_called()
            self.assertEqual((Path(tmp) / "t.log").read_text(encoding="utf-8").count("long enough"), 3)
            self.assertGreater(handler.retry_at, 0)


if __name__ == "__main__":
    unittest.main()
