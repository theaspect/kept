"""The frontend's ground (60-FRONTEND): /static/ serves only the package's web files, every page carries the content
policy, the import map points at files that exist and resolves every import our components make, and the Secrets
page is its component, fed by a status that never holds a value. Made-up secrets only."""

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, registry
from kept.keys import vault
from kept.store import archive
from kept.viewer import viewer

COMPONENTS = viewer.STATIC_DIR / "components"


def resolve(specifier: str, importer: str) -> str | None:
    """A module specifier as the browser resolves it with IMPORT_MAP (exact names, then the longest prefix), or a
    relative one against the importing URL; None when the map has no entry for a bare name."""
    if specifier.startswith(("./", "../", "/")):
        return urllib.parse.urljoin(importer, specifier)
    imports = viewer.IMPORT_MAP["imports"]
    if specifier in imports:
        return imports[specifier]
    prefixes = [p for p in imports if p.endswith("/") and specifier.startswith(p)]
    if not prefixes:
        return None
    best = max(prefixes, key=len)
    return imports[best] + specifier[len(best) :]


def file_of(url: str) -> Path:
    relative = url[len("/static/") :]
    if relative.startswith("modules/"):  # a module's own files (D116)
        name, _, relative = relative[len("modules/") :].partition("/")
        return registry.static_dir(name) / relative
    return viewer.STATIC_DIR / relative


class FrontendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = Path(cls.tmp.name) / "output"
        config.DATA_DIR = Path(cls.tmp.name)
        archive.connect().close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        vault.VAULT.lock()
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_static_serves_the_vendored_libraries_and_our_components(self):
        status, headers, body = self.get("/static/vendor/lit/index.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/javascript; charset=utf-8")
        self.assertIn("max-age", headers["Cache-Control"])  # pinned: cached
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        status, headers, _ = self.get("/static/components/secret-store.js")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-cache"))  # ours: checked each time

    def test_static_serves_nothing_else(self):
        for path in (
            "/static/../viewer.py",
            "/static/%2e%2e/viewer.py",
            "/static/components/../../viewer.py",
            "/static/vendor/MANIFEST.json/../../../vault.py",
            "/static/vendor/lit/LICENSE",
            "/static/nothing-here.js",
        ):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_every_page_carries_the_policy(self):
        for path in ("/", "/secrets", "/settings"):
            policy = self.get(path)[1]["Content-Security-Policy"]
            self.assertIn("default-src 'self'", policy, path)
            self.assertIn("connect-src 'self' data:", policy, path)  # nothing from elsewhere, icons inline
            self.assertNotIn("http", policy, path)

    def test_the_import_map_points_at_files_that_exist(self):
        for name, url in viewer.IMPORT_MAP["imports"].items():
            target = file_of(url)
            self.assertTrue(target.is_dir() if name.endswith("/") else target.is_file(), name)

    def test_every_import_of_our_components_resolves_to_a_file(self):
        seen, queue = set(), [f"/static/components/{p.name}" for p in COMPONENTS.glob("*.js")]
        queue += [f"/static/modules/{m.name}/{page.script}" for m, page in viewer.module_pages().values()]
        queue += viewer.card_part_scripts()  # the modules' card parts (D214), loaded by message-body.js
        while queue:  # our modules, and every module of the vendored libraries they pull in
            url = queue.pop()
            if url in seen:
                continue
            seen.add(url)
            source = file_of(url).read_text(encoding="utf-8")
            for specifier in re.findall(r'(?:(?<![\'"\w.])import\s*|[}*\w]\s*from\s*)["\']([^"\']+)["\']', source):
                found = resolve(specifier, url)
                self.assertIsNotNone(found, f"{specifier} (in {url}) is not in the import map")
                self.assertTrue(file_of(found).is_file(), f"{specifier} (in {url}) -> {found}: no such file")
                queue.append(found)
        self.assertGreater(len(seen), 20)

    def test_icons_come_from_the_built_in_set(self):
        chunk = (viewer.STATIC_DIR / "vendor/webawesome/chunks/chunk.L5A4HNJK.js").read_text(encoding="utf-8")
        self.assertIn("library_system_default", chunk)  # base.js registers it as the default library

    def test_the_secrets_page_is_its_component_with_the_map(self):
        body = self.get("/secrets")[2].decode()
        self.assertIn("<kept-secret-store></kept-secret-store>", body)
        self.assertIn('<script type="importmap">', body)
        self.assertLess(body.index('type="importmap"'), body.index('type="module"'))  # the map before any module
        self.assertIn('data-webawesome="/static/vendor/webawesome"', body)
        self.assertIn('type="importmap"', self.get("/")[2].decode())  # every page: its live bars are components

    def test_an_article_page_lists_its_versions_and_looks_again_on_request(self):  # Q133
        from kept.sources.telegram import raw_messages
        from kept.store import captures

        message = {
            "@type": "message",
            "id": 7 << 20,
            "chat_id": 5,
            "date": 1767225600,
            "edit_date": 0,
            "sender_id": {"@type": "messageSenderUser", "user_id": 5},
            "content": {
                "@type": "messageText",
                "text": {"@type": "formattedText", "text": "an article", "entities": []},
            },
        }
        db = archive.connect()
        try:
            raw_messages.record(db, message, "history")
            url = "https://articles.example/Edited"
            for words in ("first words", "edited words"):
                captures.record(
                    db,
                    message,
                    url,
                    "instant_view",
                    url,
                    "ok",
                    "",
                    {
                        "@type": "webPageInstantView",
                        "blocks": [{"@type": "pageBlockParagraph", "text": {"@type": "richTextPlain", "text": words}}],
                    },
                )
            db.commit()
            first, newest = [r[0] for r in db.execute("SELECT id FROM link_captures ORDER BY id")]
        finally:
            db.close()
        body = self.get(f"/iv/{first}")[2].decode()
        self.assertIn("first words", body)
        self.assertIn(f'href="/iv/{newest}"', body)  # the other version, linked
        self.assertIn('<kept-job-button job="article-again"', body)
        self.assertIn(f"{{&quot;capture&quot;: {newest}}}", body)  # asked again against the newest
        self.assertIn("edited words", self.get(f"/iv/{newest}")[2].decode())

    def test_the_data_card_reads_the_folder_and_the_models(self):
        found = json.loads(self.get("/api/data")[2])
        self.assertEqual(
            [p["name"] for p in found["parts"]],
            ["crucial", "media", "costly", "rebuildable", "downloadable", "scratch"],
        )
        self.assertIn("whisper", [m["key"] for m in found["models"]])
        self.assertTrue(all(m["state"] in ("present", "missing", "partial") for m in found["models"]))
        self.assertIn("<kept-data-folder", (COMPONENTS / "settings.js").read_text(encoding="utf-8"))
        self.assertIn("<kept-settings>", self.get("/settings")[2].decode())

    def test_every_part_of_the_settings_page_a_text_names_links_there(self):  # D168
        from kept.core import catalog

        text = (COMPONENTS / "places.js").read_text(encoding="utf-8")
        named = dict(
            re.findall(r"'([A-Z][^']*)': '([a-z]+)'", text.partition("export const SETTINGS")[2].partition("};")[0])
        )
        given = viewer.places_view()["settings"]  # every section, from the server (D213): window.KEPT_PLACES
        for key, (_, title, *_) in catalog.SECTIONS.items():
            self.assertEqual(given.get(title), key, f"the page is not told of Settings > {title}")
        self.assertIn("window.KEPT_PLACES", self.get("/settings")[2].decode())
        self.assertIn("...PLACES.settings", text)
        self.assertLessEqual(set(named.values()), set(catalog.SECTIONS) | {"data", "chats"})  # no anchor not there

    def test_the_menu_opens_three_places_by_name_and_no_path(self):  # D189
        from kept.store import datafolder
        from kept.viewer import viewer as v

        token = {"X-Token": v.WRITE_TOKEN, "Content-Type": "application/json"}

        def ask(what: str) -> int:
            body = json.dumps({"what": what}).encode()
            request = urllib.request.Request(self.base + "/api/open", data=body, method="POST", headers=token)
            try:
                return urllib.request.urlopen(request).status
            except urllib.error.HTTPError as e:
                return e.code

        opened = []
        with (
            mock.patch.object(datafolder, "open_folder", side_effect=lambda folder=None: opened.append(folder)),
            mock.patch.object(datafolder, "open_log", side_effect=lambda: opened.append("log")),
        ):
            self.assertEqual([ask(w) for w in ("app", "data", "log")], [200, 200, 200])
            self.assertEqual(ask(r"C:\Windows"), 400)  # a path is not a place's name
        self.assertEqual(opened, [config.ROOT, config.DATA_DIR, "log"])

    def test_opening_the_folder_needs_the_pages_token(self):
        for path in ("/api/data/open", "/api/data/terminal"):
            request = urllib.request.Request(
                self.base + path, data=b"{}", method="POST", headers={"Content-Type": "application/json"}
            )
            with self.assertRaises(urllib.error.HTTPError) as caught:  # no X-Token: another site cannot do it
                urllib.request.urlopen(request)
            self.assertEqual(caught.exception.code, 403)

    def test_the_status_holds_names_never_values(self):
        status = json.loads(self.get("/api/vault/status")[2])
        self.assertFalse(status["exists"])
        self.assertIn("other", status["kinds"])
        with mock.patch.dict(vault.SCRYPT, {"n": 2**10}):
            vault.VAULT.create("passphrase", "correct horse battery staple")
            vault.VAULT.put("proxy/home", "made-up-password", kind="proxy")
        raw = self.get("/api/vault/status")[2].decode()
        status = json.loads(raw)
        self.assertTrue(status["open"])
        self.assertEqual([s["name"] for s in status["secrets"]], ["proxy/home"])
        self.assertNotIn("made-up-password", raw)
        self.assertNotIn("correct horse", raw)


if __name__ == "__main__":
    unittest.main()
