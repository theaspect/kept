"""`kept secrets create|add-unlock|remove-unlock` (D093): typed hidden twice, the key saved first, never printed.
A temporary data folder, no serve (no key agent), made-up passphrases only."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import secret_store  # noqa: E402
from kept.core import config  # noqa: E402
from kept.keys import agent, vault  # noqa: E402

PASS = "made-up passphrase one"
OTHER = "made-up passphrase two"


class SecretsCommandsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR
        config.DATA_DIR = Path(self.tmp.name)
        self.patches = [mock.patch.dict(vault.SCRYPT, {"n": 2 ** 10}),          # fast in tests
                        mock.patch.object(agent, "client", return_value=None)]  # serve is not running
        for patch in self.patches:
            patch.start()
        vault.VAULT.lock()

    def tearDown(self):
        vault.VAULT.lock()
        for patch in self.patches:
            patch.stop()
        config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def run_command(self, name: str, rest: list[str], typed: list[str], answer: str = "y") -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(secret_store, "ask", side_effect=typed), \
                mock.patch("builtins.input", return_value=answer), contextlib.redirect_stdout(out):
            code = getattr(secret_store, name)(rest)
        self.assertNotIn("made-up passphrase", out.getvalue())  # never shown
        return code, out.getvalue()

    def test_create_needs_the_same_key_twice_and_saved_first(self):
        self.assertEqual(self.run_command("create", [], [PASS, OTHER])[0], 1)          # the two differ
        self.assertEqual(self.run_command("create", [], [PASS, PASS], answer="")[0], 1)  # not saved yet
        self.assertFalse(vault.Vault.exists())
        self.assertEqual(self.run_command("create", [], ["short", "short"])[0], 1)     # under 10 characters
        code, out = self.run_command("create", [], [PASS, PASS])
        self.assertEqual(code, 0, out)
        self.assertTrue(vault.Vault.exists() and vault.VAULT.is_open())
        self.assertEqual(self.run_command("create", [], [PASS, PASS])[0], 1)            # one store only

    def test_ways_in_are_added_and_removed_by_id(self):
        self.run_command("create", [], [PASS, PASS])
        vault.VAULT.lock()
        code, out = self.run_command("add_unlock", ["--passphrase", "--label", "spare"], [PASS, OTHER, OTHER])
        self.assertEqual(code, 0, out)                                                 # opened with PASS first
        unlockers = vault.VAULT.status()["unlockers"]
        self.assertEqual([u["label"] for u in unlockers], ["passphrase", "spare"])
        _, out = self.run_command("status", [], [])
        self.assertIn(f"id {unlockers[1]['id']}", out)
        vault.VAULT.lock()
        vault.VAULT.unlock(OTHER)                                                      # the new one opens it
        self.assertEqual(self.run_command("remove_unlock", [unlockers[0]["id"]], [])[0], 0)
        code, out = self.run_command("remove_unlock", [unlockers[1]["id"]], [])
        self.assertEqual(code, 1)
        self.assertIn("last way", out)
        self.assertEqual(self.run_command("add_unlock", [], [])[0], 2)                  # which kind not said


if __name__ == "__main__":
    unittest.main()
