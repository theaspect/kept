"""The secret store (D063): named secrets for every account and module, on Windows and Linux.

`secrets/vault.json` (git-ignored) holds, per secret, its name, kind, account and sealed value; never a value in plain
text. Values are sealed with `secretbox` (standard library) under one random **master key**, which is stored only
wrapped: once per **unlocker**, so one store opens several ways. An unlocker makes a key that unwraps it: Windows
Hello signing the unlocker's own salt (the TPM; one fingerprint), a passphrase through `hashlib.scrypt`, or (planned)
a browser passkey's PRF secret (WebAuthn). A check value tells a wrong passphrase or a changed Hello key from damage. A
long value (a cookie file) is sealed in numbered chunks, checked for order and completeness when opened.

The store stays open for `[secrets] forget_after_hours` (24) after its last use, then forgets the key (D146; 0: until
kept stops or Lock); nothing writes the key or a value to a file, a log or a page. Secrets: telegram/<account>/api, proxy/<name>, google/<account>/cookies (yt-dlp),
mail/<account>/password, openrouter/api_key, worker/<name>/token...
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import types
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config
from kept.keys import secretbox

if TYPE_CHECKING:  # agent imports this module: its client is named for the checker only
    from kept.keys.agent import AgentClient

FORMAT = 2  # 2: a random master key wrapped per unlocker (1 derived it from a single unlocker)
CHUNK = 8000  # bytes per sealed box (secretbox's limit is 8160)
IDLE_READ_SECONDS = 60  # how often the setting is read again: a change applies within a minute
_idle = {"read": -1e9, "seconds": 24 * 3600}
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
KINDS = {
    "telegram-api": "Telegram API keys",
    "proxy": "proxy password or secret",
    "google-cookies": "Google cookies (yt-dlp)",
    "mail-password": "mail password",
    "api-key": "API key",
    "worker-token": "worker token",
    "other": "other",
}
NAME = re.compile(r"^[a-z0-9][a-z0-9._@+-]*(/[a-z0-9._@+-]+){0,3}$")


class VaultError(Exception):
    """Wrong passphrase, a changed Hello key, damage, or a request that cannot be met: said plainly."""


class Locked(VaultError):
    pass


def path() -> Path:
    return config.shared_crucial_dir() / "secrets" / "vault.json"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# The derivation contexts below ("tg-sync secret store ...") keep the project's first name: they are inputs to the
# keys, so another name would lock every existing store out.
def _check(key: bytes) -> str:
    return _b64(hmac.new(key, b"tg-sync secret store check", hashlib.sha256).digest()[:16])


def _derive(unlock: dict[str, Any], passphrase: str | None, prf: bytes | None = None) -> bytes:
    """The key an unlocker makes (it unwraps the master key; it never seals a secret itself). A passkey's (WebAuthn)
    is made from the PRF secret its authenticator computed in the browser for the unlocker's salt."""
    if unlock["kind"] == "webauthn":
        if not prf or len(prf) < 32:
            raise VaultError("the passkey gave no PRF secret: this browser or authenticator lacks the PRF extension")
        return secretbox.hkdf_sha256(prf, base64.b64decode(unlock["salt"]), b"tg-sync secret store passkey")
    salt = base64.b64decode(unlock["salt"])
    if unlock["kind"] == "passphrase":
        if not passphrase:
            raise VaultError("the passphrase is needed")
        p = unlock.get("scrypt") or SCRYPT
        return hashlib.scrypt(
            passphrase.encode("utf-8"), salt=salt, n=p["n"], r=p["r"], p=p["p"], maxmem=128 << 20, dklen=32
        )
    if unlock["kind"] == "hello":
        from kept.keys import hello_key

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
    parts = [value[i : i + CHUNK] for i in range(0, len(value), CHUNK)] or [b""]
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
        found += plain[len(head) :]
    return found


def _unlocker(
    kind: str, passphrase: str | None, label: str, passkey: dict[str, Any] | None = None
) -> tuple[dict[str, Any], bytes]:
    """A new unlocker record (without its wrapped key yet) and the key it makes. `passkey` (kind webauthn): the
    credential id, the site it belongs to, the salt the browser evaluated and the PRF secret it got back."""
    if kind == "webauthn":
        if not passkey or not passkey.get("credential_id") or not passkey.get("salt"):
            raise VaultError("a passkey needs its credential id and salt")
        record = {
            "id": secrets.token_hex(4),
            "kind": "webauthn",
            "label": label or "passkey",
            "credential_id": str(passkey["credential_id"]),
            "rp_id": str(passkey.get("rp_id") or "localhost"),
            "salt": str(passkey["salt"]),
            "added": _now(),
        }
        return record, _derive(record, None, base64.b64decode(passkey.get("prf") or ""))
    if kind not in ("passphrase", "hello"):
        raise VaultError(f"unknown unlock {kind!r}")
    if kind == "passphrase" and len(passphrase or "") < 10:
        raise VaultError("choose a passphrase of at least 10 characters")
    record = {
        "id": secrets.token_hex(4),
        "kind": kind,
        "label": label or kind,
        "salt": _b64(secrets.token_bytes(32)),
        "added": _now(),
    }
    if kind == "passphrase":
        record["scrypt"] = dict(SCRYPT)
    return record, _derive(record, passphrase)


