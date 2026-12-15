"""Cleaning a vision model's reading (Q72): loops cut and marked, lead-ins dropped, NONE understood."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tg_sync import vision  # noqa: E402


class VisionTest(unittest.TestCase):
    def test_a_repeated_line_is_cut_once(self):
        answer = "TEXT:\n4 made-up ways\nBARCODE\nDATA\n" + "0101010\n" * 30 + "DESCRIPTION: a stand with gadgets."
        text, description, cut = vision.clean_reading(answer)
        self.assertEqual(text, "4 made-up ways\nBARCODE\nDATA\n0101010")
        self.assertEqual(description, "a stand with gadgets.")
        self.assertTrue(cut)

    def test_an_invented_counting_list_is_dropped(self):
        answer = "The text visible in the image is:\n\n" + "\n".join(f"{i}. {1944 + i}" for i in range(1, 30))
        text, _, cut = vision.clean_reading(answer)
        self.assertEqual(text, "")
        self.assertTrue(cut)

    def test_letters_spelt_out_in_a_cycle_are_cut(self):
        spelt = ["SEND A", "SOLENOID", "MO", "T", "O", "R", "E", "D"] + ["A", "N", "D"] * 10
        text, _, cut = vision.clean_reading("TEXT:\n" + "\n".join(["4 made-up ways", "BARCODE"] + spelt))
        self.assertTrue(cut)
        self.assertTrue(text.startswith("4 made-up ways\nBARCODE\nSEND A\nSOLENOID"))
        self.assertLess(len(text.splitlines()), 10)

    def test_the_forced_json_answer_is_read_the_same_way(self):
        import json
        answer = json.dumps({"text": "Второе правило\n" + "0101\n" * 9, "description": "  a  screenshot. "})
        text, description, cut = vision.clean_reading(answer)
        self.assertEqual((text, description, cut), ("Второе правило\n0101", "a screenshot.", True))
        self.assertEqual(vision.clean_reading(json.dumps({"text": "", "description": "a monument."})),
                         ("", "a monument.", False))

    def test_a_split_emoji_is_joined_and_a_lone_half_replaced(self):
        answer = '{"text": "hi \\ud83d\\ude00 and \\ud83d alone", "description": "a face \\ude00"}'
        text, description, _ = vision.clean_reading(answer)
        self.assertEqual(text, "hi \U0001F600 and \ufffd alone")
        self.assertEqual(description, "a face \ufffd")
        text.encode("utf-8")  # nothing left that UTF-8 refuses

    def test_an_answer_cut_off_by_the_token_limit_keeps_its_text(self):
        for answer in ('{"text": "LIST\\n1\\n2\\n3', '{"text": "LIST\\n1\\n2\\n3\\', '{"text": "LIST\\n1\\n2\\n3\\u00'):
            text, description, cut = vision.clean_reading(answer)
            self.assertEqual(text, "LIST\n1\n2\n3")
            self.assertEqual(description, "")
            self.assertTrue(cut)
        text, description, cut = vision.clean_reading('{"text": "Hello", "description": "A sign on a wa')
        self.assertEqual((text, description, cut), ("Hello", "A sign on a wa", True))
        self.assertEqual(vision.clean_reading("{not json at all")[0], "{not json at all")

    def test_none_and_plain_readings(self):
        self.assertEqual(vision.clean_reading("TEXT:\nNONE\nDESCRIPTION: a monument."), ("", "a monument.", False))
        text, _, cut = vision.clean_reading("TEXT:\nВторое правило\nполивать утром\nDESCRIPTION: a screenshot.")
        self.assertEqual((text, cut), ("Второе правило\nполивать утром", False))
        text, _, cut = vision.clean_reading("TEXT:\n1\n2\n3\nDESCRIPTION: a short list.")  # three is not a loop
        self.assertEqual((text, cut), ("1\n2\n3", False))


if __name__ == "__main__":
    unittest.main()
