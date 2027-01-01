"""Copies removed from Telegram once they are in a primary chat (D258): which messages are copies (files all in the
primary, an album whole, a forward of its post, not the discussion group's own copy), the sets as typed, the rule
that every chat is read whole first, and a run against a made-up Telegram that checks each copy, removes it in
batches, logs it and records it in the archive."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.core.catalog import Invalid
from kept.sources.telegram import copies
from kept.sources.telegram.tdjson import TdError

PRIMARY, SAVED, DRAFTS, GROUP, SOMEONE = 10, 20, 30, 40, 50
A, B, C = "a" * 64, "b" * 64, "c" * 64  # made-up hashes of three files


def chat(db, chat_id: int, kind: str, title: str) -> None:
    db.execute(
        "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, ?, ?, '[]', '{}', 'now')",
        (chat_id, kind, title),
    )


def message(db, chat_id, message_id, files=(), album=0, text="", origin=None, outgoing=1, status="stored") -> None:
    db.execute(
        "INSERT INTO messages (chat_id, message_id, date, sender_id, is_outgoing, media_album_id, first_seen_at) "
        "VALUES (?, ?, 0, 'user:1111', ?, ?, 'now')",
        (chat_id, message_id, outgoing, album),
    )
    db.execute(
        "INSERT INTO message_facts (chat_id, message_id, version_no, derived, time, kind, album, has_preview, links, "
        "sites, forwarded, forward_key, forward_time, origin_chat, origin_post, hashtags, source_tags, transcribed, "
        "own_text) VALUES (?, ?, 1, 1, 0, 'photo', ?, 0, '', '', ?, '', 0, ?, ?, '', '', 0, ?)",
        (chat_id, message_id, album, int(origin is not None), *(origin or (None, None)), text),
    )
    for n, sha in enumerate(files):
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (?, ?, ?, 'photo', 10, 'image/jpeg', 0, ?, ?, 'now')",
            (chat_id, message_id, f"u{chat_id}-{message_id}-{n}", status, sha),
        )


def read_whole(db, chat_id: int) -> None:
    db.execute(
        "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, finished, started_at, updated_at) "
        "VALUES (?, 1, 100, 1, 1, 1, 'now', 'now')",
        (chat_id,),
    )


def archive_of_copies(db) -> None:
    """The primary holds A, B and a forward of another channel's post; Drafts, Saved, a group and a private chat hold
    copies of them, some not whole."""
    from kept.store import versions

    db.execute("PRAGMA foreign_keys = OFF")
    for c, kind, title in ((PRIMARY, "channel", "Made-up posts"), (SAVED, "saved", "Saved Messages"),
                           (DRAFTS, "channel", "Drafts"), (GROUP, "supergroup", "Made-up discussion"),
                           (SOMEONE, "private", "someone")):  # fmt: skip
        chat(db, c, kind, title)
    message(db, PRIMARY, 1, [A], text="the post")
    message(db, PRIMARY, 2, [B])
    message(db, PRIMARY, 3, origin=(99, 5))  # a forward of another channel's post 5
    message(db, DRAFTS, 1, [A], text="a raw thought")  # a copy: its own text may differ
    message(db, DRAFTS, 2, [C])  # not in the primary
    message(db, DRAFTS, 3, [A], album=7)  # an album wholly in the primary
    message(db, DRAFTS, 4, [B], album=7)
    message(db, DRAFTS, 5, [B], album=8)  # an album with a part not in it: kept back whole
    message(db, DRAFTS, 6, [C], album=8)
    message(db, DRAFTS, 7, [B], status="pending")  # its file not stored yet: not a copy
    message(db, DRAFTS, 8, [A])  # deleted already
    versions.record_deletion(db, DRAFTS, [8])
    message(db, DRAFTS, 9, origin=(99, 5))  # a forward of the post the primary holds too
    message(db, SAVED, 1, [A], outgoing=0)  # outside the set: a suggestion (Saved Messages is the user's)
    message(db, GROUP, 1, [A], origin=(PRIMARY, 1))  # the discussion group's own copy of the post: never
    message(db, GROUP, 2, [B])  # the user's own message in a group: a suggestion
    message(db, SOMEONE, 1, [A], outgoing=0)  # someone else's: Telegram would not let the user delete it
    for c in (PRIMARY, DRAFTS):
        read_whole(db, c)
    db.commit()


class Archive:
    """A made-up archive in a folder of its own, as a context."""

    def __enter__(self):
        from kept.store import archive

        self.folder = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(config, "OUTPUT_DIR", Path(self.folder.name))
        self.patch.start()
        self.db = archive.connect()
        archive_of_copies(self.db)
        return self.db

    def __exit__(self, *exc):
        self.db.close()
        self.patch.stop()
        self.folder.cleanup()


SET = copies.CopySet("posts", PRIMARY, (DRAFTS,))


class FindTest(unittest.TestCase):
    def test_copies_albums_forwards_and_suggestions(self):
        with Archive() as db:
            found = copies.find(db, SET, copies.CopiesSettings(sets=(SET,)))
            self.assertEqual([(c.chat_id, c.message_id) for c in found.copies],
                             [(DRAFTS, 1), (DRAFTS, 3), (DRAFTS, 4), (DRAFTS, 9)])  # fmt: skip
            self.assertEqual((found.copies[0].primary_chat, found.copies[0].primary_message), (PRIMARY, 1))
            self.assertEqual(found.copies[3].primary_message, 3)  # the forward: the primary's forward of the post
            self.assertEqual(dict(found.held), {DRAFTS: 1})  # album 8's part in the primary stays with the rest
            self.assertEqual([(c.chat_id, c.message_id) for c in found.others], [(SAVED, 1), (GROUP, 2)])

    def test_the_same_text_keeps_a_copy_with_a_comment_of_its_own(self):
        with Archive() as db:
            rules = copies.CopiesSettings(sets=(SET,), text="same", others=False)
            found = copies.find(db, SET, rules)
            self.assertNotIn((DRAFTS, 1), [(c.chat_id, c.message_id) for c in found.copies])
            self.assertIn((DRAFTS, 3), [(c.chat_id, c.message_id) for c in found.copies])  # no text of its own
            self.assertEqual(found.others, [])

    def test_no_plan_until_every_chat_is_read_whole(self):
        with Archive() as db:
            db.execute("DELETE FROM sync_coverage WHERE chat_id = ?", (DRAFTS,))
            rules = copies.CopiesSettings(sets=(SET,))
            self.assertEqual(copies.incomplete(db, SET), ["Drafts"])
            found = copies.plan(db, rules)
            self.assertEqual(found, {})
            self.assertEqual(copies.load_plan(), [])
            said = "\n".join(copies.summary(db, rules, found, None))
            self.assertIn("not looked at, as not every chat of it is read whole yet in kept: Drafts", said)

    def test_the_plan_is_written_and_summed_up(self):
        with Archive() as db:
            rules = copies.CopiesSettings(sets=(SET,))
            found = copies.plan(db, rules)
            self.assertEqual(len(copies.load_plan()), 4)
            said = "\n".join(copies.summary(db, rules, found, None))
            self.assertIn("posts: the primary Made-up posts: 4 copies to remove in 1 chat", said)
            self.assertIn("Kept back, a part of an album whose other parts are not in the primary: Drafts 1", said)
            self.assertIn("Also in other chats (not touched", said)
            self.assertIn("Nothing was sent to Telegram", said)


class SetsTest(unittest.TestCase):
    def test_chats_by_title_id_or_saved(self):
        with Archive() as db:
            typed = [{"name": " posts ", "primary": "made-up POSTS", "clean": ["saved", str(DRAFTS), DRAFTS]}]
            self.assertEqual(copies.checked_sets(db, typed),
                             [{"name": "posts", "primary": PRIMARY, "clean": [SAVED, DRAFTS]}])  # fmt: skip
            for wrong in ([{"name": "x", "primary": "no such chat", "clean": ["saved"]}],
                          [{"name": "x", "primary": "saved", "clean": ["saved"]}],
                          [{"name": "x", "primary": "saved", "clean": []}],
                          [{"primary": "saved", "clean": ["Drafts"]}],
                          {"name": "x"}):  # fmt: skip
                with self.assertRaises(Invalid):
                    copies.checked_sets(db, wrong)
            self.assertIn([SAVED, "Saved Messages"], copies.chat_choices(db)["chats"])

    def test_settings_parse_and_keep_limits(self):
        rules = copies.parse_settings({"sets": [{"name": "p", "primary": 1, "clean": [2, 3]}, {"name": "bad"}],
                                       "text": "nonsense", "batch": 500})  # fmt: skip
        self.assertEqual(rules.sets, (copies.CopySet("p", 1, (2, 3)),))
        self.assertEqual((rules.text, rules.batch), ("any", 100))  # deleteMessages takes at most 100


class FakeTelegram:
    """Messages by (chat, id): whether they may be deleted for everyone, for the user alone; deletes remove them."""

    def __init__(self, messages: dict) -> None:
        self.messages = messages
        self.deleted: list[dict] = []

    def request(self, td, request: dict) -> dict:
        kind = request["@type"]
        if kind == "deleteMessages":
            self.deleted.append(request)
            for m in request["message_ids"]:
                del self.messages[(request["chat_id"], m)]
            return {}
        key = (request["chat_id"], request["message_id"])
        if key not in self.messages:
            raise TdError(404, "Not Found")
        everyone, alone = self.messages[key]
        if kind == "getMessageProperties":
            return {"can_be_deleted_for_all_users": everyone, "can_be_deleted_only_for_self": alone}
        return {}


class ApplyTest(unittest.TestCase):
    def test_each_copy_checked_removed_in_batches_logged_and_recorded(self):
        with Archive() as db, mock.patch("kept.core.progress.Progress"):
            rules = copies.CopiesSettings(sets=(SET,), batch=2, pause_seconds=7)
            copies.plan(db, rules)
            planned = copies.load_plan()
            telegram = FakeTelegram({(PRIMARY, 1): (True, False), (PRIMARY, 2): (True, False),
                                     (PRIMARY, 3): (True, False), (DRAFTS, 1): (True, False),
                                     (DRAFTS, 3): (True, False), (DRAFTS, 4): (False, True)})  # 9: gone  # fmt: skip
            slept: list[float] = []
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                counts = copies.apply(None, db, telegram, planned, rules, limit=1, sleep=slept.append)
            self.assertEqual(counts["removed"], 1)  # a limit: the first copy alone
            with contextlib.redirect_stdout(said):
                counts = copies.apply(None, db, telegram, planned, rules, sleep=slept.append)
            self.assertEqual((counts["removed"], counts["skipped"], counts["deleted"]), (2, 1, 1))
            self.assertEqual([(d["message_ids"], d["revoke"]) for d in telegram.deleted],
                             [([1], True), ([3], True), ([4], False)])  # the album: for everyone where allowed  # fmt: skip
            self.assertEqual(slept, [7])  # a pause between the two batches
            shown = said.getvalue()
            self.assertIn("removed: Drafts · message 1 · its copy in Made-up posts stays", shown)
            self.assertIn(f"skipped ({copies.GONE}): Drafts · message 9", shown)
            logged = [json.loads(line) for line in copies.log_path().read_text(encoding="utf-8").splitlines()]
            self.assertEqual([e["message_id"] for e in logged], [1, 3, 4])
            events = db.execute(
                "SELECT message_id, event, details FROM message_events WHERE chat_id = ? ORDER BY message_id",
                (DRAFTS,),
            ).fetchall()
            self.assertEqual([(m, e) for m, e, _ in events],
                             [(1, "deleted_by_cleanup"), (3, "deleted_by_cleanup"), (4, "deleted_by_cleanup"),
                              (8, "deleted"), (9, "deleted")])  # fmt: skip
            self.assertEqual(json.loads(events[0][2])["copy_in"], [PRIMARY, 1])
            with contextlib.redirect_stdout(said):
                self.assertEqual(sum(copies.apply(None, db, telegram, planned, rules).values()), 0)  # none twice

    def test_an_album_goes_whole_or_stays_and_a_copy_whose_primary_is_gone_stays(self):
        with Archive() as db, mock.patch("kept.core.progress.Progress"):
            rules = copies.CopiesSettings(sets=(SET,), pause_seconds=0)
            copies.plan(db, rules)
            telegram = FakeTelegram({(PRIMARY, 1): (True, False), (PRIMARY, 2): (True, False),
                                     (DRAFTS, 1): (True, False), (DRAFTS, 3): (True, False),
                                     (DRAFTS, 4): (False, False), (DRAFTS, 9): (True, False)})  # 10:3 gone  # fmt: skip
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                counts = copies.apply(None, db, telegram, copies.load_plan(), rules, sleep=lambda s: None)
            self.assertEqual((counts["removed"], counts["skipped"]), (1, 3))
            self.assertEqual([d["message_ids"] for d in telegram.deleted], [[1]])
            shown = said.getvalue()
            self.assertIn("skipped (its copy in the primary chat is no longer there): Drafts · message 9", shown)
            self.assertIn("skipped (Telegram does not let you delete it): Drafts · message 4", shown)
            self.assertIn("skipped (another part of its album: Telegram does not let you delete it): Drafts · "
                          "message 3", shown)  # fmt: skip


if __name__ == "__main__":
    unittest.main()
