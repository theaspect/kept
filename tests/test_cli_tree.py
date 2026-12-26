"""The command line as a tree (D092): help at every level, a wrong command line is exit 2, the actions reach their
code; the reading commands (chats, messages, files, tags) over every archived chat, as text, JSON or a table, with
paging, JSON input and a file saved. A made-up archive in a temporary folder."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.cli import tree
from kept.core import config, settings
from kept.sources.telegram import raw_messages
from kept.steps import vectors as _vectors
from kept.store import archive

CHAT, OTHER = 7, 8


def message(chat_id, message_id, text, date, content=None):
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": chat_id,
        "date": date,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": 1},
        "content": content
        or {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (7, 'channel', 'Made-up channel', '[]', '{}', 'now')")
        db.execute("INSERT INTO chats VALUES (8, 'private', 'Someone', '[]', '{}', 'now')")
        for i, text in enumerate(("notes about cats", "a reply about dogs", "more cats here", "the newest one"), 1):
            raw_messages.record(db, message(CHAT, i << 20, text, 1767225600 + i * 3600), "history")
        raw_messages.record(
            db, message(OTHER, 1 << 20, "private cats too", 1767225600), "history"
        )  # not shared: read too
        data = b"\x89PNG made-up picture"
        db.execute(
            "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) VALUES "
            "(?, ?, 'image/png', '.png', 'inline', ?, 'now')",
            ("a" * 64, len(data), data),
        )
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (7, ?, 'PIC', 'photo', ?, 'image/png', 1, 'stored', ?, 'now')",
            (1 << 20, len(data), "a" * 64),
        )
        db.commit()
        db.close()
        self.picture = data
        self.patches = [
            mock.patch.object(_vectors, "engine_from", return_value=None),  # never the real model
            mock.patch.object(settings, "load", return_value=settings.Settings()),
            mock.patch.dict("os.environ", {"KEPT_OUTPUT": ""}),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def kept(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tree.dispatch(list(words))
        return code, out.getvalue(), err.getvalue()

    # ---- the tree

    def test_help_at_every_level(self):
        code, out, _ = self.kept("help")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"telegram +what talks to Telegram")  # the names in one column, however wide
        self.assertIn("messages", out)
        self.assertEqual(self.kept()[0], 2)  # nothing asked: the help, as a wrong command line
        code, out, _ = self.kept("telegram", "help")
        self.assertIn("kept telegram sync --chat", out)
        self.assertIn("kept telegram verify-files [--deep] [--repair]", out)
        code, out, _ = self.kept("messages", "search", "--help")
        self.assertEqual(code, 0)
        self.assertIn(
            "kept messages search QUERY [--chat INT] [--sort TEXT] [--max-items INT] [--starting-token TEXT]", out
        )
        code, out, _ = self.kept("doctor", "fix", "help")
        self.assertIn("kept doctor fix [--telegram]", out)

    def test_version_answers_as_a_flag_too(self):  # --version, as every tool answers it
        code, out, _ = self.kept("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out, self.kept("version")[1])

    def test_a_wrong_command_line_is_exit_2(self):
        for words in (
            ("sync", "--chat", "7"),
            ("tool",),
            ("telegram", "nonsense"),
            ("messages", "get", "7"),
            ("messages", "search", "cats", "--frm", "x"),
            ("jobs", "list", "--output", "json"),
            ("chats", "list", "--output", "xml"),
        ):
            code, _, err = self.kept(*words)
            self.assertEqual(code, 2, words)
            self.assertTrue(err, words)

    def test_actions_reach_their_code(self):
        from kept.cli import data, runs

        with mock.patch.object(runs, "jobs", return_value=0) as jobs:
            self.kept("jobs", "stop", "3", "4")
        jobs.assert_called_once_with(["stop", "3", "4"])
        with mock.patch.object(data, "doctor", return_value=0) as doctor:
            self.kept("doctor", "fix", "--telegram")
            self.kept("doctor", "check")
        self.assertEqual([c.args[0] for c in doctor.call_args_list], [["--fix", "--telegram"], []])

    # ---- reading

    def test_chats_list_every_archived_chat(self):
        code, out, _ = self.kept("chats", "list")
        self.assertEqual(code, 0)
        self.assertIn("Made-up channel", out)
        self.assertIn("Someone", out)  # not shared with AI, read anyway (Q105)
        rows = json.loads(self.kept("chats", "list", "--output", "json")[1])["chats"]
        self.assertEqual({r["chat_id"]: r["messages"] for r in rows}, {CHAT: 4, OTHER: 1})
        table = self.kept("chats", "list", "--output", "table")[1].splitlines()
        self.assertTrue(table[0].startswith("chat_id"))
        self.assertEqual(self.kept("chats", "list", "--output", "off")[1], "")

    def test_search_sorts_as_the_page_does(self):
        _, out, _ = self.kept("messages", "search", "cats", "--sort", "newest", "--output", "json")
        dates = [m["date"] for m in json.loads(out)["results"]]
        self.assertEqual(dates, sorted(dates, reverse=True))
        code, _, err = self.kept("messages", "search", "cats", "--sort", "sideways")
        self.assertEqual(code, 1)
        self.assertIn("relevance", err)

    def test_search_pages_with_a_token(self):
        code, out, _ = self.kept("messages", "search", "cats", "--max-items", "1", "--output", "json")
        first = json.loads(out)
        self.assertEqual(len(first["results"]), 1)
        _, out, _ = self.kept(
            "messages",
            "search",
            "cats",
            "--max-items",
            "1",
            "--starting-token",
            first["next_token"],
            "--output",
            "json",
        )
        second = json.loads(out)
        seen = {(m["chat_id"], m["message_id"]) for m in first["results"] + second["results"]}
        self.assertEqual(len(seen), 2)  # no message twice across the pages
        _, text, _ = self.kept("messages", "search", "cats", "--chat", "7")
        self.assertIn("notes about cats", text)
        self.assertNotIn("private cats", text)

    def test_get_with_the_messages_around_it(self):
        _, out, _ = self.kept("messages", "get", "7", str(2 << 20), "--around", "1")
        self.assertLess(out.index("notes about cats"), out.index("a reply about dogs"))
        self.assertLess(out.index("a reply about dogs"), out.index("more cats here"))
        self.assertNotIn("the newest one", out)
        code, _, err = self.kept("messages", "get", "9", "1")
        self.assertEqual(code, 1)
        self.assertIn("not in the archive", err)

    def test_list_pages_down_the_chat(self):
        found = json.loads(self.kept("messages", "list", "7", "--max-items", "3", "--output", "json")[1])
        self.assertEqual(
            [m["text"] for m in found["messages"]], ["the newest one", "more cats here", "a reply about dogs"]
        )
        rest = json.loads(
            self.kept(
                "messages", "list", "7", "--max-items", "3", "--starting-token", found["next_token"], "--output", "json"
            )[1]
        )
        self.assertEqual([m["text"] for m in rest["messages"]], ["notes about cats"])

    def test_the_timeline_pages_across_chats(self):
        found = json.loads(self.kept("messages", "timeline", "--max-items", "3", "--output", "json")[1])
        self.assertEqual(
            [m["text"] for m in found["messages"]], ["the newest one", "more cats here", "a reply about dogs"]
        )
        rest = json.loads(
            self.kept(
                "messages", "timeline", "--max-items", "3", "--starting-token", found["next_token"], "--output", "json"
            )[1]
        )
        self.assertEqual({m["text"] for m in rest["messages"]}, {"notes about cats", "private cats too"})  # both chats
        self.assertNotIn("next_token", rest)
        dated = json.loads(self.kept("messages", "timeline", "--to", "2000-01-01", "--output", "json")[1])
        self.assertEqual(dated["messages"], [])

    def test_json_input_and_its_skeleton(self):
        skeleton = json.loads(self.kept("messages", "list", "--generate-cli-skeleton")[1])
        self.assertEqual(set(skeleton), {"chat", "from", "to", "max_items", "starting_token"})
        _, out, _ = self.kept(
            "messages", "list", "--cli-input-json", json.dumps({"chat": 7, "max_items": 1}), "--output", "json"
        )
        self.assertEqual(len(json.loads(out)["messages"]), 1)
        path = Path(self.tmp.name) / "input.json"
        path.write_text(json.dumps({"chat": 7, "message": 1 << 20}), encoding="utf-8")
        _, out, _ = self.kept("messages", "get", "--cli-input-json", f"file://{path}")
        self.assertIn("notes about cats", out)
        self.assertEqual(self.kept("messages", "list", "--cli-input-json", '{"chatt": 7}')[0], 2)

    def test_a_file_is_listed_and_saved(self):
        _, out, _ = self.kept("files", "list", "7", str(1 << 20))
        self.assertIn("image/png", out)
        folder = Path(self.tmp.name) / "out"
        folder.mkdir()
        code, out, _ = self.kept("files", "get", "7", str(1 << 20), "--save", str(folder))
        self.assertEqual(code, 0)
        saved = folder / f"7-{1 << 20}-0.png"
        self.assertEqual(saved.read_bytes(), self.picture)
        self.assertEqual(self.kept("files", "get", "7", str(1 << 20), "--index", "3", "--save", str(folder))[0], 1)

    def test_tags_are_added_listed_and_removed(self):
        code, out, _ = self.kept("tags", "add", "7", str(1 << 20), "made-up")
        self.assertEqual(code, 0)
        self.assertIn("added", out)
        self.assertIn("made-up", self.kept("tags", "list", "7")[1])
        self.assertIn("made-up", self.kept("messages", "get", "7", str(1 << 20))[1])
        self.kept("tags", "remove", "7", str(1 << 20), "made-up")
        self.assertNotIn("made-up", self.kept("messages", "get", "7", str(1 << 20))[1])


class StopTest(unittest.TestCase):  # D160; 2026-12-21: kept stop waits for serve's runs to end, not serve alone
    def test_stop_waits_for_the_runs_it_ends(self):
        from kept.core import processes, runfiles

        serve = {"pid": 1111, "url": "http://127.0.0.1:8765/"}
        ending = {"runs": [{"run": 7, "title": "Mend the archive", "what": "", "pid": 2222}], "queued": 0}
        alive = {1111: 2, 2222: 5}  # how many more looks each process stays alive for

        def running(pid):
            alive[pid] = alive.get(pid, 0) - 1
            return alive[pid] >= 0

        out = io.StringIO()
        with (
            mock.patch.object(runfiles, "serve", return_value=serve),
            mock.patch.object(runfiles, "ask_serve", return_value=ending),
            mock.patch.object(processes, "running", side_effect=running),
            mock.patch("time.sleep"),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(tree._stop(["--yes"]), 0)
        self.assertIn("kept stopped.", out.getvalue())
        self.assertLess(alive[2222], 0)  # it was waited for until it ended, after serve had


if __name__ == "__main__":
    unittest.main()
