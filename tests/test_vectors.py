"""Search by meaning (D053) with a fake model: passages, the step, the vec1 store, rank fusion. No real model runs."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive
from kept.sources.telegram import raw_messages  # noqa: E402
from kept.steps import pipeline, vectors
from kept.viewer import smart  # noqa: E402
from kept.core import config  # noqa: E402


def message(message_id, text):
    return {"@type": "message", "id": message_id, "chat_id": 7, "date": 1767225600 + message_id, "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}}


class FakeEngine:
    """Words to vectors by topic: cats, dogs and soup each own a direction; a query lands on its topic."""
    version, uses_gpu = "fake:1024", False
    TOPICS = ("cat", "dog", "soup")

    def __init__(self):
        self.calls = []

    def embed(self, texts, query=False):
        self.calls.append((len(texts), query))
        found = []
        for text in texts:
            vector = [0.0] * 8
            for i, topic in enumerate(self.TOPICS):
                vector[i] = float(text.lower().count(topic))
            vector[7] = 0.01  # never all zero
            found.append(vector)
        return found


@unittest.skipUnless(vectors.VEC1_DLL.exists(), "vec1.dll is not built (scripts\\build-vec1.cmd)")
class VectorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        db = archive.connect()
        for i, text in enumerate(["my cat sleeps all day", "walking the dog in the rain", "tomato soup recipe"], 1):
            raw_messages.record(db, message(i << 20, text), "history")
        db.commit()
        db.close()

    def tearDown(self):
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def index(self, engine):
        step = vectors.EmbeddingStep(engine)
        return pipeline.Runner(archive.connect).run([step]).kept["embeddings"]

    def test_every_text_is_embedded_once_and_found_by_meaning(self):
        engine = FakeEngine()
        self.assertEqual(self.index(engine), 3)
        self.assertEqual(self.index(engine), 0)                       # nothing changed: nothing embedded again
        db = archive.connect()
        try:
            hits = vectors.search(db, engine, "a kitten, a cat")
            self.assertEqual([(c, m >> 20) for c, m, _ in hits][:1], [(7, 1)])
            raw_messages.record(db, message(3 << 20, "soup with a cat on the label"), "update")  # an edit: again
            db.commit()
        finally:
            db.close()
        self.assertEqual(self.index(engine), 1)

    def test_a_new_model_embeds_everything_again(self):
        self.index(FakeEngine())
        other = FakeEngine()
        other.version = "other:1024"
        self.assertEqual(self.index(other), 3)

    def test_long_texts_are_cut_into_overlapping_passages(self):
        words = " ".join(f"word{i}" for i in range(800))
        parts = vectors.passages(words)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= vectors.PASSAGE_CHARS for p in parts))
        self.assertIn(parts[0][-50:].split()[-1], parts[1])             # they overlap
        self.assertEqual(vectors.passages("  short  text "), ["short text"])
        self.assertEqual(vectors.passages(""), [])


class FuseTest(unittest.TestCase):
    def test_rank_fusion_rewards_agreement(self):
        words = [(7, 1), (7, 2), (7, 3)]
        meaning = [(7, 3), (7, 9)]
        fused = smart.fuse(words, meaning)
        self.assertEqual(fused[0], (7, 3))                              # in both lists
        self.assertEqual(set(fused), {(7, 1), (7, 2), (7, 3), (7, 9)})


if __name__ == "__main__":
    unittest.main()
