"""X threads through FxEmbed's API: once per post, paced, backing off when the service is busy. No network: the
API is faked."""

import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import LinkSettings, ThrottleSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import (
    links,
    raw_messages,
)
from kept.sources.telegram.tdjson import TdError
from kept.sources.x import threads, translations
from kept.store import archive


def post(post_id, screen_name, text, at):
    return {
        "type": "status",
        "id": post_id,
        "url": f"https://x.com/{screen_name}/status/{post_id}",
        "text": text,
        "created_timestamp": at,
        "author": {"name": screen_name.title(), "screen_name": screen_name},
        "media": {"photos": [], "videos": []},
        "replying_to": None,
    }


class FakeTd:
    def __init__(self):
        self.asked = []

    def request(self, request, timeout=None, expected_errors=frozenset()):
        self.asked.append(request["text"]["text"])
        raise TdError(404, "Not Found")  # no preview: the thread still shows each post's text


def message(message_id, url):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messageText",
            "text": {
                "@type": "formattedText",
                "text": url,
                "entities": [
                    {"@type": "textEntity", "offset": 0, "length": len(url), "type": {"@type": "textEntityTypeUrl"}}
                ],
            },
        },
    }


class ThreadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.td = FakeTd()
        self.waits = []
        self.throttle = Throttle(ThrottleSettings(), clock=lambda: 0.0, sleep=self.waits.append)
        self.answers = {}
        self.calls = []

        def fake_get(url):
            self.calls.append(url)
            answer = self.answers[url]
            if isinstance(answer, Exception):
                raise answer
            return answer

        patcher = mock.patch.object(threads, "_get_json", side_effect=fake_get)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def capture(self, message_id, url, **options):
        m = message(message_id, url)
        raw_messages.record(self.db, m, "history")
        return links.capture(self.td, self.db, m, self.throttle, options=LinkSettings(translations=(), **options))

    def thread_rows(self):
        return [tuple(r) for r in self.db.execute("SELECT url, status FROM link_captures WHERE kind = 'thread'")]

    def test_post_ids_of_x_links(self):
        self.assertEqual(threads.post_id("https://x.com/someone/status/1111?s=52"), "1111")
        self.assertEqual(threads.post_id("https://fxtwitter.com/someone/status/2222/ru"), "2222")
        self.assertIsNone(threads.post_id("https://example.com/someone/status/3333"))
        self.assertIsNone(threads.post_id("https://x.com/someone"))
        # a Thread Reader page unrolls the thread of the post it names (D097)
        self.assertEqual(
            threads.post_id("https://threadreaderapp.com/thread/1111111111111111111.html"), "1111111111111111111"
        )
        self.assertIsNone(threads.post_id("https://threadreaderapp.com/user/someone"))

    def test_a_thread_keeps_the_authors_own_posts_once(self):
        api = threads.API.format(id="1111")
        self.answers[api] = {
            "code": 200,
            "status": post("1111", "someone", "1/3 the start", 100),
            "thread": [
                post("1112", "someone", "2/3 more", 200),
                post("9999", "other", "a stranger's reply", 150),
                post("1113", "someone", "3/3 the end", 300),
            ],
        }
        self.capture(1 << 20, "https://x.com/someone/status/1111")
        self.assertEqual(self.thread_rows(), [(api, "ok")])
        from kept.store import captures

        logged = self.db.execute("SELECT * FROM link_captures WHERE kind = 'thread'")
        raw = json.loads(captures.answers(self.db, logged)[0]["raw"])  # the post page's thread (D252)
        self.assertEqual([p["id"] for p in raw["posts"]], ["1111", "1112", "1113"])  # oldest first, no stranger
        self.assertEqual(
            self.td.asked[-2:],
            [
                "https://fixupx.com/someone/status/1112",  # media through Telegram
                "https://fixupx.com/someone/status/1113",
            ],
        )
        self.capture(2 << 20, "https://x.com/someone/status/1111")
        self.assertEqual(self.calls, [api])  # asked once, ever
        self.assertEqual(self.throttle.web_calls[threads.HOST], 1)

    def test_a_deleted_post_is_not_asked_again(self):
        api = threads.API.format(id="2222")
        self.answers[api] = urllib.error.HTTPError(api, 404, "Not Found", {}, io.BytesIO())
        self.capture(1 << 20, "https://x.com/someone/status/2222")
        self.capture(2 << 20, "https://x.com/someone/status/2222")
        self.assertEqual(self.thread_rows(), [(api, "unavailable")])
        self.assertEqual(self.calls, [api])

    def test_a_busy_service_is_left_alone_for_the_run(self):
        first, _second = threads.API.format(id="3333"), threads.API.format(id="4444")
        self.answers[first] = urllib.error.HTTPError(
            first, 429, "Too Many Requests", {"Retry-After": "600"}, io.BytesIO()
        )
        self.capture(1 << 20, "https://x.com/someone/status/3333")
        self.capture(2 << 20, "https://x.com/someone/status/4444")
        self.assertEqual(self.calls, [first])  # a long wait asked: no more calls this run
        self.assertEqual(self.thread_rows(), [(first, "error")])  # retried on a later run
        self.assertIn(threads.HOST, self.throttle.web_blocked)

    def test_a_short_wait_is_honoured_once(self):
        api = threads.API.format(id="5555")
        busy = urllib.error.HTTPError(api, 429, "Too Many Requests", {"Retry-After": "2"}, io.BytesIO())
        answers = iter([busy, {"code": 200, "status": post("5555", "someone", "alone", 100)}])

        def fake_get(url):
            self.calls.append(url)
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.object(threads, "_get_json", side_effect=fake_get), mock.patch.object(threads.time, "sleep"):
            self.capture(1 << 20, "https://x.com/someone/status/5555")
        self.assertEqual(self.thread_rows(), [(api, "ok")])  # a single post: no thread, settled
        self.assertEqual(len(self.calls), 2)

    def test_xs_language_decides_the_translation(self):
        api = threads.API.format(id="8888")
        answer = post("8888", "someone", "an English post", 100)
        answer["lang"] = "ru"  # X says Russian: no translation asked
        self.answers[api] = {"code": 200, "status": answer}
        self.capture(1 << 20, "https://x.com/someone/status/8888")
        self.assertEqual(threads.language_of(self.db, "https://x.com/someone/status/8888"), "ru")
        self.assertFalse(translations.needs_translation(self.db, {}, "https://x.com/someone/status/8888", "ru"))
        self.assertTrue(translations.needs_translation(self.db, {}, "https://x.com/someone/status/8888", "en"))

    def test_the_switch(self):
        self.capture(1 << 20, "https://x.com/someone/status/6666", x_threads=False)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
