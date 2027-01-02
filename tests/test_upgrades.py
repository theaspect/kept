"""Upgrades keep everything (D064): a new archive is made at SCHEMA_VERSION in three files; a release's migration
runs after a backup and keeps the data; an archive from a newer kept, or from before the first release, is refused
untouched; only the last copies are kept. The migration here is made up: none has shipped yet."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept import transitional, upgrade
from kept.core import build, config
from kept.sources.telegram import raw_messages
from kept.store import archive


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        db = archive.connect()  # a new archive: no backup, nothing to keep
        db.execute("INSERT INTO meta (key, value) VALUES ('kept', 'yes')")
        db.commit()
        db.close()

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def version(self) -> int:
        db = sqlite3.connect(archive.path())
        try:
            return db.execute("PRAGMA user_version").fetchone()[0]
        finally:
            db.close()

    def set_version(self, number: int) -> None:
        db = sqlite3.connect(archive.path())
        db.execute(f"PRAGMA user_version = {number}")
        db.commit()
        db.close()

    def test_a_new_archive_is_made_whole_in_three_files(self):
        self.assertEqual(self.version(), archive.SCHEMA_VERSION)
        self.assertFalse(archive.backup_dir().exists())  # nothing to back up
        db = archive.connect()
        try:
            for alias, table in (("main", "messages"), ("media_db", "media"), ("derived", "message_search")):
                found = db.execute(f"SELECT 1 FROM {alias}.sqlite_master WHERE name = ?", (table,)).fetchone()
                self.assertIsNotNone(found, f"{alias}.{table}")
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
        finally:
            db.close()
        self.assertTrue((config.media_level_dir() / archive.MEDIA_FILE).exists())
        self.assertTrue((config.rebuild_dir() / archive.DERIVED_FILE).exists())

    def a_release(self, transition: str):
        """This build as a made-up next release: schema SCHEMA_VERSION + 1, reached by `transition`."""
        nxt = archive.SCHEMA_VERSION + 1
        return (
            mock.patch.object(archive, "SCHEMA_VERSION", nxt),
            mock.patch.dict(transitional.ARCHIVE, {nxt: transition}),
        )

    def test_a_release_upgrade_backs_up_first_keeps_the_data_and_records_the_build(self):
        old = archive.SCHEMA_VERSION
        schema, steps = self.a_release("CREATE TABLE made_up_feature (x INTEGER)")
        with schema, steps:
            with self.assertRaises(archive.ArchiveError) as caught:  # nothing opens an archive not upgraded
                archive.connect()
            self.assertIn("kept upgrade", str(caught.exception))
            plan = {s.format: s for s in upgrade.plan()}
            self.assertEqual((plan["archive"].action, plan["archive"].have), ("migrate", old))
            upgrade.prepare(say=lambda *_: None)
            self.assertEqual(self.version(), old + 1)
            db = archive.connect()
            try:
                self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0], "yes")
                db.execute("SELECT x FROM made_up_feature")
            finally:
                db.close()
            self.assertEqual({s.format: s.action for s in upgrade.plan()}["archive"], "none")  # done once
            record = upgrade.read_record()
            self.assertEqual(record["formats"]["archive"], old + 1)
            self.assertEqual(record["written_by"], build.identity()["build"])
        copies = list(archive.backup_dir().glob("archive-schema*.sqlite"))
        self.assertEqual(len(copies), 1)
        self.assertIn(f"schema{old}-", copies[0].name)

    def test_a_failed_upgrade_leaves_the_archive_as_it_was(self):
        old = archive.SCHEMA_VERSION
        schema, steps = self.a_release("CREATE TABLE half (x); NOT SQL AT ALL")
        with schema, steps, self.assertRaises(sqlite3.Error):
            upgrade.prepare(say=lambda *_: None)
        self.assertEqual(self.version(), old)
        db = archive.connect()
        try:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone())
        finally:
            db.close()

    def test_an_archive_from_a_newer_version_is_refused_untouched(self):
        self.set_version(archive.SCHEMA_VERSION + 5)
        with self.assertRaises(upgrade.UpgradeRefused) as caught:
            upgrade.prepare(say=lambda *_: None)
        self.assertIn("update kept", str(caught.exception))
        with self.assertRaises(archive.ArchiveError):
            archive.connect()
        self.assertEqual(self.version(), archive.SCHEMA_VERSION + 5)

    def test_an_archive_with_no_way_up_is_refused_untouched(self):
        self.set_version(5)  # a development archive from before the first release: no transitions lead from it
        with self.assertRaises(upgrade.UpgradeRefused) as caught:
            upgrade.prepare(say=lambda *_: None)
        self.assertIn("cannot be upgraded", str(caught.exception))
        self.assertEqual(self.version(), 5)
        self.assertFalse(archive.backup_dir().exists())

    def test_the_derived_file_deleted_comes_back_and_search_is_made_again(self):
        db = archive.connect()
        message = {
            "chat_id": 7,
            "id": 1 << 20,
            "date": 1,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageText", "text": {"text": "a made-up word: zebrafinch"}},
        }
        raw_messages.record(db, message, "history")
        db.commit()
        db.close()
        for name in ("derived.sqlite", "derived.sqlite-wal", "derived.sqlite-shm"):  # "safe to delete" (README)
            (config.rebuild_dir() / name).unlink(missing_ok=True)
        db = archive.connect()
        try:
            self.assertTrue(archive.search_missing(db))
            self.assertEqual(archive.rebuild_search(db), 1)
            db.commit()
            self.assertFalse(archive.search_missing(db))
            found = db.execute("SELECT message_id FROM message_search WHERE message_search MATCH 'zebrafinch'")
            self.assertEqual([r[0] for r in found], [1 << 20])
        finally:
            db.close()

    def test_archive_68_records_an_embedded_players_picture(self):  # D267: the pictures of YouTube's previews
        from kept.transitional import archive_0068_player_thumbnails as upgrade

        picture = {"@type": "file", "id": 5, "size": 9, "remote": {"unique_id": "yt", "id": "remote-yt"}}
        message = {
            "@type": "message", "id": 1 << 20, "chat_id": 7, "date": 1767225600, "edit_date": 0, "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1111},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": "listen", "entities": []},
                        "link_preview": {"url": "https://music.example.com/watch?v=made-up", "type": {
                            "@type": "linkPreviewTypeEmbeddedVideoPlayer",
                            "thumbnail": {"@type": "photo", "sizes": [{"width": 1280, "height": 720, "photo": picture}]},
                        }}},
        }  # fmt: skip
        db = archive.connect()
        try:
            raw_messages.record(db, message, "history")
            db.execute("DELETE FROM message_files")  # as an older kept recorded it: without the picture
            upgrade._upgrade(db)
            upgrade._upgrade(db)  # twice: once each
            rows = db.execute("SELECT unique_id, role, status, remote_id FROM message_files").fetchall()
        finally:
            db.close()
        self.assertEqual([tuple(r) for r in rows], [("yt", upgrade.ROLE, "pending", "remote-yt")])

    def test_only_the_last_copies_are_kept(self):  # "храним не более двух последних версий" (Q273)
        self.assertEqual(archive.BACKUPS_KEPT, 2)
        archive.backup_dir().mkdir(parents=True, exist_ok=True)
        gone = archive.backup_dir() / "archive-schema1-20000101-000000-000000.sqlite-shm"  # a removed copy's, left
        gone.write_bytes(b"")
        for _ in range(archive.BACKUPS_KEPT + 2):
            db = archive.connect()
            try:
                path = archive.backup(db, "a test")
            finally:
                db.close()
            path.touch()
        self.assertEqual(len(list(archive.backup_dir().glob("archive-schema*.sqlite"))), archive.BACKUPS_KEPT)
        self.assertFalse(gone.exists())


class CostlyFilesTest(unittest.TestCase):
    """The vectors and the faces in files of their own in costly/ (5b.3): moved there by archive 66 from
    derived.sqlite, the vec1 index's trained buckets row for row, so a search answers as before; lost, made again."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_archive_66_moves_the_vectors_and_faces_out_of_derived(self):
        import array
        import random

        from kept.steps import vectors
        from kept.transitional import archive_0066_costly_vectors_faces as move

        if not vectors.VEC1_DLL.exists():
            self.skipTest("vec1.dll is not built (scripts\build-vec1.cmd)")
        db = archive.connect()
        db.close()
        db = sqlite3.connect(f"file:{archive.path().as_posix()}", uri=True)  # as the upgrade opens it
        archive._attach(db, readonly=False)
        db.enable_load_extension(True)
        db.load_extension(str(vectors.VEC1_DLL))
        self.addCleanup(db.close)  # closed before the folder goes, whatever fails
        # derived.sqlite as schema 65 had them: the faces' tables and the index with its buckets trained
        for table in ("faces", "faces_read", "faces_meta"):
            db.execute(f"DROP TABLE people.{table}")
        db.execute("DROP TABLE vectors.vector_docs")
        db.execute("CREATE TABLE derived.faces_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE derived.faces_read (sha256 TEXT PRIMARY KEY, faces INTEGER NOT NULL)")
        db.execute("CREATE TABLE derived.faces (id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, grp INTEGER NOT NULL)")
        db.execute("CREATE INDEX derived.faces_by_group ON faces (grp)")
        db.execute("INSERT INTO derived.faces VALUES (1, 'a', 3)")
        db.execute("INSERT INTO derived.faces_meta VALUES ('groups', '1')")
        db.execute("CREATE TABLE derived.vector_docs (id INTEGER PRIMARY KEY, ref TEXT NOT NULL)")
        db.execute("CREATE VIRTUAL TABLE derived.vector_index USING vec1(vector)")
        db.execute(vectors.TRAINED.replace("vector_index_trained", "derived.vector_index_trained"))
        rng = random.Random(7)
        rows = [array.array("f", (rng.uniform(-1, 1) for _ in range(8))).tobytes() for _ in range(60)]
        for n, blob in enumerate(rows, 1):
            db.execute("INSERT INTO derived.vector_docs VALUES (?, ?)", (n, f"made-up {n}"))
            db.execute("INSERT INTO derived.vector_index (rowid, vector) VALUES (?, ?)", (n, blob))
        model = db.execute(
            "SELECT vec1_train(vector, json_object('nbucket', 4, 'nthread', 1)) FROM derived.vector_index_base"
        ).fetchone()[0]
        db.execute("INSERT INTO derived.vector_index (cmd, vector) VALUES ('rebuild', ?)", (model,))
        db.execute("INSERT INTO derived.vector_index_trained VALUES (60, 4, 'then')")
        db.commit()
        query = "SELECT rowid FROM {}.vector_index(?, json_object('K', 5, 'nprobe', 1)) ORDER BY rowid"
        before = [r[0] for r in db.execute(query.format("derived"), (rows[0],))]

        db.execute("BEGIN IMMEDIATE")
        move._upgrade(db)
        db.execute("COMMIT")
        derived = {r[0] for r in db.execute("SELECT name FROM derived.sqlite_master")}
        self.assertFalse({n for n in derived if n.startswith(("vector", "faces"))})
        self.assertEqual(db.execute("SELECT * FROM people.faces").fetchall(), [(1, "a", 3)])
        self.assertIn("faces_by_group", {r[0] for r in db.execute("SELECT name FROM people.sqlite_master")})
        self.assertEqual(db.execute("SELECT count(*) FROM vectors.vector_docs").fetchone()[0], 60)
        self.assertEqual(db.execute("SELECT buckets FROM vectors.vector_index_trained").fetchone()[0], 4)
        self.assertEqual([r[0] for r in db.execute(query.format("vectors"), (rows[0],))], before)  # its buckets too
        self.assertIn(1, before)
        db.close()
        db = archive.connect()  # the build's own check finds the tables there and leaves them
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM faces").fetchone()[0], 1)
        finally:
            db.close()

    def test_a_lost_costly_file_is_made_again_empty(self):
        db = archive.connect()
        db.close()
        (config.costly_dir() / "people.sqlite").unlink()
        db = archive.connect()
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM faces_read").fetchone()[0], 0)
            self.assertIn("vector_docs", {r[0] for r in db.execute("SELECT name FROM vectors.sqlite_master")})
        finally:
            db.close()


