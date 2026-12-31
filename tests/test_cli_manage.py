"""What the pages do, from the command line (D093): settings as the settings page keeps them, a message's links, what
a link becomes, the mirrors, and the Tests and health (their live checks stand in here: no model, no Telegram)."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import tree
from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive

LINK = "https://x.com/someone/status/1111?s=52&t=AbCd"


class ManageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (7, 'channel', 'Made-up channel', '[]', '{}', 'now')")
        raw_messages.record(
            db,
            {
                "@type": "message",
                "id": 1 << 20,
                "chat_id": 7,
                "date": 1767225600,
                "is_outgoing": True,
                "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": LINK, "entities": []}},
            },
            "history",
        )
        db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
            "VALUES (7, ?, 'https://fixupx.com/someone/status/1111', 'mirror_preview', "
            "'https://x.com/someone/status/1111', '2026-12-16T00:00:00', 'ok')",
            (1 << 20,),
        )
        db.commit()
        db.close()
        self.env = mock.patch.dict("os.environ", {"KEPT_OUTPUT": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def kept(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tree.dispatch(list(words))
        return code, out.getvalue(), err.getvalue()

    def test_settings_are_set_and_reset_as_the_page_does(self):
        code, out, _ = self.kept("settings", "get", "sync.reread_days")
        self.assertEqual(code, 0)
        self.assertIn("sync.reread_days = 7", out)
        self.assertEqual(self.kept("settings", "set", "sync.reread_days", "3")[0], 0)
        found = json.loads(self.kept("settings", "get", "sync.reread_days", "--output", "json")[1])["setting"]
        self.assertEqual((found["value"], found["from"]), (3, "page"))
        code, _, err = self.kept("settings", "set", "sync.reread_days", "many")  # checked as the page checks it
        self.assertEqual(code, 1)
        self.assertIn("sync.reread_days", err)
        self.kept("settings", "set", "ocr.engines", "windows,vision-4b")  # a list from words split by commas
        self.assertEqual(
            json.loads(self.kept("settings", "get", "ocr.engines", "--output", "json")[1])["setting"]["value"],
            ["windows", "vision-4b"],
        )
        self.kept("settings", "reset", "sync.reread_days")
        self.assertIn("sync.reread_days = 7", self.kept("settings", "get", "sync.reread_days")[1])
        db = archive.connect()
        try:
            self.assertEqual({r[0] for r in db.execute("SELECT how FROM overlay_settings")}, {"command line"})
        finally:
            db.close()
        rows = json.loads(self.kept("settings", "list", "--section", "sync", "--output", "json")[1])["settings"]
        self.assertTrue(rows and all(r["name"].startswith("sync.") for r in rows))
        self.assertEqual(self.kept("settings", "get", "no.such")[0], 1)

    def test_a_messages_links_and_what_a_link_becomes(self):
        found = json.loads(self.kept("links", "list", "7", str(1 << 20), "--output", "json")[1])["links"]
        self.assertEqual(found[0]["clean"], "https://x.com/someone/status/1111")
        self.assertEqual(found[0]["mirrors"], [{"rule": "FixupX", "url": "https://fixupx.com/someone/status/1111"}])
        self.assertEqual(found[0]["captured"][0]["status"], "ok")
        code, out, _ = self.kept("links", "expand", "https://www.instagram.com/p/AbC/?fqnt=MTExMQ==")
        self.assertIn("clean: https://www.instagram.com/p/AbC/", out)
        self.assertIn("InstaFix: https://uuinstagram.com/p/AbC/", out)
        mirrors = json.loads(self.kept("links", "mirrors", "--output", "json")[1])["mirrors"]
        self.assertEqual({m["name"]: m["in_use"] for m in mirrors}["InstaFix"], True)
        self.assertEqual({m["name"]: m["works"] for m in mirrors}["vxinstagram"], False)

    def test_tests_and_health_answer_as_the_page(self):
        from kept.core import catalog
        from kept.sources.telegram import mirror_check
        from kept.steps import modules

        answer = {
            "state": "ok",
            "detail": "read 1 of your pictures",
            "samples": [
                {"url": "/media/abc", "text": "made-up words", "description": "a made-up sign", "seconds": 1.2}
            ],
        }
        with mock.patch.object(modules, "check", return_value=answer) as check:
            code, out, _ = self.kept("models", "test", "vision-4b")
        check.assert_called_once_with("ocr.engines", "vision-4b", live=True)
        self.assertIn("✓ Qwen3.5-4B: read 1 of your pictures", out)
        self.assertIn("shows: a made-up sign", out)
        self.assertEqual(self.kept("models", "test", "gpt")[0], 1)
        with mock.patch.object(
            mirror_check, "check", return_value={"state": "ok", "detail": "gave a preview", "samples": []}
        ) as test:
            self.kept("links", "test", "InstaFix", "--url", "https://www.instagram.com/p/AbC/")
        self.assertEqual(test.call_args.args[1:], ("InstaFix", "https://www.instagram.com/p/AbC/"))
        with mock.patch.object(
            catalog, "health", return_value=[{"what": "GPU", "state": "ok", "detail": "a made-up card"}]
        ):
            code, out, _ = self.kept("health")
        self.assertEqual((code, out.strip()), (0, "✓ GPU: a made-up card"))

    def test_status_says_what_the_status_page_says(self):
        found = json.loads(self.kept("status", "--output", "json")[1])
        self.assertEqual(found["totals"]["messages"], 1)
        self.assertEqual([(c["chat_id"], c["messages"]) for c in found["chats"]], [(7, 1)])
        self.assertTrue(found["totals"]["line"].startswith("1"))
        self.assertIn("Made-up channel", self.kept("status")[1])

    def test_errors_say_what_the_errors_page_says(self):
        db = archive.connect()
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "error, updated_at) VALUES (7, ?, 'BROKEN', 'photo', 2000, 'image/jpeg', 1, 'failed', "
            "'TDLib error 400: made-up', '2026-12-14T01:00:00+00:00')",
            (1 << 20,),
        )
        db.commit()
        db.close()
        found = json.loads(self.kept("errors", "list", "--output", "json")[1])
        self.assertEqual([(f["file"], f["error"]) for f in found["failed"]], [("photo", "TDLib error 400: made-up")])
        self.assertFalse(found["all"])
        self.assertTrue(json.loads(self.kept("errors", "list", "--all", "--output", "json")[1])["all"])
        self.assertIn("Failed downloads (1)", self.kept("errors", "list")[1])

    def test_a_skipped_download_is_listed_and_tried_again_by_hand(self):  # "you still should be able to manually retry"
        db = archive.connect()
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "error, updated_at) VALUES (7, ?, 'SKIPPED', 'photo', 2000, 'image/jpeg', 1, 'gone', "
            "'skipped after 3 tries: TDLib error 400: made-up', '2026-12-14T01:00:00+00:00')",
            (1 << 20,),
        )
        db.commit()
        db.close()
        found = json.loads(self.kept("errors", "list", "--output", "json")[1])
        self.assertEqual([(f["file"], f["unique_id"]) for f in found["skipped"]], [("photo", "SKIPPED")])
        self.assertEqual(found["failed"], [])
        self.assertIn("Skipped after 3 tries (1)", self.kept("errors", "list")[1])
        code, out, _ = self.kept("errors", "retry")
        self.assertEqual(code, 0)
        self.assertIn("1 skipped download to try again", out)
        self.assertIn("kept jobs start sync --chat 7", out)
        db = archive.connect()
        self.assertEqual(tuple(db.execute("SELECT status, error FROM message_files").fetchone()), ("pending", None))
        db.close()
        self.assertIn("No skipped downloads", self.kept("errors", "retry")[1])

    def test_a_chats_own_settings(self):
        found = json.loads(self.kept("chats", "settings", "--chat", "7", "--output", "json")[1])["chats"][0]
        self.assertEqual((found["chat_id"], found["values"]["sync_mode"]), (7, "incremental"))
        self.assertNotIn("mcp", found["values"])  # sharing with AI is gone (D114)
        self.assertEqual(self.kept("chats", "set", "7", "sync_mode", "full")[0], 0)
        self.assertEqual(self.kept("chats", "set", "7", "ocr", "off")[0], 0)
        found = json.loads(self.kept("chats", "settings", "--chat", "7", "--output", "json")[1])["chats"][0]
        self.assertEqual((found["values"]["sync_mode"], found["values"]["ocr"]), ("full", False))
        self.assertIn("sync_mode      full  (changed)", self.kept("chats", "settings", "--chat", "7")[1])
        code, _, err = self.kept("chats", "set", "7", "sync_mode", "sometimes")  # checked as the page checks it
        self.assertEqual(code, 1)
        self.assertIn("one of incremental, full", err)
        self.assertEqual(self.kept("chats", "set", "7", "colour", "red")[0], 1)
        self.assertEqual(self.kept("chats", "set", "9", "ocr", "on")[0], 1)  # not in the archive
        db = archive.connect()
        try:
            self.assertEqual({r[0] for r in db.execute("SELECT how FROM overlay_chat_settings")}, {"command line"})
        finally:
            db.close()

    def test_the_background_level_as_the_menu_sets_it(self):  # D132, from the command line too
        def level():
            return json.loads(self.kept("background", "show", "--output", "json")[1])["level"]

        self.assertEqual(level(), "full")
        self.assertEqual(self.kept("background", "low")[0], 0)
        self.assertEqual(level(), "low")
        self.assertIn("● off", self.kept("background", "off")[1])
        self.assertEqual(level(), "off")
        self.kept("background", "full")
        self.assertEqual(level(), "full")

    def test_the_main_pages_lists_as_dragging_them(self):  # the user: "every command both in UI and CLI"
        db = archive.connect()
        for chat, title in ((8, "Made-up group"), (9, "Made-up, not archived")):
            db.execute("INSERT INTO chats VALUES (?, 'group', ?, '[]', '{}', 'now')", (chat, title))
        raw_messages.record(
            db,
            {
                "@type": "message",
                "id": 2 << 20,
                "chat_id": 8,
                "date": 1767225700,
                "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": "hi", "entities": []}},
            },
            "history",
        )
        db.commit()
        db.close()

        def lists():
            rows = json.loads(self.kept("chats", "home", "--output", "json")[1])["chats"]
            return ([c["chat_id"] for c in rows if c["list"] == "★"], [c["chat_id"] for c in rows if c["list"] != "★"])

        self.assertEqual(lists(), ([8, 7], []))  # the most recently active first
        self.assertEqual(self.kept("chats", "star", "9")[0], 0)  # not archived yet: on the page, its Archive
        self.assertEqual(lists(), ([8, 7, 9], []))
        self.kept("chats", "move", "7", "--to", "1")
        self.assertEqual(lists(), ([7, 8, 9], []))
        self.kept("chats", "move", "8", "--hidden")  # dragged into Hidden chats: its ★ goes
        self.assertEqual(lists(), ([7, 9], [8]))
        self.kept("chats", "move", "8", "--starred", "--to", "2")  # and back
        self.assertEqual(lists(), ([7, 8, 9], []))
        _, out, _ = self.kept("chats", "move", "9", "--hidden")  # not archived: it leaves the page (D151)
        self.assertIn("left the main page", out)
        self.assertEqual(lists(), ([7, 8], []))
        self.kept("chats", "unstar", "7")
        self.assertEqual(lists(), ([8], [7]))
        self.assertIn("Hidden chats", self.kept("chats", "home")[1])
        self.assertEqual(self.kept("chats", "move", "9")[0], 1)  # not on the page: ★ it first
        self.assertEqual(self.kept("chats", "star", "12345")[0], 1)  # no such chat

    def test_blocks_join_detach_and_undo(self):
        from kept.store import blocks

        db = archive.connect()
        for i in (2, 3):
            raw_messages.record(
                db,
                {
                    "@type": "message",
                    "id": i << 20,
                    "chat_id": 7,
                    "date": 1767225600 + i * 3600,
                    "is_outgoing": True,
                    "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                    "content": {
                        "@type": "messageText",
                        "text": {"@type": "formattedText", "text": f"made-up {i}", "entities": []},
                    },
                },
                "history",
            )
        db.commit()
        db.close()

        def members() -> set[int]:
            db = archive.connect()
            try:
                return {m for b in blocks.load(db, 7).get("blocks", []) for m in b.get("members", [])}
            finally:
                db.close()

        code, out, _ = self.kept("messages", "join", "7", f"{2 << 20},{3 << 20}", str(1 << 20))
        self.assertEqual(code, 0)
        self.assertIn("joined 2 messages", out)
        self.assertEqual(members(), {1 << 20, 2 << 20, 3 << 20})
        self.assertEqual(self.kept("messages", "detach", "7", str(3 << 20))[0], 0)
        self.assertEqual(members(), {1 << 20, 2 << 20})
        self.assertEqual(self.kept("messages", "undo", "7")[0], 0)
        self.assertEqual(members(), {1 << 20, 2 << 20, 3 << 20})
        self.assertEqual(self.kept("messages", "join", "7", "x,y", "1")[0], 1)  # not message ids
        self.assertEqual(self.kept("messages", "join", "7", str(9 << 20), str(1 << 20))[0], 1)  # not in the chat

        def state() -> dict:
            db = archive.connect()
            try:
                return blocks.load(db, 7)
            finally:
                db.close()

        two = str(2 << 20)
        self.assertEqual(self.kept("messages", "collapse", "7", two)[0], 0)
        self.assertEqual(state()["collapsed"], {two: True})
        self.assertEqual(self.kept("messages", "expand", "7", two)[0], 0)
        self.assertEqual(state()["collapsed"], {two: False})
        self.assertEqual(self.kept("messages", "hide", "7", two)[0], 0)
        self.assertEqual(state()["hidden"], [2 << 20])
        code, out, _ = self.kept("messages", "unhide", "7", two)
        self.assertEqual((code, state()["hidden"]), (0, []))
        self.assertIn("shown again", out)
        code, out, _ = self.kept("messages", "break", "7", str(3 << 20))  # alone on its date: no group to break
        self.assertEqual(code, 0)
        self.assertIn("not a group", out)
        code, out, _ = self.kept("messages", "rejoin", "7", two, "--group")  # nothing split off: nothing to do
        self.assertEqual(code, 0)
        self.assertIn("nothing changed", out)

    def test_the_data_folder_and_the_setup_guide(self):
        from kept.core import settings
        from kept.store import datafolder

        parts = json.loads(self.kept("data", "show", "--output", "json")[1])
        self.assertEqual(parts["folder"], str(Path(self.tmp.name)))
        self.assertEqual(
            {p["name"] for p in parts["parts"]},
            {"crucial", "media", "costly", "rebuildable", "downloadable", "scratch"},
        )
        with mock.patch.object(datafolder, "request_move") as move:  # the program's settings file: not written here
            self.assertEqual(self.kept("data", "move", "D:/kept")[0], 0)
        self.assertEqual(str(move.call_args.args[0]).replace("\\", "/"), "D:/kept")
        with mock.patch.object(
            datafolder, "request_move", side_effect=datafolder.MoveError("the data is already there")
        ):
            code, _, err = self.kept("data", "move", "D:/kept")
        self.assertEqual((code, "already there" in err), (1, True))
        self.assertEqual(self.kept("setup", "level", "light")[0], 0)
        self.assertFalse(settings.load().search.meaning)  # what Light sets, as the guide does
        self.assertEqual(json.loads(self.kept("setup", "show", "--output", "json")[1])["level"], "light")
        self.assertEqual(self.kept("setup", "level", "everything")[0], 1)
        self.kept("setup", "done")
        self.assertTrue(json.loads(self.kept("setup", "show", "--output", "json")[1])["done"])
        self.assertIn("Windows Hello: passphrase", self.kept("setup", "hello", "passphrase")[1])  # the guide's step
        self.assertEqual(self.kept("setup", "hello", "maybe")[0], 1)
        from kept import guide

        with mock.patch.object(guide, "do_install", return_value=Path("D:/Programs/kept")) as install:
            self.assertIn("start kept from there", self.kept("setup", "install", "D:/Programs/kept", "--start-menu")[1])
        self.assertEqual(install.call_args.args[1:], ("D:/Programs/kept", True, False, False))

    def test_kept_started_at_sign_in_from_the_command_line(self):  # D209, as Settings > Start with Windows
        from kept.core import install

        with mock.patch.object(install, "startup_state", return_value={"possible": "", "on": False}):
            self.assertIn("--on to start it", self.kept("setup", "startup")[1])
        with mock.patch.object(install, "set_startup", return_value=True) as switch:
            self.assertIn("starts when you sign in", self.kept("setup", "startup", "--on")[1])
        switch.assert_called_once_with(True)
        self.assertEqual(self.kept("setup", "startup", "--on", "--off")[0], 1)
        with mock.patch.object(install, "set_startup", side_effect=install.InstallError("only on Windows")):
            code, _, err = self.kept("setup", "startup", "--off")
        self.assertEqual(code, 1)
        self.assertIn("only on Windows", err)

    def test_remove_kept_from_the_command_line(self):  # Settings > Remove kept, from the command line
        from kept.core import install
        from kept.keys import agent

        with mock.patch.object(agent, "client", return_value=object()):  # serve runs: not while it holds the files
            code, _, err = self.kept("uninstall", "--yes")
        self.assertEqual((code, "stop it first" in err), (1, True))
        with (
            mock.patch.object(agent, "client", return_value=None),
            mock.patch.object(
                install, "removal_state", return_value={"possible": "", "program": "D:/kept", "data": "E:/data"}
            ),
            mock.patch.object(install, "remove", return_value=Path("D:/kept")) as remove,
        ):
            code, out, _ = self.kept("uninstall", "--yes")
        self.assertEqual(code, 0)
        self.assertIn("E:/data stays", out)
        remove.assert_called_once()

    def test_stop_kept_from_the_command_line(self):  # the tray's Stop serve, Settings > Stop kept (D160)
        import os
        import threading
        from http.server import ThreadingHTTPServer

        from kept.core import processes, runfiles
        from kept.viewer import viewer

        info = Path(self.tmp.name) / "run" / "serve.json"
        with mock.patch.object(config, "serve_info", return_value=info):
            self.assertEqual(self.kept("stop", "--yes")[1], "kept is not running.\n")
            archive.connect().close()
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0), type("H", (viewer.Handler,), {"archive_path": archive.path()})
            )
            serving = threading.Thread(target=server.serve_forever, daemon=True)
            serving.start()
            runfiles.write_private(
                info,
                {
                    "pid": os.getpid(),
                    "url": f"http://127.0.0.1:{server.server_address[1]}/",
                    "token": viewer.WRITE_TOKEN,
                },
            )
            with (
                mock.patch.object(processes, "running", side_effect=lambda pid, since=None: serving.is_alive()),
                mock.patch("builtins.input", return_value="n"),
            ):
                code, out, _ = self.kept("stop")  # asked, and declined
                self.assertEqual(code, 1)
                self.assertIn("the secret store locks", out)
                self.assertTrue(serving.is_alive())
                code, out, _ = self.kept("stop", "--yes")
            server.server_close()
        self.assertEqual((code, out.splitlines()[-1]), (0, "kept stopped."))
        self.assertFalse(serving.is_alive())

    def test_the_secret_store_by_names_only(self):
        from kept.keys import agent, vault

        with mock.patch.object(agent, "client", return_value=None):  # no serve: nothing holds the store open
            code, out, _ = self.kept("secrets", "status")
            self.assertEqual(code, 0)
            self.assertIn("No secret store yet", out)
            store = vault.Vault()
            store.create("passphrase", "a made-up passphrase")
            store.put("proxy/home", "a made-up password", "proxy", "someone")
            code, out, _ = self.kept("secrets", "status")
            self.assertIn("proxy/home", out)
            self.assertNotIn("a made-up password", out)  # never a value
            self.assertIn("kept serve is not running", self.kept("secrets", "unlock")[1])
            from kept.cli import secret_store

            answers = iter(["a made-up passphrase", "a made-up token"])  # typed hidden: the store opened, the value
            with mock.patch.object(secret_store, "ask", side_effect=lambda prompt: next(answers)):
                code, out, _ = self.kept(
                    "secrets", "put", "worker/home", "--kind", "worker-token", "--account", "someone"
                )
            self.assertEqual(code, 0)
            self.assertNotIn("a made-up token", out)  # never shown
            self.assertEqual(store.get("worker/home"), b"a made-up token")
            self.assertEqual(self.kept("secrets", "put", "worker/x", "--kind", "colour")[0], 2)
            self.assertEqual(self.kept("secrets", "remove", "worker/home", "--yes")[0], 0)
            self.assertNotIn("worker/home", self.kept("secrets", "status")[1])
            self.assertEqual(self.kept("secrets", "remove", "worker/home", "--yes")[0], 1)  # no such secret
            self.assertEqual(self.kept("secrets", "lock")[0], 0)
            store.lock()

    def test_help_lists_the_new_groups(self):
        out = self.kept("help")[1]
        for word in ("settings", "links", "health"):
            self.assertIn(word, out)
        self.assertIn("kept models test NAME", self.kept("models", "help")[1])
        self.assertIn("kept models download NAME", self.kept("models", "help")[1])


if __name__ == "__main__":
    unittest.main()
