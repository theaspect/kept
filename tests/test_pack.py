"""app\\kept.zip (D125): the package compiled and zipped, the same bytes each time, and kept run from it: the
program's folder found, its own files read from inside the zip, a traceback with its source line, the viewer's
static files served with no step out of their folder."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import pack_kept
from kept.viewer import viewer

EPOCH = 1796217856  # made-up: any fixed time


class PackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = Path(tempfile.mkdtemp())
        cls.package = cls.temp / "staging" / "kept"
        skip = shutil.ignore_patterns("__pycache__", "*.pyc")
        shutil.copytree(ROOT / "src" / "kept", cls.package, ignore=skip)
        cls.platform = cls.temp / "staging" / "plugpoints"
        shutil.copytree(ROOT / "lib" / "plugpoints" / "src" / "plugpoints", cls.platform, ignore=skip)
        made = {"version": "9.9.9", "build": "9.9.9+20260101.1111111", "commit": "1111111", "built_at": "2026-01-01"}
        (cls.package / "build.json").write_text(json.dumps(made), encoding="utf-8")
        cls.program = cls.temp / "program"
        cls.archive = cls.program / "app" / "kept.zip"
        pack_kept.pack([cls.package, cls.platform], cls.archive, EPOCH)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp, ignore_errors=True)

    def run_from_zip(self, code: str) -> dict:
        """`code` on this Python with the zip first on its path; it prints one JSON value. Put there by the code, not
        PYTHONPATH: the app's own Python (the build's tests) ignores PYTHONPATH, its ._pth file decides."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        first = f"import sys\nsys.path.insert(0, {str(self.archive)!r})\n"
        result = subprocess.run(
            [sys.executable, "-S", "-X", "utf8", "-c", first + code],
            cwd=self.temp,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_each_module_goes_in_with_its_compiled_code(self):
        with zipfile.ZipFile(self.archive) as z:
            names = z.namelist()
            compiled = z.read("kept/core/config.pyc")
            source = z.read("kept/core/config.py")
        self.assertEqual(names, sorted(names))
        self.assertIn("kept/viewer/web/viewer.css", names)
        self.assertIn("kept/build.json", names)
        self.assertFalse([n for n in names if "__pycache__" in n])
        self.assertEqual(compiled[:4], importlib.util.MAGIC_NUMBER)
        self.assertEqual(compiled[4:8], pack_kept.UNCHECKED_HASH)
        self.assertEqual(compiled[8:16], importlib.util.source_hash(source))
        self.assertEqual(len([n for n in names if n.endswith(".py")]), len([n for n in names if n.endswith(".pyc")]))

    def test_the_same_package_makes_the_same_bytes(self):
        again = self.temp / "again.zip"
        pack_kept.pack([self.package, self.platform], again, EPOCH)
        self.assertEqual(again.read_bytes(), self.archive.read_bytes())

    def test_kept_runs_from_the_zip(self):
        found = self.run_from_zip(
            "import json, traceback, zipimport\n"
            "import kept.core.config as c, kept.core.build as b, kept.core.registry as r\n"
            "try:\n"
            "    b.parse('not a version')\n"
            "except ValueError:\n"
            "    failure = traceback.format_exc()\n"
            "print(json.dumps({'archive': str(c.ARCHIVE), 'root': str(c.ROOT), 'installed': c.INSTALLED,\n"
            "    'zipped': isinstance(c.__loader__, zipimport.zipimporter), 'build': b.identity()['build'],\n"
            "    'css': len(c.package_file('viewer/web/viewer.css').read_bytes()), 'failure': failure,\n"
            "    'module_static': r.static_dir('compare').joinpath('compare.js').is_file()}))\n"
        )
        self.assertEqual(Path(found["archive"]), self.archive.resolve())
        self.assertEqual(Path(found["root"]), self.program.resolve())
        self.assertTrue(found["installed"])
        self.assertTrue(found["zipped"])
        self.assertEqual(found["build"], "9.9.9+20260101.1111111")
        self.assertEqual(found["css"], (ROOT / "src" / "kept" / "viewer" / "web" / "viewer.css").stat().st_size)
        self.assertIn("raise ValueError(", found["failure"])  # the source line, read from the zip
        self.assertTrue(found["module_static"])  # an extension's own web files, beside its module

    def test_static_files_are_found_by_their_parts_only(self):
        base = viewer.STATIC_DIR
        self.assertIsNotNone(viewer.static_file(base, "viewer.css"))
        self.assertIsNotNone(viewer.static_file(base, "components/home.js"))
        for outside in (
            "../viewer.py",
            "components/../../viewer.py",
            "/viewer.css",
            "C:/Windows/win.ini",
            "components\\home.js",
            "components",
            "",
            "missing.js",
        ):
            self.assertIsNone(viewer.static_file(base, outside), outside)


if __name__ == "__main__":
    unittest.main()
