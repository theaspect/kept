"""Blocks: joining, reordering, detaching, automatic groups, breaking, undo. Synthetic ids."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.store import archive, blocks
from kept.core import config  # noqa: E402
from kept.sources.telegram import raw_messages  # noqa: E402

EMPTY = blocks.empty()


def state(*block_lists, separated=()):
    return {"blocks": [{"anchor": b[0], "members": list(b)} for b in block_lists],
            "separated": [list(p) for p in separated]}


class JoinTest(unittest.TestCase):
    def test_dropping_on_a_lone_message_starts_a_block_there(self):
        s = blocks.join(EMPTY, [10], 50, "after")
        self.assertEqual(s["blocks"], [{"anchor": 50, "members": [50, 10]}])
        s = blocks.join(EMPTY, [10], 50, "before")
        self.assertEqual(s["blocks"], [{"anchor": 50, "members": [10, 50]}])

    def test_several_keep_their_order_and_reordering_works(self):
        s = blocks.join(EMPTY, [3, 1], 9, "after")
        self.assertEqual(s["blocks"][0]["members"], [9, 3, 1])
        s = blocks.join(s, [1], 9, "before")                        # inside the same block: a reorder
        self.assertEqual(s["blocks"][0]["members"], [1, 9, 3])

    def test_dropping_a_whole_block_merges_it_where_dropped(self):
        s = state([5, 6], [20, 21])
        s = blocks.join(s, [5, 6], 21, "after")
        self.assertEqual(s["blocks"], [{"anchor": 20, "members": [20, 21, 5, 6]}])

    def test_moving_out_dissolves_a_block_of_one_and_moves_the_anchor(self):
        s = state([5, 6], [20, 21, 22])
        s = blocks.join(s, [5], 22, "after")                         # 6 is left alone: no block
        self.assertEqual(s["blocks"], [{"anchor": 20, "members": [20, 21, 22, 5]}])
        s = blocks.detach(s, [20], {})
        self.assertEqual(s["blocks"], [{"anchor": 21, "members": [21, 22, 5]}])

    def test_an_automatic_group_becomes_the_block_when_dropped_on(self):
        s = blocks.join(EMPTY, [99], 2, "after", run=[1, 2, 3])
        self.assertEqual(s["blocks"], [{"anchor": 2, "members": [1, 2, 99, 3]}])

    def test_dropping_on_itself_changes_nothing(self):
        self.assertIs(blocks.join(EMPTY, [4], 4), EMPTY)


class GroupsTest(unittest.TestCase):
    MESSAGES = [(1, 100, "u1"), (2, 100, "u1"), (3, 100, "u1"), (4, 100, "u2"), (5, 101, "u1"), (6, 101, "u1")]

    def test_same_second_and_sender_in_a_row(self):
        self.assertEqual(blocks.runs(self.MESSAGES, EMPTY), [[1, 2, 3], [5, 6]])

    def test_separations_and_manual_members_split_groups(self):
        self.assertEqual(blocks.runs(self.MESSAGES, state(separated=[(2, 3)])), [[1, 2], [5, 6]])
        self.assertEqual(blocks.runs(self.MESSAGES, state([2, 40])), [[5, 6]])   # 1 and 3 are no longer neighbours
        self.assertEqual(blocks.runs(self.MESSAGES, state([2, 40]), ignore_manual=True), [[1, 2, 3], [5, 6]])

    def test_break_and_detach_separate(self):
        s = blocks.break_group(EMPTY, [1, 2, 3])
        self.assertEqual(blocks.runs(self.MESSAGES, s), [[5, 6]])
        s = blocks.detach(EMPTY, [2], {2: [1, 2, 3]})
        self.assertEqual(s["separated"], [[1, 2], [2, 3]])

    def test_detaching_from_a_materialized_group_does_not_regroup(self):
        s = blocks.join(EMPTY, [9], 1, "after", run=[1, 2])          # block [1, 9, 2]
        s = blocks.detach(s, [2, 9], {2: [1, 2], 9: []})             # block of one dissolves
        self.assertEqual(s["blocks"], [])
        self.assertEqual(blocks.runs([(1, 100, "u"), (2, 100, "u")], s), [])


class OneByOneTest(unittest.TestCase):
    """D107: neighbouring forwards from one source, forwarded and first posted close in time, join."""
    MINUTE = 60

    def test_the_rule(self):
        a = (1, 1000, "user:1", "user:5", 900)
        self.assertTrue(blocks.joined(a, (2, 1060, "user:1", "user:5", 1020), 300))      # a minute apart both ways
        self.assertFalse(blocks.joined(a, (2, 1060, "user:1", "chat:-100", 1020), 300))  # another source
        self.assertFalse(blocks.joined(a, (2, 1060, "user:2", "user:5", 1020), 300))     # another forwarder
        self.assertFalse(blocks.joined(a, (2, 1600, "user:1", "user:5", 1020), 300))     # forwarded 10 minutes later
        self.assertFalse(blocks.joined(a, (2, 1060, "user:1", "user:5", 90000), 300))    # first posted a day later
        self.assertFalse(blocks.joined(a, (2, 1060, "user:1", "user:5", 1020), 0))       # 0: never
        self.assertFalse(blocks.joined((1, 1000, "user:1", "", 0), (2, 1060, "user:1", "", 0), 300))  # not forwards
        self.assertTrue(blocks.joined((1, 1000, "user:1", "", 0), (2, 1000, "user:1", "x", 5), 0))   # same second

    def test_a_chain_goes_on_past_the_window_and_stops_at_another_message(self):
        rows = [(i, 1000 + 120 * i, "user:1", "user:5", 900 + 100 * i) for i in range(1, 6)]
        rows.append((6, 1000 + 120 * 6, "user:1", "", 0))                                 # own words after
        self.assertEqual(blocks.runs(rows, EMPTY, within=300), [[1, 2, 3, 4, 5]])
        self.assertEqual(blocks.runs(rows, state(separated=[(3, 4)]), within=300), [[1, 2, 3], [4, 5]])


class AroundTest(unittest.TestCase):
    """`around` reads what a group could hold from the archive, widening while forwards one by one go on."""

    def setUp(self):
        from kept.sources.telegram import raw_messages
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for n in range(1, 9):  # forwards a minute apart from one made-up person, then a message of one's own
            forward = {"date": 1700000000 + 30 * n, "origin": {"@type": "messageOriginUser", "sender_user_id": 5}}
            message = {"@type": "message", "id": n << 20, "chat_id": 7, "date": 1700003600 + 60 * n,
                       "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                       "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": f"made-up {n}",
                                                                    "entities": []}}}
            if n < 8:
                message["forward_info"] = forward
            raw_messages.record(self.db, message, "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_the_whole_chain_from_one_message(self):
        rows = blocks.around(self.db, 7, [7 << 20], within=90)
        self.assertEqual(blocks.runs(rows, EMPTY, within=90), [[n << 20 for n in range(1, 8)]])
        self.assertEqual(rows[0][3], "user:5")
        self.assertEqual(blocks.runs(blocks.around(self.db, 7, [7 << 20], within=0), EMPTY, within=0), [])

    def test_the_viewer_shows_them_as_one_group(self):
        from unittest import mock
        from kept.core import settings
        from kept.viewer import viewer
        a = viewer.Archive(archive.path())
        try:
            with mock.patch.object(blocks, "forwards_within", return_value=300), \
                    mock.patch.object(settings, "load", return_value=settings.Settings()):
                items = viewer.chat_list(a, 7, {})["items"]
        finally:
            a.close()
        from cards import flat, parts
        found = parts(items, "block")
        self.assertEqual([(b["kind"], len(b["members"])) for b in found], [("auto", 7)])  # one group of seven
        self.assertIn("same sender, same source", found[0]["why"])
        self.assertEqual(flat(items).count("Why here: forwarded one by one"), 7)  # each part's why


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.executemany("INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, "
                            "first_seen_at) VALUES (7, ?, ?, 'user:1', 1, 0, 'now')",
                            [(1, 100), (2, 100), (3, 200), (4, 300)])

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_join_detach_and_undo_step_by_step(self):
        result = blocks.apply(self.db, {"action": "join", "chat_id": 7, "messages": [4], "target": 3})
        self.assertEqual(result["focus"], 3)
        self.assertEqual(blocks.load(self.db, 7)["blocks"], [{"anchor": 3, "members": [3, 4]}])
        blocks.apply(self.db, {"action": "join", "chat_id": 7, "messages": [3, 4], "target": 2})  # onto a group
        self.assertEqual(blocks.load(self.db, 7)["blocks"], [{"anchor": 2, "members": [1, 2, 3, 4]}])
        self.assertTrue(blocks.apply(self.db, {"action": "undo", "chat_id": 7})["undo"])
        self.assertEqual(blocks.load(self.db, 7)["blocks"], [{"anchor": 3, "members": [3, 4]}])
        blocks.apply(self.db, {"action": "undo", "chat_id": 7})
        self.assertEqual(blocks.load(self.db, 7), EMPTY)
        self.assertFalse(blocks.apply(self.db, {"action": "undo", "chat_id": 7})["changed"])
        actions = [r[0] for r in self.db.execute("SELECT action FROM overlay_block_log ORDER BY id")]
        self.assertEqual(actions, ["join", "join", "undo", "undo"])      # append-only

    def test_break_an_automatic_group_and_undo(self):
        self.assertEqual(blocks.apply(self.db, {"action": "break", "chat_id": 7, "messages": [1]})["message"],
                         "group broken")
        self.assertEqual(blocks.group_of(self.db, 7, 1, blocks.load(self.db, 7)), [])
        blocks.apply(self.db, {"action": "undo", "chat_id": 7})
        self.assertEqual(blocks.group_of(self.db, 7, 1, blocks.load(self.db, 7)), [1, 2])

    def test_bad_requests(self):
        with self.assertRaises(ValueError):
            blocks.apply(self.db, {"action": "join", "chat_id": 7, "messages": [4], "target": 999})
        with self.assertRaises(ValueError):
            blocks.apply(self.db, {"action": "explode", "chat_id": 7, "messages": [4]})


if __name__ == "__main__":
    unittest.main()
