"""Stored files on another disk (D256): each file's place recorded, read from there, downloads landing there when
asked and the disk answers; while it is away its files are left out of the steps' work and never reported missing."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, message_data
from kept.core.settings import MediaSettings
from kept.sources.telegram import card, instant_view
from kept.steps import pipeline
from kept.store import archive, media, otherdisk, verify


class OtherDiskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name) / "data"
        self.nas = Path(self.tmp.name) / "nas"  # the other disk, a folder standing in for \\NAS\kept
        self.nas.mkdir()
        self.db = archive.connect()
        otherdisk.forget()

    def tearDown(self):
        self.db.close()
        otherdisk.forget()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def source(self, name: str, data: bytes) -> Path:
        path = Path(self.tmp.name) / name
        path.write_bytes(data)
        return path

    def test_a_folder_answers_or_is_away_and_the_answer_is_kept(self):
        self.assertTrue(otherdisk.reachable(""))  # this PC
        self.assertTrue(otherdisk.reachable(str(self.nas)))
        gone = str(Path(self.tmp.name) / "unplugged")
        self.assertFalse(otherdisk.reachable(gone))
        Path(gone).mkdir()
        self.assertFalse(otherdisk.reachable(gone))  # kept a minute
        self.assertTrue(otherdisk.reachable(gone, fresh=True))

    def test_downloads_land_here_or_there_as_asked(self):
        video = b"\x00\x00\x00\x18ftypmp42 a made-up video"
        here = media.store(self.db, self.source("a.mp4", video), MediaSettings(elsewhere=str(self.nas)))
        self.assertEqual(media.place_of(self.db, here.sha256), "")  # Q306 "a": here, moved later
        there = media.store(
            self.db,
            self.source("b.mp4", video + b" another"),
            MediaSettings(elsewhere=str(self.nas), elsewhere_downloads="there"),
        )
        self.assertEqual(media.place_of(self.db, there.sha256), str(self.nas))
        path = media.file_path(there.sha256, ".mp4", str(self.nas))
        self.assertTrue(path.is_file())
        within = path.relative_to(self.nas).as_posix()  # as the data folder: never loose in the share
        self.assertEqual(within, f"media/files/{there.sha256[:2]}/{there.sha256[2:4]}/{there.sha256}.mp4")
        self.assertEqual(media.bytes_of(self.db, there.sha256), video + b" another")
        self.assertTrue(media.verify(self.db, there.sha256))

    def test_while_away_its_files_wait_and_are_not_missing(self):
        video = b"\x00\x00\x00\x18ftypmp42 a made-up video"
        stored = media.store(
            self.db,
            self.source("a.mp4", video),
            MediaSettings(elsewhere=str(self.nas), elsewhere_downloads="there"),
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (7, 1, 'U1', 'video.video', ?, 'video/mp4', 1, 'stored', ?, 'now')",
            (len(video), stored.sha256),
        )
        self.db.commit()
        work = [pipeline.Work(stored.sha256), pipeline.Work("b" * 64)]
        self.assertEqual(pipeline.here(self.db, work), work)  # it answers: every file is worked on
        with mock.patch.object(otherdisk, "_look", return_value=False):
            otherdisk.forget()
            self.assertEqual([w.key for w in pipeline.here(self.db, work)], ["b" * 64])  # left for later
            self.assertEqual(verify.check(self.db, elsewhere=True)["missing"], [])  # away is not missing
            urls = message_data.file_urls(self.db, 7, [1])
            self.assertEqual(urls, {(1, "U1"): message_data.AWAY + str(self.nas)})
            found = card.placed(lambda unique_id: urls.get((1, unique_id)), "U1")
            self.assertEqual(found, {"away": str(self.nas)})  # said as such, and no Download: it is stored
            self.assertIn("not reachable now", instant_view._failure(urls[(1, "U1")], "video") or "")
        otherdisk.forget()
        self.assertEqual(message_data.file_urls(self.db, 7, [1]), {(1, "U1"): f"/media/{stored.sha256}"})  # back
        media.file_path(stored.sha256, ".mp4", str(self.nas)).unlink()
        self.assertEqual(len(verify.check(self.db, elsewhere=True)["missing"]), 1)  # there, and gone: missing


class MoveTest(OtherDiskTest):
    """The step: each file moved and checked before this PC's copy goes, biggest first; moved back when the setting
    is emptied; nothing while the other disk is away."""

    def setUp(self):
        super().setUp()
        here = MediaSettings()
        self.big = media.store(self.db, self.source("big.mp4", b"\x00\x00\x00\x18ftypmp42" + b"v" * 4000), here)
        self.small = media.store(self.db, self.source("doc.pdf", b"%PDF-1.4 made-up" + b"d" * 300_000), here)
        self.db.commit()

    def rules(self, **given) -> MediaSettings:
        return MediaSettings(elsewhere=str(self.nas), **given)

    def run_step(self, step) -> list:
        work = step.pending(self.db)
        done = step.process(self.db, work)
        step.keep(self.db, done)
        return done

    def test_each_file_moves_checked_and_comes_back(self):
        from kept.extensions.otherdisk import mover

        step = mover.MoveStep(self.rules())
        self.assertEqual([w.key for w in step.pending(self.db)], [self.small.sha256, self.big.sha256])  # biggest first
        done = self.run_step(step)
        self.assertEqual([d.error for d in done], ["", ""])
        for stored, extension in ((self.big, ".mp4"), (self.small, ".pdf")):
            self.assertEqual(media.place_of(self.db, stored.sha256), str(self.nas))
            self.assertFalse(media.external_path(stored.sha256, extension).exists())  # this PC's copy gone
            self.assertTrue(media.verify(self.db, stored.sha256))  # read from the other disk
        self.assertEqual(list(self.nas.rglob("*.part")), [])
        self.assertEqual(step.pending(self.db), [])  # all in place
        back = mover.MoveStep(MediaSettings())  # the setting emptied: they come back
        self.run_step(back)
        self.assertEqual(otherdisk.places(self.db), [])
        self.assertTrue(media.external_path(self.big.sha256, ".mp4").exists())
        self.assertFalse(media.file_path(self.big.sha256, ".mp4", str(self.nas)).exists())

    def test_its_ring_is_the_share_of_bytes_in_place(self):  # the user: "ocr has partial progress unlike move"
        from kept.extensions.otherdisk import mover

        step = mover.MoveStep(self.rules())
        self.assertEqual(step.message_share(self.db), 0.0)
        work = [w for w in step.pending(self.db) if w.key == self.small.sha256]  # the bigger of the two
        step.keep(self.db, step.process(self.db, work))
        share = step.message_share(self.db)
        self.assertGreater(share, 0.9)
        self.assertLess(share, 1.0)
        self.assertIsNone(mover.MoveStep(MediaSettings()).message_share(self.db))  # nothing belongs elsewhere

    def test_which_files_move(self):
        from kept.extensions.otherdisk import mover

        videos = mover.MoveStep(self.rules(elsewhere_files="videos"))
        self.assertEqual([w.key for w in videos.pending(self.db)], [self.big.sha256])
        bigger = mover.MoveStep(self.rules(elsewhere_files="bigger", elsewhere_bigger_mb=0))
        self.assertEqual(len(bigger.pending(self.db)), 2)  # over 0 MB: both

    def test_the_check_on_the_other_disk_over_ssh(self):
        from kept.extensions.otherdisk import mover

        asked = []

        def ssh(words, timeout):
            asked.append(words)
            return 0, f"{self.big.sha256}  {words[-1]}\n", ""

        rules = self.rules(ssh_client="ssh.exe", ssh_host="kept-nas", ssh_folder="/volume1/kept")
        step = mover.MoveStep(rules, run=ssh)
        work = [w for w in step.pending(self.db) if w.key == self.big.sha256]
        done = step.process(self.db, work)
        step.keep(self.db, done)
        self.assertEqual(done[0].error, "")
        self.assertEqual(asked[0][:6], ["ssh.exe", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "kept-nas"])
        rel = f"media/files/{self.big.sha256[:2]}/{self.big.sha256[2:4]}/{self.big.sha256}.mp4.part"
        self.assertEqual(asked[0][6:], ["sha256sum", f"/volume1/kept/{rel}"])  # the copy, worked out there

        def wrong(words, timeout):
            return 0, "0" * 64 + f"  {words[-1]}\n", ""

        other = mover.MoveStep(rules, run=wrong)
        work = [w for w in other.pending(self.db) if w.key == self.small.sha256]
        done = other.process(self.db, work)
        other.keep(self.db, done)
        self.assertEqual(done[0].error, "the copy's SHA-256 is not the file's")
        self.assertEqual(media.place_of(self.db, self.small.sha256), "")  # this PC's copy stays, the only one
        self.assertTrue(media.external_path(self.small.sha256, ".pdf").exists())
        self.assertEqual(list(self.nas.rglob("*.part")), [])

        def no_ssh(words, timeout):
            return 255, "", "ssh: connect to host kept-nas port 22000: Connection refused"

        fallback = mover.MoveStep(rules, run=no_ssh)  # Q309: read back instead
        done = fallback.process(self.db, [w for w in fallback.pending(self.db) if w.key == self.small.sha256])
        self.assertEqual(done[0].error, "")

    def test_a_file_waits_while_a_step_works_on_it(self):
        """The user: Whisper would read a moved video over the network: a file moves once no step has work for it
        (elsewhere_after_steps, on by default); coming back it never waits; off, every file moves."""
        from kept.extensions.otherdisk import mover

        busy = mover.MoveStep(self.rules(), busy=lambda db: {self.big.sha256})  # Whisper has not heard the video
        self.assertEqual([w.key for w in busy.pending(self.db)], [self.small.sha256])
        anyway = mover.MoveStep(self.rules(elsewhere_after_steps=False), busy=lambda db: {self.big.sha256})
        self.assertEqual(len(anyway.pending(self.db)), 2)
        self.run_step(anyway)
        back = mover.MoveStep(MediaSettings(), busy=lambda db: {self.big.sha256})
        self.assertEqual(len(back.pending(self.db)), 2)  # coming back: never held

    def test_nothing_while_the_other_disk_is_away(self):
        from kept.extensions.otherdisk import mover

        step = mover.MoveStep(self.rules())
        with mock.patch.object(otherdisk, "_look", return_value=False):
            otherdisk.forget()
            self.assertEqual(step.pending(self.db), [])

    def test_the_speed_cap(self):
        from kept.extensions.otherdisk import mover

        waits = []
        step = mover.MoveStep(self.rules(elsewhere_max_mbps=1), sleep=waits.append)
        self.run_step(step)
        self.assertGreater(sum(waits), 0.2)  # 300 KB at 1 MB/s: about 0.3 s waited


class HealthCheckTest(MoveTest):
    """The other disk's health check (Q307 b): `kept telegram verify-files` looks there too, quick (missing, a wrong
    size) or deep (every hash, worked out there over SSH in batches); the Doctor's routine look leaves it alone."""

    def moved(self) -> None:
        from kept.extensions.otherdisk import mover

        self.run_step(mover.MoveStep(self.rules()))
        for stored, number in ((self.big, 1), (self.small, 2)):
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
                "sha256, updated_at) VALUES (7, ?, ?, 'document.document', ?, 'application/pdf', 1, 'stored', ?, 'now')",
                (number, f"U{number}", stored.size, stored.sha256),
            )
        self.db.commit()

    def test_quick_finds_a_wrong_size_and_the_doctor_does_not_look(self):
        self.moved()
        self.assertEqual(verify.check(self.db, elsewhere=True)["corrupt"], [])
        media.file_path(self.big.sha256, ".mp4", str(self.nas)).write_bytes(b"cut short")
        self.assertEqual([r["sha256"] for r in verify.check(self.db, elsewhere=True)["corrupt"]], [self.big.sha256])
        self.assertEqual(verify.check(self.db)["corrupt"], [])  # the Doctor's routine look: not the other disk

    def test_deep_hashes_on_the_other_disk_in_one_connection(self):
        self.moved()
        asked = []
        real = {self.big.sha256: self.big.sha256, self.small.sha256: "0" * 64}  # the small one rotted there

        def ssh(words, timeout):
            asked.append(words)
            lines = []
            for path in words[7:]:
                sha = path.rsplit("/", 1)[1].split(".")[0]
                lines.append(f"{real[sha]}  {path}")
            return 0, "\n".join(lines) + "\n", ""

        rules = self.rules(ssh_client="ssh.exe", ssh_host="kept-nas", ssh_folder="/volume1/kept")
        with mock.patch.object(verify, "_ssh_rules", return_value=rules), mock.patch.object(otherdisk, "_run", ssh):
            found = verify.check(self.db, deep=True, elsewhere=True)
        self.assertEqual(len(asked), 1)  # both files in one connection
        self.assertEqual([r["sha256"] for r in found["corrupt"]], [self.small.sha256])


