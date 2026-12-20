"""The publishing script's checks (scripts/publish.py): a release only from pushed master, a new SemVer version with
notes, and a description carrying the zip's SHA-256. No git, no GitHub: their answers are made up here."""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import publish


def fake_git(**answers):
    """git as a dict: the first words of a command -> its output."""
    defaults = {
        "rev-parse --abbrev-ref": "master",
        "status": "",
        "fetch": "",
        "rev-parse HEAD": "abc1234full",
        "rev-parse origin/master": "abc1234full",
        "tag --list": "",
        "ls-remote": "",
        "rev-parse --short=7": "abc1234",
    }
    defaults.update(answers)

    def git(*args, check=True):
        for key in sorted(defaults, key=len, reverse=True):
            if " ".join(args).startswith(key):
                return defaults[key]
        raise AssertionError(f"unexpected git {args}")

    return git


class PublishTest(unittest.TestCase):
    def test_a_release_comes_from_pushed_master_with_a_new_tag(self):
        self.assertEqual(publish.check_repository("1.0.0", fake_git()), "abc1234")
        refused = {
            "on feature: releases are made from master": {"rev-parse --abbrev-ref": "feature"},
            "uncommitted changes": {"status": " M README.md"},
            "push it first": {"rev-parse origin/master": "older"},
            "v1.0.0 exists": {"ls-remote": "abc refs/tags/v1.0.0"},
        }
        for said, answers in refused.items():
            with self.subTest(said), self.assertRaises(publish.Refused) as caught:
                publish.check_repository("1.0.0", fake_git(**answers))
            self.assertIn(said, str(caught.exception))

    def test_the_version_must_be_semver_and_newer(self):
        publish.check_version("1.0.0", None)  # nothing published yet
        publish.check_version("1.0.1", "1.0.0")
        publish.check_version("1.1.0-rc.1", "1.0.0")
        for version, latest in (("1.0.0", "1.0.0"), ("1.0.0-rc.1", "1.0.0"), ("0.9.0", "1.0.0"), ("one", None)):
            with self.subTest(version), self.assertRaises(publish.Refused):
                publish.check_version(version, latest)

    def test_the_description_carries_the_zips_sha256(self):
        text = publish.description("What changed.\n", "kept-1.0.0-abc1234-win64.zip", "ab" * 32)
        self.assertTrue(text.startswith("What changed.\n\n## Checksum"))
        self.assertIn("SHA-256: `" + "ab" * 32 + "`", text)
        self.assertIn("Get-FileHash kept-1.0.0-abc1234-win64.zip", text)
        self.assertEqual(publish.digest_of(text), "ab" * 32)

    def test_notes_are_required_and_prereleases_are_marked(self):
        with (
            mock.patch.object(publish, "NOTES", ROOT / "tests" / "no-such-folder"),
            self.assertRaises(publish.Refused) as caught,
        ):
            publish.check_notes("9.9.9")
        self.assertIn("no release notes", str(caught.exception))
        self.assertTrue(publish.check_notes("1.0.0").strip())  # the first release's notes are in the repository
        self.assertTrue(publish.is_prerelease("1.1.0-rc.1"))
        self.assertFalse(publish.is_prerelease("1.1.0+20261218.abc1234"))
        self.assertEqual(publish.zip_name("1.0.0", "abc1234"), "kept-1.0.0-abc1234-win64.zip")

    def test_ci_publishes_only_this_versions_tag_and_this_commits_zip(self):  # D178: "release should be on tag"
        version = publish.build.version()
        good = Path(publish.zip_name(version, "abc1234"))
        made = []
        with (
            mock.patch.object(publish, "check_notes", return_value="What changed."),
            mock.patch.object(publish, "sha256", return_value="0" * 64),
            mock.patch.object(publish, "release", side_effect=lambda *a, **k: made.append(a) or "https://example.com"),
            mock.patch.object(publish, "say"),
        ):
            self.assertEqual(publish.ci_release(good, "v0.0.0-made-up", "abc1234ffff"), 1)  # another version's tag
            self.assertEqual(publish.ci_release(Path("kept-x.zip"), f"v{version}", "abc1234ffff"), 1)  # not its zip
            self.assertEqual(made, [])
            self.assertEqual(publish.ci_release(good, f"v{version}", "abc1234ffff"), 0)
        self.assertEqual(made[0][0], version)
        self.assertIn("SHA-256: `" + "0" * 64, made[0][2])  # the description as from here


if __name__ == "__main__":
    unittest.main()
