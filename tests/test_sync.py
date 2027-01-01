"""Sync against a fake Telegram: date range, idempotence, edits, protected messages, media download and retry."""

import hashlib
import json
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unittest import mock as _mock

from kept.core import config
from kept.core.settings import LinkSettings, MediaSettings, Settings, ThrottleSettings
from kept.core.throttle import Throttle
from kept.sources.telegram import sync
from kept.sources.telegram.tdjson import TdError
from kept.sources.x import threads as _threads
from kept.steps.ocr.ocr import OcrSettings
from kept.steps.speech import TranscriptSettings
from kept.store import archive, captures, coverage

# Tests never call an outside site: any attempt fails the test that made it
_mock.patch.object(_threads, "_get_json", side_effect=AssertionError("tests never call outside sites")).start()
from kept.sources.x import xcaptions as _xcaptions

_mock.patch.object(_xcaptions, "_get_text", side_effect=AssertionError("tests never call outside sites")).start()
from kept.steps import vectors as _vectors

_mock.patch.object(_vectors, "engine_from", return_value=None).start()  # tests never run the real model

CHAT = 42
DAY = 86400
START = 1767225600  # 2026-01-01 00:00 UTC


def message(message_id: int, day: int, text: str = "", photo_file: int | None = None, can_be_saved: bool = True):
    content = {
        "@type": "messageText",
        "text": {"@type": "formattedText", "text": text or f"m{message_id}", "entities": []},
    }
    if photo_file is not None:
        file = {
            "@type": "file",
            "id": photo_file,
            "size": 3,
            "local": {"@type": "localFile", "path": "", "is_downloading_completed": False},
            "remote": {"@type": "remoteFile", "id": "r", "unique_id": f"U{photo_file}"},
        }
        content = {
            "@type": "messagePhoto",
            "caption": {"@type": "formattedText", "text": text, "entities": []},
            "photo": {
                "@type": "photo",
                "sizes": [
                    {
                        "@type": "photoSize",
                        "type": "s",
                        "width": 90,
                        "height": 90,
                        "photo": dict(file, id=photo_file + 1000, remote={"unique_id": f"small{photo_file}"}),
                    },
                    {"@type": "photoSize", "type": "y", "width": 1280, "height": 960, "photo": file},
                ],
            },
        }
    return {
        "@type": "message",
        "id": message_id,
        "chat_id": CHAT,
        "date": START + day * DAY,
        "edit_date": 0,
        "is_outgoing": True,
        "can_be_saved": can_be_saved,
        "sender_id": {"@type": "messageSenderUser", "user_id": CHAT},
        "content": content,
    }


def preview_video(file_id: int | None) -> dict:
    """A link preview of a made-up page, with a video when file_id is given (a photo otherwise)."""
    preview = {
        "@type": "linkPreview",
        "url": "https://example.com/v/1111",
        "display_url": "example.com/v/1111",
        "site_name": "Example",
        "title": "someone",
        "type": {"@type": "linkPreviewTypeArticle", "photo": None},
    }
    if file_id is not None:
        video = {
            "@type": "file",
            "id": file_id,
            "size": 3,
            "local": {"path": "", "is_downloading_completed": False},
            "remote": {"@type": "remoteFile", "id": f"r{file_id}", "unique_id": f"V{file_id}"},
        }
        preview["type"] = {
            "@type": "linkPreviewTypeVideo",
            "video": {"@type": "video", "mime_type": "video/mp4", "video": video},
        }
    return preview


def message_with_preview(message_id: int, day: int, file_id: int | None) -> dict:
    m = message(message_id, day, "https://example.com/v/1111")
    m["content"]["link_preview"] = preview_video(file_id)
    return m


