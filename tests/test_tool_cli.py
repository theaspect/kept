"""`kept tool` (D091): the assistants' tools on the command line, against a made-up archive: values in order or by
name, readable text and --json, the same refusals as MCP (off, a chat not shared)."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.assistants import mcp  # noqa: E402
from kept.cli import tool  # noqa: E402
from kept.core import config, settings  # noqa: E402
from kept.core.settings import McpSettings  # noqa: E402
from kept.steps import vectors as _vectors  # noqa: E402
from kept.store import archive, versions  # noqa: E402

SHARED, PRIVATE = 7, 8


def message(chat_id, message_id, text, date):
    return {"@type": "message", "id": message_id, "chat_id": chat_id, "date": date, "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}}


class ToolCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (7, 'channel', 'Made-up channel', '[]', '{}', 'now')")
        db.execute("INSERT INTO chats VALUES (8, 'private', 'Someone', '[]', '{}', 'now')")
        versions.record(db, message(SHARED, 1 << 20, "notes about cats", 1767225600), "history")
        versions.record(db, message(SHARED, 2 << 20, "a reply about dogs", 1767229200), "history")
        versions.record(db, message(PRIVATE, 1 << 20, "private cats too", 1767225600), "history")
        mcp.set_shared(db, SHARED, True)
        db.commit()
        db.close()
        self.patches = [mock.patch.object(_vectors, "engine_from", return_value=None),  # never the real model
                        mock.patch.object(settings, "load", return_value=settings.Settings(mcp=McpSettings(enabled=True)))]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def run_tool(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.tool(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_search_reads_as_text_and_as_json(self):
        code, out, _ = self.run_tool("search", "cats")
        self.assertEqual(code, 0)
        self.assertIn("#1 · ", out)
        self.assertIn("Made-up channel (7/1048576)", out)
        self.assertIn("notes about cats", out)
        self.assertNotIn("private cats", out)  # a chat not shared stays out
        code, out, _ = self.run_tool("search", "--query", "cats", "--json")
        self.assertEqual([m["text"] for m in json.loads(out)["results"]], ["notes about cats"])

    def test_values_in_order_or_by_name(self):
        _, by_order, _ = self.run_tool("get_message", "7", str(2 << 20))
        _, by_name, _ = self.run_tool("get_message", "--chat-id", "7", "--message_id", str(2 << 20))
        _, as_args, _ = self.run_tool("get_message", "--args", json.dumps({"chat_id": 7, "message_id": 2 << 20}))
        self.assertIn("a reply about dogs", by_order)
        self.assertEqual(by_order, by_name)
        self.assertEqual(by_order, as_args)
        code, out, _ = self.run_tool("timeline", "7", "--limit", "1")
        self.assertIn("(more: --before-message-id 2097152)", out)
        code, out, _ = self.run_tool("list_chats")
        self.assertIn("Made-up channel", out)

    def test_refusals_are_the_assistants(self):
        code, _, err = self.run_tool("get_message", "8", str(1 << 20))
        self.assertEqual(code, 1)
        self.assertIn("not shared with assistants", err)
        self.assertEqual(self.run_tool("get_message", "7")[0], 2)          # message_id missing
        self.assertEqual(self.run_tool("search", "cats", "--frm", "x")[0], 2)  # no such option
        self.assertEqual(self.run_tool("nonsense")[0], 2)
        with mock.patch.object(settings, "load", return_value=settings.Settings()):  # sharing off
            code, _, err = self.run_tool("search", "cats")
        self.assertEqual(code, 1)
        self.assertIn("not shared with assistants", err)

    def test_without_a_name_it_lists_the_tools(self):
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("search QUERY [--chat-id N] [--limit N] [--json]", out)
        self.assertIn("get_picture CHAT_ID MESSAGE_ID [--index N] [--json]  (not allowed now)", out)


if __name__ == "__main__":
    unittest.main()
