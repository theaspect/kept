"""llama-server shared (steps/llama.py): one process per model for every step using it, started by the first and
stopped by the last; its command; a text chat. No llama-server runs: a fake process and a fake answer stand in."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.steps import llama

QWEN = llama.Spec("Qwen3.5-4B", Path("C:/models/qwen.gguf"), Path("C:/models/qwen-mmproj.gguf"), 4608, 3072)
TEXT_ONLY = llama.Spec("Qwen3.5-0.8B", Path("C:/models/small.gguf"))


class FakeProcess:
    started: list[list[str]] = []

    def __init__(self, command, **kwargs):
        FakeProcess.started.append(command)
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.alive = False


class Answer:
    def __init__(self, body: dict):
        self.body = json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class LlamaTest(unittest.TestCase):
    def setUp(self):
        FakeProcess.started = []
        self.asked = []

        def opened(request, timeout=None):
            self.asked.append(request)
            if request.full_url.endswith("/health"):
                return Answer({"status": "ok"})
            return Answer({"choices": [{"message": {"content": "Пост про велосипеды"}}]})

        patches = [mock.patch.object(llama.subprocess, "Popen", FakeProcess)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.opened = opened

    def server(self, spec):
        found = llama.acquire(spec)
        found.opener = mock.Mock(open=self.opened)
        return found

    def test_one_process_per_model_stopped_by_its_last_user(self):
        reader, translator = self.server(QWEN), self.server(QWEN)
        self.assertIs(reader, translator)
        reader.ensure()
        translator.ensure()
        self.assertEqual(len(FakeProcess.started), 1)  # loaded once
        self.assertTrue(llama.loaded(QWEN))
        llama.release(reader)
        self.assertTrue(llama.loaded(QWEN))  # the translator still uses it
        llama.release(translator)
        self.assertFalse(llama.loaded(QWEN))  # the last one let go: stopped, out of the card's memory

    def test_its_command(self):
        vision = self.server(QWEN)
        vision.ensure()
        command = FakeProcess.started[-1]
        self.assertEqual(command[command.index("--mmproj") + 1], str(QWEN.projector))
        self.assertEqual(command[command.index("-c") + 1], "4608")
        self.assertEqual(command[command.index("--image-max-tokens") + 1], "3072")
        self.assertIn("--offline", command)
        self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
        llama.release(vision)
        text = self.server(TEXT_ONLY)
        text.ensure()
        self.assertNotIn("--mmproj", FakeProcess.started[-1])
        self.assertNotIn("--image-max-tokens", FakeProcess.started[-1])
        llama.release(text)

    def test_a_text_chat(self):
        server = self.server(TEXT_ONLY)
        said = server.chat([{"role": "user", "content": "A made-up post about bikes"}], max_tokens=200)
        self.assertEqual(said, "Пост про велосипеды")
        body = json.loads(self.asked[-1].data)
        self.assertEqual((body["max_tokens"], body["stream"]), (200, False))
        self.assertTrue(self.asked[-1].get_header("Authorization").startswith("Bearer "))
        llama.release(server)

    def test_its_identity_for_the_cards_lease(self):
        self.assertEqual(QWEN.model, str(QWEN.weights.resolve()))


if __name__ == "__main__":
    unittest.main()
