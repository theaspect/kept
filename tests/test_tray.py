"""The tray icon of serve (D073): its menu, its drawing, a failing click that never takes serve down, no tray off
Windows. The icon itself is not shown in tests."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.viewer import tray  # noqa: E402


class TrayTest(unittest.TestCase):
    def test_the_menu_offers_lock_only_while_the_store_is_open(self):
        self.assertEqual([(c, enabled) for c, _, enabled, _ in tray.menu_items(True)],
                         [(tray.OPEN, True), (tray.APP_FOLDER, True), (tray.BACKUP_FOLDER, True), (0, False),
                          (tray.LOCK, True), (0, False), (tray.STOP, True)])
        locked = dict((c, (label, enabled)) for c, label, enabled, _ in tray.menu_items(False))
        self.assertEqual(locked[tray.LOCK], ("Secret store: locked", False))

    def test_the_folder_items_open_the_app_and_the_backup_folder(self):
        labels = {c: label for c, label, _, _ in tray.menu_items(True)}
        self.assertEqual((labels[tray.APP_FOLDER], labels[tray.BACKUP_FOLDER]),
                         ("Open the app folder", "Open the backup folder"))
        opened = []
        icon = tray.Tray("http://localhost:8766/", on_open=None, on_lock=None, on_stop=None, is_open=lambda: True,
                         on_app_folder=lambda: opened.append("app"), on_backup_folder=lambda: opened.append("backup"))
        icon._do(tray.BACKUP_FOLDER)
        icon._do(tray.APP_FOLDER)
        self.assertEqual(opened, ["backup", "app"])

    def test_the_background_work_has_three_levels_when_serve_has_a_scheduler(self):
        checked = {c: on for c, _, _, on in tray.menu_items(True, background="low")}
        self.assertEqual([tray.LEVEL_ITEMS[c] for c in tray.LEVEL_ITEMS if checked[c]], ["low"])  # the one in force
        self.assertNotIn(7, {c for c, *_ in tray.menu_items(True)})                    # no scheduler: no levels
        switched = []
        icon = tray.Tray("http://localhost:8766/", on_open=None, on_lock=None, on_stop=None, is_open=lambda: True,
                         background=lambda: "low", on_background=switched.append)
        icon._do(9, icon._background_on())                    # Full power chosen
        icon._do(7, icon._background_on())                    # Off chosen
        self.assertEqual(switched, ["full", "off"])
        icon._do(8, None)                                      # no levels shown: nothing
        self.assertEqual(switched, ["full", "off"])

    def test_the_icon_is_a_disc_with_clear_corners(self):
        size = 32
        picture = tray.pixels(size)
        self.assertEqual(len(picture), size * size * 4)
        alpha = lambda x, y: picture[(y * size + x) * 4 + 3]
        self.assertEqual(alpha(0, 0), 0)                   # a corner: clear
        self.assertEqual(alpha(size // 2, size // 2), 255)  # the middle: drawn

    def test_a_failing_action_is_logged_not_raised(self):
        def broken():
            raise OSError("made-up failure")
        icon = tray.Tray("http://localhost:8766/", on_open=broken, on_lock=lambda: None, on_stop=lambda: None,
                         is_open=lambda: False)
        with self.assertLogs("kept.tray", "WARNING") as logged:
            icon._do(tray.OPEN)
        self.assertIn("open failed", logged.output[0])
        icon._do(99)  # an unknown command: nothing

    def test_no_tray_off_windows(self):
        with mock.patch.object(tray.sys, "platform", "linux"):
            self.assertIsNone(tray.start("http://localhost:8766/", None, None, None, None))


if __name__ == "__main__":
    unittest.main()
