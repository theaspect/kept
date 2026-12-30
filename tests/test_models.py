"""Models are downloaded on demand (D074): resumed, checked by SHA-256, moved into place only when they match; the
settings say which are needed. A made-up model, served on this PC: no outside site is asked."""

import hashlib
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings, space, web
from kept.steps import models

BODY = bytes(range(256)) * 4096  # 1 MB of made-up weights


class Server(BaseHTTPRequestHandler):
    body = BODY
    requests: list[str] = []

    def do_GET(self):
        Server.requests.append(self.headers.get("Range", ""))
        start = int(self.headers["Range"][6:].split("-")[0]) if self.headers.get("Range") else 0
        part = self.body[start:]
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(self.body) - 1}/{len(self.body)}")
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        self.wfile.write(part)

    def log_message(self, *args):
        pass


# Where models come from (depbook, .depbook/): Hugging Face, the OpenCV zoo by commit, ONNX Runtime's own release (Q163)
APPROVED_HOSTS = (
    "https://huggingface.co/",
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/",
    "https://github.com/microsoft/onnxruntime/releases/download/v1.32.0/",
    "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/",  # Q199, Q200
    "https://github.com/denoland/deno/releases/download/v2.9.9/",
    "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/",  # Q201
)


@mock.patch.object(space, "free", new=lambda: 10**15)  # whatever the disk running the tests has free (D247)
class ModelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/made-up.gguf"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.DATA_DIR, web._opener, web._configured
        config.DATA_DIR = Path(self.tmp.name)
        web.configure(settings.ProxySettings(web="none"))  # this PC's server: never through a proxy
        made_up = models.Model(
            "made-up",
            "Made-up model",
            "a test",
            (models.File("made-up.gguf", self.url, len(BODY), hashlib.sha256(BODY).hexdigest()),),
        )
        self.models = mock.patch.dict(models.MODELS, {"made-up": made_up}, clear=True)
        self.models.start()
        Server.requests = []

    def tearDown(self):
        self.models.stop()
        config.DATA_DIR, web._opener, web._configured = self.saved
        self.tmp.cleanup()

    def target(self) -> Path:
        return config.models_dir() / "made-up.gguf"

    def test_a_download_is_checked_then_put_in_place(self):
        self.assertEqual(models.state(models.MODELS["made-up"])["state"], "missing")
        models.download("made-up", say=lambda *_: None)
        self.assertEqual(self.target().read_bytes(), BODY)
        self.assertFalse(self.target().with_name("made-up.gguf.part").exists())
        self.assertEqual(models.state(models.MODELS["made-up"])["state"], "present")
        models.download("made-up", say=lambda *_: None)  # already here: nothing asked
        self.assertEqual(Server.requests, [""])

    def test_a_partial_download_resumes(self):
        self.target().parent.mkdir(parents=True)
        self.target().with_name("made-up.gguf.part").write_bytes(BODY[:300000])
        self.assertEqual(models.state(models.MODELS["made-up"])["state"], "partial")
        models.download("made-up", say=lambda *_: None)
        self.assertEqual(Server.requests, ["bytes=300000-"])  # only the rest was asked for
        self.assertEqual(self.target().read_bytes(), BODY)

    def test_a_cut_connection_says_to_resume(self):  # it said only "urlopen error ... EOF" (2026-12-23)
        import urllib.error

        with mock.patch.object(web, "stream", side_effect=urllib.error.URLError("EOF occurred")):
            with self.assertRaises(models.ModelError) as caught:
                models.download("made-up", say=lambda *_: None)
        self.assertIn("run the download again to resume", str(caught.exception))

    def test_a_file_that_is_not_the_pinned_one_is_deleted_never_used(self):
        with mock.patch.object(Server, "body", b"x" * len(BODY)):
            with self.assertRaises(models.ModelError) as caught:
                models.download("made-up", say=lambda *_: None)
        self.assertIn("SHA-256", str(caught.exception))
        self.assertFalse(self.target().exists())
        self.assertFalse(self.target().with_name("made-up.gguf.part").exists())

    def test_the_settings_say_which_models_are_needed(self):
        self.models.stop()
        try:
            current = settings.Settings()
            needed = models.needed(current)
            self.assertEqual(
                set(needed) & {"whisper"}, {"whisper"} if "whisper" in current.transcripts.sources else set()
            )
            on = settings.parse(
                {"search": {"meaning": True, "embedding_model": "0.6b"}, "ocr": {"engines": ["vision-0.8b", "windows"]}}
            )
            self.assertIn("embedding-0.6b", models.needed(on))
            self.assertIn("vision-0.8b", models.needed(on))
            self.assertNotIn("vision-4b", models.needed(on))
        finally:
            self.models.start()

    def test_each_module_declares_its_own_models(self):  # lean core item 15 (D154)
        from kept.core import registry

        self.models.stop()
        try:
            owners = {m.key: module.name for module, m in registry.contributors(models.MODELS_POINT)}
            self.assertEqual(
                owners,
                {
                    "whisper": "whisper",
                    "vision-4b": "ocr",
                    "vision-0.8b": "ocr",
                    "embedding-4b": "embeddings",
                    "embedding-0.6b": "embeddings",
                    "faces": "people",
                    "tube": "tube",
                },
            )
            source = Path(models.__file__).read_text(encoding="utf-8")
            for key, model in models.MODELS.items():  # the catalog's machinery names none of them
                self.assertNotIn(f'"{key}"', source, key)
                for f in model.files:
                    self.assertNotIn(f.sha256, source, f.name)
        finally:
            self.models.start()

    def test_every_model_is_pinned(self):
        self.models.stop()
        try:
            for model in models.MODELS.values():
                for f in model.files:
                    self.assertRegex(f.sha256, r"^[0-9a-f]{64}$", f.name)
                    self.assertTrue(f.url.startswith(APPROVED_HOSTS), f.name)
                    self.assertGreater(f.size, 100_000, f.name)
                    if f.member:  # a file inside a zip: the zip pinned too
                        self.assertRegex(f.zip_sha256, r"^[0-9a-f]{64}$", f.name)
            from approvals import approved_text

            approved = approved_text()
            for model in models.MODELS.values():
                for f in model.files:
                    self.assertIn(f.sha256, approved, f"{f.name}: not a hash depbook approved")
                    if f.member:
                        self.assertIn(f.zip_sha256, approved, f"{f.name}: its zip's hash is not the approved one")
        finally:
            self.models.start()


if __name__ == "__main__":
    unittest.main()
