"""Checking for a newer kept (D123): GitHub's newest release compared by Semantic Versioning, its zip proposed; asked
only when the user asks, and a failure said in words. No network: GitHub's answer is made up here."""

import io
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import build, updates


def release(tag: str, zip_name: str | None = "kept-9.0.0-abc1234-win64.zip") -> dict:
    assets = [{"name": "notes.txt", "size": 1}] + (
        [{"name": zip_name, "size": 64_000_000, "browser_download_url": "https://example.com/" + zip_name}]
        if zip_name
        else []
    )
    return {
        "tag_name": tag,
        "html_url": "https://example.com/release",
        "published_at": "2027-01-02T03:04:05Z",
        "body": "Made-up notes.",
        "assets": assets,
    }


class UpdatesTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(build, "version", return_value="1.0.0")
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_newer_release_is_proposed_with_its_zip(self):
        found = updates.check(lambda: release("v1.0.1"))
        self.assertTrue(found["newer"])
        self.assertEqual((found["latest"], found["published"]), ("1.0.1", "2027-01-02"))
        self.assertEqual(found["asset"]["name"], "kept-9.0.0-abc1234-win64.zip")  # the zip, not the other asset
        self.assertEqual(found["said"], "kept 1.0.1 is available (you have 1.0.0)")

    def test_the_same_or_an_older_release_is_not(self):
        self.assertFalse(updates.check(lambda: release("v1.0.0"))["newer"])
        self.assertEqual(updates.check(lambda: release("v1.0.0"))["said"], "kept 1.0.0 is the newest")
        older = updates.check(lambda: release("v0.9.0"))
        self.assertFalse(older["newer"])
        self.assertIn("the newest published is 0.9.0", older["said"])
        self.assertFalse(updates.check(lambda: release("v1.0.0-rc.1"))["newer"])  # a pre-release ranks below

    def test_nothing_published_yet(self):
        found = updates.check(lambda: None)
        self.assertEqual((found["latest"], found["newer"]), (None, False))
        self.assertIn("no release is published yet", found["said"])

    def test_a_tag_that_is_no_version_is_refused(self):
        with self.assertRaises(updates.CheckFailed):
            updates.check(lambda: release("nightly"))

    def test_github_s_limits_and_absence_are_said_in_words(self):
        def failing(code):
            return mock.patch(
                "urllib.request.urlopen",
                side_effect=urllib.error.HTTPError(updates.LATEST, code, "made-up", {}, io.BytesIO(b"")),
            )

        with failing(404):
            self.assertIsNone(updates._ask())
        with failing(403), self.assertRaises(updates.CheckFailed) as caught:
            updates._ask()
        self.assertIn("try again in an hour", str(caught.exception))
        with (
            mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")),
            self.assertRaises(updates.CheckFailed),
        ):
            updates._ask()

    def test_the_command_says_what_to_download_and_how(self):
        out = io.StringIO()
        with mock.patch.object(updates, "_ask", return_value=release("v2.0.0")), redirect_stdout(out):
            self.assertEqual(updates.command([]), 0)
        self.assertIn("Download: kept-9.0.0-abc1234-win64.zip (64.0 MB)", out.getvalue())
        self.assertIn("To update:", out.getvalue())
        out = io.StringIO()
        with (
            mock.patch.object(updates, "_ask", side_effect=updates.CheckFailed("GitHub could not be reached")),
            redirect_stdout(out),
        ):
            self.assertEqual(updates.command([]), 1)
        self.assertIn("Not checked: GitHub could not be reached.", out.getvalue())


if __name__ == "__main__":
    unittest.main()
