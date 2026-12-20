"""The run files: what a running serve and its key agent leave for the other processes to find them (their process,
address and token, readable by this user only), in the data folder each serves: the agent's beside the secret store
it holds (shared by both environments), serve's beside its environment's data. Serve's lets `kept stop` ask it to stop, as the tray icon's Stop serve and Settings > Stop kept do (D160)."""

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

from kept.core import config, processes


def write_private(path: Path, data: dict[str, Any]) -> None:
    """The file written whole (never half), readable by this user only (mode 600; on Windows, the profile's)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump(data, out)
    os.replace(temp, path)


def remove_own(path: Path, pid: int | None = None) -> None:
    """The file removed if this process (or `pid`, a child ended from outside) wrote it: a second serve, refused its
    port, leaves the first one's."""
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("pid") == (pid or os.getpid()):
            path.unlink()
    except (OSError, ValueError):
        pass


def serve() -> dict[str, Any] | None:
    """The running serve's file (pid, url, token), or None when no serve runs."""
    try:
        found = json.loads(config.serve_info().read_text(encoding="utf-8"))
        return found if processes.running(int(found["pid"])) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ask_serve(found: dict[str, Any], method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """One request to the running serve, as its page makes it (its write token; this PC, never through a proxy)."""
    request = urllib.request.Request(found["url"].rstrip("/") + path, method=method,
                                     data=json.dumps(body).encode("utf-8") if body is not None else None,
                                     headers={"X-Token": found["token"], "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=10) as answer:
        return json.loads(answer.read())
