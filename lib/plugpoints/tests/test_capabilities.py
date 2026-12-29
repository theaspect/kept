"""Requirements and capabilities, as OSGi's module layer: who provides what a requirement asks for, which mandatory
requirements nothing meets, an order where providers come first; every plug-in's identity and services as
capabilities. Made-up plug-ins."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from plugpoints import Capability, Plugin, Registry, Requirement, Service

DATA = "test.data"


def made(*plugins: Plugin) -> Registry:
    registry = Registry(lambda: tuple(p.name for p in plugins))
    registry._loaded = True
    for plugin in plugins:
        registry.register(plugin, plugin.name)
    return registry


READER = Plugin(
    "reader", "Reads pictures", provides=(Capability(DATA, {"type": "text:ocr"}),),
    requires=(Requirement(DATA, "(type=file:*)", multiple=True),), version="1.4.0",
)  # fmt: skip
SOURCE = Plugin(
    "source", "A source", provides=(Capability(DATA, {"type": "file:photo"}), Capability(DATA, {"type": "file:video"})),
    services={"files-of-message": Service(lambda message: [], properties={"source": "made-up"})},
)  # fmt: skip
INDEX = Plugin(
    "index", "The index", requires=(
        Requirement(DATA, "(type=text:*)", multiple=True),
        Requirement("osgi.service", "(objectClass=files-of-message)"),
        Requirement("osgi.identity", "(&(osgi.identity=reader)(version>=1.2)(!(version>=2.0)))"),
    ),
)  # fmt: skip


class CapabilitiesTest(unittest.TestCase):
    def test_who_provides_what_a_requirement_asks_for(self):
        registry = made(INDEX, READER, SOURCE)
        found = registry.providers(Requirement(DATA, "(type=file:*)"))
        self.assertEqual(
            [(p.name, c.attributes["type"]) for p, c in found], [("source", "file:photo"), ("source", "file:video")]
        )
        self.assertEqual([p.name for p, _ in registry.providers(Requirement(DATA, "(type=text:*)"))], ["reader"])

    def test_identity_and_services_are_capabilities(self):
        registry = made(INDEX, READER, SOURCE)
        identity = registry.providers(Requirement("osgi.identity", "(osgi.identity=reader)"))[0][1]
        self.assertEqual(str(identity.attributes["version"]), "1.4.0")
        service = registry.providers(Requirement("osgi.service", "(&(objectClass=files-of-message)(source=made-up))"))
        self.assertEqual([p.name for p, _ in service], ["source"])

    def test_what_nothing_provides_is_said(self):
        self.assertEqual(made(INDEX, READER, SOURCE).unresolved(), [])
        without = made(INDEX, READER)  # no source: no files, no files-of-message service
        self.assertEqual(
            [(name, r.filter) for name, r in without.unresolved()],
            [("index", "(objectClass=files-of-message)"), ("reader", "(type=file:*)")],
        )
        optional = Plugin("o", "O", requires=(Requirement(DATA, "(type=nothing)", optional=True),))
        self.assertEqual(made(optional).unresolved(), [])
        old = Plugin("reader", "Old reader", provides=(Capability(DATA, {"type": "text:ocr"}),), version="2.1")
        self.assertIn(("index", INDEX.requires[2]), made(INDEX, old, SOURCE).unresolved())  # a version out of range

    def test_providers_come_first(self):
        registry = made(INDEX, READER, SOURCE)  # the build's order: index, reader, source
        self.assertEqual([p.name for p in registry.ordered()], ["source", "reader", "index"])

    def test_a_subclass_adds_capabilities_and_requirements_of_its_own(self):  # a host's own declaration
        from dataclasses import dataclass

        @dataclass(frozen=True)
        class Step(Plugin):
            makes: tuple[str, ...] = ()
            takes: tuple[str, ...] = ()

            def capabilities(self) -> list[Capability]:
                return [*super().capabilities(), *(Capability(DATA, {"type": t}) for t in self.makes)]

            def requirements(self) -> list[Requirement]:
                return [*super().requirements(), *(Requirement(DATA, f"(type={t})") for t in self.takes)]

        registry = made(Step("b", "B", takes=("x",)), Step("a", "A", makes=("x",)))
        self.assertEqual([p.name for p in registry.ordered()], ["a", "b"])
        self.assertEqual(made(Step("b", "B", takes=("y",))).unresolved()[0][1].filter, "(type=y)")

    def test_a_circle_is_said(self):
        a = Plugin("a", "A", provides=(Capability(DATA, {"type": "x"}),), requires=(Requirement(DATA, "(type=y)"),))
        b = Plugin("b", "B", provides=(Capability(DATA, {"type": "y"}),), requires=(Requirement(DATA, "(type=x)"),))
        with self.assertRaisesRegex(ValueError, "a, b"):
            made(a, b).ordered()


if __name__ == "__main__":
    unittest.main()
