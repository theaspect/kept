"""Videos kept again at another encoding (D096): inside one message (the post and its preview's copy) and across
messages (the same preview fingerprint and length); the best copy and what keeping it would free. Made-up files."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.runs import doctor
from kept.store import archive, near_copies


class NearCopiesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.execute("PRAGMA foreign_keys = OFF")
        self.n = 0

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def video(self, chat, message, role, size, width, height, seconds, fingerprint=None):
        self.n += 1
        sha = f"{self.n:064x}"
        self.db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, created_at) VALUES "
            "(?, ?, 'video/mp4', '.mp4', 'file', 'now')",
            (sha, size),
        )
        self.db.execute(
            "INSERT INTO media_info VALUES (?, 'mp4', 'h264', ?, ?, ?, 'now')", (sha, width, height, seconds)
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, sha256, updated_at) VALUES (?, ?, ?, ?, ?, 'video/mp4', 1, 'stored', ?, 'now')",
            (chat, message, f"U{self.n}", role, size, sha),
        )
        if fingerprint is not None:
            self.db.execute(
                "INSERT OR REPLACE INTO picture_fingerprints VALUES (?, ?, 1, ?, 0.56)",
                (chat, message, fingerprint - (1 << 63)),
            )
        return sha

    def test_copies_inside_a_message_and_across_messages(self):
        own = self.video(7, 1, "video.video", 9_000_000, 720, 1280, 14.9)
        self.video(7, 1, "link_preview.type.video.video", 2_000_000, 480, 854, 15.0)  # the preview's copy
        self.video(7, 1, "mirror_preview.type.video.video", 3_000_000, 720, 1280, 40.0)  # another clip: kept apart
        print_a = 0x0F0F_0F0F_0F0F_0F0F
        self.video(7, 2, "video.video", 5_000_000, 720, 1280, 30.2, print_a)
        self.video(8, 9, "video.video", 4_000_000, 720, 1280, 30.0, print_a ^ 0b11)  # reposted: 2 bits apart
        self.video(8, 10, "video.video", 4_000_000, 720, 1280, 30.0, print_a ^ 0xFF)  # same length, other look
        self.db.commit()
        found = near_copies.groups(self.db)
        self.assertEqual(sorted(len(c["files"]) for c in found), [2, 2])
        inside = next(c for c in found if own in c["files"])
        self.assertEqual(near_copies.best(inside["files"]), own)  # the higher resolution stays
        summary = near_copies.summary(self.db)
        self.assertEqual((summary["clips"], summary["extra_files"], summary["at_other_resolutions"]), (2, 2, 1))
        self.assertEqual(summary["extra_bytes"], 2_000_000 + 4_000_000)
        self.assertEqual(summary["by_chat"], {7: 1, 8: 1})
        finding = doctor.near_copies(self.db)
        self.assertEqual(
            finding.line(),
            "videos kept again at another encoding: 2 copies in 2 chats (6.0 MB would be "
            "freed by keeping the best copy of each; not offered yet)",
        )

    def test_nothing_kept_twice_says_nothing(self):
        self.video(7, 1, "video.video", 1_000_000, 720, 1280, 10.0, 1)
        self.db.commit()
        self.assertEqual(near_copies.summary(self.db)["extra_files"], 0)
        self.assertEqual(doctor.near_copies(self.db).total, 0)


if __name__ == "__main__":
    unittest.main()
