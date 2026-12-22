"""Cleaning a vision model's reading (Q72): loops cut and marked, lead-ins dropped, NONE understood."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.steps.ocr import vision


class VisionTest(unittest.TestCase):
    def test_a_repeated_line_is_cut_once(self):
        answer = "TEXT:\n4 made-up ways\nBARCODE\nDATA\n" + "0101010\n" * 30 + "DESCRIPTION: a stand with gadgets."
        text, description, cut = vision.clean_reading(answer)
        self.assertEqual(text, "4 made-up ways\nBARCODE\nDATA\n0101010")
        self.assertEqual(description, "a stand with gadgets.")
        self.assertEqual(cut, vision.LOOP)

    def test_an_invented_counting_list_is_dropped(self):
        answer = "The text visible in the image is:\n\n" + "\n".join(f"{i}. {1944 + i}" for i in range(1, 30))
        text, _, cut = vision.clean_reading(answer)
        self.assertEqual(text, "")
        self.assertEqual(cut, vision.LOOP)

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
        self.assertEqual((text, description, cut), ("Второе правило\n0101", "a screenshot.", vision.LOOP))
        self.assertEqual(
            vision.clean_reading(json.dumps({"text": "", "description": "a monument."})), ("", "a monument.", "")
        )

    def test_a_split_emoji_is_joined_and_a_lone_half_replaced(self):
        answer = '{"text": "hi \\ud83d\\ude00 and \\ud83d alone", "description": "a face \\ude00"}'
        text, description, _ = vision.clean_reading(answer)
        self.assertEqual(text, "hi \U0001f600 and \ufffd alone")
        self.assertEqual(description, "a face \ufffd")
        text.encode("utf-8")  # nothing left that UTF-8 refuses

    def test_an_answer_cut_off_by_the_token_limit_keeps_its_text_and_says_so(self):  # not a loop (2026-12-22)
        for answer in ('{"text": "LIST\\n1\\n2\\n3', '{"text": "LIST\\n1\\n2\\n3\\', '{"text": "LIST\\n1\\n2\\n3\\u00'):
            text, description, cut = vision.clean_reading(answer)
            self.assertEqual(text, "LIST\n1\n2\n3")
            self.assertEqual(description, "")
            self.assertEqual(cut, vision.LIMIT)
        text, description, cut = vision.clean_reading('{"text": "Hello", "description": "A sign on a wa')
        self.assertEqual((text, description, cut), ("Hello", "A sign on a wa", vision.LIMIT))
        looped = '{"text": "LIST\\n' + "0101\\n" * 9  # a loop the limit also stopped: a loop
        self.assertEqual(vision.clean_reading(looped)[2], vision.LOOP)
        self.assertEqual(vision.clean_reading("{not json at all")[0], "{not json at all")

    def test_the_context_holds_a_picture_and_the_longest_answer(self):  # Q192: the limit raised to 1,000 tokens
        question = 200  # the built-in question and the chat template, with room to spare
        self.assertGreaterEqual(vision.CONTEXT, vision.IMAGE_TOKENS + question + vision.ASKS["text"][1])

    def test_none_and_plain_readings(self):
        self.assertEqual(vision.clean_reading("TEXT:\nNONE\nDESCRIPTION: a monument."), ("", "a monument.", ""))
        text, _, cut = vision.clean_reading("TEXT:\nВторое правило\nполивать утром\nDESCRIPTION: a screenshot.")
        self.assertEqual((text, cut), ("Второе правило\nполивать утром", ""))
        text, _, cut = vision.clean_reading("TEXT:\n1\n2\n3\nDESCRIPTION: a short list.")  # three is not a loop
        self.assertEqual((text, cut), ("1\n2\n3", ""))


class _Stream:
    """llama-server's streamed answer, piece by piece; counts what was read."""

    def __init__(self, pieces: list[str]):
        import json

        self.lines = [
            b"data: " + json.dumps({"choices": [{"delta": {"content": p}}]}).encode() + b"\n" for p in pieces
        ] + [b"data: [DONE]\n"]
        self.read = 0

    def open(self, request, timeout):
        self.request = request
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        for line in self.lines:
            self.read += 1
            yield line


