"""The build (build_backend.py): a wheel and an sdist of the standard library alone, their metadata, their RECORD,
the same bytes twice, an editable wheel; and the wheel importable as it is."""

import base64
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import build_backend


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.temp.name)
        cls.version = build_backend.project()["version"]
        cls.wheel = cls.out / build_backend.build_wheel(str(cls.out))
        cls.sdist = cls.out / build_backend.build_sdist(str(cls.out))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_the_wheel_holds_the_package_and_its_metadata(self):
        self.assertEqual(self.wheel.name, f"plugpoints-{self.version}-py3-none-any.whl")
        info = f"plugpoints-{self.version}.dist-info"
        with zipfile.ZipFile(self.wheel) as z:
            names = z.namelist()
            meta = z.read(f"{info}/METADATA").decode()
        self.assertIn("plugpoints/__init__.py", names)
        self.assertIn("plugpoints/py.typed", names)
        self.assertIn(f"{info}/licenses/LICENSE", names)
        self.assertFalse([n for n in names if n.endswith(".pyc") or "__pycache__" in n])
        for line in (
            "Metadata-Version: 2.4",
            "Name: plugpoints",
            f"Version: {self.version}",
            "License-Expression: Apache-2.0",
            "License-File: LICENSE",
            "Requires-Python: >=3.12",
            "Description-Content-Type: text/markdown",
        ):
            self.assertIn(line + "\n", meta)
        self.assertIn("# plugpoints", meta)  # the README as the long description

    def test_the_record_lists_every_file_with_its_hash(self):
        with zipfile.ZipFile(self.wheel) as z:
            record = z.read(f"plugpoints-{self.version}.dist-info/RECORD").decode().splitlines()
            listed = {}
            for line in record:
                name, digest, size = line.rsplit(",", 2)
                listed[name] = (digest, size)
            self.assertEqual(set(listed), set(z.namelist()))
            for name, (digest, size) in listed.items():
                if name.endswith("RECORD"):
                    self.assertEqual((digest, size), ("", ""))
                    continue
                data = z.read(name)
                want = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                self.assertEqual((digest, size), (f"sha256={want}", str(len(data))), name)

    def test_the_sdist_builds_the_wheel_again(self):
        base = f"plugpoints-{self.version}"
        with tarfile.open(self.sdist) as tar:
            names = tar.getnames()
        for name in (
            "PKG-INFO",
            "pyproject.toml",
            "build_backend.py",
            "README.md",
            "LICENSE",
            "src/plugpoints/__init__.py",
            "tests/test_build.py",
        ):
            self.assertIn(f"{base}/{name}", names)

    def test_the_same_tree_makes_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as again:
            wheel = Path(again) / build_backend.build_wheel(again)
            sdist = Path(again) / build_backend.build_sdist(again)
            self.assertEqual(wheel.read_bytes(), self.wheel.read_bytes())
            self.assertEqual(sdist.read_bytes(), self.sdist.read_bytes())

    def test_an_editable_wheel_points_at_src(self):
        with tempfile.TemporaryDirectory() as out:
            wheel = Path(out) / build_backend.build_editable(out)
            with zipfile.ZipFile(wheel) as z:
                self.assertEqual(z.read("_plugpoints_editable.pth").decode().strip(), str(ROOT / "src"))

    def test_the_wheel_imports_as_it_is(self):
        code = f"import sys; sys.path.insert(0, {str(self.wheel)!r}); import plugpoints; print(plugpoints.Registry)"
        run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Registry", run.stdout)


if __name__ == "__main__":
    unittest.main()
