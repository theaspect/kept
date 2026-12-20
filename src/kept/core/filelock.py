"""A small record shared by kept's processes, changed by one at a time: a lock file beside it, taken without blocking
and looked at again after a varied pause until a deadline (D110: every wait ends). Held only to read or write a small
file, never across work."""

import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from kept.core import waiting


@contextmanager
def locked(lock_file: Path, what: str, wait: float = 30.0) -> Generator[None]:
    """Hold `lock_file` (made if missing); TimeoutError after `wait` seconds, naming `what` and the file."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a+b") as handle:
        deadline = time.monotonic() + wait
        while True:
            try:
                handle.seek(0)
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{what} ({lock_file}) stayed locked for {wait:.0f} s") from None
                time.sleep(waiting.jittered(0.05))
        try:
            yield
        finally:
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
