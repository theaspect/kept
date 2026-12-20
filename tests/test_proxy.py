"""Proxies (D058): TDLib's proxy list made to match the settings, the web proxy, and the settings' checks."""

import sys
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import proxy, settings
from kept.core.settings import ProxySettings
from kept.sources.telegram import session


class FakeTd:
    def __init__(self, proxies=None):
        self.proxies = proxies or []
        self.calls = []

    def request(self, request, timeout=120.0, expected_errors=frozenset()):
        self.calls.append(request)
        kind = request["@type"]
        if kind == "getProxies":
            return {"@type": "addedProxies", "proxies": self.proxies}
        return {"@type": "ok"}


SOCKS = ProxySettings(telegram="socks5", telegram_host="127.0.0.1", telegram_port=1080)


class ProxyTest(unittest.TestCase):
    def test_telegram_proxy_objects(self):
        self.assertIsNone(session.telegram_proxy(ProxySettings()))
        made = session.telegram_proxy(SOCKS, "pw")
        self.assertEqual(
            made,
            {
                "@type": "proxy",
                "server": "127.0.0.1",
                "port": 1080,
                "type": {"@type": "proxyTypeSocks5", "username": "", "password": "pw"},
            },
        )
        with self.assertRaises(ValueError):
            session.telegram_proxy(ProxySettings(telegram="socks5"))  # no host or port
        with self.assertRaises(ValueError):
            session.telegram_proxy(ProxySettings(telegram="mtproto", telegram_host="example.com", telegram_port=443))
        self.assertEqual(proxy.describe(SOCKS), "SOCKS5 127.0.0.1:1080")

    def test_apply_adds_the_proxy_once_then_enables_it(self):
        td = FakeTd()
        session.apply_proxy(td, SOCKS)
        added = [c for c in td.calls if c["@type"] == "addProxy"]
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0]["enable"])
        known = {"id": 3, "is_enabled": False, "proxy": session.telegram_proxy(SOCKS)}
        td = FakeTd([known])
        session.apply_proxy(td, SOCKS)
        self.assertEqual([c["@type"] for c in td.calls], ["getProxies", "enableProxy"])
        self.assertEqual(td.calls[1]["proxy_id"], 3)

    def test_no_proxy_turns_an_enabled_one_off(self):
        td = FakeTd([{"id": 3, "is_enabled": True, "proxy": session.telegram_proxy(SOCKS)}])
        session.apply_proxy(td, ProxySettings())
        self.assertEqual([c["@type"] for c in td.calls], ["getProxies", "disableProxy"])
        td = FakeTd()
        session.apply_proxy(td, ProxySettings())
        self.assertEqual([c["@type"] for c in td.calls], ["getProxies"])  # nothing to turn off

    def test_web_proxy_modes(self):
        self.assertEqual(proxy.web_handler(ProxySettings(web="none")).proxies, {})
        given = proxy.web_handler(ProxySettings(web="http", web_url="http://127.0.0.1:8118"))
        self.assertEqual(given.proxies, {"http": "http://127.0.0.1:8118", "https": "http://127.0.0.1:8118"})
        self.assertIsInstance(proxy.web_handler(ProxySettings()), urllib.request.ProxyHandler)
        with self.assertRaises(ValueError):
            proxy.web_handler(ProxySettings(web="http"))

    def test_settings_parse_and_refuse_unknown_kinds(self):
        parsed = settings.parse({"proxy": {"telegram": "socks5", "telegram_host": "127.0.0.1", "telegram_port": 1080}})
        self.assertEqual(parsed.proxy, SOCKS)
        with self.assertRaises(ValueError):
            settings.parse({"proxy": {"telegram": "vpn"}})


if __name__ == "__main__":
    unittest.main()
