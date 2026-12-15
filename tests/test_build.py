"""The build (70-RELEASES, D076): versions follow Semantic Versioning 2.0.0 (its precedence, build metadata ignored);
pyproject.toml holds the one version; a build names its commit; only the upgrade plan imports transitional code."""

import re
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept import archive, build, vault  # noqa: E402

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "kept"


class SemverTest(unittest.TestCase):
    def test_versions_rank_as_semver_says(self):
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                   "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]  # semver.org's own example
        for lower, higher in zip(ordered, ordered[1:]):
            self.assertTrue(build.newer(higher, lower), f"{higher} > {lower}")
            self.assertFalse(build.newer(lower, higher), f"{lower} < {higher}")
        self.assertFalse(build.newer("0.1.0+20261215.abc1234", "0.1.0+dev.ffff"))  # build metadata: no precedence

    def test_what_is_not_a_version_is_refused(self):
        for bad in ("1.0", "01.0.0", "1.0.0-", "1.0.0+", "v1.0.0", "1.0.0-01", "Kept 0.1"):
            with self.assertRaises(ValueError, msg=bad):
                build.parse(bad)

    def test_the_one_version_is_semver(self):
        found = build.identity()
        build.parse(found["version"])
        build.parse(found["build"])
        self.assertTrue(found["build"].startswith(found["version"] + "+"))
        self.assertEqual(build.label(), f"Kept {found['version']}")

    def test_a_release_build_names_its_date_and_commit(self):
        made = build.for_release("0.2.0-rc.1", "a4f9da8", dirty=False, when=date(2026, 12, 15))
        self.assertEqual(made["build"], "0.2.0-rc.1+20261215.a4f9da8")
        self.assertEqual(build.for_release("0.2.0", "a4f9da8", dirty=True, when=date(2026, 12, 15))["build"],
                         "0.2.0+20261215.a4f9da8.dirty")
        self.assertEqual(made["formats"]["archive"], archive.SCHEMA_VERSION)
        self.assertEqual(made["formats"]["vault"], vault.FORMAT)
        with self.assertRaises(ValueError):
            build.for_release("0.2", "a4f9da8", dirty=False, when=date(2026, 12, 15))


class TransitionalTest(unittest.TestCase):
    def test_only_the_upgrade_plan_imports_transitional_code(self):
        pattern = re.compile(r"^\s*(from\s+(\.|kept\.?)\s*transitional|from\s+\.?\s*import\s+[^#\n]*\btransitional\b|"
                             r"import\s+kept\.transitional)", re.M)
        offenders = [p.name for p in PACKAGE.glob("*.py") if p.name != "upgrade.py"
                     and pattern.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])

    def test_each_transition_starts_with_its_card(self):
        for module in (PACKAGE / "transitional").glob("*.py"):
            if module.name == "__init__.py":
                continue
            head = module.read_text(encoding="utf-8")[:1500].lower()
            for word in ("from", "to", "introduced", "remove"):
                self.assertIn(word, head, f"{module.name}: its card says {word!r}")


if __name__ == "__main__":
    unittest.main()