class _KeyCell:
    """The master key's one home while the store is open: memory locked out of the page file (VirtualLock, mlock)
    and wiped when the store locks (D072). Python still makes short-lived copies while sealing and opening (hmac,
    hashlib); this keeps the long-lived one off the disk and out of memory once locked."""

    SIZE = 32

    def __init__(self) -> None:
        import ctypes

        self._ctypes = ctypes
        self._buffer = ctypes.create_string_buffer(self.SIZE)
        self.pinned = _pin(ctypes, ctypes.addressof(self._buffer), self.SIZE)
        self.full = False

    def put(self, key: bytes) -> None:
        if len(key) != self.SIZE:
            raise VaultError("a master key is 32 bytes")
        self._ctypes.memmove(self._buffer, key, self.SIZE)
        self.full = True

    def get(self) -> bytes:
        return self._buffer.raw[: self.SIZE]

    def wipe(self) -> None:
        self._ctypes.memset(self._buffer, 0, self.SIZE)
        self.full = False


def _pin(ctypes: types.ModuleType, address: int, size: int) -> bool:
    """Keep these bytes in memory, never in the page or swap file; False where the system refuses (a low mlock limit):
    the key then works the same, without that guard."""
    try:
        if sys.platform == "win32":
            return bool(ctypes.windll.kernel32.VirtualLock(ctypes.c_void_p(address), ctypes.c_size_t(size)))
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.mlock(ctypes.c_void_p(address), ctypes.c_size_t(size)) == 0
    except (OSError, AttributeError):
        return False


def idle_seconds() -> int:
    """How long the store stays open unused (`[secrets] forget_after_hours`; 0: no limit), read again at most once a
    minute; a settings file that cannot be read keeps the last value (logged)."""
    now = time.monotonic()
    if now - _idle["read"] >= IDLE_READ_SECONDS:
        _idle["read"] = now
        try:
            from kept.core import settings

            _idle["seconds"] = settings.load().secrets.forget_after_hours * 3600
        except Exception as e:  # never lock or crash for an unreadable setting
            logging.getLogger("kept.vault").warning(
                "secret store: its time unused could not be read (%s): %s kept", type(e).__name__, _idle["seconds"]
            )
    return int(_idle["seconds"])  # always whole: hours times 3600; the dict also holds a float time


_UNLOCKING = threading.Lock()  # one unlock at a time in this process (the agent's, or a command's own)
_dismissed = 0.0  # when Windows Hello's prompt was last cancelled: the asks waiting behind it end with it


def wanted_hello(passphrase: str | None, kind: str | None, prf: bytes | None) -> bool:
    """Whether an unlock asks Windows Hello (no passphrase, no passkey given)."""
    return (kind or ("webauthn" if prf else "passphrase" if passphrase else "hello")) == "hello"


