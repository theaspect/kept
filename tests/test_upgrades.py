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
