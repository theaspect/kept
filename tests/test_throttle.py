"""Throttle: rate, per-site delays and Telegram flood waits, on a fake clock (no real waiting)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import throttle  # noqa: E402
from kept.core.settings import ThrottleSettings  # noqa: E402
from kept.sources.telegram.tdjson import TdError  # noqa: E402


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeTd:
    def __init__(self, failures: list[TdError]):
        self.failures = list(failures)
        self.calls = 0

    def request(self, request, **options):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return {"@type": "ok"}


class ThrottleTest(unittest.TestCase):
    def make(self, **rules):
        self.fake = FakeClock()
        return throttle.Throttle(ThrottleSettings(**rules), clock=self.fake.clock, sleep=self.fake.sleep)

    def test_telegram_rate_spaces_requests(self):
        t = self.make(telegram_requests_per_second=4.0)
        for _ in range(5):
            t.before_telegram()
        self.assertAlmostEqual(self.fake.now, 1.0)  # 4 gaps of 0.25 s

    def test_web_delay_is_per_host(self):
        t = self.make(web_min_delay_seconds=3.0)
        t.before_web("https://api.fxtwitter.com/status/1")
        t.before_web("https://example.com/page")          # another host: no wait
        self.assertEqual(self.fake.now, 0.0)
        t.before_web("https://api.fxtwitter.com/status/2")
        self.assertAlmostEqual(self.fake.now, 3.0)

    def test_flood_wait_is_honoured_then_retried(self):
        t = self.make(telegram_requests_per_second=1000.0)
        td = FakeTd([TdError(429, "Too Many Requests: retry after 7")])
        self.assertEqual(t.request(td, {"@type": "getChatHistory"}), {"@type": "ok"})
        self.assertEqual(td.calls, 2)
        self.assertGreaterEqual(self.fake.now, 7.5)

    def test_too_long_flood_wait_stops_the_run(self):
        t = self.make(max_flood_wait_seconds=60)
        td = FakeTd([TdError(429, "Too Many Requests: retry after 3600")])
        with self.assertRaises(throttle.FloodWaitTooLong):
            t.request(td, {"@type": "getChatHistory"})
        self.assertEqual(td.calls, 1)
        self.assertLess(self.fake.now, 60)

    def test_example_settings_match_the_defaults(self):
        from kept.core import settings
        saved = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = Path(__file__).resolve().parents[1] / "settings.example.toml"
        try:
            self.assertEqual(settings.load(with_page=False), settings.Settings())  # the file alone, not this PC's archive
        finally:
            settings.SETTINGS_FILE = saved

    def test_other_errors_are_not_retried(self):
        t = self.make()
        td = FakeTd([TdError(400, "MESSAGE_ID_INVALID")])
        with self.assertRaises(TdError):
            t.request(td, {"@type": "getMessage"})
        self.assertEqual(td.calls, 1)


if __name__ == "__main__":
    unittest.main()
