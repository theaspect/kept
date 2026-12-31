"""The archive mends itself (D106, Q121): the background run starts when kept is idle, gives way to any job the user
starts, never asks for the secret store, and checks the chats not synced for a while. A temporary folder; no TDLib,
no child process (start and stop are replaced)."""

import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings, space
from kept.core.settings import BackgroundSettings, Settings
from kept.runs import jobs, mend, scheduler
from kept.sources.telegram import raw_messages
from kept.store import archive

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ONE_AFTER_ANOTHER = Settings(background=BackgroundSettings(tracks_together=False))  # D133's passes, not D195's tracks


@mock.patch.object(space, "free", new=lambda: 10**15)  # whatever the disk running the tests has free (D247)
class MendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def run_row(self, job: str, finished: datetime | None = None, alive: bool = False) -> int:
        """A run in the history: finished then, or running in a live process (this one's id)."""
        return self.db.execute(
            "INSERT INTO job_runs (job, argv, how, pid, started_at, finished_at, exit_code) VALUES (?, '[]', 'test', ?, "
            "?, ?, ?)",
            (
                job,
                os.getpid() if alive else None,
                (finished or (datetime.now(UTC) if alive else NOW)).isoformat(),  # a live one: after this process began
                finished.isoformat() if finished else None,
                0 if finished else None,
            ),
        ).lastrowid

    def background(self, look: bool = False, **given):
        if not look:  # each call a first look, unless the test follows the fingerprint (D136)
            scheduler._last_look = None
        with mock.patch.object(settings, "load", return_value=Settings(background=BackgroundSettings(**given))):
            started = []
            answer = scheduler.background(
                self.db, NOW, submit=lambda db, name, values, how: started.append(name) or {"run": 1}
            )
            return answer is not None and started == ["mend"]

    def test_it_starts_once_kept_has_been_idle(self):
        self.assertTrue(self.background())  # nothing ever ran
        self.run_row("sync", NOW - timedelta(minutes=2))
        self.assertFalse(self.background())  # a sync ended 2 minutes ago
        self.assertTrue(self.background(after_idle_minutes=1))
        self.assertFalse(self.background(enabled=False))
        self.run_row("mend", NOW - timedelta(minutes=1, seconds=30))  # the last run was the background's
        self.assertFalse(self.background(after_idle_minutes=1, again_minutes=30))  # after its own run: as set
        self.assertTrue(self.background(after_idle_minutes=1))  # the default: a minute after
        self.run_row("sync", alive=True)
        self.assertFalse(self.background(after_idle_minutes=0))  # something runs

    def test_nothing_new_since_the_last_run_means_no_new_run(self):  # the cheap look (D136)
        self.addCleanup(setattr, scheduler, "_last_look", None)
        scheduler._last_look = None
        with mock.patch.object(mend, "telegram_open", return_value=False):
            self.assertTrue(self.background(look=True))  # the first look: a run
            self.run_row("mend", NOW - timedelta(minutes=10))  # it ended by itself
            self.assertFalse(self.background(look=True))  # nothing changed: no run
            raw_messages.record(
                self.db,
                {
                    "@type": "message",
                    "id": 2 << 20,
                    "chat_id": 7,
                    "date": 1767225600,
                    "sender_id": {"@type": "messageSenderChat", "chat_id": 7},
                    "content": {
                        "@type": "messageText",
                        "text": {"@type": "formattedText", "text": "made-up", "entities": []},
                    },
                },
                "history",
            )
            self.db.commit()
            self.assertTrue(self.background(look=True))  # a new message: a run

    def test_chats_due_for_new_messages_start_it_beside_another_job(self):  # D193, Q190
        # a sync of one chat read Telegram in seconds, then its pictures for hours: every chat waited a day. Here the
        # offline steps' own job, which never holds Telegram (a sync past its Telegram part holds it no more, D150)
        self.run_row("work", alive=True)
        due = mock.patch.object(mend, "due_chats", return_value=[1, 2])
        with due, mock.patch.object(mend, "telegram_open", return_value=True):
            self.assertTrue(self.background())  # Telegram is free: it starts now
            self.assertFalse(self.background(sync_every_hours=0))  # never checked by itself
            with mock.patch.object(jobs, "why_not_now", return_value="run 7 holds Telegram's session"):
                self.assertFalse(self.background())  # a sync reading Telegram: it waits for that
            mended = self.run_row("mend", NOW - timedelta(seconds=30))
            self.assertFalse(self.background())  # its own last run ended half a minute ago: again_minutes
            self.db.execute("DELETE FROM job_runs WHERE id = ?", (mended,))
            self.run_row("mend", alive=True)
            self.assertFalse(self.background())  # one runs already
        with (
            mock.patch.object(mend, "due_chats", return_value=[]),
            mock.patch.object(mend, "telegram_open", return_value=True),
        ):
            self.assertFalse(self.background())  # nothing due: it waits for kept to be idle, as before
        with due, mock.patch.object(mend, "telegram_open", return_value=False):
            self.assertFalse(self.background())  # the secret store locked: nothing asks for it

    def test_unlocking_the_secret_store_starts_the_waiting_run_at_once(self):
        self.run_row("mend", NOW - timedelta(minutes=2))  # its Telegram part waited for the lock
        self.assertFalse(self.background(again_minutes=30))  # half an hour after its own run, as set
        with mock.patch.object(settings, "load", return_value=Settings(background=BackgroundSettings())):
            started = []
            scheduler.background(
                self.db, NOW, submit=lambda db, name, values, how: started.append(name) or {"run": 1}, unlocked=True
            )
        self.assertEqual(started, ["mend"])  # unlocked: at once

    def test_it_gives_way_to_a_job_needing_telegram(self):
        background = self.run_row("mend", alive=True)
        stopped = []
        with mock.patch.object(jobs, "stop", side_effect=lambda db, run: stopped.append(run)):
            self.assertEqual(jobs.make_way(self.db, jobs.JOBS["sync"]), [background])
            self.assertEqual(jobs.make_way(self.db, jobs.JOBS["work"]), [])  # the offline steps need no session
            self.assertEqual(jobs.make_way(self.db, jobs.JOBS["mend"]), [])  # it makes way for no one
            with mock.patch.object(jobs, "start", return_value=99):
                answer = jobs.submit(self.db, "sync", {"chats": "loaded"})
        self.assertEqual(stopped, [background, background])  # asked by make_way, then by submit
        self.assertIn("queued", answer)  # it starts once the session is free

    def test_chats_not_checked_for_a_while_are_due(self):
        for chat, started in ((1, NOW - timedelta(hours=1)), (2, NOW - timedelta(hours=7))):
            self.db.execute(
                "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, started_at, "
                "updated_at) VALUES (?, 1, 2, 0, 1, ?, ?)",
                (chat, started.isoformat(), started.isoformat()),
            )
        self.assertEqual(mend.due_chats(self.db, 6, [1, 2, 3], NOW), [2, 3])  # 3: never synced
        self.assertEqual(mend.due_chats(self.db, 0, [1, 2, 3], NOW), [])  # 0: never checked by itself

    def test_with_the_secret_store_locked_telegram_waits_and_nothing_asks(self):
        raw_messages.record(
            self.db,
            {
                "@type": "message",
                "id": 1 << 20,
                "chat_id": 7,
                "date": 1767225600,
                "sender_id": {"@type": "messageSenderChat", "chat_id": 7},
                "content": {
                    "@type": "messageText",
                    "text": {"@type": "formattedText", "text": "made-up", "entities": []},
                },
            },
            "history",
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at) VALUES (7, ?, 'U1', 'photo', 3, 'image/jpeg', 1, 'pending', 'now')",
            (1 << 20,),
        )
        self.db.commit()
        said = []
        with (
            mock.patch.object(mend, "telegram_open", return_value=False),
            mock.patch("kept.sources.telegram.session.open_session", side_effect=AssertionError("asked")),
            mock.patch.object(mend, "lower_priority"),
        ):
            self.assertEqual(mend.run(Settings(background=BackgroundSettings(offline=False)), say=said.append), 0)
        self.assertIn("1 chat with files to download", said)
        self.assertTrue(any("secret store is locked" in line for line in said))
        from kept.core import progress

        self.assertIsNone(progress.live_states().get(None))  # its note went with the run

    def test_the_page_says_why_telegrams_part_waits(self):  # in words, beside the steps at work (2026-12-17)
        from kept.core import progress
        from kept.core.progress import Progress
        from kept.viewer import viewer

        done = mend._waiting_note("the secret store is locked: unlock it once in kept")
        try:
            alone = viewer.progress_view(progress.live_states().get(None))["text"]
            self.assertEqual(alone, "Telegram waits: the secret store is locked: unlock it once in kept")
            working = Progress("background", total=10, unit="pictures", phase="reading text in pictures")
            working.update(3)
            working.publish()
            both = viewer.progress_view(progress.live_states().get(None))["text"]
            self.assertIn("Reading text in pictures: 3 of 10 pictures", both)
            self.assertIn("also Telegram waits: the secret store is locked", both)  # no count for a note
            working.unpublish()
        finally:
            done()
        self.assertIsNone(progress.live_states().get(None))

    def test_with_the_store_open_the_source_syncs_the_chats(self):  # through Telegram's service (D101 step 4)
        from kept.core import registry

        raw_messages.record(
            self.db,
            {
                "@type": "message",
                "id": 1 << 20,
                "chat_id": 7,
                "date": 1767225600,
                "sender_id": {"@type": "messageSenderChat", "chat_id": 7},
                "content": {
                    "@type": "messageText",
                    "text": {"@type": "formattedText", "text": "made-up", "entities": []},
                },
            },
            "history",
        )
        self.db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at) VALUES (7, ?, 'U1', 'photo', 3, 'image/jpeg', 1, 'pending', 'now')",
            (1 << 20,),
        )
        self.db.commit()
        asked, real = [], registry.service

        def fake(db, settings, chats_for, say):
            return asked.append(tuple(chats_for(p) for p in mend.PHASES))

        with (
            mock.patch.object(mend, "telegram_open", return_value=True),
            mock.patch.object(mend, "lower_priority"),
            mock.patch.object(
                registry,
                "service",
                side_effect=lambda name, source=None: fake if name == "sync-and-capture" else real(name, source),
            ),
        ):
            mend.run(Settings(background=BackgroundSettings(offline=False, sync_every_hours=0)), say=lambda _: None)
        self.assertEqual(asked, [([7], [], [7])])  # its history first (no sync yet), then its pending photo

    def test_the_tray_switch_keeps_the_setting_and_stops_a_run(self):
        background = self.run_row("mend", alive=True)
        stopped = []
        with (
            mock.patch.object(jobs, "stop", side_effect=lambda db, run: stopped.append(run)),
            mock.patch.object(settings, "file_values", return_value={}),
        ):
            mend.switch(self.db, "off")
            self.assertFalse(
                settings.parse(
                    settings.merged({}, {n: v for n, (v, _) in settings.page_changes(self.db).items()})
                ).background.enabled
            )
            mend.switch(self.db, "low")
        self.assertEqual(stopped, [background])  # off stops it; on starts nothing
        self.assertTrue(settings.page_changes(self.db)["background.enabled"][0])
        self.assertEqual(settings.page_changes(self.db)["background.power"][0], "low")

    def test_its_settings(self):
        parsed = settings.parse({"background": {"enabled": False, "sync_every_hours": 12}}).background
        self.assertEqual((parsed.enabled, parsed.sync_every_hours, parsed.downloads), (False, 12, True))
        with self.assertRaises(ValueError):
            settings.parse({"background": {"links": "yes"}})

    def test_messages_links_and_files_run_as_three_tracks(self):  # D195: "so they won't lock each other"
        import threading
        import time
        from types import SimpleNamespace

        from kept.core import progress
        from kept.sources.telegram import background, session, sync

        guard, now, done, overlap, strips = threading.Lock(), {}, [], [0], []

        def working(phase, chat):
            with guard:
                self.assertNotIn(chat, now)  # one track at a time per chat
                now[chat] = phase
                overlap[0] = max(overlap[0], len(now))
                strips.append([s["stage"] for s in progress.pipeline() or []])
            time.sleep(0.05)
            with guard:
                del now[chat]
                done.append((phase, chat))

        def reading(td, db, chat, title, since, until, settings, throttle, with_media=True, **_):
            working("files" if with_media else "messages", chat)
            return SimpleNamespace(messages=1, files_stored=0)

        def linking(td, db, chat, title, settings, throttle, with_media=True, no_files="", asked=None):
            working("links", chat)

        asked: dict[str, int] = {}

        def chats_for(phase):  # the links' and files' second pass finds nothing new
            asked[phase] = asked.get(phase, 0) + 1
            first = {"messages": [1, 2], "links": [2, 3], "downloads": [2, 4]}
            return first.get(phase, []) if asked[phase] == 1 else []

        with (
            mock.patch.object(session, "open_session"),
            mock.patch.object(session, "close"),
            mock.patch.object(sync, "sync_chat", side_effect=reading),
            mock.patch.object(sync, "capture_links", side_effect=linking),
        ):
            background.sync_and_capture(self.db, Settings(), chats_for, lambda _: None)
        self.assertEqual(
            sorted(done),
            [("files", 2), ("files", 4), ("links", 2), ("links", 3), ("messages", 1), ("messages", 2)],
        )
        self.assertGreater(overlap[0], 1)  # the tracks ran at once
        self.assertEqual({tuple(s) for s in strips}, {("reading messages", "checking links", "downloading files")})
        self.assertIsNone(progress.pipeline())  # the strip goes with the run

    def test_a_long_pass_reads_the_chats_due_meanwhile_once_a_period(self):  # D194: "mend reads messages every hour"
        from types import SimpleNamespace

        from kept.sources.telegram import background, session, sync

        done = []

        def reading(td, db, chat, title, since, until, settings, throttle, with_media=True, **_):
            return done.append(("files" if with_media else "messages", chat)) or SimpleNamespace(
                messages=1, files_stored=0
            )

        plan = {"downloads": [2, 3, 4], "due": [7]}  # chat 7's hour passed during the downloads (its read failed)
        with (
            mock.patch.object(session, "open_session"),
            mock.patch.object(session, "close"),
            mock.patch.object(sync, "sync_chat", side_effect=reading),
        ):
            background.sync_and_capture(self.db, ONE_AFTER_ANOTHER, lambda phase: plan.get(phase, []), lambda _: None)
        self.assertEqual(done, [("messages", 7), ("files", 2), ("files", 3), ("files", 4)])  # once, not before each

    def test_the_strip_shows_every_stage_of_the_run(self):  # D197: "why no circle for search index?"
        from types import SimpleNamespace

        from kept.core import dataflow, progress

        steps = [
            SimpleNamespace(phase="reading text in pictures"),
            SimpleNamespace(phase="making the search index"),
            SimpleNamespace(phase="downloading linked videos"),
        ]  # its own circle (D202)
        from kept.core import components

        # whether Whisper and llama.cpp can run on this PC (D239's `here` conditions) is the machine's, not the test's
        with (
            mock.patch.object(dataflow, "steps", return_value=steps),
            mock.patch.object(components, "quietly", return_value=object()),
            mock.patch("kept.extensions.translate.translate.missing", return_value=""),
        ):
            self.assertTrue(mend._strip(Settings(), telegram=True, offline=True))
            try:
                self.assertFalse(mend._strip(Settings(), telegram=True, offline=True))  # pinned already: not again
                self.assertEqual(
                    [s["stage"] for s in progress.pipeline() or []],
                    [
                        "reading messages",
                        "checking links",
                        "downloading files",
                        "downloading linked videos",
                        "reading text in pictures",
                        "making the search index",
                        "moving files to the other disk",  # crossed out: no other disk chosen (D256)
                    ],
                )
            finally:
                progress.unpin()
            self.assertFalse(mend._strip(Settings(), telegram=False, offline=False))  # nothing to show

    def test_a_step_after_telegrams_part_says_why_it_waits(self):  # its circle said only "not started yet"
        from types import SimpleNamespace

        from kept.core import dataflow, progress

        last = SimpleNamespace(phase="translating on this PC", after_sources=True)
        progress.pin(["reading messages", "translating on this PC"])
        try:
            with mock.patch.object(dataflow, "steps", return_value=[last]):
                mend._offline(Settings(), lambda _: None, sources_done=False)
                stage = {s["stage"]: s for s in progress.pipeline() or []}["translating on this PC"]
                self.assertEqual((stage["state"], stage["why"][:31]), ("waiting", "waits for Telegram's part (mess"))
                with mock.patch("kept.steps.pipeline.Runner") as runner:
                    runner.return_value.run.return_value = SimpleNamespace(errors={}, kept={})
                    mend._offline(Settings(), lambda _: None, sources_done=True)
                stage = {s["stage"]: s for s in progress.pipeline() or []}["translating on this PC"]
                self.assertEqual((stage["state"], stage["why"]), ("waiting", ""))  # its own state from now on
        finally:
            progress.unpin()

    def test_a_pass_says_the_chats_still_in_its_line(self):  # D201: each chat's card says its own part
        from kept.core import progress
        from kept.sources.telegram import background

        progress.pin(["reading messages", "checking links", "downloading files"])
        try:
            background._Passes.in_line("links", [7, 8], {7: 30, 8: 0, 9: 5})
            background._Passes.in_line("downloads", [7], {7: 1})  # the files: the archive's own counts
            stages = {s["stage"]: s for s in progress.pipeline() or []}
            self.assertEqual(stages["checking links"]["chats"], {"7": 30})  # 8 has nothing to check, 9 is done
            self.assertNotIn("chats", stages["downloading files"])
        finally:
            progress.unpin()

    def test_the_rounds_go_on_while_there_is_work(self):  # D194: messages, then each step its turn, again
        said, rounds = [], iter([5, 3, 0])  # items kept by each round of the steps
        due = iter([[7], [], []])
        read = []
        with (
            mock.patch.object(mend, "telegram_open", return_value=True),
            mock.patch.object(mend, "_due", side_effect=lambda db, settings: next(due)),
            mock.patch.object(mend, "_offline", side_effect=lambda settings, say, limit: next(rounds)),
            mock.patch(
                "kept.core.registry.service",
                return_value=lambda db, settings, chats_for, say: read.append(chats_for("messages")),
            ),
        ):
            mend._rounds(self.db, Settings(), said.append)
        self.assertEqual(read, [[7]])  # the chat due, before the first round
        self.assertEqual(said, ["1 chat due for new messages"])
        self.assertRaises(StopIteration, next, rounds)  # three rounds: the last kept nothing, and nothing was due

    def test_telegrams_part_reads_every_chat_then_links_then_files(self):  # "messages > links > downloads"
        from types import SimpleNamespace

        from kept.sources.telegram import background, session, sync

        done = []

        def reading(
            td, db, chat, title, since, until, settings, throttle, with_media=True, with_links=True, with_steps=True
        ):
            return done.append(("files" if with_media else "messages", chat)) or SimpleNamespace(
                messages=1, files_stored=0
            )

        def linking(td, db, chat, title, settings, throttle, with_media=True, no_files="", asked=None):
            return done.append(("links", chat)) or SimpleNamespace(files_stored=0)

        plan = {"messages": [2, 1], "links": [1, 2], "downloads": [2]}
        with (
            mock.patch.object(session, "open_session"),
            mock.patch.object(session, "close"),
            mock.patch.object(sync, "sync_chat", side_effect=reading),
            mock.patch.object(sync, "capture_links", side_effect=linking),
        ):
            background.sync_and_capture(self.db, ONE_AFTER_ANOTHER, lambda phase: plan.get(phase, []), lambda _: None)
        self.assertEqual(done, [("messages", 2), ("messages", 1), ("links", 1), ("links", 2), ("files", 2)])

    def test_the_offline_steps_run_beside_telegrams_part_and_look_again(self):  # D135
        import threading

        rounds, done_flags, telegram_running = [], [], threading.Event()

        def offline(settings, say, sources_done=True, limit=None):
            rounds.append(telegram_running.is_set())
            done_flags.append(sources_done)

        with (
            mock.patch.object(mend, "_offline", side_effect=offline),
            mock.patch.object(mend, "OFFLINE_LOOK_SECONDS", 0.05),
        ):
            beside = mend._Beside(Settings(), lambda _: None)
            telegram_running.set()  # Telegram's passes going on
            import time

            time.sleep(0.3)
            telegram_running.clear()
            beside.finish()
        self.assertTrue(any(rounds))  # rounds ran while Telegram's part ran: not after it only
        self.assertGreater(len(rounds), 2)  # it looked again (new files, Full power chosen meanwhile)
        self.assertFalse(any(done for done, during in zip(done_flags, rounds, strict=True) if during))  # D176:
        self.assertTrue(done_flags[-1])  # X's translations wait out Telegram's passes, then run in the last round

    def test_telegrams_part_starts_when_the_store_is_unlocked_during_the_run(self):  # D180
        import threading
        from types import SimpleNamespace

        beside = SimpleNamespace(idle=False, done=threading.Event())
        looks = iter([False, False, True])  # locked, locked, then unlocked while the offline work goes on
        with mock.patch.object(mend, "telegram_open", side_effect=lambda: next(looks)):
            self.assertTrue(mend._unlocked_meanwhile(beside, look=0.01))
        beside.idle = True  # the offline work ran out, still locked: the run does not wait on
        with mock.patch.object(mend, "telegram_open", return_value=False):
            self.assertFalse(mend._unlocked_meanwhile(beside, look=0.01))

    def test_the_steps_go_through_the_chats_in_the_main_pages_order(self):  # "start from the top chat"
        from kept.steps import pipeline
        from kept.store import chat_settings

        for chat in (7, 8):
            raw_messages.record(
                self.db,
                {
                    "@type": "message",
                    "id": 1 << 20,
                    "chat_id": chat,
                    "date": 1767225600,
                    "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
                    "content": {
                        "@type": "messageText",
                        "text": {"@type": "formattedText", "text": "made-up", "entities": []},
                    },
                },
                "history",
            )
        chat_settings.reorder(self.db, [8, 7])
        self.db.commit()

        class Step:
            def chat_of(self, db):
                return lambda work: int(work.key.split(":")[0])

        work = [pipeline.Work("7:a"), pipeline.Work("9:b"), pipeline.Work("8:c"), pipeline.Work("7:d")]
        ordered, of = pipeline.in_page_order(self.db, Step(), work)
        self.assertEqual([w.key for w in ordered], ["8:c", "7:a", "7:d", "9:b"])
        self.assertEqual(pipeline.per_chat(ordered, of), {7: 2, 8: 1, 9: 1})  # each chat's card says its own (D201)
        self.assertEqual(pipeline.per_chat(ordered, None), {})  # a step that cannot tell: none known

    def test_it_works_through_the_chats_in_the_main_pages_order(self):  # "higher priority chats ... first"
        from types import SimpleNamespace

        from kept.store import chat_settings

        for chat in (7, 8, 9):
            raw_messages.record(
                self.db,
                {
                    "@type": "message",
                    "id": 1 << 20,
                    "chat_id": chat,
                    "date": 1767225600,
                    "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
                    "content": {
                        "@type": "messageText",
                        "text": {"@type": "formattedText", "text": "made-up", "entities": []},
                    },
                },
                "history",
            )
        chat_settings.reorder(self.db, [9, 8, 7])
        chat_settings.star(self.db, 9, False)  # unstarred: after every ★ chat
        self.db.commit()
        found = [
            SimpleNamespace(key="files_wrong", chats={}),
            SimpleNamespace(key="history", chats={}),
            SimpleNamespace(key="downloads", chats={7: 500, 8: 3, 9: 900}),
            SimpleNamespace(key="links", chats={}),
        ]
        work = mend.plan(self.db, Settings(background=BackgroundSettings(sync_every_hours=0)), found, lambda _: None)
        self.assertEqual(work["downloads"], [8, 7, 9])  # the ★ list's order, then the hidden; not the most to do first


if __name__ == "__main__":
    unittest.main()
