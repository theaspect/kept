"""Services as OSGi's: a ranking and properties, several under one name, found by name and filter, the highest ranking
first; a bare value still works, deprecated (D008). Made-up plug-ins."""

import sys
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugpoints import Plugin, Registry, Service, Unavailable


def made(*plugins: Plugin) -> Registry:
    registry = Registry(lambda: ("first", "second", "third"))
    registry._loaded = True
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        for plugin, package in zip(plugins, ("first", "second", "third"), strict=False):
            registry.register(plugin, package)
    return registry


def translator(name: str) -> str:
    return name


SMALL = Service(lambda: "0.8b", ranking=1, properties={"language": "ru", "local": True})
BIG = Service(lambda: "4b", ranking=2, properties={"language": "ru", "local": True})
GROK = Service(lambda: "grok", ranking=3, properties={"language": "ru", "local": False, "takes": ["x.post"]})


class ServicesTest(unittest.TestCase):
    def test_the_highest_ranking_first_then_the_build_order(self):
        registry = made(
            Plugin("models", "Models", services={"translator": (SMALL, BIG)}),
            Plugin("x", "X", services={"translator": GROK}),
            Plugin("other", "Other", services={"translator": Service(lambda: "other", ranking=2)}),
        )
        self.assertEqual([f() for f in registry.services("translator")], ["grok", "4b", "other", "0.8b"])
        self.assertEqual(registry.service("translator")(), "grok")
        self.assertEqual(registry.service("translator", plugin="models")(), "4b")
        self.assertEqual([r.plugin.name for r in registry.references("translator")], ["x", "models", "other", "models"])

    def test_found_by_a_filter_over_their_properties(self):
        registry = made(
            Plugin("models", "Models", services={"translator": (SMALL, BIG)}),
            Plugin("x", "X", services={"translator": GROK}),
        )
        self.assertEqual([f() for f in registry.services("translator", "(local=true)")], ["4b", "0.8b"])
        self.assertEqual(registry.service("translator", filter="(service.ranking<=1)")(), "0.8b")
        self.assertEqual(registry.services("translator", "(takes=x.post)")[0](), "grok")
        self.assertEqual(registry.services("translator", "(plugin=models)")[0](), "4b")
        self.assertEqual(registry.ask("translator", filter="(language=en)", missing="none"), "none")
        with self.assertRaises(Unavailable):
            registry.service("translator", filter="(language=en)")

    def test_a_bare_value_works_and_is_deprecated(self):
        registry = Registry(lambda: ("first",))
        registry._loaded = True
        with warnings.catch_warnings(record=True) as said:
            warnings.simplefilter("always")
            registry.register(Plugin("old", "Old", services={"translator": translator}), "first")
            registry.register(Plugin("new", "New", services={"translator": Service(translator)}), "first")
        self.assertEqual([str(w.message) for w in said if w.category is DeprecationWarning],
                         ["plug-in old: publish translator as Service(...); a bare value is deprecated"])  # fmt: skip
        self.assertEqual(registry.services("translator"), [translator, translator])
        self.assertEqual(registry.ask("translator", "ok"), "ok")

    def test_a_tuple_of_values_is_one_bare_value_not_several(self):
        registry = made(Plugin("old", "Old", services={"formats": ("pdf", "zip")}))
        self.assertEqual(registry.services("formats"), [("pdf", "zip")])


if __name__ == "__main__":
    unittest.main()
