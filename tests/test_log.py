"""The log masks secrets at any depth."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from telegram_sync.log import redact  # noqa: E402


class RedactTest(unittest.TestCase):
    def test_masks_secret_fields_at_any_depth(self):
        request = {"@type": "setTdlibParameters", "api_id": 123, "api_hash": "ab" * 16,
                   "database_encryption_key": "c2VjcmV0", "nested": [{"phone_number": "+100", "code": "12345"}],
                   "use_test_dc": False}
        masked = redact(request)
        self.assertEqual(masked["api_hash"], "***")
        self.assertEqual(masked["api_id"], "***")
        self.assertEqual(masked["database_encryption_key"], "***")
        self.assertEqual(masked["nested"][0], {"phone_number": "***", "code": "***"})
        self.assertEqual(masked["use_test_dc"], False)
        self.assertEqual(request["api_hash"], "ab" * 16, "the original must not change")


if __name__ == "__main__":
    unittest.main()
