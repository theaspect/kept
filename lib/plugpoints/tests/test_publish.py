"""The upload (publish.py): each built file's fields as PyPI's upload API takes them, read from the file itself, the
request body, and the tag checked against the version. Nothing is sent."""

import email.parser
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import build_backend
import publish


class PublishTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        out = Path(cls.temp.name)
        cls.version = build_backend.project()["version"]
        cls.wheel = out / build_backend.build_wheel(str(out))
        cls.sdist = out / build_backend.build_sdist(str(out))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_a_wheels_fields(self):
        fields = publish.form_fields(self.wheel)
        one = dict(fields)
        self.assertEqual(one[":action"], "file_upload")
        self.assertEqual((one["filetype"], one["pyversion"]), ("bdist_wheel", "py3"))
        self.assertEqual((one["name"], one["version"], one["metadata_version"]), ("plugpoints", self.version, "2.4"))
        self.assertEqual(one["license_expression"], "Apache-2.0")
        self.assertEqual(one["description_content_type"], "text/markdown")
        self.assertTrue(one["description"].startswith("# plugpoints"))
        self.assertEqual(len(one["sha256_digest"]), 64)
        classifiers = [v for k, v in fields if k == "classifiers"]
        self.assertIn("Typing :: Typed", classifiers)
        self.assertGreater(len([v for k, v in fields if k == "project_urls"]), 1)

    def test_an_sdists_fields(self):
        one = dict(publish.form_fields(self.sdist))
        self.assertEqual((one["filetype"], one["pyversion"]), ("sdist", "source"))
        self.assertEqual(one["version"], self.version)

    def test_the_body_carries_the_fields_and_the_file(self):
        body, content_type = publish.multipart(publish.form_fields(self.wheel), self.wheel)
        head = b"Content-Type: " + content_type.encode() + b"\r\n\r\n"
        parsed = email.parser.BytesParser().parsebytes(head + body)
        parts = {part.get_param("name", header="content-disposition"): part for part in parsed.get_payload()}
        self.assertEqual(parts["content"].get_payload(decode=True), self.wheel.read_bytes())
        self.assertEqual(parts["name"].get_payload(), "plugpoints")

    def test_the_tag_must_be_the_version(self):
        publish.check_tag(f"v{self.version}")
        with self.assertRaises(SystemExit):
            publish.check_tag("v9.9.9")


if __name__ == "__main__":
    unittest.main()
