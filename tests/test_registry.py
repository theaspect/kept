"""The registry of modules and the runner's order by type (D101): modules declare what they accept, produce, publish
and consume; a step waits for whoever makes what it accepts. No engine runs: settings off, fakes for steps."""

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kept.core import dataflow, registry
from kept.core import settings as settings_file
from kept.core.settings import LinkSettings, Settings
from kept.steps import pipeline
from kept.steps.ocr.ocr import OcrSettings
from kept.steps.speech import TranscriptSettings
from kept.steps.vectors import SearchSettings
from test_pipeline import FakeStep, memory

# the modules declaring kept's extension points (D218): their consumers
CONSUMERS = (
    "kept.viewer.tray",
    "kept.core.progress",
    "kept.viewer.viewer",
    "kept.guide",
    "kept.store.items",
    "kept.store.chat_settings",
    "kept.cli.tree",
    "kept.core.settings",
    "kept.core.catalog",
    "kept.core.dataflow",
    "kept.core.limits",
    "kept.steps.modules",
    "kept.steps.models",
    "kept.store.archive",
    "kept.store.datafolder",
    "kept.runs.jobs",
    "kept.runs.doctor",
)


class RegistryTest(unittest.TestCase):
    def test_the_places_a_text_names_come_from_the_sections_and_the_modules_pages(self):  # D213
        from kept.viewer import viewer

        places = viewer.places_view()
        self.assertEqual(places["settings"]["People"], "faces")  # a module's section, by its title
        self.assertEqual(places["settings"]["Tube videos"], "youtube")
        self.assertEqual(places["settings"]["Proxy"], "proxy")  # the core's own
        self.assertEqual(places["pages"]["People page"], "/people")  # a module's page
        self.assertEqual(places["pages"]["Compare page"], "/compare")  # by its menu's words ("🔍 Compare")
        page = registry.Page("Made up", "🧪 Made up", "made-up", "kept-made-up", "made-up.js")
        made_up = registry.Plugin(name="made-up", title="Made up", contributes={"kept.pages": ({"/made-up": page},)})
        with registry.trial(made_up):
            self.assertEqual(viewer.places_view()["pages"]["Made up page"], "/made-up")

    def test_the_search_help_names_each_modules_kind_of_text(self):  # D216: seen: from the modules
        from kept.viewer import viewer

        self.assertEqual(
            viewer.seen_kinds(),
            [
                ("text", "the message's own text"),
                ("transcript", "what is said in it"),
                ("ocr", "text in its pictures"),
                ("captions", "a linked post's captions"),
                ("translation", "its translation"),
            ],
        )
        made_up = registry.Plugin(
            name="made-up",
            title="Made up",
            services={"texts-of-message": registry.Service(lambda *a: {})},
            contributes={
                "kept.text-words": ("made-up words",),
                "kept.dataflow": (registry.Dataflow(produces=("text:made_up",)),),
            },
        )
        with registry.trial(made_up):
            self.assertIn(("made_up", "made-up words"), viewer.seen_kinds())

    def test_a_chats_source_says_how_its_chats_behave(self):  # D217: never "is it Telegram?"
        from kept.store import items, status

        telegram, x = 1111, -7_000_000_000_000_005  # made-up ids: one of Telegram's, one in X's band
        self.assertEqual((items.source_of_chat(telegram), items.source_of_chat(x)), ("telegram", "x"))
        self.assertEqual((items.synced(telegram), items.synced(x)), (True, False))
        self.assertEqual((status.live_word(telegram), status.live_word(x)), ("● syncing now", "● importing now"))
        self.assertEqual(items.chat_source(x)[1].mark[0], "source-x")
        band = registry.ChatSource(band=(-5_000_000_000_000_010, -5_000_000_000_000_000), live="reading now")
        with registry.trial(registry.Plugin(name="made-up", title="Made up", contributes={"kept.chats": (band,)})):
            chat = -5_000_000_000_000_001
            self.assertEqual((items.source_of_chat(chat), status.live_word(chat)), ("made-up", "● reading now"))
            self.assertIn(f"NOT BETWEEN {band.band[0]} AND {band.band[1]}", items.telegram_only())
        self.assertEqual(items.source_of_chat(-5_000_000_000_000_001), "telegram")  # gone with it

    def test_types_match_by_family(self):
        self.assertTrue(dataflow.matches("text:", "text:ocr"))
        self.assertTrue(dataflow.matches("file:video", "file:"))
        self.assertFalse(dataflow.matches("text:", "file:"))
        self.assertFalse(dataflow.matches("file:audio", "file:video"))
        producers = {"downloads": ("file:",), "ocr": ("text:ocr",), "whisper": ("text:transcript",), "index": ()}
        self.assertEqual(dataflow.upstream(("text:",), producers), ("ocr", "whisper"))
        self.assertEqual(dataflow.upstream(("file:image", "file:video"), producers), ("downloads",))
        self.assertEqual(dataflow.upstream(("text:ocr",), producers, own="ocr"), ())  # never itself
        self.assertEqual(registry.family("file:image"), "(|(type=file:image*)(type=file:))")  # as OSGi filters

    def test_a_modules_dataflow_is_its_capabilities_and_requirements(self):  # plugpoints D008, kept D238
        ocr = registry.REGISTRY.plugin("ocr")
        made = registry.REGISTRY.providers(registry.Requirement(registry.DATA, registry.family("text:")))
        self.assertIn("ocr", {p.name for p, _ in made})
        self.assertIn(registry.Requirement(registry.RESOURCE, "(name=gpu)", optional=True), ocr.requirements())
        takes = [r for r in ocr.requirements() if r.namespace == registry.DATA]
        self.assertTrue(takes and all(r.optional and r.multiple for r in takes))
        self.assertEqual([m.name for m in dataflow.publishing("search")], ["embeddings"])

    def test_the_build_resolves(self):  # as OSGi's resolver would: no mandatory requirement unmet, no circle
        self.assertEqual(registry.REGISTRY.unresolved(), [])
        self.assertTrue(registry.REGISTRY.ordered())
        self.assertEqual(registry.REGISTRY.ambiguous(), [])  # no point taking one has two (plugpoints D009)

    def test_every_service_the_code_asks_for_is_published(self):  # "a service nobody publishes" (Q286)
        import ast

        asked: dict[str, set[str]] = {}
        root = Path(registry.__file__).resolve().parents[1]
        for path in root.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                func = node.func if isinstance(node, ast.Call) else None
                if not (
                    isinstance(func, ast.Attribute)
                    and func.attr in ("service", "services", "ask")
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "registry"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    continue
                asked.setdefault(node.args[0].value, set()).add(path.relative_to(root).as_posix())
        self.assertGreater(len(asked), 20)
        unmet = {
            name: sorted(where)
            for name, where in asked.items()
            if not registry.REGISTRY.providers(registry.Requirement("osgi.service", f"(objectClass={name})"))
        }
        self.assertEqual(unmet, {})

    def test_the_build_registers_its_modules_with_their_four_parts(self):
        found = {m.name: m for m in registry.modules()}
        self.assertTrue({"ocr", "whisper", "embeddings"} <= set(found))
        self.assertEqual(dataflow.flow_of(found["ocr"]).accepts, ("file:image", "file:video"))
        self.assertEqual(dataflow.flow_of(found["whisper"]).produces, ("text:transcript",))
        self.assertEqual(dataflow.flow_of(found["embeddings"]).accepts, ("text:",))
        self.assertEqual([m.name for m in dataflow.publishing("search")], ["embeddings"])  # by meaning
        sectioned = {m.name for m, _ in registry.contributors(settings_file.SECTIONS)}
        stepping = {m.name for m, _ in registry.contributors(dataflow.STEPS)}
        self.assertTrue(all(n in stepping and n in sectioned for n in ("ocr", "whisper", "embeddings")))
        self.assertEqual(found["x"].contributes["kept.engines"][0].key, "fxembed")  # the sources' engines (step 4)
        self.assertEqual(found["telegram"].contributes["kept.engines"][0].point, "transcripts.voice_sources")

    def test_steps_accepting_a_type_ask_only_those_modules(self):  # Telegram's "index only" run (lean core, item 2)
        def refuse(*_):
            raise AssertionError("a module not taking text was asked for its steps")

        made = [
            registry.Plugin(
                "made-up-text",
                "Made-up",
                contributes={
                    "kept.dataflow": (registry.Dataflow(accepts=("text:",)),),
                    "kept.steps": (lambda *_: ["indexing"],),
                },
            ),
            registry.Plugin(
                "made-up-files",
                "Made-up",
                contributes={
                    "kept.dataflow": (registry.Dataflow(accepts=("file:image",)),),
                    "kept.steps": (refuse,),
                },
            ),
        ]
        with registry.trial(*made):
            self.assertEqual(
                dataflow.steps(Settings(search=SearchSettings(meaning=False)), accepting="text:"), ["indexing"]
            )

    def test_a_modules_commands_go_by_its_own_name(
        self,
    ):  # Q165: "each module have the same name between cli and module"
        from kept.cli import tree

        for module in registry.modules():
            groups = {g for theirs in module.contributes.get("kept.commands", ()) for g in theirs}
            self.assertLessEqual(groups, {module.name}, module.name)
            self.assertNotIn(module.name, tree.GROUPS, f"{module.name}: a core group of that name")

    def test_modules_turned_off_give_no_steps(self):
        off = Settings(
            ocr=OcrSettings(engines=()),
            transcripts=TranscriptSettings(sources=(), voice_sources=()),
            search=SearchSettings(meaning=False),
            links=LinkSettings(x_previews=False, translations=()),
        )
        self.assertEqual(dataflow.steps(off), [])

    def test_modules_publish_their_settings_and_the_page_gathers_them(self):
        from kept.steps import speech, vectors
        from kept.steps.ocr import ocr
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
        owners = {
            "ocr": {"steps/ocr/ocr.py", "steps/ocr/readings.py", "steps/ocr/vision.py"},
            "whisper": {"steps/speech.py"},
            "embeddings": {"steps/vectors.py"},
            "people": {"extensions/people/people.py"},
        }
        for module in registry.modules():
            for table in (name for own in module.contributes.get("kept.tables", ()) for name in own.names):
                pattern = re.compile(rf"\b(FROM|JOIN|INTO|UPDATE|TABLE)\s+(derived\.)?{table}\b", re.IGNORECASE)
                readers = {
                    str(f.relative_to(src)).replace("\\", "/")
                    for f in src.rglob("*.py")
                    if pattern.search(f.read_text(encoding="utf-8"))
                }
                self.assertLessEqual(readers, allowed | owners.get(module.name, set()), (module.name, table))

    # D101 step 4: who still reaches into Telegram's package past its manifest; the list only shrinks
    REACHING_INTO_TELEGRAM: set[str] = set()  # none since step 5: Telegram's commands and routes are its own

    def test_a_messages_services_have_one_provider(self):  # store/items.py asks the source module (Telegram today)
        from kept.store import items

        message = {"content": {"@type": "messageText", "text": {"text": "see https://example.com/a", "entities": []}}}
        self.assertEqual(items.links_of(message), ["https://example.com/a"])
        with self.assertRaises(registry.Unavailable):
            registry.service("made-up-service")
        with registry.trial(
            registry.Plugin("fake-source", "Made up", services={"made-up-service": registry.Service(lambda: 1)})
        ):
            self.assertEqual(registry.service("made-up-service")(), 1)
            with registry.trial(
                registry.Plugin("fake-source", "Made up", services={"made-up-service": registry.Service(lambda: 2)})
            ):
                self.assertEqual(registry.service("made-up-service")(), 2)  # registering again replaces it

    def test_a_module_takes_its_shapes_from_beside_the_registry(self):  # lean core item 16 (D155)
        import re

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        frames = re.compile(
            r"from kept\.cli\.tree import|from kept\.cli import (tree|options)\b|"
            r"from kept\.runs\.jobs import|from kept\.cli\.options import"
        )
        found = {
            str(f.relative_to(src)).replace("\\", "/")
            for part in ("steps", "extensions", "sources")
            for f in (src / part).rglob("*.py")
            if frames.search(f.read_text(encoding="utf-8"))
        }
        self.assertEqual(found, set(), "a module's Action, Job, Param and options come from kept.core.shapes")

    def test_the_settings_catalog_is_the_cores(self):  # lean core item 17a (D158)
        import re

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        mend = (src / "runs" / "mend.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"from kept\.viewer|import kept\.viewer", mend))  # the background run
        for name in ("cli/manage.py", "viewer/setup_page.py"):
            self.assertNotIn("settings_page", (src / name).read_text(encoding="utf-8"), name)
        from kept.core import catalog
        from kept.viewer import settings_page

        self.assertIs(settings_page.change, catalog.change)  # the page draws the core's catalog

    def test_the_command_line_takes_nothing_from_the_viewer(self):  # lean core item 17b (D162)
        import re

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        found = [
            (path.name, line.strip())
            for path in sorted((src / "cli").glob("*.py"))
            for line in path.read_text(encoding="utf-8").splitlines()
            if re.search(r"from kept\.viewer|import kept\.viewer", line)
        ]
        self.assertEqual(found, [("tree.py", "from kept.viewer import viewer")])  # `kept serve` starts it, nothing more
        for below in ("store", "core", "runs", "steps"):  # nor does anything beneath the surfaces
            for path in sorted((src / below).rglob("*.py")):
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(
                    re.search(r"^\s*(from kept\.viewer|import kept\.viewer)", text, re.M), path.relative_to(src)
                )

    def test_every_contribution_goes_to_a_declared_point(self):  # D218: a mistyped id would never be read
        import importlib

        for consumer in CONSUMERS:  # each declares its points when imported
            importlib.import_module(consumer)
        self.assertEqual(registry.REGISTRY.undeclared(), [])
        self.assertTrue({"kept.tray", "kept.stages", "kept.card-parts"} <= {p.id for p in registry.REGISTRY.points()})

    def test_only_the_installed_modules_count(self):  # lean core item 14 (D152)
        before = [m.name for m in registry.modules()]
        stray = registry.register(
            registry.Plugin(
                "stray-module", "Made up, not in installed.py", services={"made-up-stray": registry.Service(lambda: 1)}
            )
        )
        try:
            self.assertEqual([m.name for m in registry.modules()], before)  # imported, yet it counts for nothing
            with self.assertRaises(registry.Unavailable):
                registry.service("made-up-stray")
        finally:
            registry.REGISTRY.forget(stray.name)

    def test_the_core_imports_no_modules_code(self):  # lean core item 14: only installed.py names them
        import re

        from kept import installed

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        packages = []
        for name in installed.MODULES:  # each module's package: "kept.steps.ocr.ocr" -> kept.steps.ocr
            parent, _, leaf = name.rpartition(".")
            packages.append(parent if leaf in ("module", parent.rpartition(".")[2]) else name)
        found = set()
        for package in packages:
            parent, _, leaf = package.rpartition(".")
            pattern = re.compile(rf"\b{re.escape(package)}\b|from {re.escape(parent)} import [^\n#]*\b{leaf}\b")
            inside = package.removeprefix("kept.").replace(".", "/")
            for f in src.rglob("*.py"):
                rel = str(f.relative_to(src)).replace("\\", "/")
                if rel == "installed.py" or rel == inside + ".py" or rel.startswith(inside + "/"):
                    continue
                if any(
                    rel == other.removeprefix("kept.").replace(".", "/") + ".py"
                    or rel.startswith(other.removeprefix("kept.").replace(".", "/") + "/")
                    for other in packages
                ):
                    continue  # one module calling another goes through services; its own test is Telegram's
                if pattern.search(f.read_text(encoding="utf-8")):
                    found.add((rel, package))
        self.assertEqual(found, set(), "the core imports a module's code: ask for its service instead")

    def test_a_modules_commands_join_the_tree(self):  # D101 step 5
        import contextlib
        import io

        from kept.cli import tree

        ran = []
        with registry.trial(
            registry.Plugin(
                "fake-commands",
                "Made up",
                contributes={
                    "kept.commands": (
                        {
                            "made-up": (
                                "a made-up group",
                                {
                                    "go": tree.Action(
                                        "[--far]", "go somewhere made up", lambda rest: ran.append(rest) or 0
                                    )
                                },
                            )
                        },
                    )
                },
            )
        ):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(tree.dispatch(["help"]), 0)
                self.assertEqual(tree.dispatch(["made-up", "go", "--far"]), 0)
                self.assertEqual(tree.dispatch(["made-up", "help"]), 0)
            self.assertRegex(out.getvalue(), r"made-up +a made-up group: go")
            self.assertIn("kept made-up go [--far]", out.getvalue())
            self.assertEqual(ran, [["--far"]])
            names = list(tree.groups())  # the modules' own groups first, in the build's order, then the core's
            modules = list(tree.module_groups())
            self.assertEqual(names[: len(modules)], modules)
            self.assertTrue({"telegram", "x", "ocr", "whisper", "compare", "people"} <= set(modules))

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

        fake = registry.trial(
            registry.Plugin(
                "fake-pages",
                "Made up",
                contributes={
                    "kept.routes": (
                        {
                            "GET /api/made-up": lambda db, request: {
                                "asked": request.get("q"),
                                "chats": db.execute("SELECT count(*) FROM chats").fetchone()[0],
                            },
                            "POST /api/made-up/echo": lambda db, request: {"echo": request.get("value")},
                            "POST /api/made-up/refuse": refuse,
                        },
                    )
                },
            )
        )
        fake.__enter__()
        tmp = tempfile.TemporaryDirectory()
        saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(tmp.name)
        archive.connect().close()
        server = ThreadingHTTPServer(("127.0.0.1", 0), type("H", (viewer.Handler,), {"archive_path": archive.path()}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def ask(path, body=None, token=viewer.WRITE_TOKEN):
            request = urllib.request.Request(
                base + path,
                data=None if body is None else json.dumps(body).encode(),
                method="GET" if body is None else "POST",
                headers={"X-Token": token},
            )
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
            fake.__exit__(None, None, None)
        self.assertIsNotNone(viewer.module_route("GET", "/api/telegram"))  # Telegram's login state, its own route
        self.assertIsNotNone(viewer.module_route("POST", "/api/telegram/start"))

    def test_only_the_listed_files_import_telegrams_code(self):
        import re

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        pattern = re.compile(r"kept\.sources\.telegram\b|from kept\.sources import telegram\b")
        found = {
            str(f.relative_to(src)).replace("\\", "/")
            for f in src.rglob("*.py")
            if pattern.search(f.read_text(encoding="utf-8"))
        }
        outside = {f for f in found if not f.startswith("sources/telegram/")} - {"installed.py"}  # the build's list
        self.assertEqual(outside - self.REACHING_INTO_TELEGRAM, set(), "new: call Telegram's services instead")
        self.assertEqual(self.REACHING_INTO_TELEGRAM - outside, set(), "no longer importing it: take it off the list")

    # Files outside Telegram's package that still read TDLib's message format (D060: the core reads Items, its source
    # reads its own JSON). A new one fails; one that stops is taken off, so the list only shrinks.
    READING_TDLIB_JSON = {
        "core/throttle.py",
        "store/archive.py",
        "transitional/archive_0039_places.py",  # a migration's frozen SQL: the forwards' original times (D165)
        "transitional/archive_0042_rich_text.py",  # a migration's frozen code: a rich message's words (D199)
        "transitional/archive_0068_player_thumbnails.py",  # a migration's frozen code: a player's picture (D267)
    }

    def test_only_the_listed_files_read_tdlibs_json(self):
        import re

        src = Path(__file__).resolve().parents[1] / "src" / "kept"
        pattern = re.compile(
            r'"@type"|forward_info|media_album_id|interaction_info|"message(?!Create")[A-Z][A-Za-z]+"|'
            r'"linkPreviewType|"textEntityType|get\("content"\) or \{\}\)\.get\('
        )
        found = {
            str(f.relative_to(src)).replace("\\", "/")
            for f in src.rglob("*.py")
            if not str(f.relative_to(src)).replace("\\", "/").startswith("sources/telegram/")
            and pattern.search(f.read_text(encoding="utf-8"))
        }
        self.assertEqual(found - self.READING_TDLIB_JSON, set(), "new: read an Item (store/items.py) instead")
        self.assertEqual(self.READING_TDLIB_JSON - found, set(), "no longer reading it: take it off the list")

    def test_telegrams_messages_read_as_items(self):  # D060: the core's view of a message, whatever its source
        from kept.store import items

        forwarded = {
            "chat_id": 7,
            "id": 3 << 20,
            "date": 1767225600,
            "edit_date": 1767225660,
            "media_album_id": "99",
            "forward_info": {
                "date": 1767200000,
                "origin": {
                    "@type": "messageOriginChannel",
                    "chat_id": -1001111,
                    "message_id": 5 << 20,
                    "author_signature": "someone",
                },
            },
            "reply_to": {
                "@type": "messageReplyToMessage",
                "chat_id": -1002222,
                "message_id": 1 << 20,
                "quote": {"text": {"@type": "formattedText", "text": "made-up", "entities": []}},
            },
            "content": {"@type": "messageVideoNote", "video_note": {}},
        }
        item = items.item(forwarded)
        self.assertEqual(
            (item.chat, item.id, item.time, item.edited, item.kind, item.group),
            (7, 3 << 20, 1767225600, 1767225660, "round", 99),
        )
        self.assertEqual(
            item.forward,
            items.Forward(
                key="chat:-1001111:someone",
                kind="chat",
                chat=-1001111,
                signature="someone",
                time=1767200000,
                original=(-1001111, 5 << 20),
            ),
        )
        self.assertEqual(item.reply, items.Reply(chat=-1002222, id=1 << 20, quote={"text": "made-up", "entities": []}))
        text = items.item(
            {
                "chat_id": 7,
                "id": 1,
                "content": {
                    "@type": "messageText",
                    "text": {"@type": "formattedText", "text": "see https://example.com", "entities": []},
                    "link_preview": {"url": "https://example.com", "title": "A made-up page"},
                },
            }
        )
        self.assertEqual(
            (text.kind, text.text, text.title, text.previewed, text.forward, text.reply),
            ("text", "see https://example.com", "A made-up page", True, None, None),
        )
        hidden = items.item(
            {"forward_info": {"origin": {"@type": "messageOriginHiddenUser", "sender_name": "Someone"}}}
        )
        self.assertEqual((hidden.forward.key, hidden.forward.name, hidden.time), ("hidden:Someone", "Someone", 0))

    def test_search_fuses_every_provider_with_the_words(self):  # D101 step 3: providers behind one `search` service
        import sqlite3

        from kept.store import smart

        db = sqlite3.connect(":memory:")
        from kept.store import archive

        db.executescript(
            "CREATE TABLE messages (chat_id, message_id, date); "
            + archive.search_schema().replace("derived.", "")  # the word index's own columns
            + "INSERT INTO messages VALUES (7, 1, 1), (7, 2, 2), (7, 3, 3);"
            "INSERT INTO message_search (rowid, text, chat_id, message_id) VALUES (1, 'made-up words', 7, 1)"
        )
        smart_hits = registry.Plugin(
            "fake-search",
            "A made-up search",
            contributes={"kept.dataflow": (registry.Dataflow(publishes=("search:sound",)),)},
            services={"search": registry.Service(lambda *a: [(7, 2), (7, 1)])},
        )
        off = registry.Plugin(
            "off-search",
            "Off",
            contributes={"kept.dataflow": (registry.Dataflow(publishes=("search:smell",)),)},
            services={
                "search": registry.Service(lambda *a: (_ for _ in ()).throw(registry.Unavailable("switched off here")))
            },
        )
        with registry.trial(smart_hits, off):
            found = smart.find(db, smart.parse("words"))
        self.assertEqual(found.keys[0], (7, 1))  # by words and by the provider: first
        self.assertEqual(found.how[(7, 1)], "both")
        self.assertEqual(found.how[(7, 2)], "sound")  # the provider's own label
        self.assertIn("switched off here", found.meaning_note)  # one that cannot run says why


class TypedOrderTest(unittest.TestCase):
    def test_a_step_waits_for_whoever_makes_what_it_accepts(self):
        runner = pipeline.Runner(memory)
        runner.IDLE_WAIT = 0.05
        runner.producer("downloads", produces=("file:",))
        reader = FakeStep("reader", [])  # accepts files, makes text
        reader.accepts, reader.produces = ("file:image",), ("text:ocr",)

        class Index(FakeStep):  # its work is what the reader kept, as a real step reads it from the archive
            def pending(self, db):
                with reader.lock, self.lock:
                    return [pipeline.Work(f"text of {k}") for k in reader.kept if f"text of {k}" not in self.kept]

        index = Index("index", [])  # accepts any text, waits for the reader (not for downloads)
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
