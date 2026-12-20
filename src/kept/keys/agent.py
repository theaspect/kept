"""The key agent (Q73, D072): a child process of `kept serve` that keeps the open secret store, so one unlock serves
the viewer, scheduled jobs and terminal commands, on Windows, Linux and in Docker alike.

`serve` starts it with a fresh random token; it listens on 127.0.0.1 (a port the system picks) and writes its address
and token to a file only the user can read, in the data folder whose secret store it holds (config.agent_info():
rebuildable/run/agent.json, mode 600), never with the program; a viewer of another data folder has its own (D160).
It ends when `serve` ends (it checks its parent every WATCH seconds) and removes the file.

Protocol: one JSON line per connection, `{"token", "op", ...}`, answered by one JSON line. It never hands out the
master key: only a named secret (`get`), each one logged with who asked. Everything else the store does (create,
unlock by any of its ways, lock, put, remove, add or remove a way in) runs here, so the key lives in this process only,
in memory locked out of the page file and wiped on lock (vault._KeyCell). Python and not C: 20-KEY-STORAGE (Q76).
"""

import base64
import hmac
import json
import logging
import os
import secrets
import socket
import socketserver
import sys
import threading
import time
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from kept.core import config, runfiles
from kept.keys import vault

if TYPE_CHECKING:  # imported where the agent starts, as before
    import subprocess

log = logging.getLogger("kept.agent")
WATCH = 2.0


def info_path() -> Path:
    return config.agent_info()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# What each change to the store is called in the log (D124: every action logged, however fast; never a value)
LOGGED = {
    "create": "created",
    "unlock": "unlocked",
    "lock": "locked",
    "put": "secret {name} stored",
    "remove": "secret {name} removed",
    "add_unlocker": "a way in ({kind}) added",
    "remove_unlocker": "a way in removed",
}


def dispatch(store: vault.Vault, request: dict[str, Any]) -> Any:
    """One operation on the store held here."""
    op = request.get("op")
    if op in LOGGED:
        what = LOGGED[op].format(name=request.get("name", "?"), kind=request.get("kind", "?"))
        log.info("agent: secret store %s, asked by %s", what, request.get("who") or "an unnamed caller")
    if op == "status":
        return store.status()
    if op == "is_open":
        return store.is_open()
    if op == "create":
        store.create(request["unlock"], request.get("passphrase"), request.get("label", ""), request.get("recovery"))
        return True
    if op == "unlock":
        prf = request.get("prf")
        store.unlock(
            request.get("passphrase"),
            kind=request.get("kind"),
            prf=base64.b64decode(prf) if prf else None,
            unlocker=request.get("unlocker"),
        )
        return True
    if op == "lock":
        store.lock()
        return True
    if op == "get":
        value = store.get(request["name"])
        log.info("agent: secret %s handed to %s", request["name"], request.get("who") or "an unnamed caller")
        return _b64(value)
    if op == "put":
        store.put(
            request["name"],
            base64.b64decode(request["value"]),
            request.get("kind", "other"),
            request.get("account", ""),
        )
        return True
    if op == "remove":
        return store.remove(request["name"])
    if op == "add_unlocker":
        return store.add_unlocker(
            request["kind"], request.get("passphrase"), request.get("label", ""), request.get("passkey")
        )
    if op == "remove_unlocker":
        store.remove_unlocker(request["id"])
        return True
    raise vault.VaultError(f"unknown operation {op!r}")


class _Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        server = cast("_Server", self.server)  # the only server this handler serves
        try:
            request = json.loads(self.rfile.readline(1 << 22) or b"{}")
            if not hmac.compare_digest(str(request.get("token", "")), server.token):
                answer = {"error": "not allowed"}
            else:
                answer = {"result": dispatch(server.store, request)}
        except vault.Locked as e:
            answer = {"error": str(e), "locked": True}
        except vault.VaultError as e:
            answer = {"error": str(e)}
        except Exception as e:  # never the request's content in the log: it may hold a secret
            log.warning("agent: a request failed: %s", type(e).__name__)
            answer = {"error": f"{type(e).__name__}: {e}"}
        self.wfile.write(json.dumps(answer).encode("utf-8") + b"\n")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False
    token: str  # set by make_server
    store: vault.Vault


def _alive(pid: int) -> bool:
    from kept.core import processes

    return processes.running(pid)


def make_server(store: vault.Vault | None = None) -> _Server:
    """The agent's listener on 127.0.0.1 (a port the system picks), with a fresh token and its own store."""
    server = _Server(("127.0.0.1", 0), _Handler)
    server.token = secrets.token_urlsafe(32)
    server.store = store or vault.Vault()
    return server


def _harden() -> None:
    """On Linux, no other process of this user may attach to the agent or read its memory, and it leaves no core
    dump (PR_SET_DUMPABLE 0). Windows has no such switch for a user's own processes."""
    if not sys.platform.startswith("linux"):
        return
    import ctypes

    try:
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE = 4
    except (OSError, AttributeError):
        log.warning("agent: could not turn off attaching and core dumps")