class FakeTelegram:
    def __init__(self, messages, folder: Path):
        self.messages = sorted(messages, key=lambda m: m["id"], reverse=True)
        self.folder = folder
        self.fail_downloads: set[int] = set()
        self.deleted: list[int] = []
        self.history_calls = 0
        self.sizes: dict[int, int] = {}  # file id -> size in bytes (default 3)
        self.avatar_unique_id: str | None = "AVATAR1"
        self.user_calls: list[int] = []
        self.stale: set[int] = set()  # file ids from an earlier TDLib session
        self.aliases: dict[int, str] = {}  # file id -> the other file it names now (a reused id)
        self.flaky: dict[int, int] = {}  # file id -> how many more times its download "fails or is canceled"
        self.originals: set[tuple[int, int]] = set()  # (chat id, message id) of originals that still exist
        self.refetched: dict[tuple[int, int], dict] = {}  # (chat id, message id) -> the message as getMessage has it
        self.message_checks = 0
        self.link_preview: dict | None = None  # what getLinkPreview answers now (None: Telegram has none)
        self.users = {
            CHAT: {"@type": "user", "id": CHAT, "first_name": "Me", "last_name": ""},
            777: {
                "@type": "user",
                "id": 777,
                "first_name": "Ann",
                "last_name": "Lee",
                "usernames": {"active_usernames": ["ann"]},
                "phone_number": "+15550001",
                "status": {"@type": "userStatusOnline"},
                "profile_photo": {
                    "small": {"@type": "file", "id": 950, "size": 3, "remote": {"unique_id": "ANN1", "id": "rann"}}
                },
            },
        }
        self.download_calls: list[tuple[int, int, int]] = []
        self.interrupt_at_page = 0

    def request(self, request, timeout=120.0, expected_errors=frozenset()):
        kind = request["@type"]
        if kind == "getChatMessageByDate":
            older = [m for m in self.messages if m["date"] <= request["date"]]
            if not older:
                raise TdError(404, "Not Found")
            return older[0]
        if kind == "getChatHistory":
            self.history_calls += 1
            if self.history_calls == self.interrupt_at_page:
                raise KeyboardInterrupt  # the user pressed Ctrl+C while this page was asked for
            start = request["from_message_id"]
            page = [m for m in self.messages if start == 0 or m["id"] <= start]
            return {"@type": "messages", "messages": page[: min(request["limit"], 3)]}  # small pages, like TDLib
        if kind == "cancelDownloadFile":
            self.cancelled = getattr(self, "cancelled", []) + [request["file_id"]]
            return {"@type": "ok"}
        if kind == "downloadFile":
            file_id, offset, limit = request["file_id"], request["offset"], request["limit"]
            self.download_calls.append((file_id, offset, limit))
            if file_id in self.fail_downloads:
                raise TdError(500, "Internal server error")
            if file_id in self.stale:
                raise TdError(400, "File not found")
            if file_id == 0:
                raise TdError(400, "Invalid file identifier")  # what TDLib says to id 0
            if self.flaky.get(file_id, 0) > 0:
                self.flaky[file_id] -= 1
                raise TdError(400, "File download has failed or was canceled")
            size = self.sizes.get(file_id, 3)
            if limit and offset + limit < size:  # a part: TDLib reports the ready prefix from `offset`
                return {
                    "@type": "file",
                    "id": file_id,
                    "size": size,
                    "local": {
                        "path": "",
                        "is_downloading_completed": False,
                        "download_offset": offset,
                        "downloaded_prefix_size": limit,
                    },
                }
            path = self.folder / f"tdlib_{file_id}.jpg"
            path.write_bytes((f"jpeg{file_id}".encode() * size)[:size])
            done = {
                "@type": "file",
                "id": file_id,
                "size": size,
                "local": {"path": str(path), "is_downloading_completed": True},
            }
            if file_id in self.aliases:
                done["remote"] = {"unique_id": self.aliases[file_id]}
            return done
        if kind == "deleteFile":
            self.deleted.append(request["file_id"])
            return {"@type": "ok"}
        if kind == "getUser":
            self.user_calls.append(request["user_id"])
            if request["user_id"] in self.users:
                return self.users[request["user_id"]]
            raise TdError(400, "User not found")
        if kind == "getMessage":
            self.message_checks += 1
            key = (request["chat_id"], request["message_id"])
            if key in self.refetched:
                return self.refetched[key]
            if key in self.originals:
                return {"@type": "message", "chat_id": key[0], "id": key[1]}
            raise TdError(404, "Not Found")
        if kind == "getMessageLink":
            return {
                "@type": "messageLink",
                "link": f"https://t.me/c/1/{request['message_id'] >> 20}",
                "is_public": False,
            }
        if kind == "getRemoteFile":
            return {"@type": "file", "id": 7000, "size": 3, "remote": {"id": request["remote_file_id"]}}
        if kind == "getLinkPreview":
            if self.link_preview is None:
                raise TdError(404, "Not Found")
            return self.link_preview
        if kind == "getMe":
            return {"@type": "user", "id": 1}
        if kind == "getChat":
            chat = {
                "@type": "chat",
                "id": CHAT,
                "title": "Test channel",
                "accent_color_id": 3,
                "type": {"@type": "chatTypeSupergroup", "supergroup_id": 9, "is_channel": True},
                "message_auto_delete_time": getattr(self, "auto_delete", 0),
            }
            if self.avatar_unique_id:
                chat["photo"] = {
                    "@type": "chatPhotoInfo",
                    "small": {"@type": "file", "id": 900, "size": 3, "remote": {"unique_id": self.avatar_unique_id}},
                }
            return chat
        if kind == "getSupergroup":  # its public username (D200): none
            return {"@type": "supergroup", "id": request.get("supergroup_id"), "usernames": None}
        raise AssertionError(f"unexpected request {kind}")


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.threads = set(threading.enumerate())  # those running before: a test's own are waited for at its end
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_output, self.saved_data = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = Path(self.tmp.name) / "output"
        config.DATA_DIR = Path(self.tmp.name)  # the limits' record (a sync writes its chat, D150)
        self.db = archive.connect()
        self.settings = Settings(
            media=MediaSettings(inline_max_bytes=1000),
            throttle=ThrottleSettings(pause_between_batches_seconds=0, min_free_gb=0),  # whatever the disk has (D247)
            links=LinkSettings(x_threads=False),
            transcripts=TranscriptSettings(sources=(), voice_sources=()),
            ocr=OcrSettings(engines=()),
        )
        self.throttle = Throttle(self.settings.throttle, clock=lambda: 0.0, sleep=lambda s: None)
        self.td = FakeTelegram(
            [
                message(1, 0),
                message(2, 3),
                message(3, 10, "cat", photo_file=7),
                message(4, 12),
                message(5, 15, can_be_saved=False),
                message(6, 40),
            ],
            Path(self.tmp.name),
        )

    def tearDown(self):
        self.db.close()
        # a sync stopped by Ctrl+C leaves its downloads' or steps' threads ending a moment later, the archive still
        # open: removing the folder then failed now and again ("in use by another process", 2026-12-29)
        for thread in set(threading.enumerate()) - self.threads:
            thread.join(10)
        config.OUTPUT_DIR, config.DATA_DIR = self.saved_output, self.saved_data
        self.tmp.cleanup()

    def run_sync(self, since_day=None, until_day=None, with_media=True, skip=0, limit=None, full=True):
        """A sync of the made-up chat; full by default (what most tests check), incremental with full=False."""
        since = START + since_day * DAY if since_day is not None else None
        until = START + until_day * DAY if until_day is not None else None
        return sync.sync_chat(
            self.td,
            self.db,
            CHAT,
            "test",
            since,
            until,
            self.settings,
            self.throttle,
            with_media,
            skip=skip,
            limit=limit,
            full=full,
        )

    def incremental(self, today=45):
        """An incremental sync on day `today` of the made-up chat (7 days read again: from day today - 7)."""
        with _mock.patch.object(sync, "_now", return_value=START + today * DAY):
            return self.run_sync(full=False)

    def test_the_first_message_date_is_asked_from_the_smallest_id(self):
        class Td:
            def __init__(self, answer):
                self.answer, self.asked = answer, []

            def request(self, request, timeout=120.0, expected_errors=frozenset()):
                self.asked.append(request)
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer

        td = Td({"messages": [{"id": 5, "date": 1700000000}]})
        self.assertEqual(sync.first_message_date(td, CHAT, self.throttle), 1700000000)
        self.assertEqual(
            (td.asked[0]["from_message_id"], td.asked[0]["offset"], td.asked[0]["limit"]), (1 << 20, -2, 2)
        )
        self.assertIsNone(sync.first_message_date(Td(TdError(400, "Bad Request")), CHAT, self.throttle))
        self.assertIsNone(sync.first_message_date(Td({"messages": []}), CHAT, self.throttle))

    def test_incremental_reads_the_new_messages_and_the_last_days(self):
        self.run_sync()
        newer, old_edit, recent_edit = message(7, 44, "new"), message(4, 12, "m4 edited"), message(6, 40, "m6 edited")
        old_edit["edit_date"], recent_edit["edit_date"] = START + 41 * DAY, START + 42 * DAY
        self.td.messages = [newer] + [{4: old_edit, 6: recent_edit}.get(m["id"], m) for m in self.td.messages]
        calls = self.td.history_calls
        result = self.incremental()  # 7 is new, 6 is within the last 7 days, 5 was read: stop
        self.assertEqual(result.new_versions, 2)  # 7, and 6's edit; 4's edit is not seen
        self.assertEqual(self.td.history_calls - calls, 1)
        self.assertTrue(coverage.summary(self.db, CHAT)["complete"])  # the spans meet: still one, to the start
        self.assertEqual(self.run_sync().new_versions, 1)  # a full read finds 4's edit

    def test_incremental_notices_deletions_only_where_it_read(self):
        self.run_sync()
        self.td.messages = [m for m in self.td.messages if m["id"] not in (6, 2)]
        result = self.incremental()
        self.assertEqual(result.deleted_noticed, 1)  # 6, within the window; 2 was not read again
        self.assertEqual([r[0] for r in self.db.execute("SELECT message_id FROM message_events")], [6])

    def test_incremental_finishes_an_interrupted_first_sync(self):
        self.td.interrupt_at_page = 2  # pages of 3: 6, 5, 4 read, then Ctrl+C
        with self.assertRaises(KeyboardInterrupt):
            self.run_sync()
        self.td.interrupt_at_page = 0
        self.incremental()  # 6 again (recent), 5 and 4 passed over, then 3, 2, 1
        self.assertEqual(self.ids(), [1, 2, 3, 4, 6])
        self.assertTrue(coverage.summary(self.db, CHAT)["complete"])

    def test_a_chat_set_to_full_is_read_in_full(self):
        from kept.store import chat_settings

        self.run_sync()
        full_read = self.td.history_calls
        chat_settings.change(self.db, CHAT, "sync_mode", "full")
        self.incremental()
        self.assertEqual(self.td.history_calls, 2 * full_read)  # every page again

    def test_files_follow_the_chats_own_setting(self):
        from kept.store import chat_settings

        chat_settings.change(self.db, CHAT, "files", "none")
        self.assertEqual(self.run_sync().files_stored, 0)
        self.assertEqual(self.db.execute("SELECT status FROM message_files").fetchone()[0], "pending")  # for later
        chat_settings.change(self.db, CHAT, "files", "small")
        chat_settings.change(self.db, CHAT, "files_max_mb", 1)
        self.assertEqual(self.run_sync().files_stored, 1)  # 3 bytes: under 1 MB

    def test_skip_and_limit_count_newest_first(self):
        # newest first: 6, 5 (protected), 4, 3, 2, 1; skip 1 -> start at 5; limit 2 -> 5 and 4
        result = self.run_sync(skip=1, limit=2)
        self.assertEqual(self.ids(), [4])
        self.assertEqual(result.protected_skipped, 1)

    def test_limit_within_dates(self):
        self.run_sync(since_day=2, until_day=20, limit=2)  # in range newest first: 5 (protected), 4, 3, 2
        self.assertEqual(self.ids(), [4])

    def ids(self):
        return [r[0] for r in self.db.execute("SELECT message_id FROM messages ORDER BY message_id")]

    def test_only_the_date_range_is_recorded(self):
        result = self.run_sync(since_day=2, until_day=20)
        self.assertEqual(self.ids(), [2, 3, 4])
        self.assertEqual(result.protected_skipped, 1)
        self.assertEqual(result.messages, 3)

    def test_open_range_records_everything_savable(self):
        self.run_sync()
        self.assertEqual(self.ids(), [1, 2, 3, 4, 6])

    def test_rerun_adds_nothing_and_an_edit_adds_a_version(self):
        self.run_sync()
        again = self.run_sync()
        self.assertEqual((again.new_versions, again.files_stored), (0, 0))
        edited = message(4, 12, "m4 edited")
        edited["edit_date"] = START + 13 * DAY
        self.td.messages = [edited if m["id"] == 4 else m for m in self.td.messages]
        self.assertEqual(self.run_sync().new_versions, 1)
        self.assertEqual(
            self.db.execute("SELECT max(version_no) FROM message_versions WHERE message_id = 4").fetchone()[0], 2
        )

    def test_replaced_media_is_a_new_version_and_both_files_are_kept(self):
        self.run_sync()
        replaced = message(3, 10, "cat", photo_file=8)  # the sender swapped the photo (editMessageMedia)
        replaced["edit_date"] = START + 11 * DAY
        self.td.messages = [replaced if m["id"] == 3 else m for m in self.td.messages]
        self.assertEqual(self.run_sync().new_versions, 1)
        files = {
            r[0]: r[1] for r in self.db.execute("SELECT unique_id, status FROM message_files WHERE message_id = 3")
        }
        self.assertEqual(files, {"U7": "stored", "U8": "stored"})  # old photo kept, new one downloaded
        kinds = [
            r[0]
            for r in self.db.execute(
                "SELECT content_type FROM message_versions WHERE message_id = 3 ORDER BY version_no"
            )
        ]
        self.assertEqual(kinds, ["messagePhoto", "messagePhoto"])

    def test_one_replaced_image_in_an_album_downloads_only_that_image(self):
        album = []
        for i in range(10):
            m = message(100 + i, 20, f"photo {i}", photo_file=200 + i)
            m["media_album_id"] = "777"
            album.append(m)
        self.td.messages = sorted(album, key=lambda m: m["id"], reverse=True)
        self.run_sync()
        self.td.download_calls.clear()
        replaced = message(104, 20, "photo 4", photo_file=299)  # image 4 of 10 swapped by the sender
        replaced["media_album_id"], replaced["edit_date"] = "777", START + 21 * DAY
        self.td.messages = [replaced if m["id"] == 104 else m for m in self.td.messages]
        result = self.run_sync()
        self.assertEqual(result.new_versions, 1)  # only message 104 changed
        self.assertEqual({c[0] for c in self.td.download_calls if c[0] < 900}, {299})  # only the new image fetched
        self.assertEqual(result.files_stored, 1)

    def test_text_message_gaining_a_photo_is_a_new_version(self):
        self.run_sync()
        gained = message(4, 12, "now with a picture", photo_file=9)  # text message edited to add media
        gained["edit_date"] = START + 13 * DAY
        self.td.messages = [gained if m["id"] == 4 else m for m in self.td.messages]
        self.run_sync()
        kinds = [
            r[0]
            for r in self.db.execute(
                "SELECT content_type FROM message_versions WHERE message_id = 4 ORDER BY version_no"
            )
        ]
        self.assertEqual(kinds, ["messageText", "messagePhoto"])
        self.assertEqual(
            self.db.execute("SELECT status FROM message_files WHERE message_id = 4").fetchone()[0], "stored"
        )

    def test_largest_photo_is_stored_and_tdlib_copy_freed(self):
        result = self.run_sync()
        self.assertEqual(result.files_stored, 1)
        row = self.db.execute("SELECT unique_id, role, status, sha256 FROM message_files").fetchone()
        self.assertEqual((row["unique_id"], row["role"], row["status"]), ("U7", "photo", "stored"))
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM media WHERE sha256 = ?", (row["sha256"],)).fetchone())
        self.assertEqual(self.td.deleted[0], 7)

    def test_a_file_already_stored_is_reused_not_downloaded_again(self):
        self.td.messages.insert(0, message(7, 20, "same cat again", photo_file=7))  # the same photo, U7, once more
        result = self.run_sync()
        self.assertEqual((result.files_stored, result.files_reused), (1, 1))
        self.assertEqual(len([c for c in self.td.download_calls if c[0] == 7]), 1)
        rows = self.db.execute(
            "SELECT message_id, status, sha256 FROM message_files WHERE unique_id = 'U7' ORDER BY message_id"
        ).fetchall()
        self.assertEqual([r["status"] for r in rows], ["stored", "stored"])
        self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])

    def test_a_full_read_covers_the_whole_history(self):
        self.run_sync()
        found = coverage.spans(self.db, CHAT)
        self.assertEqual([(x.low, x.high, x.to_start, x.at_newest) for x in found], [(1, 6, True, True)])
        self.assertTrue(coverage.summary(self.db, CHAT)["complete"])

    def test_an_interrupted_read_keeps_what_it_read_and_shows_the_hole(self):
        self.td.interrupt_at_page = 2  # pages of 3: 6, 5, 4 read, then Ctrl+C
        with self.assertRaises(KeyboardInterrupt):
            self.run_sync()
        row = self.db.execute("SELECT low_id, high_id, to_start, finished FROM sync_coverage").fetchone()
        self.assertEqual(tuple(row), (4, 6, 0, 0))
        c = coverage.summary(self.db, CHAT)
        self.assertEqual((c["to_start"], c["complete"]), (False, False))
        self.td.interrupt_at_page = 0
        self.run_sync()  # the next run reads everything: complete
        self.assertTrue(coverage.summary(self.db, CHAT)["complete"])

    def test_a_limited_read_is_not_complete(self):
        self.run_sync(limit=2)
        self.assertFalse(coverage.spans(self.db, CHAT)[0].to_start)

    def test_people_are_named_once_without_phone_numbers(self):
        forwarded = message(7, 41, "fwd")
        forwarded["forward_info"] = {
            "@type": "messageForwardInfo",
            "date": START,
            "origin": {"@type": "messageOriginUser", "sender_user_id": 777},
        }
        hidden = message(8, 42, "hidden")
        hidden["forward_info"] = {"origin": {"@type": "messageOriginUser", "sender_user_id": 999}}
        self.td.messages = sorted(self.td.messages + [forwarded, hidden], key=lambda m: m["id"], reverse=True)
        self.run_sync()
        row = self.db.execute("SELECT first_name, last_name, username, raw FROM users WHERE user_id = 777").fetchone()
        self.assertEqual((row[0], row[1], row[2]), ("Ann", "Lee", "ann"))
        self.assertNotIn("phone_number", row[3])
        self.assertNotIn("status", row[3])
        self.assertIsNone(self.db.execute("SELECT 1 FROM users WHERE user_id = 999").fetchone())  # unknown: skipped
        self.assertEqual(self.db.execute("SELECT unique_id FROM user_photos WHERE user_id = 777").fetchone()[0], "ANN1")
        asked = list(self.td.user_calls)
        self.run_sync()
        self.assertEqual([u for u in self.td.user_calls[len(asked) :] if u != 999], [])  # known ones not asked again

    def test_a_picture_saved_in_an_earlier_session_is_not_another_file(self):
        group = -1009
        self.db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'supergroup', "
            "'A group', '[]', ?, 'x')",
            (
                group,
                json.dumps(
                    {
                        "photo": {
                            "small": {
                                "@type": "file",
                                "id": 960,
                                "size": 12,
                                "remote": {"id": "rgroup", "unique_id": "GROUP1"},
                            }
                        }
                    }
                ),
            ),
        )
        self.db.commit()  # listed before the login was made again: 960 is an id of that earlier session
        self.td.aliases = {960: "SOMEONE ELSE", 7000: "GROUP1"}  # 960 names another file now; renewed, 7000
        self.td.sizes = {960: 12, 7000: 12}
        forwarded = message(7, 41, "fwd")
        forwarded["forward_info"] = {
            "origin": {"@type": "messageOriginChannel", "chat_id": group, "message_id": 5 << 20}
        }
        self.td.messages = sorted(self.td.messages + [forwarded], key=lambda m: m["id"], reverse=True)
        self.run_sync()
        row = self.db.execute("SELECT unique_id, sha256 FROM chat_photos WHERE chat_id = ?", (group,)).fetchone()
        self.assertEqual(row[0], "GROUP1")
        self.assertEqual(row[1], hashlib.sha256(b"jpeg7000jpeg").hexdigest())  # the group's own picture

    def test_the_pictures_check_replaces_the_wrong_ones_and_goes_on_where_it_left(self):  # Q171
        from kept.sources.telegram import pictures

        self.run_sync()  # the chat's own picture, AVATAR1
        self.db.execute("UPDATE chat_photos SET sha256 = 'wrong', updated_at = '2026-12-01'")
        self.db.execute(
            "INSERT INTO user_photos (user_id, unique_id, sha256, updated_at) VALUES "
            "(777, 'ANN1', 'wrong too', '2026-12-01'), (999, 'GONE1', 'kept', '2026-12-01')"
        )
        self.db.commit()
        found = pictures.check(self.td, self.db, self.throttle, self.settings)
        self.assertEqual(found, {"checked": 2, "replaced": 2, "unreachable": 1})  # 999: Telegram knows no such user
        self.assertNotIn(self.db.execute("SELECT sha256 FROM chat_photos").fetchone()[0], ("wrong",))
        rows = dict(self.db.execute("SELECT user_id, sha256 FROM user_photos").fetchall())
        self.assertEqual(rows[999], "kept")  # out of reach: left as it was
        self.assertNotEqual(rows[777], "wrong too")
        self.assertIsNone(self.db.execute("SELECT 1 FROM meta WHERE key = ?", (pictures.STARTED,)).fetchone())
        # a check stopped half way: the pictures written since it began are done
        self.db.execute("INSERT INTO meta (key, value) VALUES (?, '2026-12-02')", (pictures.STARTED,))
        self.db.execute("UPDATE user_photos SET updated_at = '2026-12-01' WHERE user_id = 777")
        self.db.commit()
        self.assertEqual(
            pictures.check(self.td, self.db, self.throttle, self.settings),
            {"checked": 1, "replaced": 0, "unreachable": 0},
        )

    def test_deleted_messages_are_noticed_on_a_complete_read_only(self):
        self.run_sync()
        self.td.messages = [m for m in self.td.messages if m["id"] != 4]
        self.run_sync(limit=10)  # partial read: nothing concluded
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_events").fetchone()[0], 0)
        result = self.run_sync()  # complete read: 4 is gone
        self.assertEqual(result.deleted_noticed, 1)
        self.assertEqual(
            [tuple(r) for r in self.db.execute("SELECT message_id, event FROM message_events")], [(4, "deleted")]
        )
        self.run_sync()  # recorded once
        self.assertEqual(self.db.execute("SELECT count(*) FROM message_events").fetchone()[0], 1)
        self.assertIsNotNone(self.db.execute("SELECT 1 FROM messages WHERE message_id = 4").fetchone())  # kept

    def test_forwarded_originals_are_checked_once_a_week(self):
        alive, gone = message(7, 41, "alive"), message(8, 42, "gone")
        alive["forward_info"] = {"origin": {"@type": "messageOriginChannel", "chat_id": -1009, "message_id": 5 << 20}}
        gone["forward_info"] = {"origin": {"@type": "messageOriginChannel", "chat_id": -1009, "message_id": 6 << 20}}
        self.td.messages = sorted(self.td.messages + [alive, gone], key=lambda m: m["id"], reverse=True)
        self.td.originals = {(-1009, 5 << 20)}
        self.run_sync()
        rows = dict(self.db.execute("SELECT origin_message_id >> 20, status FROM forward_origins").fetchall())
        self.assertEqual(rows, {5: "exists", 6: "deleted"})
        self.assertEqual(
            self.db.execute("SELECT link FROM forward_origins WHERE status = 'exists'").fetchone()[0],
            "https://t.me/c/1/5",
        )
        checks = self.td.message_checks
        self.run_sync()
        self.assertEqual(self.td.message_checks, checks)  # not asked again within a week

    def test_chat_row_and_avatar_are_refreshed_only_when_changed(self):
        self.run_sync()
        chat = self.db.execute("SELECT kind, title FROM chats WHERE chat_id = ?", (CHAT,)).fetchone()
        self.assertEqual((chat["kind"], chat["title"]), ("channel", "Test channel"))
        self.assertEqual(self.db.execute("SELECT unique_id FROM chat_photos").fetchone()[0], "AVATAR1")
        calls = len([c for c in self.td.download_calls if c[0] == 900])
        self.run_sync()  # same photo: not downloaded again
        self.assertEqual(len([c for c in self.td.download_calls if c[0] == 900]), calls)
        self.td.avatar_unique_id = "AVATAR2"  # new photo: downloaded
        self.run_sync()
        self.assertEqual(self.db.execute("SELECT unique_id FROM chat_photos").fetchone()[0], "AVATAR2")

    def test_stale_file_id_is_renewed_from_the_remote_id(self):
        self.run_sync(with_media=False)
        self.db.execute("UPDATE message_files SET remote_id = ''")  # queued before remote ids were kept
        self.db.commit()
        self.td.stale = {7}
        result = self.run_sync()
        self.assertEqual((result.files_stored, result.files_failed), (1, 0))
        self.assertIn(7000, [file_id for file_id, _, _ in self.td.download_calls])  # downloaded by the renewed id
        row = self.db.execute("SELECT remote_id, status FROM message_files").fetchone()
        # not its id: a history page read meanwhile records the message's file again with the id the history gives
        # (the session's own, in TDLib), before or after the download (it failed CI once, 2026-12-30)
        self.assertEqual((row[0], row[1]), ("r", "stored"))

    def test_stale_file_is_renewed_from_its_message_first(self):
        # getMessage's file id knows its source, so TDLib can refresh an expired file reference; getRemoteFile's can't
        self.td.stale = {7}
        self.td.refetched[(CHAT, 3)] = message(3, 10, "cat", photo_file=8)
        self.td.refetched[(CHAT, 3)]["content"]["photo"]["sizes"][1]["photo"]["remote"]["unique_id"] = "U7"
        result = self.run_sync()
        self.assertEqual((result.files_stored, result.files_failed), (1, 0))
        self.assertEqual(self.db.execute("SELECT tdlib_file_id FROM message_files").fetchone()[0], 8)

    def test_a_chat_with_an_auto_delete_timer_is_not_synced(self):
        self.td.auto_delete = 7 * 86400
        with self.assertRaises(sync.TimedChat) as caught:
            self.run_sync()
        self.assertIn("7 days", str(caught.exception))
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages").fetchone()[0], 0)  # nothing read

    def preview_sync(self, refetched_file: int | None) -> sync.SyncResult:
        """Message 7's preview video V70 has a stale id; getMessage now shows the preview rebuilt (D054)."""
        self.td.messages = [message_with_preview(7, 50, 70)]
        self.td.stale = {70}
        self.td.refetched[(CHAT, 7)] = message_with_preview(7, 50, refetched_file)
        return self.run_sync()

    def files(self) -> dict[str, tuple[str, str]]:
        return {r[0]: (r[1], r[2] or "") for r in self.db.execute("SELECT unique_id, status, error FROM message_files")}

    def test_a_rebuilt_preview_is_a_new_version_with_the_new_copy(self):
        result = self.preview_sync(71)  # the same video, uploaded again under a new id
        self.assertEqual((result.files_replaced, result.files_gone, result.files_failed), (1, 0, 0))
        found = self.files()
        self.assertEqual(found["V70"][0], "gone")
        self.assertIn("new copy is in version 2", found["V70"][1])
        self.assertEqual(found["V71"][0], "stored")  # downloaded in the same run
        versions = self.db.execute("SELECT version_no, source FROM message_versions WHERE message_id = 7").fetchall()
        self.assertEqual([tuple(v) for v in versions], [(1, "history"), (2, "download")])

    def test_a_preview_rebuilt_without_the_file_is_asked_for_again(self):
        self.td.link_preview = preview_video(72)  # Telegram's preview of the link, asked now, has it
        result = self.preview_sync(None)
        self.assertEqual((result.files_replaced, result.files_gone), (1, 0))
        found = self.files()
        self.assertEqual((found["V70"][0], found["V72"][0]), ("gone", "stored"))
        capture = self.db.execute("SELECT kind, status, detail FROM link_captures WHERE message_id = 7").fetchone()
        self.assertEqual(tuple(capture), ("link_preview", "ok", "rebuilt"))

    def test_a_preview_file_with_no_new_copy_anywhere_is_gone(self):
        result = self.preview_sync(None)  # and getLinkPreview has none
        self.assertEqual((result.files_replaced, result.files_gone), (0, 1))
        self.assertEqual(self.files()["V70"][0], "gone")

    def test_a_preview_taken_away_since_is_gone_not_retried_for_ever(self):  # a YouTube preview's video, 2026-12-23
        self.td.messages = [message_with_preview(7, 50, 70)]
        self.run_sync(with_media=False)  # version 1 holds the preview's video, queued
        without = message(7, 50, "cat")  # then Telegram took the preview away: version 2 has none
        self.td.messages = [without]
        self.td.stale = {70}
        self.td.refetched[(CHAT, 7)] = without
        result = self.run_sync()
        self.assertEqual((result.files_failed, result.files_gone), (0, 1))
        self.assertEqual(self.files()["V70"][0], "gone")

    def test_file_the_message_no_longer_holds_is_gone_not_failed(self):
        self.td.stale = {7}
        self.td.refetched[(CHAT, 3)] = message(3, 10, "cat")  # the photo is gone from the message
        result = self.run_sync()
        self.assertEqual((result.files_failed, result.files_gone), (0, 1))
        status, error = self.db.execute("SELECT status, error FROM message_files").fetchone()
        self.assertEqual(status, "gone")
        self.assertIn("no longer has this file", error)
        self.td.stale = set()
        self.assertEqual(self.run_sync().files_stored, 0)  # never retried

    def test_links_of_archived_messages_are_captured_without_reading_history(self):
        self.run_sync(with_media=False)
        calls = self.td.history_calls
        result = sync.capture_links(self.td, self.db, CHAT, "test", self.settings, self.throttle)
        self.assertEqual(self.td.history_calls, calls)  # no history read
        self.assertEqual(result.files_stored, 1)  # and the queued files downloaded

    def test_a_chats_link_capture_counts_its_share_of_the_runs_links(self):
        """A chat's Links said "3.1k left" (its every message) while the run's said 7 (the messages with a link never
        asked about): the chat's figure is its share of the run's whole, never more (2026-12-28)."""
        from kept.sources.telegram import links

        self.td.messages.append(message(9, 50, "see https://example.com/made-up"))  # one message with a link
        self.td.messages.sort(key=lambda m: m["id"], reverse=True)
        self.run_sync(with_media=False)
        self.db.execute("DELETE FROM link_captures")  # as if no link of the chat was ever asked about
        self.db.commit()
        asked = links.Asked(self.db, self.settings)
        share = links.never_asked(self.db, self.settings, set(), asked).get(CHAT, 0)
        with _mock.patch.object(sync, "Progress", wraps=sync.Progress) as made:
            sync.capture_links(self.td, self.db, CHAT, "test", self.settings, self.throttle, asked=asked)
        bars = [c.kwargs for c in made.call_args_list if c.kwargs.get("phase") == "checking links"]
        messages = self.db.execute("SELECT count(*) FROM latest_versions WHERE chat_id = ?", (CHAT,)).fetchone()[0]
        self.assertGreater(share, 0)
        self.assertEqual((bars[0]["total"], bars[0]["unit"]), (share, "messages"))
        self.assertLess(share, messages)  # the chat's messages with nothing to ask are no part of it
        again = links.never_asked(self.db, self.settings, set()).get(CHAT, 0)
        self.assertEqual(again, 0)  # asked about now: nothing left for the run either

    def test_reused_file_id_naming_another_file_is_caught(self):
        self.td.aliases = {7: "SOMEONE_ELSES"}  # id 7 now names a different file
        self.td.sizes[7000] = 8
        result = self.run_sync()
        self.assertEqual((result.files_stored, result.files_failed), (1, 0))
        row = self.db.execute("SELECT tdlib_file_id, sha256 FROM message_files").fetchone()
        self.assertEqual(row[0], 7000)  # renewed through the remote id
        data = self.db.execute("SELECT data FROM media WHERE sha256 = ?", (row[1],)).fetchone()[0]
        self.assertTrue(data.startswith(b"jpeg7000"))  # the right file, not file 7's impostor
        self.assertEqual(self.td.cancelled, [7])  # the impostor stopped on its first answer

    def test_stored_file_contradicting_its_role_is_downloaded_again(self):
        self.run_sync()
        sha = self.db.execute("SELECT sha256 FROM message_files").fetchone()[0]
        self.db.execute("UPDATE message_files SET role = 'mirror_preview.type.video.video'")
        self.db.execute("UPDATE media_info SET format = 'JPEG' WHERE sha256 = ?", (sha,))
        self.db.commit()
        result = self.run_sync()
        self.assertEqual(result.files_stored, 1)  # repaired: queued and downloaded again
        # (the files download beside the reading now: with the id kept from before, or the one the reading renewed)
        self.assertEqual(self.db.execute("SELECT status FROM message_files").fetchone()[0], "stored")

    def test_a_sync_writes_its_chat_while_telegram_is_asked_and_hands_its_steps_over(self):  # D150
        from kept.core import limits

        seen = []
        real = self.td.request

        def request(asked, timeout=120.0, expected_errors=frozenset()):
            if asked["@type"] == "getChatHistory" and not seen:
                seen.append([(e["name"], e["mode"]) for e in limits.users()])
            return real(asked, timeout, expected_errors)

        self.td.request = request
        handed: list = []
        sync.sync_chat(self.td, self.db, CHAT, "test", None, None, self.settings, self.throttle, leftover=handed)
        self.assertEqual(seen, [[(f"chat:{CHAT}", "write")]])  # while its history is read
        self.assertEqual(limits.users(), [])  # let go once Telegram's part is done
        self.assertIsInstance(handed[0], sync.Leftover)  # its steps: finished by the caller
        handed[0].finish()
        self.assertFalse(handed[0].worker.is_alive())

    def test_files_pending_from_before_download_while_the_messages_are_read(self):  # the user, 2026-12-16
        self.run_sync(with_media=False)  # the photo is found and left pending
        began, waited = threading.Event(), []
        real = self.td.request

        def request(asked, timeout=120.0, expected_errors=frozenset()):
            if asked["@type"] == "downloadFile":
                began.set()
            elif asked["@type"] == "getChatHistory" and not waited:
                waited.append(began.wait(5))  # the reading's first page: the download began already
            return real(asked, timeout, expected_errors)

        self.td.request = request
        self.assertEqual(self.run_sync().files_stored, 1)
        self.assertEqual(waited, [True])

    def test_a_file_asked_for_on_its_card_comes_whatever_the_chats_files_setting(self):  # download on demand
        from kept.store import chat_settings

        self.run_sync(with_media=False)
        chat_settings.change(self.db, CHAT, "files", "none")
        self.db.commit()
        self.assertEqual(self.run_sync().files_stored, 0)  # files off in this chat: left pending
        unique_id = self.db.execute("SELECT unique_id FROM message_files WHERE status = 'pending'").fetchone()[0]
        result = sync.SyncResult()
        sync.download_pending(self.td, self.db, CHAT, "test", self.throttle, self.settings, result, asked={unique_id})
        self.assertEqual(result.files_stored, 1)
        self.assertEqual(
            self.db.execute("SELECT status FROM message_files WHERE unique_id = ?", (unique_id,)).fetchone()[0],
            "stored",
        )
        result = sync.SyncResult()
        sync.download_pending(self.td, self.db, CHAT, "test", self.throttle, self.settings, result, asked={"NONE"})
        self.assertEqual(result.files_stored, 0)  # only what was asked for

    def test_a_pending_files_id_from_an_earlier_session_is_never_tried(self):  # the user: "will it break file ids?"
        self.run_sync(with_media=False)  # id 7, given by that session's TDLib
        old = self.td
        self.td = FakeTelegram(old.messages, old.folder)  # a new session: id 7 names another file now
        self.td.aliases = {7: "SOMEONE_ELSES"}
        began, real = threading.Event(), self.td.request

        def request(asked, timeout=120.0, expected_errors=frozenset()):
            if asked["@type"] == "downloadFile":
                began.set()
            elif asked["@type"] == "getChatHistory":
                began.wait(5)  # the download goes first, before the reading gives ids
            return real(asked, timeout, expected_errors)

        self.td.request = request
        self.assertEqual(self.run_sync().files_stored, 1)
        self.assertNotIn(7, [file_id for file_id, _, _ in self.td.download_calls])  # looked up again: 7000

    def test_a_page_of_history_that_timed_out_is_asked_again(self):  # one slow answer ended a sync (2026-12-17)
        from kept.sources.telegram.tdjson import TdTimeout

        real, failed = self.td.request, []

        def request(asked, timeout=120.0, expected_errors=frozenset()):
            if asked["@type"] == "getChatHistory" and not failed:
                failed.append(True)
                raise TdTimeout("getChatHistory", 120)
            return real(asked, timeout, expected_errors)

        self.td.request = request
        with _mock.patch.object(sync, "HISTORY_RETRY_PAUSE", 0.01), self.assertLogs("kept.sync", "WARNING"):
            result = self.run_sync(with_media=False)
        self.assertEqual(failed, [True])
        self.assertGreater(result.messages, 0)  # read to the end all the same

    def test_transient_local_failure_is_retried_in_the_same_run(self):
        self.td.flaky = {7: 2}  # fails twice (antivirus holding the temp file), then works
        result = self.run_sync()
        self.assertEqual((result.files_stored, result.files_failed), (1, 0))

    def test_persistent_local_failure_still_counts_as_failed(self):
        self.td.flaky = {7: 99, 7000: 99}
        self.assertEqual(self.run_sync().files_failed, 1)

    def test_recovered_download_is_recorded(self):
        self.td.fail_downloads = {7}
        self.run_sync()
        self.td.fail_downloads = set()
        self.run_sync()
        row = self.db.execute("SELECT unique_id, error FROM download_recoveries").fetchone()
        self.assertEqual(row[0], "U7")
        self.assertIn("Internal server error", row[1])

    def test_failed_download_is_retried_on_the_next_run(self):
        self.td.fail_downloads = {7}
        self.assertEqual(self.run_sync().files_failed, 1)
        self.assertEqual(self.db.execute("SELECT status FROM message_files").fetchone()[0], "failed")
        self.td.fail_downloads = set()
        self.assertEqual(self.run_sync().files_stored, 1)

    def test_a_download_failing_on_three_days_is_skipped(self):  # "after few retries mark as skipped and go on"
        self.td.fail_downloads = {7, 7000}

        def errors():
            return self.db.execute("SELECT status, error FROM message_files").fetchone()

        def a_day_passes():
            self.db.execute("UPDATE message_files SET updated_at = datetime(updated_at, '-1 day')")
            self.db.commit()

        self.assertEqual(self.run_sync().files_failed, 1)
        self.assertTrue(errors()[1].startswith("try 1: "), errors())
        self.run_sync()  # the same day: the same try
        self.assertTrue(errors()[1].startswith("try 1: "), errors())
        a_day_passes()
        self.run_sync()
        self.assertTrue(errors()[1].startswith("try 2: "), errors())
        a_day_passes()
        result = self.run_sync()
        self.assertEqual((result.files_failed, result.files_gone), (0, 1))
        status, error = errors()
        self.assertEqual(status, "gone")
        self.assertTrue(error.startswith("skipped after 3 tries: "), error)
        self.assertNotIn("try ", error)
        self.td.fail_downloads = set()
        self.assertEqual(self.run_sync().files_stored, 0)  # passed over from now on
        self.assertEqual(captures.retry_skipped(self.db, chat=999), (0, []))  # another chat's: none
        self.assertEqual(captures.retry_skipped(self.db), (1, [CHAT]))  # Try again, by hand
        self.db.commit()
        self.assertEqual(self.run_sync().files_stored, 1)

    def capped(self, **rules):
        clock = {"now": 0.0}
        self.settings = Settings(
            media=MediaSettings(inline_max_bytes=1000),
            throttle=ThrottleSettings(**{"pause_between_batches_seconds": 0, "min_free_gb": 0, **rules}),
            links=LinkSettings(x_threads=False),
            transcripts=TranscriptSettings(sources=(), voice_sources=()),
            ocr=OcrSettings(engines=()),
        )
        self.throttle = Throttle(
            self.settings.throttle,
            clock=lambda: clock["now"],
            sleep=lambda s: clock.__setitem__("now", clock["now"] + s),
        )
        return clock

    def test_speed_cap_downloads_in_parts_and_pauses(self):
        clock = self.capped(
            download_bytes_per_second=1000,
            download_chunk_bytes=1000,
            pause_between_files_seconds=0,
            telegram_requests_per_second=1000,
        )
        self.td.sizes[7] = 4500
        self.assertEqual(self.run_sync().files_stored, 1)
        parts = [(offset, limit) for file_id, offset, limit in self.td.download_calls if file_id == 7]
        self.assertEqual(parts, [(0, 1000), (1000, 1000), (2000, 1000), (3000, 1000), (4000, 1000)])
        self.assertGreaterEqual(clock["now"], 4.5)  # 4500 bytes at 1000 B/s

    def declare_photo_size(self, size):
        """Make message 3 declare its photo as `size` bytes, as Telegram does in the file object."""
        for m in self.td.messages:
            if m["id"] == 3:
                m["content"]["photo"]["sizes"][-1]["photo"]["size"] = size

    def test_progress_uses_the_real_size_when_telegram_declared_less(self):
        self.capped(
            download_bytes_per_second=1000,
            download_chunk_bytes=1000,
            pause_between_files_seconds=0,
            telegram_requests_per_second=1000,
        )
        self.td.sizes[7] = 9000
        self.declare_photo_size(3000)  # a preview's declared size, far below the file's
        saved = sync.BIG_FILE
        sync.BIG_FILE = 2000
        try:
            with self.assertLogs("kept.sync", level="INFO") as logs:
                self.run_sync()
        finally:
            sync.BIG_FILE = saved
        percents = [int(p) for line in logs.output for p in re.findall(r"\((\d+)%\)", line)]
        self.assertTrue(percents and max(percents) <= 100, percents)  # never 3013%
        self.assertFalse(any("about -" in line for line in logs.output))  # never a negative time left

    def test_big_files_report_progress(self):
        self.capped(
            download_bytes_per_second=1000,
            download_chunk_bytes=1000,
            pause_between_files_seconds=0,
            telegram_requests_per_second=1000,
        )
        self.td.sizes[7] = 9000
        self.declare_photo_size(9000)
        saved = sync.BIG_FILE
        sync.BIG_FILE = 5000
        try:
            with self.assertLogs("kept.sync", level="INFO") as logs:
                self.run_sync()
        finally:
            sync.BIG_FILE = saved
        lines = [line for line in logs.output if "file 1/1" in line and "photo" in line]
        self.assertTrue(all("mirror_preview" not in line and "type." not in line for line in lines))
        self.assertIn("test: file 1/1 · photo · message of ", lines[0])  # the start line: which file
        self.assertTrue(any("(44%)" in line and "about 0:05 left" in line for line in lines), lines)  # every 2 s

    def test_uncapped_big_files_still_come_in_parts(self):
        self.capped(download_bytes_per_second=0)
        self.td.sizes[7] = 4500
        self.declare_photo_size(4500)
        saved = sync.UNCAPPED_CHUNK
        sync.UNCAPPED_CHUNK = 2000
        try:
            self.run_sync()
        finally:
            sync.UNCAPPED_CHUNK = saved
        self.assertEqual([c[1:] for c in self.td.download_calls if c[0] == 7], [(0, 2000), (2000, 2000), (4000, 2000)])

    def test_link_phase_has_its_own_progress_line(self):
        with self.assertLogs("kept.progress", level="INFO") as logs:
            self.run_sync()
        self.assertTrue(
            any("test checking links: 5 messages checked" in line for line in logs.output), logs.output
        )  # its own line; its bar follows what the reading expects in all (2026-12-16)
        self.assertTrue(any(":test: 6 messages" in line for line in logs.output), logs.output)  # reading, apart

    def test_unlimited_speed_downloads_in_one_call(self):
        self.capped(download_bytes_per_second=0)
        self.td.sizes[7] = 4500
        self.run_sync()
        self.assertEqual([c for c in self.td.download_calls if c[0] == 7], [(7, 0, 0)])

    def test_run_budget_leaves_the_rest_pending(self):
        self.capped(max_download_bytes_per_run=1, download_bytes_per_second=0, pause_between_files_seconds=0)
        self.td.messages.append(message(7, 41, "dog", photo_file=8))
        self.td.messages.sort(key=lambda m: m["id"], reverse=True)
        result = self.run_sync()
        self.assertEqual(result.files_stored, 1)
        statuses = sorted(r[0] for r in self.db.execute("SELECT status FROM message_files"))
        self.assertEqual(statuses, ["pending", "stored"])

    def test_downloads_wait_at_the_disks_floor(self):  # Q294: never failed, fetched once space is freed
        from kept.core import space

        self.capped(min_free_gb=50, download_bytes_per_second=0, pause_between_files_seconds=0)
        with _mock.patch.object(space, "free", return_value=49 * 10**9):
            result = self.run_sync()
        self.assertEqual(result.files_stored, 0)
        self.assertIn("49.0 GB free on", result.space_short)
        self.assertEqual([r[0] for r in self.db.execute("SELECT status FROM message_files")], ["pending"])
        with _mock.patch.object(space, "free", return_value=60 * 10**9):  # space freed: it comes
            self.assertEqual(self.run_sync().files_stored, 1)

    def test_range_before_the_first_message_finds_nothing(self):
        result = self.run_sync(since_day=-10, until_day=-5)
        self.assertEqual(result.messages, 0)
        self.assertEqual(self.td.history_calls, 0)


if __name__ == "__main__":
    unittest.main()
