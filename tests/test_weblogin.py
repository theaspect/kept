"""Logging in to Telegram from the Secrets page (D078), against a made-up TDLib: each step waits for the page's
answer, a wrong code is said and asked again, the session is ready with the account's name; Telegram's session is
held meanwhile (no sync starts beside it) and released at the end. Made-up keys, number and code only."""

import queue
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive
from kept.runs import jobs
from kept.sources.telegram import session, weblogin
from kept.keys import vault
from kept.core import config  # noqa: E402
from kept.sources.telegram.tdjson import TdError  # noqa: E402

PASS = "correct horse battery staple"


def state(kind: str, **extra) -> dict:
    return {"@type": "updateAuthorizationState", "authorization_state": {"@type": kind, **extra}}


class FakeTd:
    """Answers like TDLib's authorization: parameters, phone number, code (12345), ready."""

    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.sent: list[dict] = []

    def send(self, request):
        self.sent.append(request)
        if request["@type"] == "getOption":
            self.events.put(state("authorizationStateWaitTdlibParameters"))
        if request["@type"] == "close":
            self.events.put(state("authorizationStateClosed"))
        return ""

    def receive(self, timeout=1.0):
        try:
            return self.events.get(timeout=min(timeout, 0.2))
        except queue.Empty:
            return None

    def request(self, request, timeout=120.0):
        self.sent.append(request)
        kind = request["@type"]
        if kind == "setTdlibParameters":
            self.events.put(state("authorizationStateWaitPhoneNumber"))
        elif kind == "setAuthenticationPhoneNumber":
            self.events.put(state("authorizationStateWaitCode"))
        elif kind == "checkAuthenticationCode":
            if request["code"] != "12345":
                raise TdError(400, "PHONE_CODE_INVALID")
            self.events.put(state("authorizationStateReady"))
        elif kind == "getMe":
            return {"first_name": "Someone", "last_name": ""}
        return {}


class WebLoginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR, vault.VAULT
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        config.use_environment(True)
        archive.connect().close()
        self.patches = [mock.patch.dict(vault.SCRYPT, {"n": 2 ** 10}),
                        mock.patch.object(weblogin.session, "apply_proxy", lambda *a: None)]
        for patch in self.patches:
            patch.start()
        vault.VAULT = vault.Vault()
        vault.VAULT.create("passphrase", PASS)
        self.td = FakeTd()
        self.td_patch = mock.patch.object(session, "TdClient", return_value=self.td)
        self.td_patch.start()
        self.login = weblogin.Login()

    def tearDown(self):
        self.td_patch.stop()
        for patch in self.patches:
            patch.stop()
        vault.VAULT.lock()
        config.OUTPUT_DIR, config.DATA_DIR, vault.VAULT = self.saved
        config.use_environment(True)
        self.tmp.cleanup()

    def held(self) -> list:
        from kept.core import limits
        return [e for e in limits.users() if e["name"] == "source:telegram" and e["state"] == "holds"]

    def wait_for(self, step: str) -> dict:
        for _ in range(100):
            found = self.login.status()
            if found["step"] == step and not found.get("working"):
                return found
            time.sleep(0.05)
        self.fail(f"never reached {step}: {self.login.status()}")

    def test_without_keys_it_says_so(self):
        with self.assertRaises(weblogin.LoginError) as caught:
            self.login.start()
        self.assertIn("API keys", str(caught.exception))

    def test_the_steps_are_answered_from_the_page(self):
        vault.put_telegram_keys(vault.VAULT, 1111, "0" * 32)
        self.login.start()
        self.assertEqual(self.wait_for("phone")["prompt"][:12], "Phone number")
        self.assertTrue(self.held())                                      # Telegram's session is the login's now
        db = archive.connect()
        try:
            with self.assertRaises(ValueError) as caught:
                jobs.start(db, "sync", {"chats": "loaded"})
            self.assertIn("login", str(caught.exception))
        finally:
            db.close()
        self.login.answer("+10000000000")
        self.wait_for("code")
        self.login.answer("99999")
        found = self.wait_for("code")
        self.assertEqual(found["error"], "PHONE_CODE_INVALID")           # said, and asked again
        self.login.answer("12345")
        self.assertEqual(self.wait_for("ready")["name"], "Someone")
        for _ in range(40):
            if not self.held():
                break
            time.sleep(0.05)
        self.assertFalse(self.held())                                     # released: syncs may run again
        self.assertIn({"@type": "close"}, self.td.sent)                 # TDLib closed

    def test_cancel_ends_it_and_releases_the_session(self):
        vault.put_telegram_keys(vault.VAULT, 1111, "0" * 32)
        self.login.start()
        self.wait_for("phone")
        self.login.cancel()
        self.wait_for("cancelled")
        for _ in range(40):
            if not self.held():
                break
            time.sleep(0.05)
        self.assertFalse(self.held())

    def test_nothing_is_answered_when_nothing_is_asked(self):
        with self.assertRaises(weblogin.LoginError):
            self.login.answer("12345")


if __name__ == "__main__":
    unittest.main()
