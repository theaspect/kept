"""The registry of modules and the runner's order by type (D101): modules declare what they accept, produce, publish
and consume; a step waits for whoever makes what it accepts. No engine runs: settings off, fakes for steps."""

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kept.core import registry  # noqa: E402
from kept.core.settings import Settings  # noqa: E402
from kept.steps.ocr import OcrSettings  # noqa: E402
from kept.steps.speech import TranscriptSettings  # noqa: E402
from kept.steps.vectors import SearchSettings  # noqa: E402
from kept.steps import pipeline  # noqa: E402
from test_pipeline import FakeStep, memory  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_types_match_by_family(self):
        self.assertTrue(registry.matches("text:", "text:ocr"))
        self.assertTrue(registry.matches("file:video", "file:"))
        self.assertFalse(registry.matches("text:", "file:"))
        self.assertFalse(registry.matches("file:audio", "file:video"))
        producers = {"downloads": ("file:",), "ocr": ("text:ocr",), "whisper": ("text:transcript",), "index": ()}
        self.assertEqual(registry.upstream(("text:",), producers), ("ocr", "whisper"))
        self.assertEqual(registry.upstream(("file:image", "file:video"), producers), ("downloads",))
        self.assertEqual(registry.upstream(("text:ocr",), producers, own="ocr"), ())  # never itself

    def test_the_build_registers_its_modules_with_their_four_parts(self):
        found = {m.name: m for m in registry.modules()}
        self.assertTrue({"ocr", "whisper", "embeddings"} <= set(found))
        self.assertEqual(found["ocr"].accepts, ("file:image", "file:video"))
        self.assertEqual(found["whisper"].produces, ("text:transcript",))
        self.assertEqual(found["embeddings"].accepts, ("text:",))
        self.assertEqual([m.name for m in registry.publishing("search")], ["embeddings"])  # by meaning
        self.assertTrue(all(m.steps is not None and m.settings for m in found.values()))

    def test_modules_turned_off_give_no_steps(self):
        off = Settings(ocr=OcrSettings(engines=()), transcripts=TranscriptSettings(sources=(), voice_sources=()),
                       search=SearchSettings(meaning=False))
        self.assertEqual(registry.steps(off), [])


    def test_modules_publish_their_settings_and_the_page_gathers_them(self):
        from kept.steps import ocr, speech, vectors
        from kept.viewer import settings_page
        self.assertIs(settings_page.SETTINGS["ocr.engines"], ocr.DECLARES["ocr.engines"])  # declared by the module
        self.assertIs(settings_page.SETTINGS["transcripts.sources"], speech.DECLARES["transcripts.sources"])
        self.assertIs(settings_page.SETTINGS["search.meaning"], vectors.DECLARES["search.meaning"])
        self.assertEqual(list(settings_page.SECTIONS)[:3], ["transcripts", "ocr", "search"])  # the build's order
        self.assertEqual(settings_page.SECTIONS["ocr"][1], "Text in pictures")
        self.assertIn("sync.reread_days", settings_page.SETTINGS)  # the core's own sections stay
        source = Path(settings_page.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"ocr.engines"', source)  # no longer written in the page

    def test_a_modules_tables_are_read_only_by_the_module(self):  # Q117: through its services, never its tables
        import re
        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        allowed = {"store/archive.py"}  # the schema
        owners = {"ocr": {"steps/ocr.py", "store/readings.py", "steps/vision.py"}, "whisper": {"steps/speech.py"},
                  "embeddings": {"steps/vectors.py"}}
        for module in registry.modules():
            for table in module.tables:
                pattern = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE|TABLE)\s+(derived\.)?{table}\b", re.IGNORECASE)
                readers = {str(f.relative_to(src)).replace("\\", "/") for f in src.rglob("*.py")
                           if pattern.search(f.read_text(encoding="utf-8"))}
                self.assertLessEqual(readers, allowed | owners.get(module.name, set()), (module.name, table))

class TypedOrderTest(unittest.TestCase):
    def test_a_step_waits_for_whoever_makes_what_it_accepts(self):
        runner = pipeline.Runner(memory)
        runner.IDLE_WAIT = 0.05
        runner.producer("downloads", produces=("file:",))
        reader = FakeStep("reader", [])            # accepts files, makes text
        reader.accepts, reader.produces = ("file:image",), ("text:ocr",)
        class Index(FakeStep):  # its work is what the reader kept, as a real step reads it from the archive
            def pending(self, db):
                with reader.lock, self.lock:
                    return [pipeline.Work(f"text of {k}") for k in reader.kept if f"text of {k}" not in self.kept]
        index = Index("index", [])                 # accepts any text, waits for the reader (not for downloads)
        index.accepts, index.produces = ("text:",), ()

        def produce():
            for key in "xy":
                time.sleep(0.03)
                with reader.lock:
                    reader.items.append(key)
                runner.produced("downloads")
            runner.finished("downloads")
        threading.Thread(target=produce).start()
        report = runner.run([reader, index])
        self.assertEqual(runner._after, {"reader": ("downloads",), "index": ("reader",)})
        self.assertEqual(sorted(index.kept), ["text of x", "text of y"])  # it waited for the reader's work
        self.assertEqual(report.kept["reader"], 2)


if __name__ == "__main__":
    unittest.main()
