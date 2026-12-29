"""llama-server shared (D237's plan, step 2): one process per model in kept's process, used by every step that asks
for that model (text in pictures reads pictures with it, translation sends it texts), started by the first user and
stopped when the last one lets go.

A server listens on 127.0.0.1 at a random port with a random key, its web page off, offline; its model loaded once.
`Spec` says which model and how (weights, the vision projector, the context); two users asking for the same spec get
the same server. The graphics card's lease knows (steps/gpu.py, `Need.model`): a second user of a model already loaded
in this process needs no more of the card's memory.
"""

import json
import logging
import secrets
import socket
import subprocess
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kept.core import config

log = logging.getLogger("kept.llama")

SERVER = config.LLAMA_DIR / "llama-server.exe"
READY_SECONDS = 300  # loading a model takes seconds to a minute; a server not ready in five has failed


@dataclass(frozen=True)
class Spec:
    """One model as a server runs it: two users with the same spec share the process."""

    title: str  # for people: "Qwen3.5-4B"
    weights: Path
    projector: Path | None = None  # the vision projector: pictures besides text
    context: int = 4096  # tokens a request may take, the question and its answer together
    image_tokens: int = 0  # a picture's tokens at most (0: the server's default)

    @property
    def model(self) -> str:
        """Its identity for the card's lease: the same weights in this process are loaded once."""
        return str(self.weights.resolve())


class Server:
    """One llama-server process; `users` counts who holds it (acquire, release)."""

    def __init__(self, spec: Spec) -> None:
        self.spec = spec
        self.users = 0
        self.process: subprocess.Popen[bytes] | None = None
        self.base = self.key = ""
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never a proxy
        self._guard = threading.Lock()

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def ensure(self) -> None:
        """Started, and ready to answer; started again when it stopped meanwhile."""
        with self._guard:
            if not self.running():
                self._start()

    def _start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.key = secrets.token_urlsafe(16)
        spec = self.spec
        command = [str(SERVER), "-m", str(spec.weights)]
        if spec.projector is not None:
            command += ["--mmproj", str(spec.projector)]
        command += ["--host", "127.0.0.1", "--port", str(port), "--api-key", self.key, "--no-webui", "--offline",
                    "--jinja", "-c", str(spec.context)]  # fmt: skip
        if spec.image_tokens:
            command += ["--image-max-tokens", str(spec.image_tokens)]
        command += ["--chat-template-kwargs", json.dumps({"enable_thinking": False})]
        self.process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.base = f"http://127.0.0.1:{port}"
        started = time.monotonic()
        while time.monotonic() - started < READY_SECONDS:
            if self.process.poll() is not None:
                raise RuntimeError(f"{spec.title}: llama-server stopped while loading the model")
            try:
                self.opener.open(self._request("/health"), timeout=2)
                log.info("llama: %s loaded in %.0f s", spec.title, time.monotonic() - started)
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError(f"{spec.title}: llama-server did not get ready in {READY_SECONDS // 60} minutes")

    def _request(self, path: str, body: dict[str, Any] | None = None) -> urllib.request.Request:
        headers = {"Authorization": f"Bearer {self.key}"}
        if body is None:
            return urllib.request.Request(self.base + path, headers=headers)
        headers["Content-Type"] = "application/json"
        return urllib.request.Request(self.base + path, json.dumps(body).encode("utf-8"), headers)

    def chat(self, messages: list[dict[str, Any]], max_tokens: int, timeout: float = 600.0, **extra: Any) -> str:
        """One answer to a chat, whole (not streamed): a text-only request (translation). Thinking is off."""
        self.ensure()
        body = {"messages": messages, "max_tokens": max_tokens, "temperature": 0.2, "stream": False, **extra}
        with self.opener.open(self._request("/v1/chat/completions", body), timeout=timeout) as answer:
            found = json.loads(answer.read().decode("utf-8"))
        return ((found.get("choices") or [{}])[0].get("message") or {}).get("content") or ""

    def stop(self) -> None:
        with self._guard:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(30)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            self.process = None


_POOL: dict[Spec, Server] = {}
_POOL_GUARD = threading.Lock()


def acquire(spec: Spec) -> Server:
    """The server for a spec, shared: made (not started) for its first user; `release` when done with it."""
    with _POOL_GUARD:
        server = _POOL.get(spec)
        if server is None:
            server = _POOL[spec] = Server(spec)
        server.users += 1
        return server


def release(server: Server) -> None:
    """A user done with it: the last one stops the process (its model leaves the card's memory)."""
    with _POOL_GUARD:
        server.users = max(0, server.users - 1)
        if server.users:
            return
        _POOL.pop(server.spec, None)
    server.stop()


def loaded(spec: Spec) -> bool:
    """Whether a server for this spec runs in this process now."""
    with _POOL_GUARD:
        server = _POOL.get(spec)
    return server is not None and server.running()