class Vault:
    """One open (or closed) secret store; thread-safe, so the viewer's requests can share it."""

    def __init__(self) -> None:
        self._key = _KeyCell()
        self._used = 0.0  # the last use (time.time()): idle_seconds() later, the key is forgotten
        self._guard = threading.Lock()

    # ---- state
    @staticmethod
    def exists() -> bool:
        return path().exists()

    def is_open(self) -> bool:
        idle = idle_seconds()
        with self._guard:
            if self._key.full and idle and time.time() - self._used > idle:
                self._key.wipe()  # idle too long: forgotten
                from kept.core.render import duration

                logging.getLogger("kept.vault").info(
                    "secret store: locked, unused for %s (Settings, Secret store); unlock it again from the tray, the "
                    "🔒 button or the menu",
                    duration(idle),
                )
            return self._key.full

    def status(self) -> dict[str, Any]:
        """What the page shows: whether it exists and is open, how it unlocks, and the secrets' names (never values)."""
        if not self.exists():
            return {"exists": False, "open": False, "secrets": []}
        data = _load()
        kinds = sorted({u["kind"] for u in data["unlockers"]})
        return {
            "exists": True,
            "open": self.is_open(),
            "unlock": "passphrase" if kinds == ["passphrase"] else kinds[0] if len(kinds) == 1 else "either",
            "unlockers": [
                {
                    "id": u["id"],
                    "kind": u["kind"],
                    "label": u.get("label", u["kind"]),
                    "added": u.get("added", ""),
                    "credential_id": u.get("credential_id", ""),
                    "rp_id": u.get("rp_id", ""),
                    "salt": u.get("salt", "") if u["kind"] == "webauthn" else "",
                }
                for u in data["unlockers"]
            ],
            "secrets": [
                {
                    "name": n,
                    "kind": s.get("kind", "other"),
                    "account": s.get("account", ""),
                    "updated": s.get("updated", ""),
                    "size": s.get("size", 0),
                }
                for n, s in sorted(data["secrets"].items())
            ],
        }

    # ---- open and close
    def create(self, unlock: str, passphrase: str | None = None, label: str = "", recovery: str | None = None) -> None:
        """A new store. `recovery`: a recovery key (a passphrase the user saved elsewhere), a second way in when the
        first unlock is Windows Hello, which a new PC or a Hello reset would lose for good."""
        if self.exists():
            raise VaultError("a secret store exists already")
        if unlock == "hello" and not recovery:
            raise VaultError("Windows Hello alone could be lost with this PC: save a recovery key too")
        record, wrapping = _unlocker(unlock, passphrase, label)
        master = secrets.token_bytes(32)
        record["wrapped"] = secretbox.seal(wrapping, master)
        records = [record]
        if recovery:
            spare, spare_key = _unlocker("passphrase", recovery, "recovery key")
            spare["wrapped"] = secretbox.seal(spare_key, master)
            records.append(spare)
        _save({"version": FORMAT, "check": _check(master), "unlockers": records, "secrets": {}})
        self._remember(master)

    def unlock(
        self,
        passphrase: str | None = None,
        kind: str | None = None,
        prf: bytes | None = None,
        unlocker: str | None = None,
    ) -> None:
        """Open the store with one of its unlockers: the passphrase if one is given, a passkey's PRF secret (with its
        unlocker id), else Windows Hello. One at a time: a second ask while Windows Hello's prompt is up waits for it,
        and finds the store open (two prompts showed at once, 2026-12-25: "it shows 2 for some reason")."""
        global _dismissed
        asked = time.monotonic()
        with _UNLOCKING:
            hello = wanted_hello(passphrase, kind, prf)
            if hello and self.is_open():
                return  # opened by the ask before this one: no second prompt
            if hello and _dismissed > asked:  # the prompt this one waited behind was cancelled: so is this one
                raise VaultError("the Windows Hello prompt was dismissed")  # (the user: "it opens again after i close")
            try:
                self._unlock(passphrase, kind, prf, unlocker)
            except Exception as e:
                if hello and getattr(e, "code", None) == -3:  # hello_key.CANCELED
                    _dismissed = time.monotonic()
                raise

    def _unlock(self, passphrase: str | None, kind: str | None, prf: bytes | None, unlocker: str | None) -> None:
        data = _load()
        wanted = kind or ("webauthn" if prf else "passphrase" if passphrase else "hello")
        candidates = [u for u in data["unlockers"] if u["kind"] == wanted and (unlocker is None or u["id"] == unlocker)]
        if not candidates:
            raise VaultError(f"this store has no {wanted} unlock")
        for record in candidates:
            try:
                master = secretbox.open_box(_derive(record, passphrase, prf), record["wrapped"])
            except secretbox.BoxError:
                continue
            if hmac.compare_digest(_check(master), data["check"]):
                self._remember(master)
                return
        raise VaultError(
            "wrong passphrase"
            if wanted == "passphrase"
            else "this passkey's secret does not open the store"
            if wanted == "webauthn"
            else "the Windows Hello key changed: this unlock can no longer open the store"
        )

    def add_unlocker(
        self, kind: str, passphrase: str | None = None, label: str = "", passkey: dict[str, Any] | None = None
    ) -> str:
        """One more way to open the store (it must be open): a passphrase, this PC's Windows Hello, or a passkey."""
        master = self._open_key()
        record, wrapping = _unlocker(kind, passphrase, label, passkey)
        record["wrapped"] = secretbox.seal(wrapping, master)
        data = _load()
        data["unlockers"].append(record)
        _save(data)
        return record["id"]

    def remove_unlocker(self, unlocker: str) -> None:
        self._open_key()
        data = _load()
        left = [u for u in data["unlockers"] if u["id"] != unlocker]
        if len(left) == len(data["unlockers"]):
            raise VaultError("no such unlock")
        if not left:
            raise VaultError("the last way to open the store cannot be removed")
        data["unlockers"] = left
        _save(data)

    def lock(self) -> None:
        with self._guard:
            self._key.wipe()

    def _remember(self, key: bytes) -> None:
        with self._guard:
            self._key.put(key)
            self._used = time.time()

    def _open_key(self) -> bytes:
        if not self.is_open():
            raise Locked("the secret store is locked: unlock it first")
        with self._guard:
            self._used = time.time()  # in use: the idle time starts again
            return self._key.get()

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
        data["secrets"][name] = {
            "kind": kind,
            "account": account,
            "updated": _now(),
            "size": len(raw),
            "boxes": _seal(key, name, raw),
        }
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

    def temp_file(self, name: str, suffix: str = ".txt") -> AbstractContextManager[Path]:
        return temp_file(self, name, suffix)


