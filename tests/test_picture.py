"""Picture fingerprints: comparing them, storing them, and joining pictures that look the same."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.settings import DuplicateSettings
from kept.sources.telegram import raw_messages
from kept.store import archive, blocks, duplicates, items, picture


def photo(message_id, caption="", mini="AAAA", width=1000, height=1000):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": 1767225600 + message_id * 3600,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": {
            "@type": "messagePhoto",
            "caption": {"text": caption, "entities": []},
            "photo": {
                "minithumbnail": {"width": 40, "height": 40, "data": mini},
                "sizes": [
                    {
                        "type": "y",
                        "width": width,
                        "height": height,
                        "photo": {
                            "@type": "file",
                            "id": message_id,
                            "size": 10,
                            "remote": {"unique_id": f"U{message_id}"},
                        },
                    }
                ],
            },
        },
    }


class CompareTest(unittest.TestCase):
    def test_close_pairs_finds_what_comparing_every_pair_finds(self):
        import random

        rng = random.Random(5)
        base = [rng.getrandbits(64) for _ in range(40)]
        prints = {
            i: (b ^ sum(1 << rng.randrange(64) for _ in range(rng.randrange(8))), 1.0) for i, b in enumerate(base * 5)
        }  # copies of 40 pictures, 0-7 bits changed
        for within in (0, 1, 2, 3, 5, 6, 9):  # even and odd: the slices change with it
            every = [
                (a, b, (prints[a][0] ^ prints[b][0]).bit_count())
                for a in sorted(prints)
                for b in sorted(prints)
                if a < b and (prints[a][0] ^ prints[b][0]).bit_count() <= within
            ]
            self.assertEqual(picture.close_pairs(prints, within, 0.05), every)

    def test_distance_and_close_pairs_need_the_same_shape(self):
        prints = {1: (0b1111, 1.0), 2: (0b1110, 1.0), 3: (0b1110, 1.6), 4: (0xFFFF << 40, 1.0)}
        self.assertEqual(picture.distance(0b1111, 0b0110), 2)
        self.assertEqual(picture.close_pairs(prints, 2, 0.05), [(1, 2, 1)])  # 3 has another shape, 4 is far

    def test_preview_of_a_photo(self):
        data, aspect = items.picture_preview(photo(1, width=800, height=400))
        self.assertEqual((data, aspect), (b"\x00\x00\x00", 2.0))
        self.assertIsNone(items.picture_preview({"content": {"@type": "messageText"}}))


class LinkPreviewTest(unittest.TestCase):
    def test_a_link_previews_video_stands_for_the_messages_picture(self):
        message = {
            "content": {
                "@type": "messageText",
                "text": {"text": "https://example.com", "entities": []},
                "link_preview": {
                    "type": {
                        "@type": "linkPreviewTypeVideo",
                        "video": {"width": 720, "height": 1280, "minithumbnail": {"data": "AAAA"}},
                    }
                },
            }
        }
        self.assertEqual(items.picture_preview(message), (b"\x00\x00\x00", 720 / 1280))


class JoinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for m in (photo(1), photo(2), photo(3, caption="a different thought"), photo(4)):
            raw_messages.record(self.db, m, "history")
        self.assertEqual(picture.fill_missing(self.db), 4)  # "AAAA" is no JPEG: stored without a fingerprint
        self.assertEqual(picture.fill_missing(self.db), 0)  # done once per version
        self.assertEqual(picture.load(self.db, 7), {})
        for message_id, value in ((1, 0b1010), (2, 0b1011), (3, 0b1010), (4, 0xFFFF << 30)):  # made-up prints
            self.db.execute(
                "UPDATE picture_fingerprints SET fingerprint = ?, aspect = 1.0 WHERE message_id = ?",
                (value - (1 << 63), message_id),
            )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_a_chats_pairs_are_kept_until_its_fingerprints_change(self):  # D113
        self.assertEqual(picture.chat_pairs(self.db, 7, 2, 0.05), [(1, 2, 1), (1, 3, 0), (2, 3, 1)])
        self.db.execute("UPDATE picture_fingerprints SET fingerprint = ? WHERE message_id = 4", (0b1110 - (1 << 63),))
        self.assertEqual(
            picture.chat_pairs(self.db, 7, 2, 0.05),  # a print changed: found again
            [(1, 2, 1), (1, 3, 0), (1, 4, 1), (2, 3, 1), (2, 4, 2), (3, 4, 1)],
        )
        self.db.execute("DELETE FROM picture_fingerprints WHERE message_id = 1")
        self.assertEqual(picture.chat_pairs(self.db, 7, 2, 0.05), [(2, 3, 1), (2, 4, 2), (3, 4, 1)])

    def test_pictures_that_look_the_same_join_with_the_same_text(self):
        found = duplicates.groups(self.db, 7, blocks.empty())
        self.assertEqual(found, [[1, 2]])  # 3 has its own caption, 4 looks different
        self.assertEqual(
            duplicates.groups(self.db, 7, blocks.empty(), rules=DuplicateSettings(picture_join_distance=-1)), []
        )  # switched off
        why = duplicates.why(photo(1), photo(2), picture.load(self.db, 7))
        self.assertEqual(why, ["picture looks the same (1 of 64 bits differ)"])


if __name__ == "__main__":
    unittest.main()