class AskTest(unittest.TestCase):
    def test_a_plain_answer_is_read_to_the_end(self):
        stream = _Stream(['{"text": "Hel', 'lo\\nworld", ', '"description": "a sign"}'])
        self.assertEqual(
            vision.ask(stream, "http://127.0.0.1:1", "k", b"BM"), '{"text": "Hello\\nworld", "description": "a sign"}'
        )
        self.assertEqual(stream.read, 4)

    def test_a_counting_loop_is_dropped_as_soon_as_it_shows(self):
        stream = _Stream(['{"text": "LIST\\n1205'] + [f"\\n{n}" for n in range(126, 400)])
        answer = vision.ask(stream, "http://127.0.0.1:1", "k", b"BM")
        self.assertLess(stream.read, 15)  # not 275 pieces
        self.assertEqual(vision.clean_reading(answer), ("LIST\n1205", "", vision.LOOP))

    def test_a_looping_description_is_stopped_and_cut_to_one_round(self):
        stream = _Stream(['{"description": "Two students', " and a desk"] + [" and a desk"] * 100)
        answer = vision.ask(stream, "http://127.0.0.1:1", "k", b"BM", "description")
        self.assertLess(stream.read, 10)
        self.assertEqual(vision.clean_description(answer), ("Two students and a desk", True))
        self.assertEqual(vision.clean_description('{"description": "A plain sentence."}'), ("A plain sentence.", False))
        self.assertEqual(
            vision.clean_description('{"description": "A desk at 3.5 m. It is made-up. More."}'),
            ("A desk at 3.5 m.", False),
        )
        self.assertEqual(
            vision.clean_description('{"description": "A long run-on sentence about a desk,'),
            ("A long run-on sentence about a desk…", False),
        )  # the answer limit: not a loop

    def test_text_and_description_are_two_questions_so_a_loop_in_one_keeps_the_other(self):
        import json

        class TwoAnswers:
            def __init__(self):
                self.asked = []

            def open(self, request, timeout):
                part = next(iter(json.loads(request.data)["response_format"]["json_schema"]["schema"]["properties"]))
                self.asked.append(part)
                if part == "description":
                    return _Stream(['{"description": "Two students at desks."}']).open(request, timeout)
                return _Stream(['{"text": "LIST\\n1205'] + [f"\\n{n}" for n in range(126, 400)]).open(request, timeout)

        opener = TwoAnswers()
        self.assertEqual(
            vision.read_picture(opener, "http://127.0.0.1:1", "k", b"BM"),
            ("LIST\n1205", "Two students at desks.", vision.LOOP),
        )
        self.assertEqual(opener.asked, ["description", "text"])

    def test_the_request_streams(self):
        import json

        stream = _Stream(['{"text": "", "description": ""}'])
        vision.ask(stream, "http://127.0.0.1:1", "k", b"BM")
        self.assertTrue(json.loads(stream.request.data)["stream"])


class PromptTest(unittest.TestCase):
    def test_a_new_wording_is_a_new_version_so_pictures_are_read_again(self):
        def version(prompts):
            with mock.patch.object(vision.Path, "exists", return_value=True):
                return vision.VisionEngine("vision-0.8b", prompts).version

        built_in = version(None)
        self.assertEqual(
            built_in, version({"text": vision.ASKS["text"][0], "description": vision.ASKS["description"][0]})
        )
        self.assertNotEqual(built_in, version({"text": "Read it.", "description": vision.ASKS["description"][0]}))
        self.assertTrue(built_in.startswith("2:"))

    def test_the_question_asked_is_the_one_given(self):
        import json

        stream = _Stream(['{"text": ""}'])
        vision.ask(stream, "http://127.0.0.1:1", "k", b"BM", "text", prompt="Read the made-up sign.")
        content = json.loads(stream.request.data)["messages"][0]["content"]
        self.assertEqual(content[1]["text"], "Read the made-up sign.")


def _bmp_24(rows: list[list[tuple[int, int, int]]]) -> bytes:
    """A small 24-bit BMP, rows given top to bottom as (blue, green, red)."""
    import struct

    width = len(rows[0])
    stride = (width * 3 + 3) & ~3
    body = b"".join(bytes(c for pixel in row for c in pixel).ljust(stride, b"\0") for row in reversed(rows))
    return (
        b"BM"
        + struct.pack("<IHHI", 54 + len(body), 0, 0, 54)
        + struct.pack("<IiiHHIIiiII", 40, width, len(rows), 1, 24, 0, len(body), 2835, 2835, 0, 0)
        + body
    )


@unittest.skipUnless((vision.config.BIN_DIR / "win_ocr.dll").exists(), "win_ocr.dll not built")
class PictureForTheModelTest(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.data = mock.patch.object(vision.config, "OUTPUT_DIR", Path(self.tmp.name))  # its work folder
        self.data.start()

    def tearDown(self):
        self.data.stop()
        self.tmp.cleanup()

    def test_it_is_a_24_bit_bmp_with_rows_bottom_up(self):
        """llama.cpp misread the 32-bit top-down BMP: every picture became the same empty one."""
        red, blue = (0, 0, 255), (255, 0, 0)
        picture = vision.to_bmp(_bmp_24([[red, red, red], [blue, blue, blue]]))
        self.assertEqual(picture[28:30], (24).to_bytes(2, "little"))
        self.assertEqual(int.from_bytes(picture[22:26], "little", signed=True), 2)  # positive: bottom row first
        self.assertEqual(tuple(picture[54:57]), blue)  # the bottom row's first pixel
        self.assertEqual(tuple(picture[54 + 12 : 54 + 15]), red)  # the top row (stride 12)


if __name__ == "__main__":
    unittest.main()