type Store = Vault | AgentClient  # this process's own store or the agent's: the same calls


@contextmanager
def temp_file(store: Store, name: str, suffix: str = ".txt") -> Generator[Path]:
    """A secret as a file for a tool that only reads files (yt-dlp's cookies): readable by this user only, removed
    when the block ends, whatever happens. `store`: this process's Vault or the agent's."""
    value = store.get(name)
    handle, file_name = tempfile.mkstemp(prefix="kept-", suffix=suffix)
    try:
        os.chmod(file_name, 0o600)
        with os.fdopen(handle, "wb") as out:
            out.write(value)
        yield Path(file_name)
    finally:
        with suppress(OSError):
            os.unlink(file_name)


TELEGRAM_API, TELEGRAM_DB_KEY, TELEGRAM_PROXY = "telegram/main/api", "telegram/main/database_key", "proxy/telegram"


@dataclass(frozen=True)
class TelegramSecrets:
    """What a TDLib session needs from the store: the database key, the API keys, the proxy's secret if any."""

    database_key: bytes
    api_id: int
    api_hash: str
    proxy_secret: str = ""

    def __repr__(self) -> str:  # never printed by accident
        return f"TelegramSecrets(api_id={self.api_id}, api_hash=***, database_key=***, proxy_secret=***)"


def _names(store: Store) -> set[str]:
    return {s["name"] for s in store.status()["secrets"]}


def open_store(store: Store, ask_passphrase: Callable[[], str] | None = None) -> None:
    """Unlock the store here when it is locked: Windows Hello if it has that unlock, else the passphrase that
    `ask_passphrase()` gives (a terminal); raises VaultError when neither can."""
    if store.is_open():
        return
    if not Vault.exists():
        raise VaultError("there is no secret store yet: create it on the Secrets page (start kept, then Secrets)")
    kinds = {u["kind"] for u in store.status()["unlockers"]}
    if "hello" in kinds:
        store.unlock(kind="hello")
    elif ask_passphrase is not None and "passphrase" in kinds:
        store.unlock(ask_passphrase())
    else:
        raise Locked("the secret store is locked: unlock it on the Secrets page first")


def has_telegram_keys(store: Store) -> bool:
    return TELEGRAM_API in _names(store)


def put_telegram_keys(store: Store, api_id: int, api_hash: str) -> None:
    """Telegram's API keys into the (open) store; TDLib's database key is made here the first time."""
    store.put(TELEGRAM_API, json.dumps({"api_id": api_id, "api_hash": api_hash}), "telegram-api", "main")
    if TELEGRAM_DB_KEY not in _names(store):
        store.put(TELEGRAM_DB_KEY, secrets.token_bytes(32), "telegram-api", "main")


def telegram_secrets(store: Store) -> TelegramSecrets:
    """The session's secrets from the (open) store."""
    names = _names(store)
    if TELEGRAM_API not in names or TELEGRAM_DB_KEY not in names:
        raise VaultError("Telegram's API keys are not in the secret store yet: run `kept telegram login`")
    api = json.loads(store.get(TELEGRAM_API))
    proxy = store.get(TELEGRAM_PROXY).decode("utf-8") if TELEGRAM_PROXY in names else ""
    return TelegramSecrets(store.get(TELEGRAM_DB_KEY), int(api["api_id"]), api["api_hash"], proxy)


VAULT: Store = Vault()  # this process's own store; `serve` puts the agent's here (D072)


def store(who: str = "") -> Store:
    """The store a command uses: the agent's while `serve` runs one and it is open (no prompt), else this process's
    own, which the command unlocks itself (Windows Hello or the passphrase, as before)."""
    from kept.keys import agent

    found = agent.client(who)
    if found is not None and found.is_open():
        return found
    return VAULT
