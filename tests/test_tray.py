"""The tray icon of serve (D073): its menu, its drawing, a failing click that never takes serve down, no tray off
Windows. The icon itself is not shown in tests."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.viewer import tray


class TrayTest(unittest.TestCase):
    def test_the_menu_locks_an_open_store_and_unlocks_a_locked_one(self):
        self.assertEqual(
            [(c, enabled) for c, _, enabled, _ in tray.menu_items(True)],
            [
                (tray.OPEN, True),
                (tray.APP_FOLDER, True),
                (tray.BACKUP_FOLDER, True),
                (tray.LOG, True),
                (0, False),
                (tray.LOCK, True),
                (0, False),
                (tray.STOP, True),
            ],
        )
        locked = dict((c, (label, enabled)) for c, label, enabled, _ in tray.menu_items(False))
        self.assertNotIn(tray.LOCK, locked)
        self.assertEqual(locked[tray.UNLOCK], ("🔒 Unlock the secret store…", True))  # D142: from the tray itself
        unlocked = []
        icon = tray.Tray(
            "http://localhost:8766/",
            on_open=None,
            on_lock=None,
            on_stop=None,
            is_open=lambda: False,
            on_unlock=lambda: unlocked.append(True),
        )
        icon._do(tray.UNLOCK)
        self.assertEqual(unlocked, [True])

    def test_the_icon_follows_what_it_shows(self):  # D142, D172
        from kept.viewer.icon import State

        store = {"open": False}
        now = {"state": State(locked=True)}
        icon = tray.Tray(
            "http://localhost:8766/",
            on_open=None,
            on_lock=None,
            on_stop=None,
            is_open=lambda: store["open"],
            state=lambda: now["state"],
        )
        icon._picture = lambda state: hash(state)  # no Windows here: the state stands for its icon
        icon.shown = State(locked=True)
        told = []
        icon._notify = told.append
        icon._look()
        self.assertEqual(told, [])  # the same: nothing to change
        now["state"] = State("low", running=True)
        icon._look()
        self.assertEqual((icon.shown, icon._icon, told), (now["state"], hash(now["state"]), [tray.NIM_MODIFY]))
        now["state"] = None
        icon.state = lambda: (_ for _ in ()).throw(OSError("the archive is busy"))
        icon._look()
        self.assertEqual(icon.shown, State(locked=True))  # unknown: the padlock as the store says
        icon.state, store["open"] = None, True
        icon._look()
        self.assertEqual(icon.shown, State())

    def test_the_folder_items_open_the_app_and_the_backup_folder(self):  # and the log (D189)
        labels = {c: label for c, label, _, _ in tray.menu_items(True)}
        self.assertEqual(
            (labels[tray.APP_FOLDER], labels[tray.BACKUP_FOLDER], labels[tray.LOG]),
            ("Open the app folder", "Open the backup folder", "Open the log"),
        )
        opened = []
        icon = tray.Tray(
            "http://localhost:8766/",
            on_open=None,
            on_lock=None,
            on_stop=None,
            is_open=lambda: True,
            on_app_folder=lambda: opened.append("app"),
            on_backup_folder=lambda: opened.append("backup"),
            on_log=lambda: opened.append("log"),
        )
        icon._do(tray.BACKUP_FOLDER)
        icon._do(tray.APP_FOLDER)
        icon._do(tray.LOG)
        self.assertEqual(opened, ["backup", "app", "log"])

    def test_the_modules_items_are_drawn_above_stop_serve_and_chosen(self):  # D210: modules provide, the tray shows
        from kept.core import registry

        chosen = []
        items = [
            registry.TrayItem("A made-up switch", lambda: chosen.append("switch"), lambda: True),
            registry.TrayItem("Not here", lambda: chosen.append("never"), lambda: None),  # left out this time
            registry.TrayItem("A plain item", lambda: chosen.append("plain")),
            registry.TrayItem("Failing", lambda: None, lambda: 1 / 0),  # its state unreadable: left out
        ]
        provided = tray.shown(items)
        self.assertEqual([(i.label, t) for i, t in provided], [("A made-up switch", True), ("A plain item", False)])
        menu = tray.menu_items(True, provided=[(i.label, t) for i, t in provided])
        self.assertEqual(
            [(c, label, on) for c, label, _, on in menu[-3:]],
            [
                (tray.PROVIDED, "A made-up switch", True),
                (tray.PROVIDED + 1, "A plain item", False),
                (tray.STOP, "Stop serve", False),
            ],
        )
        icon = tray.Tray("http://localhost:8766/", on_open=None, on_lock=None, on_stop=None, is_open=lambda: True)
        icon._do(tray.PROVIDED + 1, None, [i for i, _ in provided])
        self.assertEqual(chosen, ["plain"])
        with registry.trial(registry.Manifest(name="made-up", title="Made up", contributes={"kept.tray": (items[2],)})):
            self.assertIn(items[2], icon._provided())
        broken = registry.TrayItem("Broken", lambda: 1 / 0)
        icon._do(tray.PROVIDED, None, [broken])  # a failing click never takes serve down

    def test_start_with_windows_is_a_modules_item(self):  # D209: "should be in tray menu"
        from kept.core import install, registry
        from kept.extensions.startup import module

        self.assertIn(module.MANIFEST.contributes["kept.tray"][0], registry.contributions(tray.TRAY))
        with mock.patch.object(install, "startup_state", return_value={"possible": "", "on": False}):
            self.assertIs(module.ticked(), False)
            with mock.patch.object(install, "set_startup", return_value=True) as switch:
                module.switch()
        switch.assert_called_once_with(True)
        with mock.patch.object(install, "startup_state", return_value={"possible": "only on Windows", "on": False}):
            self.assertIsNone(module.ticked())  # the source tree: not in the menu

    def test_the_background_work_has_three_levels_when_serve_has_a_scheduler(self):
        checked = {c: on for c, _, _, on in tray.menu_items(True, background="low")}
        self.assertEqual([tray.LEVEL_ITEMS[c] for c in tray.LEVEL_ITEMS if checked[c]], ["low"])  # the one in force
        self.assertNotIn(7, {c for c, *_ in tray.menu_items(True)})  # no scheduler: no levels
        switched = []
        icon = tray.Tray(
            "http://localhost:8766/",
            on_open=None,
            on_lock=None,
            on_stop=None,
            is_open=lambda: True,
            background=lambda: "low",
            on_background=switched.append,
        )
        icon._do(9, icon._background_on())  # Full power chosen
        icon._do(7, icon._background_on())  # Off chosen
        self.assertEqual(switched, ["full", "off"])
        icon._do(8, None)  # no levels shown: nothing
        self.assertEqual(switched, ["full", "off"])

    def test_the_icon_says_the_level_a_run_and_the_lock(self):  # D172
        from kept.viewer import icon

        size = 32
        plain = icon.pixels(size)
        self.assertEqual(len(plain), size * size * 4)

        def at(picture, x, y):
            return picture[(y * size + x) * 4 : (y * size + x) * 4 + 4]

        self.assertEqual(at(plain, 0, 0)[3], 0)  # a corner: clear
        self.assertEqual(at(plain, 3, 16)[:3], bytes(icon.TEAL))  # Full power: teal
        off, low = icon.pixels(size, icon.State("off")), icon.pixels(size, icon.State("low"))
        self.assertEqual(at(off, 3, 16)[:3], bytes(icon.GREY))  # Off: grey
        self.assertEqual(at(low, 4, 10)[:3], bytes(icon.GREY))  # Low: its upper half grey,
        self.assertEqual(at(low, 4, 22)[:3], bytes(icon.TEAL))  # its lower half teal
        running = icon.pixels(size, icon.State(running=True))
        self.assertEqual(at(running, 25, 6)[:3], bytes(icon.GREEN))  # a job running: the dot at the upper right
        locked = icon.pixels(size, icon.State(locked=True))
        self.assertEqual(locked[: size * 4 * (size // 4)], plain[: size * 4 * (size // 4)])  # the padlock: lower right
        self.assertEqual(at(locked, size - 3, size - 2)[3], 255)  # drawn where the disc left the corner clear
        both = icon.State("low", running=True, locked=True)
        self.assertEqual(both.words(), "kept · Low power · a job running · the secret store locked")
        self.assertEqual(icon.parse({"level": "low", "running": "1", "locked": "1"}), both)
        self.assertEqual(icon.parse({"level": "made-up"}), icon.State())
        self.assertTrue(icon.png(size, both).startswith(b"\x89PNG\r\n"))
        self.assertEqual(icon.ico(size, both)[22:], icon.png(size, both))  # the .ico holds the PNG

    def test_a_failing_action_is_logged_not_raised(self):
        def broken():
            raise OSError("made-up failure")

        icon = tray.Tray(
            "http://localhost:8766/", on_open=broken, on_lock=lambda: None, on_stop=lambda: None, is_open=lambda: False
        )
        with self.assertLogs("kept.tray", "WARNING") as logged:
            icon._do(tray.OPEN)
        self.assertIn("open failed", logged.output[0])
        icon._do(99)  # an unknown command: nothing

    def test_no_tray_off_windows(self):
        with mock.patch.object(tray.sys, "platform", "linux"):
            self.assertIsNone(tray.start("http://localhost:8766/", None, None, None, None))


if __name__ == "__main__":
    unittest.main()
