"""The secret store (D063): named secrets for every account and module, on Windows and Linux.

`secrets/vault.json` (git-ignored) holds, per secret, its name, kind, account and sealed value; never a value in plain
text. Values are sealed with `secretbox` (standard library) under one master key, which is never stored. An
**unlocker** makes it: Windows Hello signing the vault's own salt (the TPM; one fingerprint), or a passphrase through
`hashlib.scrypt`. A check value tells a wrong passphrase or a changed Hello key from damage. A long value (a cookie
file) is sealed in numbered chunks, checked for order and completeness when opened.

The viewer keeps the vault open for IDLE_SECONDS after the last use, then forgets the key; nothing writes the key or a
value to a file, a log or a page. Secrets: telegram/<account>/api, proxy/<name>, google/<account>/cookies (yt-dlp),
mail/<account>/password, openrouter/api_key, worker/<name>/token...
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, secretbox

FORMAT = 1
CHUNK = 8000                      # bytes per sealed box (secretbox's limit is 8160)
IDLE_SECONDS = 15 * 60
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}
KINDS = {"telegram-api": "Telegram API keys", "proxy": "proxy password or secret",
         "google-cookies": "Google cookies (yt-dlp)", "mail-password": "mail password", "api-key": "API key",
         "worker-token": "worker token", "other": "other"}
NAME = re.compile(r"^[a-z0-9][a-z0-9._@+-]*(/[a-z0-9._@+-]+){0,3}$")


class VaultError(Exception):
    """Wrong passphrase, a changed Hello key, damage, or a request that cannot be met: said plainly."""


class Locked(VaultError):
    pass


def path() -> Path:
    return config.ROOT / "secrets" / "vault.json"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check(key: bytes) -> str:
    return _b64(hmac.new(key, b"tg-sync secret store check", hashlib.sha256).digest()[:16])


def _derive(unlock: dict[str, Any], passphrase: str | None) -> bytes:
    salt = base64.b64decode(unlock["salt"])
    if unlock["kind"] == "passphrase":
        if not passphrase:
            raise VaultError("the passphrase is needed")
        p = unlock.get("scrypt") or SCRYPT
        return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=p["n"], r=p["r"], p=p["p"], maxmem=128 << 20,
                              dklen=32)
    if unlock["kind"] == "hello":
        from . import hello_key
        signature = hello_key.sign_salted(b"secret-store/" + salt, create=True)
        return secretbox.hkdf_sha256(signature, salt, b"tg-sync secret store key")
    raise VaultError(f"unknown unlock {unlock['kind']!r}")


def _load() -> dict[str, Any]:
    if not path().exists():
        raise VaultError("there is no secret store yet: create it first")
    data = json.loads(path().read_text(encoding="utf-8"))
    if data.get("version") != FORMAT:
        raise VaultError(f"unknown secret store version {data.get('version')}")
    return data


def _save(data: dict[str, Any]) -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    temp = path().with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(temp, path())  # whole or not at all


def _seal(key: bytes, name: str, value: bytes) -> list[dict[str, str]]:
    parts = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)] or [b""]
    return [secretbox.seal(key, f"{name}\n{i}/{len(parts)}\n".encode() + part) for i, part in enumerate(parts)]


def _open(key: bytes, name: str, boxes: list[dict[str, str]]) -> bytes:
    found = b""
    for i, box in enumerate(boxes):
        try:
            plain = secretbox.open_box(key, box)
        except secretbox.BoxError:
            raise VaultError(f"{name}: damaged, or sealed under another key") from None
        head = f"{name}\n{i}/{len(boxes)}\n".encode()
        if not plain.startswith(head):  # moved between secrets, reordered or cut short
            raise VaultError(f"{name}: its parts do not belong together")
        found += plain[len(head):]
    return found


class Vault:
    """One open (or closed) secret store; thread-safe, so the viewer's requests can share it."""

    def __init__(self):
        self._key: bytes | None = None
        self._until = 0.0
        self._guard = threading.Lock()

    # ---- state
    @staticmethod
    def exists() -> bool:
        return path().exists()

    def is_open(self) -> bool:
        with self._guard:
            if self._key is not None and time.time() > self._until:
                self._key = None  # idle too long: forgotten
            return self._key is not None

    def status(self) -> dict[str, Any]:
        """What the page shows: whether it exists and is open, how it unlocks, and the secrets' names (never values)."""
        if not self.exists():
            return {"exists": False, "open": False, "secrets": []}
        data = _load()
        return {"exists": True, "open": self.is_open(), "unlock": data["unlock"]["kind"],
                "secrets": [{"name": n, "kind": s.get("kind", "other"), "account": s.get("account", ""),
                             "updated": s.get("updated", ""), "size": s.get("size", 0)}
                            for n, s in sorted(data["secrets"].items())]}

    # ---- open and close
    def create(self, unlock: str, passphrase: str | None = None) -> None:
        if self.exists():
            raise VaultError("a secret store exists already")
        if unlock == "passphrase" and len(passphrase or "") < 10:
            raise VaultError("choose a passphrase of at least 10 characters")
        record = {"kind": unlock, "salt": _b64(secrets.token_bytes(32))}
        if unlock == "passphrase":
            record["scrypt"] = SCRYPT
        key = _derive(record, passphrase)
        record["check"] = _check(key)
        _save({"version": FORMAT, "unlock": record, "secrets": {}})
        self._remember(key)

    def unlock(self, passphrase: str | None = None) -> None:
        data = _load()
        key = _derive(data["unlock"], passphrase)
        if not hmac.compare_digest(_check(key), data["unlock"]["check"]):
            raise VaultError("wrong passphrase" if data["unlock"]["kind"] == "passphrase" else
                             "the Windows Hello key changed: this store can no longer be opened")
        self._remember(key)

    def lock(self) -> None:
        with self._guard:
            self._key = None

    def _remember(self, key: bytes) -> None:
        with self._guard:
            self._key, self._until = key, time.time() + IDLE_SECONDS

    def _open_key(self) -> bytes:
        if not self.is_open():
            raise Locked("the secret store is locked: unlock it first")
        with self._guard:
            self._until = time.time() + IDLE_SECONDS  # in use: the idle time starts again
            return self._key  # type: ignore[return-value]

    # ---- secrets
    def put(self, name: str, value: str | bytes, kind: str = "other", account: str = "") -> None:
        if not NAME.match(name):
            raise VaultError("a name is lower case letters, digits and . _ @ + -, up to four parts joined by /")
        if kind not in KINDS:
            raise VaultError(f"unknown kind {kind!r}")
        raw = value.encode("utf-8") if isinstance(value, str) else value
        if not raw:
            raise VaultError("an empty secret: remove it instead")
        key = self._open_key()
        data = _load()
        data["secrets"][name] = {"kind": kind, "account": account, "updated": _now(), "size": len(raw),
                                 "boxes": _seal(key, name, raw)}
        _save(data)

    def get(self, name: str) -> bytes:
        key = self._open_key()
        found = _load()["secrets"].get(name)
        if found is None:
            raise VaultError(f"no secret {name!r}")
        return _open(key, name, found["boxes"])

    def remove(self, name: str) -> bool:
        self._open_key()
        data = _load()
        if data["secrets"].pop(name, None) is None:
            return False
        _save(data)
        return True

    @contextmanager
    def temp_file(self, name: str, suffix: str = ".txt"):
        """A secret as a file for a tool that only reads files (yt-dlp's cookies): readable by this user only,
        removed when the block ends, whatever happens."""
        value = self.get(name)
        handle, file_name = tempfile.mkstemp(prefix="tg-sync-", suffix=suffix)
        try:
            os.chmod(file_name, 0o600)
            with os.fdopen(handle, "wb") as out:
                out.write(value)
            yield Path(file_name)
        finally:
            try:
                os.unlink(file_name)
            except OSError:
                pass


VAULT = Vault()  # the viewer's one store
