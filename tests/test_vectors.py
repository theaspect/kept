"""Search by meaning (D053) with a fake model: passages, the step, the vec1 store, rank fusion. No real model runs."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.steps import pipeline, vectors
from kept.store import (
    archive,
    smart,
)


def message(message_id, text):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600 + message_id,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }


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
        self.assertEqual(self.index(engine), 0)  # nothing changed: nothing embedded again
        db = archive.connect()
        try:
            hits = vectors.search(db, engine, "a kitten, a cat")
            self.assertEqual([(c, m >> 20) for c, m, _ in hits][:1], [(7, 1)])
            why = vectors.explained(db, engine, "a kitten, a cat")[0]  # D184: the passage it came by
            within = vectors.explained(db, engine, "a kitten, a cat", 1, " AND m.message_id = ?", [3 << 20])
            self.assertEqual([m >> 20 for _, m, _, _ in within], [3])  # D187: the nearest among the filtered
            self.assertEqual((why[1] >> 20, why[2], why[3]), (1, "", "my cat sleeps all day"))
            raw_messages.record(db, message(3 << 20, "soup with a cat on the label"), "update")  # an edit: again
            db.commit()
        finally:
            db.close()
        self.assertEqual(self.index(engine), 1)

    def test_the_index_in_buckets_answers_at_once_then_in_whole(self):  # Q213: "do a immediately and then b"
        from unittest import mock

        db = archive.connect()
        raw_messages.record(db, message(4 << 20, "a second cat"), "history")  # vec1 trains on 4 at least
        db.commit()
        db.close()
        engine = FakeEngine()
        with mock.patch.object(vectors, "TRAIN_FROM", 4):
            self.index(engine)  # embedded, then sorted into buckets when the step looks for more work
        db = archive.connect()
        try:
            self.assertEqual(vectors.buckets(db), 1)
            with mock.patch.object(vectors, "TRAIN_FROM", 4):
                self.assertEqual(vectors.to_train(db), 0)  # until twice as many
            vectors.load_vec1(db, create=False)
            vector = vectors.query_vector(engine, "a kitten, a cat")
            fast = vectors.nearest_passages(db, vector, engine.version)
            whole = vectors.nearest_passages(db, vector, engine.version, exhaustive=True)
            self.assertEqual({ref for _, ref, _, _ in fast[:2]}, {f"7:{1 << 20}", f"7:{4 << 20}"})  # the two cats
            self.assertEqual(whole, fast)  # one bucket: the same answer
            self.assertIs(vectors.nearest_passages(db, vector, engine.version, exhaustive=True), whole)  # held
        finally:
            db.close()

    def test_a_query_is_turned_into_a_vector_once_even_across_restarts(self):  # "you can cache search vectors"
        engine = FakeEngine()
        first = vectors.query_vector(engine, "Soup  for supper")
        vectors._QUERY_CACHE.clear()  # as after a restart
        self.assertEqual(vectors.query_vector(engine, "soup for supper"), first)  # from disk
        self.assertEqual(engine.calls, [(1, True)])  # made once
        stored = (config.rebuild_dir() / "search" / "queries.sqlite").read_bytes()
        self.assertNotIn(b"supper", stored)  # its hash only, never the words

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
        self.assertIn(parts[0][-50:].split()[-1], parts[1])  # they overlap
        self.assertEqual(vectors.passages("  short  text "), ["short text"])
        self.assertEqual(vectors.passages(""), [])


class FuseTest(unittest.TestCase):
    def test_rank_fusion_rewards_agreement(self):
        words = [(7, 1), (7, 2), (7, 3)]
        meaning = [(7, 3), (7, 9)]
        fused = smart.fuse(words, meaning)
        self.assertEqual(fused[0], (7, 3))  # in both lists
        self.assertEqual(set(fused), {(7, 1), (7, 2), (7, 3), (7, 9)})


class EngineTest(unittest.TestCase):  # D177: serve's searches through a model kept loaded
    def test_serves_queries_use_the_kept_loaded_model_and_the_index_its_own(self):
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder)
            for exe in ("llama-server.exe", "llama-embedding.exe"):
                (bin_dir / exe).write_bytes(b"made-up")
            model = bin_dir / "model.gguf"
            model.write_bytes(b"made-up")
            rules = lambda mode: SimpleNamespace(  # noqa: E731 (engine_from is a stand-in in the full run: test_links)
                meaning=True, embedding_model=str(model), embedding_mode=mode, embedding_device="gpu"
            )
            with mock.patch.object(vectors, "LLAMA_BIN", bin_dir), mock.patch.object(vectors, "_resident", {}):
                pick = lambda mode, query: type(vectors.engine_for(rules(mode), for_query=query))  # noqa: E731
                with mock.patch.object(vectors, "RESIDENT_QUERIES", False):  # a command: no server for a query
                    self.assertIs(pick("load", True), vectors.LlamaCli)
                    self.assertIs(pick("load", False), vectors.LlamaServer)  # the index keeps its model (D225)
                with mock.patch.object(vectors, "RESIDENT_QUERIES", True):  # serve
                    self.assertIs(pick("load", True), vectors.LlamaServer)
                    self.assertIs(pick("cli", True), vectors.LlamaCli)  # as the setting says
                    self.assertIs(pick("cli", False), vectors.LlamaCli)
                    one = vectors.engine_for(rules("load"), for_query=True)
                    self.assertIs(vectors.engine_for(rules("server"), for_query=True), one)  # one per model
                    self.assertFalse(one.uses_gpu)  # a query: the CPU, whoever holds the card
                    self.assertEqual(one.version, vectors.LlamaCli(model).version)  # the same vectors: one index
                    index = vectors.engine_for(rules("load"))
                    self.assertIsNot(index, one)  # the step's own, never the searches'
                    self.assertTrue(index.uses_gpu and index.for_index)
                    self.assertEqual(vectors.EmbeddingStep(index).uses, ("gpu",))  # the card's lease, as before

    def test_the_index_lets_its_kept_loaded_model_go_when_the_step_closes(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder)
            (bin_dir / "llama-server.exe").write_bytes(b"made-up")
            model = bin_dir / "model.gguf"
            model.write_bytes(b"made-up")
            with mock.patch.object(vectors, "LLAMA_BIN", bin_dir):
                engine = vectors.LlamaServer(model, "gpu", for_index=True)
            server = mock.Mock()
            server.poll.return_value = None  # running
            engine._server = server
            vectors.EmbeddingStep(engine).close()  # the pipeline: the card given up, or the step done
            server.terminate.assert_called_once()
            self.assertIsNone(engine._server)
            vectors.EmbeddingStep(engine).close()  # closing again is harmless


if __name__ == "__main__":
    unittest.main()
