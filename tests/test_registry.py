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
        self.assertTrue(all(found[n].steps is not None and found[n].settings for n in ("ocr", "whisper", "embeddings")))
        self.assertEqual(found["x"].engines[0].key, "fxembed")  # the sources' engines are theirs too (step 4)
        self.assertEqual(found["telegram"].engines[0].point, "transcripts.voice_sources")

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

    # D101 step 4: who still reaches into Telegram's package past its manifest; the list only shrinks
    REACHING_INTO_TELEGRAM: set[str] = set()  # none since step 5: Telegram's commands and routes are its own

    def test_a_messages_services_have_one_provider(self):  # store/items.py asks the source module (Telegram today)
        from kept.store import items
        message = {"content": {"@type": "messageText", "text": {"text": "see https://example.com/a", "entities": []}}}
        self.assertEqual(items.links_of(message), ["https://example.com/a"])
        with self.assertRaises(registry.Unavailable):
            registry.service("made-up-service")
        first = registry.register(registry.Manifest("fake-source", "Made up", services={"made-up-service": lambda: 1}))
        try:
            self.assertEqual(registry.service("made-up-service")(), 1)
            registry.register(registry.Manifest("fake-source", "Made up", services={"made-up-service": lambda: 2}))
            self.assertEqual(registry.service("made-up-service")(), 2)  # registering again replaces it
        finally:
            registry._modules.pop(first.name, None)
            registry._ordered = None
            registry._single.clear()

    def test_a_modules_commands_join_the_tree(self):  # D101 step 5
        import contextlib
        import io
        from kept.cli import tree
        ran = []
        fake = registry.register(registry.Manifest("fake-commands", "Made up", commands={
            "made-up": ("a made-up group", {"go": tree.Action("[--far]", "go somewhere made up",
                                                              lambda rest: ran.append(rest) or 0)})}))
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(tree.dispatch(["help"]), 0)
                self.assertEqual(tree.dispatch(["made-up", "go", "--far"]), 0)
                self.assertEqual(tree.dispatch(["made-up", "help"]), 0)
            self.assertIn("made-up   a made-up group: go", out.getvalue())
            self.assertIn("kept made-up go [--far]", out.getvalue())
            self.assertEqual(ran, [["--far"]])
            self.assertIn("telegram", list(tree.groups())[:1])  # Telegram's own, first, as before
        finally:
            registry._modules.pop(fake.name, None)
            registry._ordered = None
            registry._single.clear()

    def test_a_modules_routes_answer_in_the_viewer(self):  # D101 step 5
        import json
        import tempfile
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from kept.core import config
        from kept.store import archive
        from kept.viewer import viewer

        def refuse(db, request):
            raise registry.Refused("a made-up reason")

        fake = registry.register(registry.Manifest("fake-pages", "Made up", routes={
            "GET /api/made-up": lambda db, request: {"asked": request.get("q"), "chats": db.execute(
                "SELECT count(*) FROM chats").fetchone()[0]},
            "POST /api/made-up/echo": lambda db, request: {"echo": request.get("value")},
            "POST /api/made-up/refuse": refuse}))
        tmp = tempfile.TemporaryDirectory()
        saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(tmp.name)
        archive.connect().close()
        server = ThreadingHTTPServer(("127.0.0.1", 0), type("H", (viewer.Handler,), {"archive_path": archive.path()}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def ask(path, body=None, token=viewer.WRITE_TOKEN):
            request = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                             method="GET" if body is None else "POST", headers={"X-Token": token})
            try:
                with urllib.request.urlopen(request) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        try:
            self.assertEqual(ask("/api/made-up?q=words"), (200, {"asked": "words", "chats": 0}))
            self.assertEqual(ask("/api/made-up/echo", {"value": "made-up"}), (200, {"echo": "made-up"}))
            self.assertEqual(ask("/api/made-up/refuse", {}), (400, {"error": "a made-up reason"}))
            self.assertEqual(ask("/api/made-up/echo", {}, token="wrong")[0], 403)  # the write token still guards it
            self.assertEqual(ask("/api/made-up/nothing", {})[0], 404)
        finally:
            server.shutdown()
            server.server_close()
            config.OUTPUT_DIR, config.DATA_DIR = saved
            tmp.cleanup()
            registry._modules.pop(fake.name, None)
            registry._ordered = None
            registry._single.clear()
        self.assertIsNotNone(registry.route("GET", "/api/telegram"))  # Telegram's login state, its own route
        self.assertIsNotNone(registry.route("POST", "/api/telegram/start"))

    def test_only_the_listed_files_import_telegrams_code(self):
        import re
        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        pattern = re.compile(r"kept\.sources\.telegram\b|from kept\.sources import telegram\b")
        found = {str(f.relative_to(src)).replace("\\", "/") for f in src.rglob("*.py")
                 if pattern.search(f.read_text(encoding="utf-8"))}
        outside = {f for f in found if not f.startswith("sources/telegram/")} - {"installed.py"}  # the build's list
        self.assertEqual(outside - self.REACHING_INTO_TELEGRAM, set(), "new: call Telegram's services instead")
        self.assertEqual(self.REACHING_INTO_TELEGRAM - outside, set(), "no longer importing it: take it off the list")

    def test_search_fuses_every_provider_with_the_words(self):  # D101 step 3: providers behind one `search` service
        import sqlite3
        from kept.viewer import smart
        db = sqlite3.connect(":memory:")
        from kept.store import archive
        db.executescript("CREATE TABLE messages (chat_id, message_id, date); "
                         + archive.search_schema().replace("derived.", "") +  # the word index's own columns
                         "INSERT INTO messages VALUES (7, 1, 1), (7, 2, 2), (7, 3, 3);"
                         "INSERT INTO message_search (rowid, text, chat_id, message_id) VALUES (1, 'made-up words', 7, 1)")
        smart_hits = registry.register(registry.Manifest("fake-search", "A made-up search", publishes=("search:sound",),
                                                         services={"search": lambda *a: [(7, 2), (7, 1)]}))
        off = registry.register(registry.Manifest("off-search", "Off", publishes=("search:smell",), services={
            "search": lambda *a: (_ for _ in ()).throw(registry.Unavailable("switched off here"))}))
        try:
            found = smart.find(db, smart.parse("words"))
        finally:
            for name in (smart_hits.name, off.name):
                registry._modules.pop(name, None)
            registry._ordered = None
        self.assertEqual(found.keys[0], (7, 1))                      # by words and by the provider: first
        self.assertEqual(found.how[(7, 1)], "both")
        self.assertEqual(found.how[(7, 2)], "sound")                 # the provider's own label
        self.assertIn("switched off here", found.meaning_note)       # one that cannot run says why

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
