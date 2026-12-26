"""Each chat's own settings (D080): defaults, changes checked and kept in the overlay, what they change in a sync's
settings and in the offline steps' queries, and the viewer's endpoints. Made-up chats only."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import Settings
from kept.store import archive, chat_settings
from kept.viewer import viewer

CHANNEL, GROUP = -1001111, -1002222


def add_chat(db, chat_id: int, title: str, messages: int) -> None:
    db.execute("INSERT INTO chats VALUES (?, 'channel', ?, '[]', '{}', '2026-12-15T00:00:00')", (chat_id, title))
    db.executemany(
        "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
        "first_seen_at) VALUES (?, ?, 0, 'chat:1', 0, 0, '2026-12-15T00:00:00')",
        [(chat_id, n << 20) for n in range(1, messages + 1)],
    )
    from kept.store import ids

    ids.items(db, chat_id, [n << 20 for n in range(1, messages + 1)])  # their stable ids, as a sync gives them (D111)


class ChatSettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = Path(cls.tmp.name) / "output"
        config.DATA_DIR = Path(cls.tmp.name)
        db = archive.connect()
        add_chat(db, CHANNEL, "Made-up channel", 3)
        add_chat(db, GROUP, "Made-up group", 1)
        db.commit()
        db.close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def setUp(self):
        self.db = archive.connect()
        self.db.execute("DELETE FROM overlay_chat_settings")
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def post(self, body: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            self.base + "/api/chat-settings",
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_defaults_then_a_change_kept_in_the_overlay(self):
        self.assertEqual(chat_settings.values(self.db, CHANNEL), chat_settings.defaults())
        found = chat_settings.change(self.db, CHANNEL, "sync_mode", "full")
        self.assertEqual(found["sync_mode"], "full")
        chat_settings.change(self.db, CHANNEL, "sync_mode", "incremental")  # the latest row wins
        self.assertEqual(chat_settings.values(self.db, CHANNEL)["sync_mode"], "incremental")
        self.assertEqual(chat_settings.values(self.db, GROUP), chat_settings.defaults())  # others untouched

    def test_bad_values_are_refused(self):
        for name, value in (
            ("sync_mode", "sometimes"),
            ("in_all", "yes"),
            ("files_max_mb", 0),
            ("files_max_mb", 1.5),
            ("nothing", True),
        ):
            with self.assertRaises(chat_settings.Invalid, msg=name):
                chat_settings.change(self.db, CHANNEL, name, value)

    def test_what_a_sync_of_the_chat_runs_with(self):
        chosen = {**chat_settings.defaults(), "ocr": False, "transcripts": False}
        applied = chat_settings.applied(Settings(), chosen)
        self.assertEqual((applied.ocr.engines, applied.transcripts.sources, applied.links.transcripts), ((), (), False))
        self.assertEqual(chat_settings.applied(Settings(), chat_settings.defaults()), Settings())  # unchanged
        self.assertIsNone(chat_settings.file_cap(chat_settings.defaults()))
        self.assertEqual(chat_settings.file_cap({**chosen, "files": "none"}), 0)
        self.assertEqual(chat_settings.file_cap({**chosen, "files": "small", "files_max_mb": 5}), 5 << 20)

    def test_a_module_adds_its_own_chat_setting(self):  # D211: the modules provide, the chat settings show
        from kept.core import registry

        seen = []
        spec = dict(
            label="A made-up switch",
            kind="bool",
            default=True,
            short="Made up",
            help="made-up",
            applies=lambda settings, on: seen.append(on) or settings,
        )
        with registry.trial(
            registry.Manifest(name="made-up", title="Made up", contributes={"kept.chat-settings": ({"made_up": spec},)})
        ):
            self.assertTrue(chat_settings.defaults()["made_up"])
            chat_settings.change(self.db, CHANNEL, "made_up", False)
            self.assertFalse(chat_settings.values(self.db, CHANNEL)["made_up"])
            chat_settings.applied(Settings(), chat_settings.values(self.db, CHANNEL))
            self.assertEqual(seen, [False])
            shown = {d["name"]: d for d in chat_settings.declared_json()}
            self.assertEqual(shown["made_up"]["short"], "Made up")  # a column of the All chats table
            self.assertNotIn("applies", shown["made_up"])  # nothing of the code goes to the page
            json.dumps(chat_settings.declared_json())
        self.assertNotIn("made_up", chat_settings.defaults())  # gone with the module
        self.assertEqual(  # the modules' own, from their manifests
            {n: s["label"] for n, s in chat_settings.declared().items() if n in ("ocr", "transcripts", "youtube")},
            {"ocr": "Text in pictures", "transcripts": "Transcripts", "youtube": "YouTube videos"},
        )

    def test_the_offline_steps_pass_over_a_chat_switched_off(self):
        self.db.execute("CREATE TEMP TABLE f (chat_id)")
        self.db.executemany("INSERT INTO f VALUES (?)", [(CHANNEL,), (GROUP,)])
        chat_settings.change(self.db, GROUP, "ocr", False)
        query = "SELECT chat_id FROM f WHERE 1" + chat_settings.off_sql("ocr")
        self.assertEqual([r[0] for r in self.db.execute(query)], [CHANNEL])
        query = "SELECT chat_id FROM f WHERE 1" + chat_settings.off_sql("transcripts")
        self.assertEqual(len(self.db.execute(query).fetchall()), 2)

    def test_the_viewer_lists_and_changes_them(self):
        with urllib.request.urlopen(self.base + "/api/chat-settings") as response:
            found = json.loads(response.read())
        self.assertEqual([c["chat_id"] for c in found["chats"]], [CHANNEL, GROUP])  # most messages first
        self.assertEqual(found["chats"][0]["title"], "Made-up channel")
        self.assertIn("files_max_mb", [d["name"] for d in found["declared"]])
        status, answer = self.post({"chat_id": GROUP, "name": "files", "value": "small"})
        self.assertEqual((status, answer["values"]["files"]), (200, "small"))
        status, answer = self.post({"chat_id": GROUP, "name": "files", "value": "some"})
        self.assertEqual(status, 400)
        self.assertIn("one of", answer["error"])
        self.assertEqual(self.post({"chat_id": 5, "name": "ocr", "value": False})[0], 400)  # not in the archive
        with urllib.request.urlopen(self.base + f"/api/chat-settings?chat={GROUP}") as response:
            one = json.loads(response.read())
        self.assertEqual([(c["chat_id"], c["values"]["files"]) for c in one["chats"]], [(GROUP, "small")])

    def test_changes_need_the_pages_token(self):
        request = urllib.request.Request(
            self.base + "/api/chat-settings",
            method="POST",
            data=json.dumps({"chat_id": GROUP, "name": "ocr", "value": False}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code, 403)

    def test_the_chat_page_has_the_button(self):
        from kept.store import archive, ids

        db = archive.connect()
        try:
            box = ids.container_of(db, CHANNEL)  # its page names its container (D111)
        finally:
            db.close()
        with urllib.request.urlopen(self.base + f"/chat/{box}") as response:
            body = response.read().decode()
        import html as _html
        import re as _re

        head = json.loads(_html.unescape(_re.search(r'<kept-chat-head[^>]* data-view="([^"]*)"', body).group(1)))
        self.assertEqual((head["chat"], head["sync"]), (CHANNEL, True))  # its settings, Sync and Full (chat-head.js)
        self.assertNotIn(f'<kept-sync-button chat="{CHANNEL}" label="⟳ Sync" full>', body)  # Sync, and Full

    def test_the_main_page_follows_the_star_and_the_users_order(self):
        third = -1003333
        add_chat(self.db, third, "Made-up third", 2)
        self.db.commit()
        try:
            starred, hidden = chat_settings.home_lists(self.db)
            self.assertEqual((set(starred), hidden), ({CHANNEL, GROUP, third}, []))  # archived: ★ unless unstarred
            chat_settings.reorder(self.db, [GROUP, third, CHANNEL])  # dragged into the user's order
            self.assertEqual(chat_settings.home_lists(self.db), ([GROUP, third, CHANNEL], []))
            chat_settings.star(self.db, CHANNEL, False)  # unstarred: under Hidden chats
            chat_settings.star(self.db, third, False)  # ... at the top of them (Q149)
            self.assertEqual(chat_settings.home_lists(self.db), ([GROUP], [third, CHANNEL]))
            chat_settings.star(self.db, CHANNEL, True)  # starred: the bottom of ★
            self.assertEqual(chat_settings.home_lists(self.db), ([GROUP, CHANNEL], [third]))
            self.assertEqual(chat_settings.home_rank(self.db), {GROUP: 0, CHANNEL: 1, third: 2})  # the mend's order
            self.assertNotIn("home_order", chat_settings.values(self.db, GROUP))  # not a setting to switch
            self.assertNotIn("home_order", [d["name"] for d in chat_settings.declared_json()])
        finally:
            self.db.execute("DELETE FROM overlay_chat_settings WHERE name IN ('favourite', 'home_order')")
            self.db.execute("DELETE FROM messages WHERE chat_id = ?", (third,))
            self.db.execute("DELETE FROM chats WHERE chat_id = ?", (third,))
            self.db.commit()

    def test_a_chat_dragged_into_the_other_list_changes_its_star_and_place(self):  # D147
        def order(body):
            request = urllib.request.Request(
                self.base + "/api/home/order",
                data=json.dumps(body).encode(),
                method="POST",
                headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
            )
            with urllib.request.urlopen(request) as response:
                return json.loads(response.read())

        try:
            self.assertEqual(order({"chats": [GROUP], "moved": GROUP, "on": False}), {"ok": True})  # into Hidden
            self.assertEqual(chat_settings.home_lists(self.db), ([CHANNEL], [GROUP]))
            self.assertEqual(order({"chats": [GROUP, CHANNEL], "moved": GROUP, "on": True}), {"ok": True})  # back,
            self.assertEqual(chat_settings.home_lists(self.db), ([GROUP, CHANNEL], []))  # above the channel
        finally:
            self.db.execute("DELETE FROM overlay_chat_settings WHERE name IN ('favourite', 'home_order')")
            self.db.commit()

    def test_the_upgrade_makes_a_hidden_chat_an_unstarred_one(self):
        from kept import transitional
        from kept.store import ids

        transitional.load()
        try:
            for chat, value in ((CHANNEL, "1"), (GROUP, "1"), (GROUP, "0")):  # the group was hidden, then shown again
                self.db.execute(
                    "INSERT INTO overlay_chat_settings (container_id, name, value, at, how) "
                    "VALUES (?, 'hidden', ?, datetime('now'), 'test')",
                    (ids.container(self.db, chat), value),
                )
            self.db.executescript(transitional.ARCHIVE[36])
            self.assertEqual(chat_settings.home_lists(self.db), ([GROUP], [CHANNEL]))
        finally:
            self.db.execute("DELETE FROM overlay_chat_settings WHERE name IN ('hidden', 'favourite')")
            self.db.commit()


if __name__ == "__main__":
    unittest.main()
