"""Duplicates: which messages are copies, how a group shows, and the user's ways out and back."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # cards.py
from cards import cards, flat, unfold
from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, blocks, duplicates
from kept.viewer import viewer


def text_message(message_id, text, *, origin=None, url_at=None, sender=1, date=None):
    entities = []
    if url_at is not None:
        start, length = url_at
        entities.append({"offset": start, "length": length, "type": {"@type": "textEntityTypeUrl"}})
    message = {
        "@type": "message",
        "id": message_id,
        "chat_id": 7,
        "date": date or 1767225600 + message_id * 3600,
        "is_outgoing": True,
        "sender_id": {"@type": "messageSenderUser", "user_id": sender},
        "content": {"@type": "messageText", "text": {"text": text, "entities": entities}},
    }
    if origin:
        message["forward_info"] = {
            "date": 1,
            "origin": {"@type": "messageOriginChannel", "chat_id": origin[0], "message_id": origin[1]},
        }
    return message


FX, X = "https://fxtwitter.com/s/status/192", "https://x.com/s/status/192"


class CanonicalTest(unittest.TestCase):
    def test_one_name_per_thing(self):
        self.assertEqual(duplicates.canonical("https://x.com/a/status/123?s=20"), "twitter:123")
        self.assertEqual(duplicates.canonical("fixupx.com/a/status/123"), "twitter:123")
        self.assertEqual(duplicates.canonical("https://www.youtube.com/watch?v=abc&t=5"), "youtube:abc")
        self.assertEqual(duplicates.canonical("https://youtu.be/abc?si=x"), "youtube:abc")
        self.assertEqual(duplicates.canonical("https://m.youtube.com/shorts/abc"), "youtube:abc")
        self.assertEqual(duplicates.canonical("https://Example.org/page/?utm_source=t&id=2"), "example.org/page?id=2")

    def test_own_text_ignores_links_and_hashtags(self):
        self.assertEqual(duplicates.own_text(text_message(1, "https://x.com/a/status/1\n#Anger  ")), "")
        self.assertEqual(duplicates.own_text(text_message(1, "Hello  World #tag")), "hello world")


class GroupsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        long_thought = "a long thought worth keeping"
        for m in [
            text_message(1, FX, url_at=(0, len(FX))),
            text_message(2, X + "\n#anger", url_at=(0, len(X))),  # same post, a hashtag
            text_message(3, X + " my own very different comment", url_at=(0, len(X))),
            text_message(4, "repost", origin=(-100, 5 << 20)),
            text_message(5, "repost again", origin=(-100, 5 << 20)),  # same original
            text_message(6, long_thought),
            text_message(7, long_thought + " #later"),  # same text
            text_message(8, "ok"),
            text_message(9, "ok"),  # too short alone
        ]:
            raw_messages.record(self.db, m, "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def test_the_same_caption_under_different_videos_is_not_a_copy(self):
        def video(message_id, unique_id):
            m = text_message(message_id, "Thanks for using the example bot")
            m["content"] = {
                "@type": "messageVideo",
                "caption": {"text": "Thanks for using the example bot", "entities": []},
                "video": {
                    "@type": "video",
                    "video": {
                        "@type": "file",
                        "id": message_id,
                        "size": 1,
                        "remote": {"id": "R", "unique_id": unique_id},
                    },
                },
            }
            return m

        a, b, c = video(20, "VA"), video(21, "VB"), video(22, "VA")
        self.assertFalse(set(duplicates.keys(a)) & set(duplicates.keys(b)))  # another video: not a copy
        self.assertEqual(duplicates.keys(a), duplicates.keys(c))  # the same video: a copy

    def test_copies_are_found(self):
        self.assertEqual(duplicates.groups(self.db, 7, blocks.empty()), [[1, 2], [4, 5], [6, 7]])

    def test_the_same_bytes_under_another_file_id_are_a_copy(self):
        for message_id, sha in ((8, "a" * 64), (9, "a" * 64)):  # "ok" twice: too short alone, but the same video
            self.db.execute(
                "INSERT INTO media (sha256, size, mime, extension, storage, data, created_at) "
                "VALUES (?, 1, 'video/mp4', '.mp4', 'inline', x'00', 'now') ON CONFLICT DO NOTHING",
                (sha,),
            )
            self.db.execute(
                "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
                "status, sha256, updated_at) VALUES (7, ?, ?, ?, 1, 'video/mp4', 1, 'stored', ?, 'now')",
                (
                    message_id,
                    f"U{message_id}",
                    "video.video" if message_id == 8 else "link_preview.type.video.video",
                    sha,
                ),
            )
        self.assertIn([8, 9], duplicates.groups(self.db, 7, blocks.empty()))
        found = duplicates.why(text_message(8, "ok"), text_message(9, "ok"), stored=duplicates.stored_files(self.db, 7))
        self.assertIn("same file contents", found)

    def test_manual_blocks_and_the_users_choices_win(self):
        state = {**blocks.empty(), "blocks": [{"anchor": 1, "members": [1, 8]}], "unduplicated": [4]}
        self.assertEqual(duplicates.groups(self.db, 7, state), [[6, 7]])

    def test_split_rejoin_collapse_hide_and_undo(self):
        def apply(**request):
            return blocks.apply(self.db, {"chat_id": 7, **request})

        self.assertEqual(apply(action="detach", messages=[2])["message"], "detached 1 message")
        self.assertEqual(blocks.load(self.db, 7)["unduplicated"], [2])
        self.assertEqual(blocks.separated_by_user(blocks.load(self.db, 7)), {2})
        apply(action="rejoin", messages=[2])
        self.assertEqual(blocks.load(self.db, 7)["unduplicated"], [])
        apply(action="break", messages=[6])  # the whole group
        self.assertEqual(blocks.load(self.db, 7)["unduplicated"], [6, 7])
        self.assertEqual(apply(action="rejoin-group", messages=[7])["message"], "rejoined 2 messages")
        apply(action="collapse", messages=[6], value=True)
        apply(action="hide", messages=[7], value=True)
        state = blocks.load(self.db, 7)
        self.assertEqual((state["collapsed"], state["hidden"]), ({"6": True}, [7]))
        apply(action="undo")
        apply(action="undo")
        state = blocks.load(self.db, 7)
        self.assertEqual((state["collapsed"], state["hidden"]), ({}, []))

    def test_copies_inside_a_block_are_collapsed_and_labelled(self):
        blocks.save(self.db, 7, {**blocks.empty(), "blocks": [{"anchor": 6, "members": [6, 8, 7]}]})
        self.db.commit()
        a = viewer.Archive(archive.path())
        try:
            body = unfold(flat(viewer.chat_list(a, 7, {})["items"]))
        finally:
            a.close()
        self.assertIn('<block kind="manual" members="6,8,7"', body)  # the block keeps its members and order
        self.assertIn('class="msg collapsed" id="m7"', body)  # 7 repeats 6
        self.assertIn({"t": "copy_of", "id": 6, "why": "same text"}, self.heads())  # with the reason it was joined
        self.assertIn("Why here: you joined it (and it is a copy of #0: same text)", body)
        self.assertNotIn('class="msg collapsed" id="m6"', body)

    def heads(self) -> list[dict]:
        """Every mark in the chat's card headers (D100: drawn in the browser from these)."""
        a = viewer.Archive(archive.path())
        try:
            found = cards(flat(viewer.chat_list(a, 7, {})["items"]))
        finally:
            a.close()
        return [h for c in found.values() for h in c["head"]]

    def test_the_scan_follows_a_message_that_changed(self):  # its keys kept between scans (D113)
        before = {m: keys for m, _, keys in duplicates.scan(self.db, 7)}
        first = min(before)
        message = json.loads(
            self.db.execute(
                "SELECT raw FROM latest_versions WHERE chat_id = 7 AND message_id = ?", (first,)
            ).fetchone()[0]
        )
        message["content"] = {"@type": "messageText", "text": {"text": "an edit, made up", "entities": []}}
        message["edit_date"] = 1767300000
        raw_messages.record(self.db, message, "update")
        after = {m: keys for m, _, keys in duplicates.scan(self.db, 7)}
        self.assertNotEqual(after[first], before[first])  # read again
        self.assertEqual(
            {m: k for m, k in after.items() if m != first}, {m: k for m, k in before.items() if m != first}
        )  # the others as they were

    def test_the_group_shows_at_its_oldest_copy_with_later_ones_collapsed(self):
        a = viewer.Archive(archive.path())
        try:
            body = unfold(flat(viewer.chat_list(a, 7, {})["items"]))
            box = a.box(7)
        finally:
            a.close()
        self.assertIn('<block kind="dup" members="1,2" first="1" last="1"', body)
        self.assertIn('class="msg collapsed" id="m2"', body)
        self.assertNotIn('class="msg collapsed" id="m1"', body)
        self.assertIn(f'<moved id="7" chat="7" container="{box}" kind="dup" anchor="6"', body)  # where 6's copy stood

    def test_a_reply_close_by_stays_in_its_place(self):  # Q321 "a": a quick exchange read in its order (2027-01-02)
        from kept.core.settings import DuplicateSettings

        asked = text_message(40, "a made-up question", date=1767225600)
        reply = text_message(42, "a made-up answer", date=1767225600 + 180)  # three minutes later, one message apart
        reply["reply_to"] = {"@type": "messageReplyToMessage", "chat_id": 7, "message_id": 40}
        for m in (asked, text_message(41, "something else", date=1767225600 + 60), reply):
            raw_messages.record(self.db, m, "history")
        self.db.commit()
        self.assertEqual(duplicates.reply_links(self.db, 7)[42], 40)  # still a reply: its "reply to" a link
        self.assertNotIn([40, 42], duplicates.groups(self.db, 7, blocks.empty()))
        every = DuplicateSettings(reply_join_minutes=0, reply_join_messages=0)
        self.assertIn([40, 42], duplicates.groups(self.db, 7, blocks.empty(), rules=every))
        near = DuplicateSettings(reply_join_minutes=0, reply_join_messages=1)  # one message between: far enough
        self.assertIn([40, 42], duplicates.groups(self.db, 7, blocks.empty(), rules=near))

    def test_a_reply_joins_the_message_it_answers_and_stays_open(self):
        reply = text_message(30, "my comment on it")
        reply["reply_to"] = {
            "@type": "messageReplyToMessage",
            "chat_id": 7,
            "message_id": 4,
            "quote": {"@type": "textQuote", "text": {"text": "repost", "entities": []}},
        }
        elsewhere = text_message(31, "about another chat's post")
        elsewhere["reply_to"] = {"@type": "messageReplyToMessage", "chat_id": -100555, "message_id": 4}
        for m in (reply, elsewhere):
            raw_messages.record(self.db, m, "history")
        self.db.commit()
        self.assertEqual(duplicates.reply_links(self.db, 7), {30: 4})  # another chat's message: not joined
        self.assertIn([4, 5, 30], duplicates.groups(self.db, 7, blocks.empty()))
        self.assertIn([4, 5], duplicates.groups(self.db, 7, blocks.empty(), with_replies=False))  # not a copy
        a = viewer.Archive(archive.path())
        try:
            body = unfold(flat(viewer.chat_list(a, 7, {})["items"]))
        finally:
            a.close()
        self.assertIn('<block kind="reply" members="4,5,30"', body)
        self.assertIn({"t": "reply_to", "id": 4}, self.heads())  # "↩ reply to #0" (4 >> 20)
        self.assertNotIn('class="msg collapsed" id="m30"', body)  # a reply stays open
        self.assertIn("repost", body)  # the quote it answers
        self.assertIn({"t": "reply_elsewhere", "where": "another chat"}, self.heads())
        # the thread's label is short (a long one ran off the card); its tip lists each reply
        self.assertIn('why="1 reply to #0 · 1 copy" full="replies: #0 answers #0; copies:', body)


if __name__ == "__main__":
    unittest.main()
