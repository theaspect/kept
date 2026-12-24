"""The secret store (D063), with a passphrase: sealed values, wrong keys refused, damage and tampering caught, long
values in chunks, the idle lock, and the temporary file for tools. Made-up secrets only."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.keys import vault

PASS = "correct horse battery staple"


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR
        config.DATA_DIR = Path(self.tmp.name)
        self.patch = mock.patch.dict(vault.SCRYPT, {"n": 2**10})  # fast in tests; the real one is 2^15
        self.patch.start()
        self.v = vault.Vault()
        self.v.create("passphrase", PASS)

    def tearDown(self):
        self.patch.stop()
        config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_values_are_sealed_and_read_back(self):
        self.v.put("proxy/home", "made-up-password", kind="proxy")
        self.assertEqual(self.v.get("proxy/home"), b"made-up-password")
        self.assertNotIn("made-up-password", vault.path().read_text(encoding="utf-8"))  # never in plain text
        status = self.v.status()
        self.assertEqual([s["name"] for s in status["secrets"]], ["proxy/home"])
        self.assertNotIn("boxes", json.dumps(status))  # the page gets no values

    def test_a_wrong_passphrase_is_refused_and_a_locked_store_gives_nothing(self):
        self.v.put("api/one", "x" * 10, kind="api-key")
        self.v.lock()
        with self.assertRaises(vault.Locked):
            self.v.get("api/one")
        with self.assertRaises(vault.VaultError):
            self.v.unlock("not the passphrase")
        self.v.unlock(PASS)
        self.assertEqual(self.v.get("api/one"), b"x" * 10)

    def test_long_values_are_chunked_and_parts_cannot_be_swapped(self):
        cookies = ("# Netscape HTTP Cookie File\n" + ".example.com\tTRUE\t/\tTRUE\t0\tname\tvalue\n" * 900).encode()
        self.v.put("google/someone/cookies", cookies, kind="google-cookies")
        self.assertEqual(self.v.get("google/someone/cookies"), cookies)
        data = json.loads(vault.path().read_text(encoding="utf-8"))
        boxes = data["secrets"]["google/someone/cookies"]["boxes"]
        self.assertGreater(len(boxes), 1)
        boxes[0], boxes[1] = boxes[1], boxes[0]  # reordered on disk
        vault.path().write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(vault.VaultError):
            self.v.get("google/someone/cookies")

    def test_a_secret_moved_under_another_name_is_refused(self):
        self.v.put("api/a", "first", kind="api-key")
        data = json.loads(vault.path().read_text(encoding="utf-8"))
        data["secrets"]["api/b"] = data["secrets"]["api/a"]
        vault.path().write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(vault.VaultError):
            self.v.get("api/b")

    def test_the_store_forgets_its_key_when_idle(self):
        with mock.patch("time.time", return_value=10**10):  # far later than [secrets] forget_after_hours
            self.assertFalse(self.v.is_open())

    def test_names_and_kinds_are_checked(self):
        with self.assertRaises(vault.VaultError):
            self.v.put("../etc/passwd", "x")
        with self.assertRaises(vault.VaultError):
            self.v.put("api/x", "x", kind="nonsense")
        with self.assertRaises(vault.VaultError):
            vault.Vault().create("passphrase", "short")  # exists already, and too short anyway

    def test_a_temporary_file_disappears_after_use(self):
        self.v.put("google/someone/cookies", "cookie text", kind="google-cookies")
        with self.v.temp_file("google/someone/cookies") as file:
            self.assertEqual(file.read_bytes(), b"cookie text")
        self.assertFalse(file.exists())

    def test_one_store_opens_several_ways(self):
        self.v.put("api/one", "made-up", kind="api-key")
        second = self.v.add_unlocker("passphrase", "another long passphrase", label="spare")
        for phrase in (PASS, "another long passphrase"):
            self.v.lock()
            self.v.unlock(phrase)
            self.assertEqual(self.v.get("api/one"), b"made-up")  # the same master key either way
        first = [u["id"] for u in self.v.status()["unlockers"] if u["id"] != second][0]
        self.v.remove_unlocker(first)
        self.v.lock()
        with self.assertRaises(vault.VaultError):
            self.v.unlock(PASS)  # that way is gone
        self.v.unlock("another long passphrase")
        with self.assertRaises(vault.VaultError):
            self.v.remove_unlocker(second)  # never the last one

    def test_the_first_login_seals_telegrams_keys_and_the_session_reads_them(self):
        from kept.sources.telegram import session

        self.assertFalse(vault.has_telegram_keys(self.v))
        with (
            mock.patch.object(vault, "store", return_value=self.v),
            mock.patch.object(session, "ask_api_keys", return_value=(1111, "made-up-hash")) as asked,
        ):
            with self.assertRaises(session.LoginRequired):
                session.unlock_or_setup(interactive=False)  # a job never asks
            first = session.unlock_or_setup(interactive=True)  # the first login asks once
            self.v.put(vault.TELEGRAM_PROXY, "made-up-proxy", "proxy", "telegram")
            self.v.lock()
            with mock.patch.object(session, "ask_passphrase", return_value=lambda: PASS):
                again = session.unlock_or_setup(interactive=True)  # unlocked here; not asked again
        self.assertEqual(asked.call_count, 1)
        self.assertEqual((again.api_id, again.api_hash, again.proxy_secret), (1111, "made-up-hash", "made-up-proxy"))
        self.assertEqual(again.database_key, first.database_key)  # made once, kept
        self.assertEqual(len(first.database_key), 32)
        self.assertNotIn("made-up-hash", repr(again))  # never printed by accident

    def test_a_passkey_opens_the_store_with_its_prf_secret(self):
        import base64

        prf, salt = bytes(range(32)), base64.b64encode(b"s" * 32).decode()
        passkey = {"credential_id": "Y3JlZA", "rp_id": "localhost", "salt": salt, "prf": base64.b64encode(prf).decode()}
        self.v.put("api/one", "made-up", kind="api-key")
        unlocker = self.v.add_unlocker("webauthn", label="laptop", passkey=passkey)
        self.v.lock()
        with self.assertRaises(vault.VaultError):
            self.v.unlock(prf=bytes(32), unlocker=unlocker)  # another authenticator's secret
        with self.assertRaises(vault.VaultError):
            self.v.unlock(prf=b"short", unlocker=unlocker)  # no PRF from the browser
        self.v.unlock(prf=prf, unlocker=unlocker)
        self.assertEqual(self.v.get("api/one"), b"made-up")
        listed = [u for u in self.v.status()["unlockers"] if u["kind"] == "webauthn"][0]
        self.assertEqual((listed["credential_id"], listed["salt"]), ("Y3JlZA", salt))  # what the browser needs
        self.assertNotIn("prf", listed)  # never the secret itself

    def test_windows_hello_comes_with_a_recovery_key(self):
        real_derive = vault._derive

        def derive(record, passphrase, prf=None):  # Windows Hello stood in by a fixed signature
            return b"\x05" * 32 if record["kind"] == "hello" else real_derive(record, passphrase, prf)

        vault.path().unlink()
        store = vault.Vault()
        with mock.patch.object(vault, "_derive", side_effect=derive):
            with self.assertRaises(vault.VaultError):
                store.create("hello")  # Hello alone could be lost with the PC
            store.create("hello", recovery="Kasun tibom dekol!")
            store.put("api/one", "made-up", kind="api-key")
            self.assertEqual(sorted(u["label"] for u in store.status()["unlockers"]), ["hello", "recovery key"])
        store.lock()
        store.unlock("Kasun tibom dekol!")  # the recovery key alone opens it
        self.assertEqual(store.get("api/one"), b"made-up")

    def test_one_windows_hello_prompt_however_many_ask_at_once(self):  # "it shows 2", "it opens again after i close"
        import threading
        import time

        from kept.keys import hello_key

        real_derive = vault._derive
        prompts, answer, up = [], {"cancel": False}, threading.Event()

        def derive(record, passphrase, prf=None):  # the prompt, up until the test answers it
            if record["kind"] != "hello":
                return real_derive(record, passphrase, prf)
            prompts.append(1)
            up.set()
            release.wait(5)
            if answer["cancel"]:
                raise hello_key.HelloError(hello_key.CANCELED)
            return b"\x05" * 32

        vault.path().unlink()
        store = vault.Vault()
        with mock.patch.object(vault, "_derive", side_effect=derive):
            release = threading.Event()
            release.set()
            store.create("hello", recovery="Kasun tibom dekol!")
            for cancel, opened in ((True, False), (False, True)):
                store.lock()
                prompts.clear()
                up.clear()
                release = threading.Event()
                answer["cancel"] = cancel
                ended = []

                def ask(ended=ended):  # this round's list
                    try:
                        store.unlock()
                        ended.append("open")
                    except vault.VaultError:
                        ended.append("not")
                    except hello_key.HelloError:
                        ended.append("cancelled")

                first = threading.Thread(target=ask)
                first.start()
                up.wait(5)  # its prompt is up
                second = threading.Thread(target=ask)  # the tray, or a second click, meanwhile
                second.start()
                time.sleep(0.3)  # it waits behind the prompt that is up
                release.set()  # the user answers
                first.join(5)
                second.join(5)
                self.assertEqual(len(prompts), 1)  # one prompt, never a second after it
                self.assertEqual(store.is_open(), opened)
                self.assertEqual(sorted(ended), ["open", "open"] if opened else ["cancelled", "not"])

    def test_creating_from_the_page_needs_the_key_saved(self):
        from kept.viewer import vault_page

        vault.path().unlink()
        with mock.patch.object(vault, "VAULT", vault.Vault()):
            with self.assertRaises(vault.VaultError):
                vault_page.handle("create", {"unlock": "passphrase", "passphrase": PASS})
            vault_page.handle("create", {"unlock": "passphrase", "passphrase": PASS, "saved": "on"})
            self.assertTrue(vault.VAULT.is_open())

    def test_the_page_shows_names_never_values(self):
        from kept.viewer import vault_page

        with mock.patch.object(vault, "VAULT", self.v):
            vault_page.handle(
                "put",
                {
                    "name": "mail/someone/password",
                    "value": "made-up-secret",
                    "kind": "mail-password",
                    "account": "someone@example.com",
                },
            )
            shown = json.dumps(vault_page.status_json())  # what the page's component draws
            self.assertIn("mail/someone/password", shown)
            self.assertNotIn("made-up-secret", shown)
            vault_page.handle("lock", {})
            self.assertFalse(vault_page.status_json()["open"])
            with self.assertRaises(vault.VaultError):
                vault_page.handle("remove", {"name": "mail/someone/password"})  # locked: nothing changes
            vault_page.handle("unlock", {"passphrase": PASS})
            vault_page.handle("remove", {"name": "mail/someone/password"})
            self.assertEqual(self.v.status()["secrets"], [])


if __name__ == "__main__":
    unittest.main()
