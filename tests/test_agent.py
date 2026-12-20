"""The key agent (D072): the store held in one process and used by others with a token; the key's memory locked and
wiped; commands falling back to their own store. Made-up secrets only; the agent runs in a thread here."""

import os
import signal
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, runfiles
from kept.keys import agent, vault

PASS = "correct horse battery staple"


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR
        config.DATA_DIR = Path(self.tmp.name)
        self.info = Path(self.tmp.name) / "state" / "agent.json"
        self.patches = [
            mock.patch.dict(vault.SCRYPT, {"n": 2**10}),
            mock.patch.object(agent, "info_path", return_value=self.info),
        ]
        for patch in self.patches:
            patch.start()
        self.server = agent.make_server()
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        runfiles.write_private(
            self.info, {"pid": os.getpid(), "port": self.server.server_address[1], "token": self.server.token}
        )
        self.client = agent.client("a test")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for patch in self.patches:
            patch.stop()
        config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_the_store_is_used_through_the_agent(self):
        self.assertIsNotNone(self.client)
        self.client.create("passphrase", PASS)
        self.client.put("proxy/home", "made-up-password", kind="proxy")
        self.assertEqual(self.client.get("proxy/home"), b"made-up-password")
        self.assertTrue(self.server.store.is_open())  # open in the agent, not here
        self.assertEqual([s["name"] for s in self.client.status()["secrets"]], ["proxy/home"])
        self.client.lock()
        with self.assertRaises(vault.Locked):
            self.client.get("proxy/home")
        self.client.unlock(PASS)
        self.assertTrue(self.client.remove("proxy/home"))

    def test_its_file_goes_when_serve_ends_it(self):  # terminated at once on Windows: its own clean-up never runs
        class Child:
            pid, ended = 4242, False

            def poll(self):
                return 0 if self.ended else None

            def terminate(self):
                self.ended = True

            def wait(self, timeout):
                return 0

        runfiles.write_private(self.info, {"pid": 4242, "port": 1, "token": "x"})
        agent.stop(Child())
        self.assertFalse(self.info.exists())
        runfiles.write_private(self.info, {"pid": 5151, "port": 1, "token": "x"})  # another serve's agent's: kept
        agent.stop(Child())
        self.assertTrue(self.info.exists())

    def test_a_wrong_token_is_refused(self):
        stranger = agent.AgentClient(self.server.server_address[1], "made-up-token")
        with self.assertRaises(vault.VaultError) as caught:
            stranger.status()
        self.assertIn("not allowed", str(caught.exception))

    def test_a_tool_gets_a_file_that_is_removed_after(self):
        self.client.create("passphrase", PASS)
        self.client.put("google/someone/cookies", "# made-up cookies", kind="google-cookies")
        with self.client.temp_file("google/someone/cookies") as path:
            self.assertEqual(path.read_text(), "# made-up cookies")
        self.assertFalse(path.exists())

    def test_commands_use_the_agent_only_while_its_store_is_open(self):
        self.client.create("passphrase", PASS)
        self.assertIsInstance(vault.store("a test"), agent.AgentClient)
        self.client.lock()
        self.assertIs(vault.store("a test"), vault.VAULT)  # the command unlocks its own
        self.info.unlink()
        self.assertIs(vault.store("a test"), vault.VAULT)  # no serve

    def test_the_file_is_private(self):
        if sys.platform == "win32":
            self.skipTest("Windows: the file is private by its folder (the user's profile)")
        self.assertEqual(self.info.stat().st_mode & 0o777, 0o600)

    def test_every_change_is_logged_with_who_asked_and_no_value(self):  # D124: whatever its timing
        with self.assertLogs("kept.agent", "INFO") as logged:
            self.client.create("passphrase", PASS)
            self.client.put("proxy/home", "made-up-password", kind="proxy")
            self.client.lock()
            self.client.unlock(PASS)
        said = "\n".join(logged.output)
        for what in ("created", "secret proxy/home stored", "locked", "unlocked"):
            self.assertIn(f"secret store {what}, asked by a test", said)
        self.assertNotIn("made-up-password", said)
        self.assertNotIn(PASS, said)

    def test_the_idle_lock_is_logged(self):  # the user: "telegram locked again without restart"
        self.client.create("passphrase", PASS)
        self.server.store._used -= 25 * 3600  # unused for a day and an hour: past the default 24 hours (D146)
        with self.assertLogs("kept.vault", "INFO") as logged:
            self.assertFalse(self.client.is_open())
        self.assertIn("locked, unused for 1 day", "\n".join(logged.output))

    def test_it_stays_open_as_long_as_the_setting_says(self):  # the user: "otherwise mend job is unusable"
        self.client.create("passphrase", PASS)
        self.server.store._used -= 23 * 3600
        self.assertTrue(self.client.is_open())  # a night of background work: still open
        with mock.patch.object(vault, "idle_seconds", return_value=0):  # 0: no limit
            self.server.store._used -= 10**6
            self.assertTrue(self.client.is_open())

    def test_an_unknown_operation_is_an_error_not_a_crash(self):
        with self.assertRaises(vault.VaultError):
            self.client._ask("dump_master_key")
        self.assertTrue(self.thread.is_alive())


class RunTest(unittest.TestCase):
    def test_it_ends_with_its_parent_and_removes_its_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = Path(tmp) / "agent.json"
            before = signal.getsignal(signal.SIGINT)
            try:
                with (
                    mock.patch.object(agent, "info_path", return_value=info),
                    mock.patch.object(agent, "_alive", return_value=False),
                ):
                    self.assertEqual(agent.run(parent_pid=1111), 0)
            finally:
                signal.signal(signal.SIGINT, before)
            self.assertFalse(info.exists())


class KeyCellTest(unittest.TestCase):
    def test_lock_wipes_the_key(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(config, "DATA_DIR", Path(tmp)),
            mock.patch.dict(vault.SCRYPT, {"n": 2**10}),
        ):
            store = vault.Vault()
            store.create("passphrase", PASS)
            self.assertNotEqual(store._key.get(), bytes(32))
            store.lock()
            self.assertEqual(store._key.get(), bytes(32))
            self.assertFalse(store.is_open())

    def test_the_memory_is_kept_out_of_the_page_file_on_windows(self):
        if sys.platform != "win32":
            self.skipTest("mlock may be refused by a low limit; the store then works without it")
        self.assertTrue(vault._KeyCell().pinned)


if __name__ == "__main__":
    unittest.main()
