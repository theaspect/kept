"""The checks beside the guide to setting up the other disk (D257), each said in words: what passed, or what failed
and what to do. Run on a click from Settings, Data and models; they read the settings as saved, or the values the
guide is about to save. They never change the NAS or ~/.ssh: a check writes one small file into the folder and
removes it."""

import contextlib
import dataclasses
import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

from kept.store import media, otherdisk

SETUP = "Settings > Media storage"


def _rules(values: dict[str, Any]) -> Any:
    from kept.core import settings

    rules = settings.load().media
    given = {k: str(values[k]).strip() for k in ("elsewhere", "ssh_client", "ssh_host", "ssh_folder") if k in values}
    if "elsewhere" in given:
        given["elsewhere"] = given["elsewhere"].rstrip("\\/")
    return dataclasses.replace(rules, **given)


def _said(ok: bool, said: str, **more: Any) -> dict[str, Any]:
    return {"ok": ok, "said": said, **more}


def reach(folder: str) -> dict[str, Any]:
    """Whether kept can write, read and remove a file in the folder, as the user it runs as."""
    if not folder:
        return _said(False, f"No folder yet: name it in {SETUP}, Stored files on another disk (\\\\NAS\\kept).")
    if not otherdisk.reachable(folder, fresh=True):
        return _said(False, f"{folder} does not answer. Open it once in Explorer, enter the NAS's user and password "
                     "and tick Remember my credentials: kept runs as you and uses them. Check the address, and that "
                     "the NAS is on this network.")  # fmt: skip
    probe = media.files_under(folder) / f".kept-check-{secrets.token_hex(4)}.txt"  # in kept's own folder there
    data = secrets.token_bytes(64)
    try:
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(data)
        back = probe.read_bytes()
    except OSError as e:
        return _said(False, f"{folder} answers, but a file cannot be written there ({e.strerror or e}): give your "
                     "NAS user read and write on the share.")  # fmt: skip
    finally:
        with contextlib.suppress(OSError):
            probe.unlink(missing_ok=True)
    if back != data:
        return _said(False, f"A file written to {folder} came back different: check the NAS's disks.")
    return _said(True, f"kept writes, reads and removes files in {folder}.")


def _ssh(words: list[str]) -> tuple[int, str, str]:
    try:
        done = subprocess.run(words, capture_output=True, text=True, timeout=60, check=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)
    return done.returncode, done.stdout, done.stderr


def ssh(rules: Any) -> dict[str, Any]:
    """Whether the NAS hashes a file of the folder over SSH as kept would, and refuses anything else with that key."""
    client = otherdisk.ssh_client(rules)
    if not client:
        return _said(False, "No SSH program on this PC: turn on Windows' own (Settings > System > Optional features > Add > "
                     f"OpenSSH Client), or name another in {SETUP}, SSH program.")  # fmt: skip
    if not Path(client).is_file():
        return _said(False, f"The SSH program {client} is not there: check {SETUP}, SSH program.")
    if not (rules.ssh_host and rules.ssh_folder):
        return _said(False, f"Name the host (as ~/.ssh/config calls it) and the folder as the NAS sees it in {SETUP}.")
    folder = rules.elsewhere
    reached = reach(folder)
    if not reached["ok"]:
        return reached
    name = f".kept-check-{secrets.token_hex(4)}.txt"
    probe = media.files_under(folder) / name
    within = media.files_under("").as_posix().lstrip("/")
    try:
        probe.write_bytes(secrets.token_bytes(64))
        here = media.hash_of_path(probe)
        base = [client, "-o", "BatchMode=yes", "-o", f"ConnectTimeout={otherdisk.SSH_CONNECT_SECONDS}", rules.ssh_host]
        code, out, err = _ssh([*base, "sha256sum", f"{rules.ssh_folder}/{within}/{name}"])
    finally:
        with contextlib.suppress(OSError):
            probe.unlink(missing_ok=True)
    first = (out.split() or [""])[0]
    if code != 0 or len(first) != 64:
        why = (err or out).strip().splitlines()
        return _said(False, f"The NAS gave no hash: {why[-1] if why else f'ssh ended with {code}'}. "
                     "Check the host in ~/.ssh/config (address, port, user, the key), that SSH is on in the NAS, and "
                     "that the folder is the one the NAS sees.")  # fmt: skip
    if first != here:
        return _said(
            False, f"The NAS hashed {rules.ssh_folder}/{within}/{name} differently: is it the same folder as {folder}?"
        )
    code, out, _ = _ssh([*base, "echo", "kept-check"])
    if code == 0 and "kept-check" in out:
        return _said(True, "The NAS hashes kept's files over SSH. But this key may run anything there: limit it to "
                     "hashing (the guide's script and its authorized_keys line), so a lost laptop cannot do more.",
                     warn=True)  # fmt: skip
    return _said(True, "The NAS hashes kept's files over SSH, and the key refuses anything else.")


def check(step: str, values: dict[str, Any] | None = None) -> dict[str, Any]:
    """One of the guide's checks ("reach", "ssh"), on the saved settings or the values given."""
    rules = _rules(values or {})
    if step == "reach":
        return reach(rules.elsewhere)
    if step == "ssh":
        return ssh(rules)
    return _said(False, f"no such check: {step}")


def windows_ssh() -> str:
    """Windows' own ssh.exe when it is turned on, else ""."""
    path = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
    return str(path) if path.is_file() else ""
