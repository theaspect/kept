"""Stored files on another disk (D256): a NAS or a second drive, named in Settings ("Stored files on another disk").

Each stored file beside the database is in exactly one place, recorded in its media row (`place`: '' here, else the
folder holding it, `\\\\NAS\\kept`), so kept never probes the other disk to find a file. That folder may be away (another
network, the NAS asleep or locked): looked at in a thread with a timeout, as a share that does not answer can hang a
plain look for 20 seconds and more, and the answer kept a minute. While a place is away its files are left out of the
steps' work (pipeline), shown as such on a card, and nothing about them is marked failed or missing.
"""

import logging
import os
import re
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("kept.otherdisk")

REACH_SECONDS = 3.0  # how long a look at the folder may take before it counts as away
KEPT_SECONDS = 60.0  # how long an answer is trusted

_seen: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()


def _look(folder: str) -> bool:
    """Whether the folder answers within REACH_SECONDS (a thread: a stat of an absent share can hang)."""
    found: list[bool] = []
    probe = threading.Thread(target=lambda: found.append(os.path.isdir(folder)), daemon=True, name="elsewhere")
    probe.start()
    probe.join(REACH_SECONDS)
    return bool(found and found[0])


def reachable(folder: str, fresh: bool = False) -> bool:
    """Whether the other disk's folder is there now ('' is this PC: always); kept a minute unless `fresh`."""
    if not folder:
        return True
    now = time.monotonic()
    with _lock:
        seen = _seen.get(folder)
    if seen and not fresh and now - seen[0] < KEPT_SECONDS:
        return seen[1]
    answer = _look(folder)
    with _lock:
        _seen[folder] = (time.monotonic(), answer)
    return answer


def forget() -> None:
    """Every kept answer dropped (a test, a setting changed)."""
    with _lock:
        _seen.clear()


def places(db: sqlite3.Connection) -> list[str]:
    """The other folders holding stored files now (none: every file is here, or no media store at all)."""
    try:
        return [r[0] for r in db.execute("SELECT DISTINCT place FROM media WHERE place != ''")]
    except (sqlite3.OperationalError, AttributeError):  # a step's own database without stored files (a test)
        return []


def away_files(db: sqlite3.Connection) -> set[str]:
    """The stored files (sha256) whose folder is away now: none while every file is here or every folder answers."""
    away = [p for p in places(db) if not reachable(p)]
    if not away:
        return set()
    marks = ",".join("?" * len(away))
    return {r[0] for r in db.execute(f"SELECT sha256 FROM media WHERE place IN ({marks})", away)}


# ---- the check of a file on the other disk itself, over SSH (Q309): its SHA-256 worked out there, only it travels

HEX = re.compile(r"^([0-9a-f]{64})\s+\*?(\S.*)$")
WINDOWS_SSH = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
SSH_CONNECT_SECONDS = 15
SSH_BYTES_PER_SECOND = 20_000_000  # the other machine reads a file at least this fast
SSH_BATCH = 50  # files hashed in one connection by the health check

Runner = Callable[[list[str], float], tuple[int, str, str]]


def _run(words: list[str], timeout: float) -> tuple[int, str, str]:
    done = subprocess.run(words, capture_output=True, text=True, timeout=timeout, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    return done.returncode, done.stdout, done.stderr


def ssh_client(rules: Any) -> str:
    """The ssh program: the setting's, else the `ssh` the PATH finds (the one typing ssh runs: any client does, they
    read the same ~/.ssh), else Windows' own by its path; "" for none."""
    import shutil

    if rules.ssh_client:
        return rules.ssh_client
    return shutil.which("ssh") or (str(WINDOWS_SSH) if WINDOWS_SSH.is_file() else "")


def ssh_ready(rules: Any) -> bool:
    """Whether copies on the other disk can be checked there: a client, the host and the folder as it sees it."""
    return bool(ssh_client(rules) and rules.ssh_host and rules.ssh_folder)


def hashes_over_ssh(rules: Any, files: list[tuple[str, int]], run: Runner | None = None) -> dict[str, str]:
    """relative path -> its SHA-256 worked out on the other machine (`sha256sum` there), for `files` (relative path
    under the folder, size); {} when SSH is not set up or did not answer (the caller reads the files instead)."""
    if not files or not ssh_ready(rules):
        return {}
    words = [ssh_client(rules), "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_CONNECT_SECONDS}", rules.ssh_host,
             "sha256sum", *(f"{rules.ssh_folder}/{rel}" for rel, _ in files)]  # fmt: skip
    seconds = SSH_CONNECT_SECONDS + sum(size for _, size in files) / SSH_BYTES_PER_SECOND + 30
    try:
        code, out, err = (run or _run)(words, seconds)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("other disk: the SSH check did not answer (%s); the files are read instead", e)
        return {}
    found = {}
    prefix = rules.ssh_folder + "/"
    for line in out.splitlines():
        hit = HEX.match(line.strip())
        if hit and hit.group(2).startswith(prefix):
            found[hit.group(2)[len(prefix) :]] = hit.group(1)
    if not found:
        log.warning("other disk: the SSH check gave no hash (%s); the files are read instead",
                    (err or out).strip()[:200] or f"ssh ended with {code}")  # fmt: skip
    return found
