"""The vendored frontend libraries (Q74): every file as the manifest says, and nothing that loads from outside."""

import hashlib
import json
import sys
import unittest
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[1] / "src" / "kept" / "viewer" / "web" / "vendor"


class VendorTest(unittest.TestCase):
    def test_every_file_matches_the_manifest_and_nothing_else_is_there(self):
        manifest = json.loads((VENDOR / "MANIFEST.json").read_text(encoding="utf-8"))
        for path, digest in manifest.items():
            self.assertEqual(hashlib.sha256((VENDOR / path).read_bytes()).hexdigest(), digest, path)
        present = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file()} - {"MANIFEST.json"}
        self.assertEqual(present, set(manifest))  # no file added by hand

    def test_the_theme_that_loads_outside_fonts_is_not_there(self):
        self.assertFalse((VENDOR / "webawesome" / "styles" / "themes" / "awesome.css").exists())


if __name__ == "__main__":
    unittest.main()