def run(parent_pid: int | None = None) -> int:
    """The agent's process: serve until the parent (`serve`) is gone. Ctrl+C in serve's console stops serve, and
    the agent follows within WATCH seconds; it never runs on its own."""
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _harden()
    server = make_server()
    path = info_path()
    runfiles.write_private(path, {"pid": os.getpid(), "port": server.server_address[1], "token": server.token})

    def watch() -> None:
        while parent_pid and _alive(parent_pid):
            time.sleep(WATCH)
        server.shutdown()

    threading.Thread(target=watch, name="agent-watch", daemon=True).start()
    log.info(
        "agent: listening on 127.0.0.1:%d for serve (process %s); key memory %s",
        server.server_address[1],
        parent_pid,
        "locked" if server.store._key.pinned else "not locked (the system refused)",
    )
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        server.store.lock()
        runfiles.remove_own(path)
        log.info("agent: stopped")
    return 0


# ---------------------------------------------------------------- the other side: asking the agent


class AgentClient:
    """The secret store as the agent holds it: the same calls as vault.Vault, answered by the agent."""

    def __init__(self, port: int, token: str, who: str = "") -> None:
        self.port, self.token, self.who = port, token, who

    def _ask(self, op: str, **fields: Any) -> Any:
        with socket.create_connection(("127.0.0.1", self.port), timeout=120) as conn:
            conn.sendall(json.dumps({"token": self.token, "op": op, "who": self.who, **fields}).encode("utf-8") + b"\n")
            reply = b""
            while not reply.endswith(b"\n"):
                chunk = conn.recv(1 << 16)
                if not chunk:
                    break
                reply += chunk
        answer = json.loads(reply or b"{}")
        if "error" in answer:
            raise (vault.Locked if answer.get("locked") else vault.VaultError)(answer["error"])
        return answer.get("result")

    @staticmethod
    def exists() -> bool:
        return vault.Vault.exists()

    def status(self) -> dict[str, Any]:
        return self._ask("status")

    def is_open(self) -> bool:
        return bool(self._ask("is_open"))

    def create(self, unlock: str, passphrase: str | None = None, label: str = "", recovery: str | None = None) -> None:
        self._ask("create", unlock=unlock, passphrase=passphrase, label=label, recovery=recovery)

    def unlock(
        self,
        passphrase: str | None = None,
        kind: str | None = None,
        prf: bytes | None = None,
        unlocker: str | None = None,
    ) -> None:
        self._ask("unlock", passphrase=passphrase, kind=kind, prf=_b64(prf) if prf else None, unlocker=unlocker)

    def lock(self) -> None:
        self._ask("lock")

    def get(self, name: str) -> bytes:
        return base64.b64decode(self._ask("get", name=name))

    def put(self, name: str, value: str | bytes, kind: str = "other", account: str = "") -> None:
        raw = value.encode("utf-8") if isinstance(value, str) else value
        self._ask("put", name=name, value=_b64(raw), kind=kind, account=account)

    def remove(self, name: str) -> bool:
        return bool(self._ask("remove", name=name))

    def add_unlocker(
        self, kind: str, passphrase: str | None = None, label: str = "", passkey: dict[str, Any] | None = None
    ) -> str:
        return self._ask("add_unlocker", kind=kind, passphrase=passphrase, label=label, passkey=passkey)

    def remove_unlocker(self, unlocker: str) -> None:
        self._ask("remove_unlocker", id=unlocker)

    def temp_file(self, name: str, suffix: str = ".txt") -> AbstractContextManager[Path]:
        return vault.temp_file(self, name, suffix)


def client(who: str = "") -> AgentClient | None:
    """The running agent, or None (no `serve`, or it stopped)."""
    try:
        info = json.loads(info_path().read_text(encoding="utf-8"))
        found = AgentClient(int(info["port"]), str(info["token"]), who)
        found._ask("is_open")
        return found
    except (OSError, ValueError, KeyError, vault.VaultError):
        return None


def start(
    ready_within: float = 15.0,
) -> "tuple[subprocess.Popen[bytes], AgentClient] | tuple[None, None]":
    """Start the agent as `serve`'s child: (the process, a client), or (None, None) when it did not come up (serve
    then keeps the store in its own process, as before)."""
    import subprocess

    from kept.core import config

    environment = {**os.environ, "PYTHONPATH": str(config.PACKAGE_PARENT)}
    child = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "kept", "agent", "--parent", str(os.getpid())],
        cwd=str(config.ROOT),
        env=environment,
    )  # serve's console: Windows Hello's prompt shows
    began = time.monotonic()
    while time.monotonic() - began < ready_within and child.poll() is None:
        try:
            info = json.loads(info_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
        if info.get("pid") == child.pid:
            found = client("serve")
            if found is not None:
                return child, found
        time.sleep(0.1)
    stop(child)
    return None, None


def stop(child: "subprocess.Popen[bytes] | None") -> None:
    if child is None or child.poll() is not None:
        return
    child.terminate()  # on Windows at once: its own clean-up does not run, so its file goes here
    try:
        child.wait(10)
    except Exception:
        child.kill()
    runfiles.remove_own(info_path(), child.pid)
