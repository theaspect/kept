"""Outside requests: each one logged with its answer, size and time; nothing really leaves the machine here."""

import io
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import web


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class WebTest(unittest.TestCase):
    def test_an_answer_is_logged_with_its_size(self):
        with (
            mock.patch("urllib.request.urlopen", return_value=FakeResponse(b"x" * 2048)),
            self.assertLogs("kept.web", "DEBUG") as logs,
        ):
            body = web.get("https://api.example.com/2/thread/1111", {}, "FxEmbed")
        self.assertEqual(len(body), 2048)
        self.assertRegex(
            logs.output[0],
            r"FxEmbed: GET https://api\.example\.com/2/thread/1111 answered 200, "
            r"2(\.0)? KB in \d+ ms",
        )

    def test_a_refusal_is_logged_and_passed_on(self):
        refusal = urllib.error.HTTPError("https://api.example.com/x", 429, "Too Many Requests", None, None)
        with (
            mock.patch("urllib.request.urlopen", side_effect=refusal),
            self.assertLogs("kept.web", "DEBUG") as logs,
            self.assertRaises(urllib.error.HTTPError),
        ):
            web.get("https://api.example.com/x", {}, "FxEmbed")
        self.assertIn("answered 429 Too Many Requests", logs.output[0])


if __name__ == "__main__":
    unittest.main()
