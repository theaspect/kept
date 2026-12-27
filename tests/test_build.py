"""The build (70-RELEASES, D076): versions follow Semantic Versioning 2.0.0 (its precedence, build metadata ignored);
pyproject.toml holds the one version; a build names its commit; only the upgrade plan imports transitional code."""

import re
import sys
import unittest
from datetime import date
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import build
from kept.keys import vault
from kept.store import archive

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "kept"


class SemverTest(unittest.TestCase):
    def test_versions_rank_as_semver_says(self):
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
        ]  # semver.org's own example
        for lower, higher in pairwise(ordered):
            self.assertTrue(build.newer(higher, lower), f"{higher} > {lower}")
            self.assertFalse(build.newer(lower, higher), f"{lower} < {higher}")
        self.assertFalse(build.newer("0.1.0+20261215.abc1234", "0.1.0+dev.ffff"))  # build metadata: no precedence

    def test_what_is_not_a_version_is_refused(self):
        for bad in ("1.0", "01.0.0", "1.0.0-", "1.0.0+", "v1.0.0", "1.0.0-01", "kept 0.1"):
            with self.assertRaises(ValueError, msg=bad):
                build.parse(bad)

    def test_the_one_version_is_semver(self):
        found = build.identity()
        build.parse(found["version"])
        build.parse(found["build"])
        self.assertTrue(found["build"].startswith(found["version"] + "+"))
        self.assertEqual(build.label(), f"kept {found['version']}")

    def test_the_build_and_the_install_know_no_store_vault_or_agent(self):  # lean core item 19 (D157)
        import re

        core = Path(__file__).resolve().parents[1] / "src" / "kept" / "core"
        for name in ("build.py", "install.py"):
            source = (core / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"from kept\.(store|keys)\b|import kept\.(store|keys)\b", source), name)

    def test_a_release_build_names_its_date_and_commit(self):
        from kept import upgrade

        formats = upgrade.formats()
        made = build.for_release("0.2.0-rc.1", "a4f9da8", dirty=False, when=date(2026, 12, 15), formats=formats)
        self.assertEqual(made["build"], "0.2.0-rc.1+20261215.a4f9da8")
        self.assertEqual(
            build.for_release("0.2.0", "a4f9da8", dirty=True, when=date(2026, 12, 15), formats=formats)["build"],
            "0.2.0+20261215.a4f9da8.dirty",
        )
        self.assertEqual(made["formats"]["archive"], archive.SCHEMA_VERSION)
        self.assertEqual(made["formats"]["vault"], vault.FORMAT)
        with self.assertRaises(ValueError):
            build.for_release("0.2", "a4f9da8", dirty=False, when=date(2026, 12, 15), formats={})


class SubmoduleTest(unittest.TestCase):
    def test_each_submodule_is_pinned_where_depbook_approved_it(self):
        """A submodule's commit moves only with its approval (Q86): the repository's pin is one depbook approved."""
        import subprocess

        root = Path(__file__).resolve().parents[1]
        try:
            listed = subprocess.run(
                ["git", "ls-files", "--stage", "--", "third_party"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        pins = {line.split("\t")[1]: line.split()[1] for line in listed.splitlines() if line.startswith("160000 ")}
        self.assertEqual(
            sorted(pins), ["third_party/llama.cpp", "third_party/td", "third_party/vcpkg", "third_party/whisper.cpp"]
        )
        from approvals import approved_text

        approved = approved_text()
        for path, commit in pins.items():
            self.assertIn(commit[:8], approved, f"{path} at {commit[:8]}: not a commit depbook approved")


class TransitionalTest(unittest.TestCase):
    def test_only_the_upgrade_plan_imports_transitional_code(self):
        pattern = re.compile(
            r"^\s*(from\s+(\.|kept\.?)\s*transitional|from\s+\.?\s*import\s+[^#\n]*\btransitional\b|"
            r"import\s+kept\.transitional)",
            re.M,
        )
        offenders = [
            p.name
            for p in PACKAGE.glob("*.py")
            if p.name != "upgrade.py" and pattern.search(p.read_text(encoding="utf-8"))
        ]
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


class EditedPortsTest(unittest.TestCase):  # D223: vcpkg's ports with kept's edits, made at build time
    def setUp(self):
        import importlib
        import tempfile

        scripts = str(Path(__file__).resolve().parents[1] / "scripts")
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        self.ports = importlib.import_module("vcpkg_ports")
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

    def registry(self, line):
        port = self.tmp / "registry" / "openssl"
        (port / "windows").mkdir(parents=True)
        (port / "vcpkg.json").write_text('{"name": "openssl"}\n', encoding="utf-8")
        (port / "windows" / "portfile.cmake").write_text(f"# made up\n{line}\nmore\n", encoding="utf-8")
        return self.tmp / "registry"

    def test_the_compiler_is_named_without_its_path(self):
        line = "cmake_path(NATIVE_PATH VCPKG_DETECTED_CMAKE_C_COMPILER NORMALIZE cc)"
        into = self.tmp / "edited"
        self.assertEqual(self.ports.make(self.registry(line), into), ["openssl"])
        text = (into / "openssl" / "windows" / "portfile.cmake").read_text(encoding="utf-8")
        self.assertIn(f'{line}\nset(cc "cl.exe")', text)
        self.assertTrue((into / "openssl" / "vcpkg.json").exists())  # the rest of the port as the registry has it

    def test_a_changed_port_stops_the_build(self):
        with self.assertRaises(self.ports.Stale):
            self.ports.make(self.registry("set(cc somewhere)"), self.tmp / "edited")


class ReproducibleEnvTest(unittest.TestCase):  # D223: what every compiler of the native parts is given
    def setUp(self):
        import importlib.util

        scripts = Path(__file__).resolve().parents[1] / "scripts"
        sys.path.insert(0, str(scripts))
        self.addCleanup(sys.path.remove, str(scripts))
        spec = importlib.util.spec_from_file_location("build_script", scripts / "build.py")
        assert spec and spec.loader
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)

    def test_every_machine_gives_the_compiler_one_name(self):
        import os
        from unittest import mock

        script = self.script
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(script, "parts_epoch", lambda: "1"):
            script.reproducible_env()
            self.assertEqual(os.environ["_CLUSTER_NETWORK_NAME_"], "KEPT")  # what GetComputerNameW answers cl
            self.assertEqual(os.environ["CL"], "/Brepro")

    def part_built_after(self, recorded_recipe):
        """A part whose last build was stamped with recorded_recipe: is its old object still there after a build?"""
        import json
        import tempfile
        from unittest import mock

        script, root = self.script, Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, root, True)
        (root / "build" / "objs").mkdir(parents=True)
        (root / "build" / "objs" / "old.obj").write_bytes(b"made up")
        (root / "stamps").mkdir()
        (root / "stamps" / "p.json").write_text(json.dumps({"key": f"{recorded_recipe}|x"}), encoding="utf-8")
        command = [sys.executable, "-c", "open('out.dll', 'w').close()"]
        part = script.Part("p", "a made-up part", command, ["out.dll"], objects="build/objs")
        with mock.patch.object(script, "ROOT", root), mock.patch.object(script, "STAMPS", root / "stamps"):
            with mock.patch.object(script, "say", lambda *_: None):
                script.build_part(part, force=True)
        return (root / "build" / "objs" / "old.obj").exists()

    def test_a_new_recipe_builds_from_scratch(self):  # Ninja would keep objects compiled under the old one
        self.assertFalse(self.part_built_after("reproducible-0"))

    def test_the_same_recipe_keeps_the_objects(self):
        self.assertTrue(self.part_built_after(self.script.RECIPE))
