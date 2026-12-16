"""The MCP server (D059) against a made-up archive: the protocol, what is refused, what is handed out, changes."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive
from kept.sources.telegram import raw_messages  # noqa: E402
from kept.assistants import mcp
from kept.core import config, settings  # noqa: E402
from kept.core.settings import McpSettings  # noqa: E402
from kept.steps import vectors as _vectors  # noqa: E402
mock.patch.object(_vectors, "engine_from", return_value=None).start()  # tests never run the real model

ON = McpSettings(enabled=True)
SHARED, PRIVATE = 7, 8


def message(chat_id, message_id, text, date):
    return {"@type": "message", "id": message_id, "chat_id": chat_id, "date": date, "is_outgoing": True,
            "sender_id": {"@type": "messageSenderUser", "user_id": 1},
            "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}}}


class McpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (7, 'channel', 'Made-up channel', '[]', '{}', 'now')")
        db.execute("INSERT INTO chats VALUES (8, 'private', 'Someone', '[]', '{}', 'now')")
        raw_messages.record(db, message(SHARED, 1 << 20, "notes about cats", 1767225600), "history")
        raw_messages.record(db, message(SHARED, 2 << 20, "a reply about dogs", 1767229200), "history")
        raw_messages.record(db, message(PRIVATE, 1 << 20, "private cats too", 1767225600), "history")
        mcp.set_shared(db, SHARED, True)
        db.commit()
        db.close()

    def tearDown(self):
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def result(self, name, args, rules=ON):
        answer = mcp.call(name, args, rules)
        return answer["isError"], (answer.get("structuredContent") or answer["content"][0]["text"])

    def test_the_protocol_answers_initialize_list_and_call(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "nonsense"}]
        out = io.BytesIO()
        with mock.patch.object(settings, "load", return_value=settings.Settings(mcp=ON)):
            mcp.serve(io.BytesIO(b"".join(json.dumps(l).encode() + b"\n" for l in lines)), out)
        answers = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([a["id"] for a in answers], [1, 2, 3])                    # no answer to a notification
        self.assertEqual(answers[0]["result"]["protocolVersion"], "2025-06-18")
        names = {t["name"] for t in answers[1]["result"]["tools"]}
        self.assertIn("search", names)
        self.assertIn("tag_message", names)                                       # changes allowed by default
        self.assertNotIn("get_picture", names)                                    # pictures off by default
        self.assertEqual(answers[2]["error"]["code"], -32601)

    def test_off_by_default_refuses_every_call(self):
        failed, text = self.result("search", {"query": "cats"}, McpSettings())
        self.assertTrue(failed)
        self.assertIn("not shared with assistants", text)

    def test_only_shared_chats_are_searched_and_read(self):
        failed, found = self.result("search", {"query": "cats"})
        self.assertFalse(failed)
        self.assertEqual([(m["chat_id"], m["text"]) for m in found["results"]], [(SHARED, "notes about cats")])
        self.assertIn("viewer_url", found["results"][0])
        failed, text = self.result("get_message", {"chat_id": PRIVATE, "message_id": 1 << 20})
        self.assertTrue(failed)
        self.assertIn("not shared", text)
        failed, chats = self.result("list_chats", {})
        self.assertEqual([c["title"] for c in chats["chats"]], ["Made-up channel"])

    def test_search_merges_matches_by_meaning(self):
        meaning = [(SHARED, 2 << 20, 0.2), (SHARED, 1 << 20, 0.3)]
        with mock.patch.object(_vectors, "by_meaning", return_value=meaning):
            failed, found = self.result("search", {"query": "cats"})
        how = {m["number"]: m["matched_by"] for m in found["results"]}
        self.assertEqual(how, {1: "both", 2: "meaning"})          # "dogs" came by meaning only
        failed, found = self.result("search", {"query": "cats"})  # no index here: words only, said so
        self.assertIn("words only", found["meaning"])

    def test_context_and_timeline(self):
        failed, around = self.result("context", {"chat_id": SHARED, "message_id": 1 << 20, "after": 1})
        self.assertEqual([m["number"] for m in around["messages"]], [1, 2])
        failed, page = self.result("timeline", {"chat_id": SHARED, "limit": 1})
        self.assertEqual([m["number"] for m in page["messages"]], [2])
        self.assertEqual(page["next"], {"before_message_id": 2 << 20})

    def test_tags_are_changed_only_when_allowed(self):
        failed, done = self.result("tag_message", {"chat_id": SHARED, "message_id": 1 << 20, "tag": "Read later"})
        self.assertFalse(failed)
        self.assertEqual(done["tag"], "read_later")
        failed, found = self.result("search", {"query": "tag:read_later"})
        self.assertEqual([m["number"] for m in found["results"]], [1])
        failed, text = self.result("tag_message", {"chat_id": SHARED, "message_id": 1 << 20, "tag": "x"},
                                   McpSettings(enabled=True, changes=False))
        self.assertTrue(failed)
        names = {t["name"] for t in mcp.tool_list(McpSettings(enabled=True, changes=False))}
        self.assertNotIn("tag_message", names)

    def test_pictures_need_their_switch(self):
        failed, text = self.result("get_picture", {"chat_id": SHARED, "message_id": 1 << 20})
        self.assertTrue(failed)
        self.assertIn("pictures are not shared", text)

    def test_every_call_is_logged_with_what_went_out(self):
        with self.assertLogs("kept.mcp", "INFO") as logged:
            self.result("search", {"query": "cats"})
        self.assertIn("1 message(s) from chat(s) 7", logged.output[-1])

    def test_setup_lines_name_this_python_and_the_source_folder(self):
        lines = mcp.setup_lines()
        self.assertIn("claude mcp add kept", lines["claude_code"])
        desktop = json.loads(lines["claude_desktop"])["mcpServers"]["kept"]
        self.assertEqual(desktop["args"], ["-m", "kept", "mcp"])
        self.assertEqual(desktop["command"], sys.executable)
        self.assertTrue(desktop["env"]["PYTHONPATH"].endswith("src"))


if __name__ == "__main__":
    unittest.main()
