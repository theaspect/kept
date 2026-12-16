"""Proxies (D058): one for Telegram (TDLib's own: SOCKS5, HTTP CONNECT or MTProto), one for our requests to outside
sites (FxEmbed, X's video server: the Windows / environment proxy, none, or a given HTTP proxy).

A proxy's password (SOCKS5, HTTP) or an MTProto proxy's secret lives in the vault (`kept telegram proxy-secret`),
never in the settings. TDLib keeps its proxy list in its own encrypted database; `apply` makes that list match the
settings at every session start, before login, so every connection goes through it.
"""

import logging
import socket
import struct
import urllib.request
from typing import Any

from kept.sources.telegram.tdjson import TdClient, TdError

log = logging.getLogger("kept.proxy")

KINDS = ("none", "socks5", "http", "mtproto")
# A Telegram data centre (DC 2) for the reachability check: a TCP connection through the proxy, no data sent
TELEGRAM_DC = ("149.154.167.51", 443)


def telegram_proxy(rules, secret: str = "") -> dict[str, Any] | None:
    """TDLib's `proxy` object for the settings, or None when Telegram connects directly."""
    if rules.telegram == "none":
        return None
    if not rules.telegram_host or not 0 < rules.telegram_port < 65536:
        raise ValueError("the Telegram proxy needs a host and a port")
    if rules.telegram == "socks5":
        kind = {"@type": "proxyTypeSocks5", "username": rules.telegram_user, "password": secret}
    elif rules.telegram == "http":
        kind = {"@type": "proxyTypeHttp", "username": rules.telegram_user, "password": secret, "http_only": False}
    elif rules.telegram == "mtproto":
        if not secret:
            raise ValueError("an MTProto proxy needs its secret: kept telegram proxy-secret")
        kind = {"@type": "proxyTypeMtproto", "secret": secret}
    else:
        raise ValueError(f"unknown proxy kind {rules.telegram!r} (known: {', '.join(KINDS)})")
    return {"@type": "proxy", "server": rules.telegram_host, "port": rules.telegram_port, "type": kind}


def describe(rules) -> str:
    """'SOCKS5 127.0.0.1:1080' or 'none (direct)', for logs and the settings page; never the password."""
    if rules.telegram == "none":
        return "none (direct)"
    who = f"{rules.telegram_user}@" if rules.telegram_user else ""
    return f"{rules.telegram.upper() if rules.telegram != 'mtproto' else 'MTProto'} {who}{rules.telegram_host}:{rules.telegram_port}"


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (a.get("server"), a.get("port"), a.get("type")) == (b.get("server"), b.get("port"), b.get("type"))


def apply(td: TdClient, rules, secret: str = "") -> None:
    """Make TDLib's enabled proxy match the settings: enable the matching entry (added if missing), or disable any
    proxy for a direct connection. Called right after setTdlibParameters, before anything goes to Telegram."""
    wanted = telegram_proxy(rules, secret)
    try:
        added = td.request({"@type": "getProxies"}).get("proxies") or []
    except TdError as e:
        log.warning("Telegram proxy: could not read TDLib's list: %s", e.message)
        added = []
    if wanted is None:
        if any(p.get("is_enabled") for p in added):
            td.request({"@type": "disableProxy"})
            log.info("Telegram: proxy turned off, connecting directly")
        return
    match = next((p for p in added if _same(p.get("proxy") or {}, wanted)), None)
    if match is None:
        td.request({"@type": "addProxy", "proxy": wanted, "enable": True, "comment": "Kept settings"})
    elif not match.get("is_enabled"):
        td.request({"@type": "enableProxy", "proxy_id": match["id"]})
    log.info("Telegram: through the proxy %s", describe(rules))


def _socks5_connect(sock: socket.socket, host: str, port: int, user: str, password: str) -> None:
    methods = b"\x00\x02" if user else b"\x00"
    sock.sendall(b"\x05" + bytes([len(methods)]) + methods)
    answer = sock.recv(2)
    if len(answer) < 2 or answer[0] != 5 or answer[1] == 0xFF:
        raise OSError("not a SOCKS5 proxy, or it accepts none of our login methods")
    if answer[1] == 2:
        name, word = user.encode(), password.encode()
        sock.sendall(b"\x01" + bytes([len(name)]) + name + bytes([len(word)]) + word)
        if sock.recv(2)[1:2] != b"\x00":
            raise OSError("the SOCKS5 proxy refused the user name or password")
    sock.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(host) + struct.pack(">H", port))
    reply = sock.recv(10)
    if len(reply) < 2 or reply[1] != 0:
        raise OSError(f"the SOCKS5 proxy could not reach {host}:{port} (code {reply[1] if len(reply) > 1 else '?'})")


def _http_connect(sock: socket.socket, host: str, port: int) -> None:
    sock.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
    status = sock.recv(256).split(b"\r\n", 1)[0].decode("latin-1")
    if " 200" not in status:
        raise OSError(f"the HTTP proxy answered {status or 'nothing'} to CONNECT")


def check_telegram(rules, secret: str = "", timeout: float = 15) -> str:
    """Whether Telegram is reachable the configured way: a TCP connection to a Telegram data centre through the
    proxy (an MTProto proxy: to the proxy itself). Returns what was checked; raises OSError or ValueError."""
    if rules.telegram == "none":
        with socket.create_connection(TELEGRAM_DC, timeout):
            return "Telegram's servers answer directly"
    telegram_proxy(rules, secret)  # the settings make a proxy at all
    with socket.create_connection((rules.telegram_host, rules.telegram_port), timeout) as sock:
        sock.settimeout(timeout)
        if rules.telegram == "socks5":
            _socks5_connect(sock, *TELEGRAM_DC, rules.telegram_user, secret)
            return f"Telegram's servers answer through {describe(rules)}"
        if rules.telegram == "http":
            _http_connect(sock, *TELEGRAM_DC)
            return f"Telegram's servers answer through {describe(rules)}"
        return f"the MTProto proxy {rules.telegram_host}:{rules.telegram_port} answers"


def web_handler(rules) -> urllib.request.ProxyHandler:
    """The proxy for our own requests to outside sites: Windows' and the environment's (`system`, urllib's own
    lookup: HTTPS_PROXY, NO_PROXY, Internet Settings), none, or the given HTTP proxy."""
    if rules.web == "none":
        return urllib.request.ProxyHandler({})
    if rules.web == "http":
        if not rules.web_url:
            raise ValueError("the web proxy needs an address, e.g. http://127.0.0.1:8118")
        return urllib.request.ProxyHandler({"http": rules.web_url, "https": rules.web_url})
    return urllib.request.ProxyHandler()


def describe_web(rules) -> str:
    if rules.web == "none":
        return "none (direct)"
    if rules.web == "http":
        return rules.web_url
    found = urllib.request.getproxies()
    return f"Windows / environment: {found.get('https') or found.get('http') or 'none set'}"
