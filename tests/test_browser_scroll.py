"""Scrolling a chat as the browser does it (D099): a made-up chat of eight years served by a viewer on this PC, driven in
headless Edge over its DevTools protocol (a small WebSocket client, standard library only). A day chosen on the rail,
then scrolling up through pages that load above: the day read never jumps forward, and the rail's ticks stay big enough
to hit. Skipped when Edge is not installed."""

import base64
import json
import os
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config
from kept.sources.telegram import raw_messages
from kept.store import archive, ids
from kept.viewer import live, viewer

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
CHAT = 1111

STATE = """(() => {
  const probe = window.innerHeight / 3;
  const card = [...document.querySelectorAll('#messages [data-day]')].find(c => c.getBoundingClientRect().bottom > probe);
  return card ? card.dataset.day : null;
})()"""


class Cdp:
    """Just enough of Chrome's DevTools protocol: calls and their answers over one WebSocket."""

    def __init__(self, ws_url: str):
        host_port, path = ws_url[len("ws://") :].split("/", 1)
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        reply = b""
        while b"\r\n\r\n" not in reply:
            reply += self.sock.recv(4096)
        self.buffer = reply.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0

    def close(self) -> None:
        self.sock.close()

    def _send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        n = len(data)
        size = (
            bytes([0x80 | n])
            if n < 126
            else bytes([0x80 | 126]) + struct.pack(">H", n)
            if n < 65536
            else bytes([0x80 | 127]) + struct.pack(">Q", n)
        )
        self.sock.sendall(bytes([0x81]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n: int) -> bytes:
        while len(self.buffer) < n:
            self.buffer += self.sock.recv(65536)
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def _frame(self) -> str:
        _, second = self._read(2)
        n = second & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        return self._read(n).decode("utf-8", "replace")

    def call(self, method: str, **params):
        self.next_id += 1
        me = self.next_id
        self._send(json.dumps({"id": me, "method": method, "params": params}))
        while True:
            message = json.loads(self._frame())
            if message.get("id") == me:
                return message.get("result")

    def js(self, expression: str):
        found = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        return (found.get("result") or {}).get("value")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(EDGE.exists(), "Microsoft Edge is not installed here")
class ScrollTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(cls.tmp.name)
        db = archive.connect()
        db.execute(
            "INSERT INTO chats (chat_id, kind, title, lists, raw, fetched_at) VALUES (?, 'saved', 'Made-up', "
            "'[]', '{}', 'now')",
            (CHAT,),
        )
        rng, t, n = random.Random(3), 1496275200, 0  # 2017-06-01 to the end of 2024, busier in 2021-2022
        while t < 1735689600:
            t += rng.randint(600, 20000 if 2021 <= time.gmtime(t).tm_year <= 2022 else 200000)
            n += 1
            raw_messages.record(
                db,
                {
                    "@type": "message",
                    "id": n << 20,
                    "chat_id": CHAT,
                    "date": t,
                    "sender_id": {"@type": "messageSenderUser", "user_id": 1},
                    "content": {
                        "@type": "messageText",
                        "text": {"text": f"made-up message {n} " + "words " * rng.randint(3, 60), "entities": []},
                    },
                },
                "history",
            )
        db.commit()
        box = ids.container_of(db, CHAT)
        db.close()
        handler = type("H", (viewer.Handler,), {"archive_path": archive.path()})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.listening = live.start()  # the pages' event stream, as serve runs it (D262)
        port = free_port()
        cls.edge = subprocess.Popen(
            [
                str(EDGE),
                "--headless=new",
                "--disable-gpu",
                f"--user-data-dir={cls.tmp.name}/edge",
                "--no-first-run",
                f"--remote-debugging-port={port}",
                "--window-size=1366,720",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pages = []
        for _ in range(100):
            try:
                pages = [
                    p
                    for p in json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json").read())
                    if p.get("type") == "page"
                ]
                if pages:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        cls.cdp = Cdp(pages[0]["webSocketDebuggerUrl"])
        cls.cdp.call("Page.navigate", url=f"http://127.0.0.1:{cls.server.server_address[1]}/chat/{box}")
        for _ in range(50):
            if cls.cdp.js("document.querySelectorAll('#messages [data-day]').length"):
                break
            time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.cdp.close()
        cls.edge.kill()
        cls.edge.wait(10)
        live.stop(cls.listening)
        cls.server.shutdown()
        cls.server.server_close()
        config.OUTPUT_DIR, config.DATA_DIR = cls.saved
        cls.tmp.cleanup()

    def test_a_chosen_day_then_scrolling_up_never_jumps_back(self):
        cdp = self.cdp
        ticks = cdp.js("""[...document.querySelectorAll('#rail .rail-tick')].map(t => {
            const r = t.getBoundingClientRect(); return [t.dataset.start, r.top, r.height]; })""")
        self.assertLessEqual(len(ticks), viewer.RAIL_MAX_TICKS)
        self.assertGreaterEqual(min(h for _, _, h in ticks), 10)  # big enough to hit (6 px were not)
        start, top, height = ticks[len(ticks) // 3]
        x, y = cdp.js("innerWidth") - 20, top + height / 2
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            cdp.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        time.sleep(1)
        days = [cdp.js(STATE)]
        self.assertLessEqual(days[0][:7], start[:4] + "-12")  # the chosen period's messages are shown
        for _ in range(40):  # up through older pages landing above
            cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=600, y=400, deltaX=0, deltaY=-300)
            time.sleep(0.2)
            days.append(cdp.js(STATE))
        self.assertGreater(cdp.js("document.querySelectorAll('#messages [data-day]').length"), 50)  # pages loaded
        jumps = [(a, b) for a, b in pairwise(days) if a and b and b > a]
        self.assertEqual(jumps, [], "scrolling up, the day read went forward: the view jumped back")

    def test_the_settings_address_follows_the_scroll_and_leads_back(self):
        """The user: "when i scroll setting url should update automatically", "each section and subsection should
        be navigable": the setting read is in the address, the page's top has none, and an address of a setting in
        a folded section opens it and shows the setting."""
        cdp = self.cdp
        page = f"http://127.0.0.1:{self.server.server_address[1]}/settings"
        cdp.call("Page.navigate", url=page)
        root = "document.querySelector('kept-settings').shadowRoot"
        for _ in range(150):
            if cdp.js("!!document.querySelector('kept-settings')?.shadowRoot?.querySelector('section.card .setting')"):
                break
            time.sleep(0.2)
        plain = cdp.js(f"[...{root}.querySelectorAll('section.card[id] > .setting')].map(s => s.id)")
        self.assertGreater(len(plain), 4)
        aim = plain[len(plain) // 2]
        # at the view's top, under the bar: the setting read
        cdp.js(f"window.scrollBy(0, {root}.getElementById('{aim}').getBoundingClientRect().top - 70)")
        time.sleep(0.6)
        hash_ = cdp.js("location.hash")
        self.assertTrue(hash_.startswith("#s-"), hash_)
        section = cdp.js(f"{root}.getElementById('{aim}').closest('section').id")
        self.assertEqual(cdp.js(f"{root}.querySelector('nav a.section.current').getAttribute('href')"), f"#{section}")
        self.assertIn(hash_[1:], cdp.js(f"[...{root}.querySelectorAll('nav a.sub')].map(a => a.hash.slice(1))"))
        cdp.js("window.scrollTo(0, 0)")
        time.sleep(0.6)
        self.assertEqual(cdp.js("location.hash"), "")
        folded = cdp.js(f"{root}.querySelector('details.card[id]:not([open]) .setting')?.id")
        self.assertTrue(folded, "no advanced section folded")
        cdp.call("Page.navigate", url=f"{page}?opened=1#{folded}")  # a fresh load, not a hash change
        for _ in range(150):
            if cdp.js(f"!!document.querySelector('kept-settings')?.shadowRoot?.getElementById('{folded}')"):
                break
            time.sleep(0.2)
        time.sleep(1.5)  # the glide there
        top = cdp.js(f"{root}.getElementById('{folded}').getBoundingClientRect().top")
        self.assertTrue(0 < top < cdp.js("innerHeight") / 2, top)  # under the bar, near the top
        self.assertTrue(cdp.js(f"{root}.getElementById('{folded}').closest('details').open"))
        self.assertEqual(cdp.js("location.hash"), f"#{folded}")  # the place opened stays in the address
        here = cdp.js(f"[...{root}.querySelectorAll('nav a.sub.here')].map(a => a.hash.slice(1))")
        self.assertEqual(here, [folded])  # its section's settings listed beside, it lit

    def test_a_file_not_here_is_downloaded_from_its_card(self):  # download on demand (30-TODO)
        from unittest import mock

        from kept.runs import jobs

        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (9, 'channel', 'A made-up channel of pictures', '[]', '{}', 'now')")
        photo = {"@type": "photo", "sizes": [{"@type": "photoSize", "width": 800, "height": 600,
                 "photo": {"@type": "file", "id": 5, "size": 4096, "remote": {"unique_id": "PIC"}}}]}  # fmt: skip
        raw_messages.record(
            db,
            {"@type": "message", "id": 1 << 20, "chat_id": 9, "date": 1735689600,
             "sender_id": {"@type": "messageSenderChat", "chat_id": 9},
             "content": {"@type": "messagePhoto", "photo": photo, "caption": {"text": "", "entities": []}}},
            "history",
        )  # fmt: skip
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "updated_at) VALUES (9, ?, 'PIC', 'photo', 4096, 'image/jpeg', 5, 'pending', 'now')",
            (1 << 20,),
        )
        db.commit()
        box = ids.container_of(db, 9)
        cdp = self.cdp
        try:
            with mock.patch.object(jobs, "submit", return_value={"run": 77}) as submit:
                cdp.call("Page.navigate", url=f"http://127.0.0.1:{self.server.server_address[1]}/chat/{box}")
                button = "document.querySelector('kept-message .download-now')"
                for _ in range(100):
                    if cdp.js(f"!!{button}"):
                        break
                    time.sleep(0.2)
                self.assertIn(
                    "not downloaded", cdp.js("document.querySelector('kept-message .missing')?.textContent || ''")
                )
                cdp.js(f"{button}.click()")
                for _ in range(50):
                    if submit.called:
                        break
                    time.sleep(0.1)
                time.sleep(0.3)
                said = cdp.js(f"{button}.textContent")
        finally:  # off the main page again: the tests of its lists count one chat
            from kept.store import chat_settings

            chat_settings.change(db, 9, "kept", False)
            db.commit()
            db.close()
        self.assertEqual(submit.call_args.args[1:], ("download", {"files": [f"9:{1 << 20}:PIC"]}))
        self.assertEqual(said, "downloading now…")

    def test_the_eye_hides_a_chat_not_in_kept_yet_too(self):
        """The user, on ★ chats saying "not in kept yet · Keep": "хочу прятать нескачанные чаты тоже". Its eye takes
        its ★ off and it leaves the page (D151: Hidden chats lists the chats in kept), All your chats still has it."""
        from kept.store import chat_settings

        db = archive.connect()
        db.execute("INSERT INTO chats VALUES (8, 'channel', 'A made-up channel', '[]', '{}', 'now')")
        chat_settings.star(db, 8, True)
        db.commit()
        cdp = self.cdp
        try:
            cdp.call("Page.navigate", url=f"http://127.0.0.1:{self.server.server_address[1]}/")
            row = "document.querySelector('kept-home .home-row.not-yet[data-row=\"8\"]')"
            for _ in range(100):
                if cdp.js(f"!!{row}?.querySelector('.eye')"):
                    break
                time.sleep(0.2)
            self.assertTrue(cdp.js(f"!!{row}?.querySelector('.eye')"))
            cdp.js(f"{row}.querySelector('.eye').click()")
            time.sleep(0.8)
            self.assertFalse(cdp.js(f"!!{row}"))  # off the page
            self.assertIn("left this page", cdp.js("document.querySelector('kept-home .home-note')?.textContent || ''"))
            self.assertFalse(chat_settings.values(db, 8)["favourite"])
        finally:
            db.close()  # chat 8 stays, unstarred and not in kept: on no list of the main page

    def test_the_eye_hides_a_chat_and_shows_it_again(self):
        """The user: "dragging isn't convenient. we need some kind of icon to quickly hide reveal chats", and the
        count beside Hidden chats did not follow: one click moves the row across, the count with it."""
        cdp = self.cdp
        cdp.call("Page.navigate", url=f"http://127.0.0.1:{self.server.server_address[1]}/")
        for _ in range(100):
            if cdp.js("!!document.querySelector('kept-home .chats a[data-row] .eye')"):
                break
            time.sleep(0.2)
        toggle = "document.querySelector('kept-home [data-row] .eye').click()"
        hidden = "document.querySelector('kept-home .hidden-toggle')?.textContent.trim() || ''"
        self.assertEqual(cdp.js(hidden), "")  # none hidden yet: no Hidden chats at all
        cdp.js(toggle)
        time.sleep(0.5)
        self.assertIn("Hidden chats (1)", cdp.js(hidden))
        self.assertTrue(cdp.js("!!document.querySelector('kept-home .no-stars')"))  # the ★ list empty now
        cdp.js("document.querySelector('kept-home .hidden-toggle').click()")  # unfold, then show it again
        time.sleep(0.3)
        cdp.js(toggle)
        time.sleep(0.5)
        self.assertEqual(cdp.js(hidden), "")
        self.assertEqual(
            cdp.js("document.querySelectorAll('kept-home .chats a[data-row]:not(.hidden-chat)').length"), 1
        )

    def test_the_main_page_follows_a_chat_hidden_elsewhere(self):
        """The user, after dragging a chat into Hidden chats: "the archived isn't increased", then "похоже счетчикам
        тоже нужна шина событий": a chat hidden by another page or a command, the open page's count follows, no reload."""
        cdp, base = self.cdp, f"http://127.0.0.1:{self.server.server_address[1]}"
        cdp.call("Page.navigate", url=base + "/")
        for _ in range(100):
            if cdp.js("!!document.querySelector('kept-home .chats a[data-row]')"):
                break
            time.sleep(0.2)
        cdp.js("window.notReloaded = true")
        hidden = "document.querySelector('kept-home .hidden-toggle')?.textContent.trim() || ''"

        def star(on: bool) -> None:  # as another tab does
            request = urllib.request.Request(
                base + "/api/home/star",
                data=json.dumps({"chat_id": CHAT, "on": on}).encode(),
                headers={"Content-Type": "application/json", "X-Token": viewer.WRITE_TOKEN},
                method="POST",
            )
            urllib.request.urlopen(request).read()

        def shown(expected: str) -> str:
            for _ in range(50):
                if (said := cdp.js(hidden)) == expected or expected and expected in said:
                    return said
                time.sleep(0.1)
            return cdp.js(hidden)

        self.assertEqual(shown(""), "")
        star(False)
        try:
            self.assertIn("Hidden chats (1)", shown("Hidden chats (1)"))
        finally:
            star(True)
        self.assertEqual(shown(""), "")
        self.assertTrue(cdp.js("window.notReloaded === true"))  # the same page, its counts followed

    def test_the_timeline_keeps_a_bounded_list_and_finds_its_way_back(self):  # it kept every card (2026-12-17)
        cdp = self.cdp
        cdp.call("Page.navigate", url=f"http://127.0.0.1:{self.server.server_address[1]}/all")
        for _ in range(150):  # 10 s was too short on a busy CI runner (2026-12-30): its first page not there yet
            if cdp.js("document.querySelectorAll('#messages [data-day]').length"):
                break
            time.sleep(0.2)
        newest = cdp.js(STATE)
        self.assertTrue(newest, "the Timeline's first page did not load in 30 s")
        most = 0
        for _ in range(70):  # up through many pages
            cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=600, y=400, deltaX=0, deltaY=-1500)
            time.sleep(0.15)
            most = max(most, cdp.js("document.querySelectorAll('#messages > *').length"))
        far = cdp.js(STATE)
        self.assertLess(far, newest)  # went back in time
        self.assertLessEqual(most, 300 + 60)  # the far end dropped, a page at a time
        self.assertTrue(cdp.js("[...document.querySelectorAll('.sentinel')].at(-1).dataset.href"))  # newest: to load
        days = [far]
        for _ in range(140):  # and down again, to the newest
            cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=600, y=400, deltaX=0, deltaY=1500)
            time.sleep(0.15)
            days.append(cdp.js(STATE))
            if cdp.js("document.documentElement.scrollHeight - innerHeight - scrollY") < 5 and cdp.js(
                "!document.querySelector('.sentinel:not([hidden])')?.dataset.href"
            ):
                break
        backwards = [(a, b) for a, b in pairwise(days) if a and b and b < a]
        self.assertEqual(backwards, [], "scrolling down, the day read went back")
        self.assertEqual(days[-1][:7], newest[:7])  # the dropped pages came back


if __name__ == "__main__":
    unittest.main()