class GuideTest(OtherDiskTest):
    """The guide's checks (D257), said in words: the folder written, read and cleaned; the NAS hashing over SSH and the
    key refusing anything else."""

    def test_any_ssh_client_does(self):
        """The user: "can't i just use ssh and whichever is available should work": the setting's, else the ssh the
        PATH finds, else Windows' own by its path."""
        with mock.patch("shutil.which", return_value=r"C:\Program Files\Git\usr\bin\ssh.exe"):
            self.assertEqual(otherdisk.ssh_client(MediaSettings()), r"C:\Program Files\Git\usr\bin\ssh.exe")
            self.assertEqual(otherdisk.ssh_client(MediaSettings(ssh_client=r"D:\tools\ssh.exe")), r"D:\tools\ssh.exe")
        with mock.patch("shutil.which", return_value=None), mock.patch.object(Path, "is_file", return_value=True):
            self.assertEqual(otherdisk.ssh_client(MediaSettings()), str(otherdisk.WINDOWS_SSH))

    def test_the_folder_check(self):
        from kept.extensions.otherdisk import guide

        self.assertIn("No folder yet", guide.reach("")["said"])
        found = guide.reach(str(self.nas))
        self.assertTrue(found["ok"], found)
        self.assertEqual(list(self.nas.rglob(".kept-check-*")), [])  # its probe removed
        self.assertTrue((self.nas / "media" / "files").is_dir())  # written in kept's own folder there
        away = guide.reach(str(Path(self.tmp.name) / "unplugged"))
        self.assertFalse(away["ok"])
        self.assertIn("Remember my credentials", away["said"])

    def test_the_ssh_check(self):
        from kept.extensions.otherdisk import guide

        client = Path(self.tmp.name) / "ssh.exe"
        client.write_bytes(b"")
        rules = MediaSettings(elsewhere=str(self.nas), ssh_client=str(client), ssh_host="kept-nas",
                              ssh_folder="/volume1/kept")  # fmt: skip
        asked = []

        def answers(restricted: bool):
            def ssh(words):
                asked.append(words[6:])
                if words[6] == "sha256sum":
                    local = self.nas / words[7].removeprefix("/volume1/kept/")
                    return 0, f"{media.hash_of_path(local)}  {words[7]}\n", ""
                if restricted:
                    return 1, "", "only sha256sum of kept's files"
                return 0, "kept-check\n", ""

            return ssh

        with mock.patch.object(guide, "_ssh", answers(True)):
            found = guide.ssh(rules)
        self.assertEqual((found["ok"], found.get("warn")), (True, None), found)
        self.assertIn("refuses anything else", found["said"])
        self.assertEqual(asked[1], ["echo", "kept-check"])
        with mock.patch.object(guide, "_ssh", answers(False)):
            found = guide.ssh(rules)
        self.assertTrue(found["ok"] and found["warn"])  # it works, but the key is not limited
        with mock.patch.object(guide, "_ssh", lambda words: (255, "", "ssh: Could not resolve hostname kept-nas")):
            found = guide.ssh(rules)
        self.assertFalse(found["ok"])
        self.assertIn("Could not resolve hostname", found["said"])
        self.assertEqual(list(self.nas.rglob(".kept-check-*")), [])
        self.assertIn("No SSH program", guide.ssh(MediaSettings(elsewhere=str(self.nas)))["said"]
                      if not guide.windows_ssh() else "No SSH program")  # fmt: skip


if __name__ == "__main__":
    unittest.main()
