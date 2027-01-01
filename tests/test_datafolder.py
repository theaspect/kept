"""Moving the data folder (Q78): asked for on the settings page, done when kept starts next (the archive is open
now); the data's parts move, kept's own run/ stays; a failure moves everything back. Made-up files only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.store import datafolder


class MoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home, self.target = base / "home", base / "elsewhere" / "kept"
        for name, text in {
            "crucial/archive.sqlite": "archive",
            "crucial/telegram/td.binlog": "login",
            "rebuildable/derived.sqlite": "index",
            "downloadable/models/m.gguf": "weights",
            "README.txt": "kept's data",
            "run/agent.json": "{}",
        }.items():
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text(text, encoding="utf-8")
        self.patches = [
            mock.patch.object(config, "DATA_DIR", self.home),
            mock.patch.object(config, "home", return_value=self.home),
            mock.patch.object(config, "INSTALLED", True),
            mock.patch.object(config, "program_settings_file", return_value=base / "settings.toml"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_a_target_must_be_somewhere_else_and_free(self):
        self.assertIn("full path", datafolder.check_target(Path("kept")))
        self.assertIn("already there", datafolder.check_target(self.home))
        self.assertIn("inside", datafolder.check_target(self.home / "crucial" / "x"))
        (self.target / "crucial").mkdir(parents=True)
        self.assertIn("already holds crucial", datafolder.check_target(self.target))
        (self.target / "crucial").rmdir()
        self.assertEqual(datafolder.check_target(self.target), "")

    def test_a_move_is_asked_for_then_done_at_the_next_start(self):
        datafolder.request_move(self.target)
        self.assertEqual(config.pending_move(), str(self.target.resolve()))
        self.assertTrue((self.home / "crucial" / "archive.sqlite").exists())  # nothing moves yet
        self.assertTrue(datafolder.move_pending(say=lambda *_: None))
        for name, text in {
            "crucial/archive.sqlite": "archive",
            "crucial/telegram/td.binlog": "login",
            "rebuildable/derived.sqlite": "index",
            "downloadable/models/m.gguf": "weights",
        }.items():
            self.assertEqual((self.target / name).read_text(encoding="utf-8"), text, name)
        self.assertFalse((self.home / "crucial").exists())  # moved, never copied
        self.assertTrue((self.home / "run" / "agent.json").exists())  # kept's own, stays
        self.assertEqual(config.chosen_data_folder(), str(self.target.resolve()))
        self.assertEqual(config.pending_move(), "")
        self.assertEqual(config.DATA_DIR, self.target.resolve())

    def test_cancel_takes_the_request_back(self):
        datafolder.request_move(self.target)
        datafolder.cancel_move()
        self.assertEqual(config.pending_move(), "")
        self.assertFalse(datafolder.move_pending(say=lambda *_: None))

    def test_a_failure_moves_everything_back(self):
        datafolder.request_move(self.target)
        real = datafolder._move

        def failing(source, target, say):
            if source.name == "downloadable":
                raise OSError("made-up disk error")
            real(source, target, say)

        with mock.patch.object(datafolder, "_move", side_effect=failing):
            self.assertFalse(datafolder.move_pending(say=lambda *_: None))
        self.assertEqual((self.home / "crucial" / "archive.sqlite").read_text(encoding="utf-8"), "archive")
        self.assertEqual((self.home / "rebuildable" / "derived.sqlite").read_text(encoding="utf-8"), "index")
        self.assertEqual(config.chosen_data_folder(), "")  # still the default
        self.assertEqual(config.pending_move(), str(self.target.resolve()))  # the request stays, said why


if __name__ == "__main__":
    unittest.main()


class CacheTest(unittest.TestCase):  # the user: "make sure that db is purgeable", "on demand"
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_a_cache_is_emptied_on_demand_with_what_is_held_in_memory(self):
        import kept.installed  # noqa: F401  # every module registered, as in the program
        from kept.steps import vectors

        path = vectors.queries_path()
        path.parent.mkdir(parents=True)
        path.write_bytes(b"made-up" * 100)
        path.with_name(path.name + "-wal").write_bytes(b"x" * 50)
        vectors._QUERY_CACHE[("model", "made-up query")] = b"vector"
        listed = {c["key"]: c for c in datafolder.caches()}
        self.assertEqual(listed["search-queries"]["bytes"], 750)
        self.assertIn("compare-files", listed)  # the comparison's hashes too
        self.assertEqual(datafolder.empty("search-queries"), 750)
        self.assertFalse(path.exists())
        self.assertEqual(vectors._QUERY_CACHE, {})  # and the copy in memory
        self.assertEqual({c["key"]: c["bytes"] for c in datafolder.caches()}["search-queries"], 0)
        with self.assertRaises(ValueError):
            datafolder.empty("no-such-cache")


class MediaSizeTest(unittest.TestCase):
    """media/'s size read from the media's record through its index (87-SLOW-PLACES), not by a walk: the same bytes."""

    def test_the_record_says_what_the_walk_says(self):
        from kept.core import settings
        from kept.store import archive, media

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "data"
            with mock.patch.object(config, "DATA_DIR", root), mock.patch.object(config, "OUTPUT_DIR", root):
                db = archive.connect()
                try:
                    for n, size in enumerate((5000, 70000)):
                        source = Path(folder) / f"clip{n}.mp4"
                        source.write_bytes(bytes([n + 1]) * size)
                        media.store(db, source, settings.MediaSettings())
                    db.commit()
                    plan = " ".join(
                        r[-1]
                        for r in db.execute(
                            "EXPLAIN QUERY PLAN SELECT coalesce(sum(size), 0) FROM media INDEXED BY media_here "
                            "WHERE storage = 'file' AND place = ''"
                        )
                    )
                    self.assertIn("COVERING INDEX media_here", plan)  # never the table's rows
                    db.execute("PRAGMA media_db.wal_checkpoint(TRUNCATE)")  # both read the files as they stand
                    parts = {p["name"]: p["bytes"] for p in datafolder.summary(db)["parts"]}
                    self.assertEqual(parts["media"], datafolder._size(root / "media"))
                finally:
                    db.close()
