"""Installing kept from the setup guide (D128): where the program may go, the copy (an older kept replaced, its
settings kept), the shortcuts chosen, and a restarted kept waiting for the one before it."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, install


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.saved = config.ROOT, config.DATA_DIR, config.INSTALLED
        self.unzipped = base / "Downloads" / "kept"  # the program as unzipped: made-up contents
        for name, text in {
            "kept.exe": "launcher",
            "kept.com": "launcher",
            "README.txt": "readme",
            "app/kept.zip": "program",
            "python/python.exe": "python",
            "bin/tdjson.dll": "tdlib",
        }.items():
            (self.unzipped / name).parent.mkdir(parents=True, exist_ok=True)
            (self.unzipped / name).write_text(text, encoding="utf-8")
        config.ROOT, config.DATA_DIR, config.INSTALLED = self.unzipped, base / "data", True
        self.target = base / "Programs" / "kept"

    def tearDown(self):
        config.ROOT, config.DATA_DIR, config.INSTALLED = self.saved
        self.tmp.cleanup()

    def test_where_the_program_may_go(self):
        self.assertEqual(install.check_folder(self.target), "")
        self.assertEqual(install.check_folder(self.unzipped), "")  # here already: shortcuts only
        self.assertIn("full path", install.check_folder(Path("kept")))
        self.assertIn("program's own folder", install.check_folder(self.unzipped / "inner"))
        self.assertIn("data folder", install.check_folder(config.DATA_DIR / "program"))
        busy = Path(self.tmp.name) / "Documents"
        busy.mkdir()
        (busy / "letter.txt").write_text("made-up", encoding="utf-8")
        self.assertIn("other files", install.check_folder(busy))

    def test_the_copy_replaces_an_older_kept_and_keeps_its_settings(self):
        old = self.target
        for name, text in {
            "kept.exe": "old",
            "app/kept/old.py": "old",
            "settings.toml": "[viewer]\nport = 9000\n",
        }.items():
            (old / name).parent.mkdir(parents=True, exist_ok=True)
            (old / name).write_text(text, encoding="utf-8")
        install.copy_program(self.target)
        self.assertEqual((self.target / "app" / "kept.zip").read_text(encoding="utf-8"), "program")
        self.assertFalse((self.target / "app" / "kept").exists())  # the older program: gone
        self.assertEqual((self.target / "kept.exe").read_text(encoding="utf-8"), "launcher")
        self.assertIn("9000", (self.target / "settings.toml").read_text(encoding="utf-8"))  # the user's settings stay

    def test_install_makes_the_shortcuts_chosen_and_says_when_to_restart(self):
        links = {
            "start_menu": Path(self.tmp.name) / "menu" / "kept.lnk",
            "desktop": Path(self.tmp.name) / "desk" / "kept.lnk",
            "startup": Path(self.tmp.name) / "startup" / "kept.lnk",
        }
        links["desktop"].parent.mkdir()
        links["desktop"].write_text("an old shortcut", encoding="utf-8")
        made = []
        with (
            mock.patch.object(install, "possible", return_value=""),
            mock.patch.object(install, "shortcut_paths", return_value=links),
            mock.patch.object(install, "make_shortcut", side_effect=lambda *made_with: made.append(made_with)),
        ):
            self.assertTrue(install.install(self.target, start_menu=True, desktop=False, startup=True))
            self.assertFalse(install.install(self.unzipped, start_menu=True, desktop=False))  # here: no restart
        self.assertEqual(made[0], (links["start_menu"], self.target.resolve(), ""))
        self.assertEqual(made[1], (links["startup"], self.target.resolve(), "serve --no-browser"))  # D209: no tab
        self.assertEqual(len(made), 3)  # the second install: the Start menu's alone
        self.assertFalse(links["desktop"].exists())  # unticked: the old one removed

    def test_kept_started_at_sign_in_switched_on_and_off(self):  # D209: "a configuration param to run kept"
        link = Path(self.tmp.name) / "Startup" / "kept.lnk"
        made = []

        def make(at, program, arguments=""):
            made.append((program, arguments))
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_text("a made-up shortcut", encoding="utf-8")

        with (
            mock.patch.object(install, "possible", return_value=""),
            mock.patch.object(install.sys, "platform", "win32"),
            mock.patch.object(
                install,
                "shortcut_paths",
                return_value={
                    "start_menu": link.with_name("m.lnk"),
                    "desktop": link.with_name("d.lnk"),
                    "startup": link,
                },
            ),
            mock.patch.object(install, "make_shortcut", side_effect=make),
        ):
            self.assertEqual(install.startup_state(), {"possible": "", "on": False})
            self.assertTrue(install.set_startup(True))
            self.assertEqual(made, [(self.unzipped.resolve(), "serve --no-browser")])  # the program running now
            self.assertTrue(install.startup_state()["on"])
            self.assertFalse(install.set_startup(False))
            self.assertFalse(link.exists())
            config.ROOT = Path(self.tmp.name) / "Documents"  # not a kept program folder (the source tree)
            config.ROOT.mkdir()
            self.assertIn("does not look like", install.startup_state()["possible"])
            with self.assertRaises(install.InstallError):
                install.set_startup(True)

    def test_install_is_refused_where_it_cannot_be_done(self):
        with mock.patch.object(install, "possible", return_value="only on Windows"):
            with self.assertRaises(install.InstallError):
                install.install(self.target, True, False)
        config.INSTALLED = False
        with mock.patch.object(install.sys, "platform", "win32"):
            self.assertIn("source tree", install.possible())

    def test_paths_are_shown_with_localappdata_and_read_back(self):
        local = str(Path(self.tmp.name) / "Local")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": local}), mock.patch.object(install.sys, "platform", "win32"):
            shown = install.shown(Path(local) / "Programs" / "kept")
            self.assertEqual(shown, "%LOCALAPPDATA%\\Programs\\kept")
            self.assertEqual(install.expand(f'"{shown}"'), Path(local) / "Programs" / "kept")
            self.assertEqual(install.shown(local), "%LOCALAPPDATA%")
            self.assertEqual(install.shown(local + "Other"), local + "Other")  # only the folder itself, not a prefix
            self.assertEqual(install.shown("D:\\kept"), "D:\\kept")

    def test_removing_kept_says_what_goes_and_refuses_what_is_not_kept(self):  # D137
        with (
            mock.patch.object(install, "possible", return_value=""),
            mock.patch.object(install, "shortcuts_state", return_value={"start_menu": True, "desktop": False}),
        ):
            state = install.removal_state()
            self.assertEqual(state["possible"], "")
            config.ROOT = Path(self.tmp.name) / "Documents"  # not a kept program folder
            config.ROOT.mkdir()
            self.assertIn("does not look like", install.removal_state()["possible"])
            with self.assertRaises(install.InstallError):
                install.remove()
        with self.assertRaises(install.InstallError):
            install.removal_script(Path("C:/100%/kept"), 4242, [])  # a path cmd would misread

    @unittest.skipUnless(sys.platform == "win32", "the removal script is Windows' cmd")
    def test_the_removal_script_waits_for_kept_then_deletes_the_program_and_the_shortcuts(self):
        import subprocess

        link = Path(self.tmp.name) / "menu" / "kept.lnk"
        link.parent.mkdir()
        link.write_text("a made-up shortcut", encoding="utf-8")
        kept = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])  # stands in for serve
        script = Path(self.tmp.name) / "remove.cmd"
        script.write_text(install.removal_script(self.unzipped, kept.pid, [link]), encoding="utf-8")
        subprocess.run(["cmd", "/c", str(script)], timeout=60, capture_output=True)
        self.assertIsNotNone(kept.poll())  # it waited for kept to end
        self.assertFalse(self.unzipped.exists())  # the program: gone
        self.assertFalse(link.exists())  # the shortcut: gone
        self.assertFalse(script.exists())  # and the script itself
        self.assertTrue((Path(self.tmp.name) / "Downloads").exists())  # nothing beside the program

    def test_a_restarted_kept_waits_for_the_one_before(self):
        with (
            mock.patch.dict(os.environ, {install.AFTER_ENV: "4242"}),
            mock.patch("kept.core.processes.running", side_effect=[True, True, False]) as running,
            mock.patch("kept.core.processes.agent_running", return_value=False),
            mock.patch.object(install.time, "sleep"),
        ):
            self.assertTrue(install.wait_for_previous())
            self.assertNotIn(install.AFTER_ENV, os.environ)  # not passed on to its jobs
        self.assertEqual(running.call_count, 3)
        self.assertFalse(install.wait_for_previous())  # an ordinary start: nothing to wait for


if __name__ == "__main__":
    unittest.main()
