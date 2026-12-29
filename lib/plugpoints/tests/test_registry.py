"""The registry: points, plug-ins, services and the build's order, on made-up plug-ins; the README's example as
written; and that the package imports the standard library alone."""

import ast
import re
import subprocess
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugpoints import Plugin, Point, Registry, Service, Unavailable


@dataclass(frozen=True)
class Item:
    label: str
    order: int = 0


ITEMS = Point("test.items", Item)
SORTED = Point("test.items", Item, order=lambda item: item.order)
ONE = Point("test.one", str, many=False)


def made(composition: tuple[str, ...] = ("first", "second")) -> Registry:
    registry = Registry(lambda: composition)
    registry._loaded = True  # nothing to import: the plug-ins are registered by hand, as from those packages
    return registry


class PlugpointsTest(unittest.TestCase):
    def test_the_build_order_is_the_compositions_not_the_registrations(self):
        registry = made()
        registry.register(Plugin("b", "B", contributes={"test.items": (Item("from b"),)}), "second")
        registry.register(Plugin("a", "A", contributes={"test.items": (Item("from a"),)}), "first")
        self.assertEqual([p.name for p in registry.plugins()], ["a", "b"])
        self.assertEqual([i.label for i in registry.contributions(ITEMS)], ["from a", "from b"])

    def test_a_plugin_from_a_package_outside_the_build_counts_for_nothing(self):
        registry = made()
        registry.register(Plugin("stray", "Stray", services={"s": Service(lambda: 1)}), "elsewhere")
        self.assertEqual(registry.plugins(), [])
        with self.assertRaises(Unavailable):
            registry.service("s")
        self.assertEqual(registry.ask("s", missing="none"), "none")

    def test_a_point_orders_its_contributions_and_checks_their_type(self):
        registry = made()
        registry.register(Plugin("a", "A", contributes={"test.items": (Item("late", 20), Item("early", 10))}), "first")
        self.assertEqual([i.label for i in registry.contributions(SORTED)], ["early", "late"])
        self.assertEqual([p.name for p, _ in registry.contributors(SORTED)], ["a", "a"])
        registry.register(Plugin("b", "B", contributes={"test.items": ("not an Item",)}), "second")
        with self.assertRaisesRegex(TypeError, "b contributes a str to test.items"):
            registry.contributions(ITEMS)

    def test_a_point_taking_one_uses_the_first(self):
        registry = made()
        with self.assertRaises(Unavailable):
            registry.one(ONE)
        registry.register(Plugin("b", "B", contributes={"test.one": ("b's",)}), "second")
        registry.register(Plugin("a", "A", contributes={"test.one": ("a's",)}), "first")
        self.assertEqual(registry.one(ONE), "a's")
        self.assertEqual(registry.ambiguous(), [])  # ONE is not declared here: only declared points are looked at
        registry.declare(ONE)
        registry.declare(ITEMS)
        registry.register(Plugin("c", "C", contributes={"test.items": (Item("one"), Item("two"))}), "first")
        self.assertEqual(registry.ambiguous(), [("test.one", ["a", "b"])])  # b's is never read; many-points aside

    def test_services_first_in_order_or_the_named_plugins(self):
        registry = made()
        registry.register(Plugin("a", "A", services={"greet": Service(lambda who: f"a greets {who}")}), "first")
        registry.register(Plugin("b", "B", services={"greet": Service(lambda who: f"b greets {who}")}), "second")
        self.assertEqual(registry.ask("greet", "someone"), "a greets someone")
        self.assertEqual(registry.service("greet", "b")("someone"), "b greets someone")
        self.assertEqual(len(registry.services("greet")), 2)
        with self.assertRaises(Unavailable):
            registry.service("greet", "c")

    def test_a_trial_counts_for_its_length_and_every_change_is_seen(self):
        registry = made()
        before = registry.generation
        with registry.trial(Plugin("t", "T", contributes={"test.items": (Item("tried"),)})):
            self.assertEqual([i.label for i in registry.contributions(ITEMS)], ["tried"])
        self.assertEqual(registry.contributions(ITEMS), [])  # gone again, the cached lookup with it
        self.assertGreater(registry.generation, before)

    def test_a_trial_named_like_a_real_plugin_gives_it_back(self):  # it once took the real one out for good
        registry = made()
        real = registry.register(Plugin("a", "A", contributes={"test.items": (Item("real"),)}), "first")
        with registry.trial(Plugin("a", "Stand-in", contributes={"test.items": (Item("stand-in"),)})):
            self.assertEqual([i.label for i in registry.contributions(ITEMS)], ["stand-in"])
        self.assertEqual([i.label for i in registry.contributions(ITEMS)], ["real"])
        self.assertIs(registry.plugin("a"), real)
        self.assertEqual(registry.package_of("a"), "first")

    def test_a_contribution_to_an_undeclared_point_is_found(self):
        registry = made()
        registry.register(
            Plugin("a", "A", contributes={"test.items": (Item("x"),), "test.itmes": (Item("y"),)}), "first"
        )
        self.assertIs(registry.declare(ITEMS), ITEMS)
        self.assertEqual(registry.points(), [ITEMS])
        self.assertEqual(registry.undeclared(), [("a", "test.itmes")])  # the typo, never read

    def test_a_plugin_without_files_has_no_folder(self):
        registry = made()
        registry.register(Plugin("a", "A"), "first")
        self.assertIsNone(registry.resources("a"))
        self.assertIsNone(registry.resources("missing"))

    def test_it_imports_the_standard_library_alone(self):
        for path in (ROOT / "src" / "plugpoints").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module or ""]
                outside = [n for n in names if n.split(".")[0] not in sys.stdlib_module_names | {"plugpoints"}]
                self.assertFalse(outside, path.name)

    def test_the_readmes_example_runs_as_written(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        example = re.search(r"## A quick example\s+```python\n(.*?)```", readme, re.S)
        self.assertIsNotNone(example)
        assert example is not None
        run = subprocess.run(
            [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\n" + example[1]],
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), ["Monthly report", "report for 2026-01"])


if __name__ == "__main__":
    unittest.main()
