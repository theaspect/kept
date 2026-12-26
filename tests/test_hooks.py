"""The privacy hooks (D221) with a real git, in a made-up repository: made-up private words, no archive, an
isolated git configuration. A commit or a push holding a word is stopped (its lines, its file names, its message,
a commit made with --no-verify at the push), so is an address that isn't GitHub's noreply one; a verdict lets one
through; without the list nothing passes."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOREPLY = "someone@users.noreply.github.com"
WORDS = """words = ['\\bzorblaxian\\b', 'quuxcorp\\.example']

[[allowed]]
match = "zorblaxian"
repository = "made-up"
path = "docs/allowed.md"
reason = "a made-up verdict for one file"
"""


@unittest.skipUnless(shutil.which("git"), "needs git")
class HooksTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.repo = base / "made-up"
        (self.repo / "scripts" / "hooks").mkdir(parents=True)
        shutil.copy(ROOT / "scripts" / "privacy_scan.py", self.repo / "scripts")
        for hook in ("pre-commit", "commit-msg", "pre-push"):
            shutil.copy(ROOT / "scripts" / "hooks" / hook, self.repo / "scripts" / "hooks")
        self.words = base / "private-words.toml"
        self.words.write_text(WORDS, encoding="utf-8")
        (base / "gitconfig").write_text("", encoding="utf-8")
        self.env = {
            **os.environ,
            "PRIVATE_WORDS": str(self.words),
            "PRIVACY_ARCHIVES": "",  # no archive: the list alone
            "GIT_CONFIG_GLOBAL": str(base / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Someone")
        self.git("config", "user.email", NOREPLY)
        self.git("config", "core.hooksPath", "scripts/hooks")
        remote = base / "github" / "made-up.git"  # a verdict's repository is the origin's name, as on GitHub
        self.git("init", "--quiet", "--bare", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.commit("README.md", "a made-up project\n", "Start")  # the hooks' own files, as a real clone has them

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True, encoding="utf-8", check=check
        )

    def commit(self, path: str, text: str, message: str, *extra: str) -> subprocess.CompletedProcess:
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        return self.git("commit", "--quiet", "-m", message, *extra, check=False)

    def test_a_clean_commit_and_push_pass(self):
        self.assertEqual(self.commit("notes.md", "nothing private here\n", "Add notes").returncode, 0)
        self.assertEqual(self.git("push", "--quiet", "origin", "main", check=False).returncode, 0)

    def test_a_private_word_in_a_line_stops_the_commit(self):
        done = self.commit("notes.md", "met the Zorblaxian team\n", "Add notes")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("zorblaxian", done.stdout + done.stderr)

    def test_a_private_word_in_a_file_name_stops_the_commit(self):
        done = self.commit("quuxcorp.example/plan.md", "plain words\n", "Add a plan")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("quuxcorp.example", done.stdout + done.stderr)

    def test_a_private_word_in_the_message_stops_the_commit(self):
        done = self.commit("notes.md", "plain words\n", "Notes for zorblaxian")
        self.assertNotEqual(done.returncode, 0)

    def test_an_address_that_is_not_noreply_stops_the_commit(self):
        self.git("config", "user.email", "someone@example.com")
        done = self.commit("notes.md", "plain words\n", "Add notes")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("someone@example.com", done.stdout + done.stderr)

    def test_a_verdict_lets_its_file_through_and_no_other(self):
        self.assertEqual(self.commit("docs/allowed.md", "about zorblaxian\n", "Allowed").returncode, 0)
        self.assertNotEqual(self.commit("docs/other.md", "about zorblaxian\n", "Not allowed").returncode, 0)

    def test_the_push_catches_a_commit_made_without_the_hooks(self):
        self.assertEqual(self.commit("notes.md", "met the zorblaxian team\n", "Sneak", "--no-verify").returncode, 0)
        pushed = self.git("push", "--quiet", "origin", "main", check=False)
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("zorblaxian", pushed.stdout + pushed.stderr)

    def test_without_the_list_nothing_passes(self):
        self.words.unlink()
        done = self.commit("notes.md", "nothing private here\n", "Add notes")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no usable list", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