class CostlyTest(unittest.TestCase):
    """The projections in costly/projections.sqlite (5b.2, D254): moved there by archive 62, ids and all; a lost file
    is made again empty."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)

    def tearDown(self):
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def test_archive_62_moves_the_projections_out_of_the_archive(self):
        from kept.transitional import (
            archive_0047_projections,
            archive_0051_projection_history,
            archive_0062_costly_projections,
        )

        db = archive.connect()
        db.close()
        db = sqlite3.connect(f"file:{archive.path().as_posix()}", uri=True)  # as the upgrade opens it
        archive._attach(db, readonly=False)
        for table in ("projection_history", "projections", "texts"):
            db.execute(f"DROP TABLE costly.{table}")
        db.executescript(archive_0047_projections.ARCHIVE[47] + archive_0051_projection_history.ARCHIVE[51])  # 61's
        db.execute("INSERT INTO main.texts VALUES ('h1', 'A made-up text', 'en', 'now')")
        db.execute(
            "INSERT INTO main.projections (id, resource_kind, resource_key, kind, language, producer, strength, version, "
            "status, value, made_at) VALUES (7, 'text', 'h1', 'translation', 'ru', 'qwen-4b', 2, '1', 'ok', "
            "'Придуманный текст', 'now')"
        )
        db.execute(
            "INSERT INTO main.projection_history (resource_kind, resource_key, kind, producer, version, value, made_at, "
            "replaced_at) VALUES ('page', 'https://example.com/a', 'article', 'telegram', '1', '{}', 'then', 'now')"
        )
        archive_0062_costly_projections._upgrade(db)
        db.commit()
        self.assertEqual(db.execute("SELECT id, value FROM costly.projections").fetchall(), [(7, "Придуманный текст")])
        self.assertEqual(db.execute("SELECT count(*) FROM costly.texts").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT count(*) FROM costly.projection_history").fetchone()[0], 1)
        main = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master")}
        self.assertFalse(main & {"texts", "projections", "projection_history", "projection_history_of"})
        self.assertEqual(
            db.execute("SELECT value FROM projections").fetchone()[0], "Придуманный текст"
        )  # found by name
        db.close()
        self.assertTrue((config.costly_dir() / archive.COSTLY_FILE).exists())

    def test_a_lost_projections_file_is_made_again_empty(self):
        db = archive.connect()
        db.execute("INSERT INTO texts VALUES ('h1', 'A made-up text', 'en', 'now')")
        db.close()
        for side in ("", "-wal", "-shm"):
            (config.costly_dir() / f"{archive.COSTLY_FILE}{side}").unlink(missing_ok=True)
        db = archive.connect()
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM texts").fetchone()[0], 0)  # there, empty
        finally:
            db.close()


class FoldersTest(unittest.TestCase):
    """The data folder laid out by level once (Q302, D254): backup/ and rebuildable/ into crucial/, media/,
    rebuildable/ and scratch/, in the data folder and test/, before anything opens the data."""

    OLD = {
        "backup/archive.sqlite": "archive",
        "backup/media.sqlite": "media",
        "backup/media/ab/cd/abcd.jpg": "picture",
        "backup/kept.json": "{}",
        "backup/telegram/td.binlog": "login",
        "backup/secrets/vault.json": "sealed",
        "backup/settings.toml": "[sync]",
        "backup/relink/plan.json": "[]",
        "backup/something-newer.txt": "kept",
        "rebuildable/derived.sqlite": "index",
        "rebuildable/search/queries.sqlite": "queries",
        "rebuildable/viewer-cache.sqlite": "cache",
        "rebuildable/logs/kept.log": "log",
        "rebuildable/before-upgrade/archive-schema60.sqlite": "copy",
        "rebuildable/telegram-files/photos/1.jpg": "download",
        "rebuildable/doctor.json": "{}",
        "downloadable/models/m.gguf": "weights",
        "test/backup/archive.sqlite": "test archive",
        "test/rebuildable/live/sync.json": "{}",
    }
    NEW = {
        "crucial/archive.sqlite": "archive",
        "media/media.sqlite": "media",
        "media/files/ab/cd/abcd.jpg": "picture",
        "crucial/kept.json": "{}",
        "crucial/telegram/td.binlog": "login",
        "crucial/secrets/vault.json": "sealed",
        "crucial/settings.toml": "[sync]",
        "crucial/relink/plan.json": "[]",
        "crucial/something-newer.txt": "kept",  # anything else it held was backed up: crucial
        "rebuildable/derived.sqlite": "index",
        "rebuildable/search/queries.sqlite": "queries",
        "scratch/viewer-cache.sqlite": "cache",
        "scratch/logs/kept.log": "log",
        "scratch/before-upgrade/archive-schema60.sqlite": "copy",
        "scratch/telegram-files/photos/1.jpg": "download",
        "scratch/doctor.json": "{}",
        "downloadable/models/m.gguf": "weights",
        "test/crucial/archive.sqlite": "test archive",
        "test/scratch/live/sync.json": "{}",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        for name, text in self.OLD.items():
            (self.data / name).parent.mkdir(parents=True, exist_ok=True)
            (self.data / name).write_text(text, encoding="utf-8")
        self.patch = mock.patch.object(config, "DATA_DIR", self.data)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_every_part_moves_to_its_level_once(self):
        self.assertEqual([s.format for s in upgrade.plan()], ["data folder"])  # alone: the rest read after it
        said = []
        self.assertTrue(upgrade.prepare_folders(say=said.append))
        for name, text in self.NEW.items():
            self.assertEqual((self.data / name).read_text(encoding="utf-8"), text, name)
        self.assertFalse((self.data / "backup").exists())
        self.assertFalse((self.data / "test" / "backup").exists())
        self.assertTrue((self.data / "costly").is_dir())
        self.assertEqual(len(said), 2)  # the data folder and test/
        self.assertFalse(upgrade.prepare_folders(say=said.append))  # once

    def test_an_older_kept_running_is_refused_untouched(self):
        import os

        info = self.data / "rebuildable" / "run" / "serve.json"
        info.parent.mkdir(parents=True)
        info.write_text(f'{{"pid": {os.getpid()}}}', encoding="utf-8")  # this process: alive
        with self.assertRaises(upgrade.UpgradeRefused):
            upgrade.prepare_folders(say=lambda *_: None)
        self.assertTrue((self.data / "backup" / "archive.sqlite").exists())
        self.assertFalse((self.data / "crucial").exists())

    def test_an_archive_held_open_is_refused_before_anything_moves(self):
        (self.data / "backup" / "archive.sqlite").unlink()
        held = sqlite3.connect(self.data / "backup" / "archive.sqlite")  # as a running kept holds it
        try:
            held.execute("CREATE TABLE t (x)")
            with self.assertRaises(upgrade.UpgradeRefused):
                upgrade.prepare_folders(say=lambda *_: None)
            self.assertTrue((self.data / "backup" / "media.sqlite").exists())  # nothing else moved
        finally:
            held.close()


if __name__ == "__main__":
    unittest.main()
