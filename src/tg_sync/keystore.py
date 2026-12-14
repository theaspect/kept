"""The vault: TDLib's database key and the Telegram API keys, unlocked by one Windows Hello signature (D008, D011).

One record in Windows Credential Manager holds a random salt, a check value and the API keys encrypted under a key
derived from the Hello signature of that salt. TDLib's database key is derived from the same signature and stored
nowhere. One fingerprint per start unlocks both.
"""

import base64
import hmac
import json
import secrets
from dataclasses import dataclass

from . import hello_key, secretbox, wincred

# Stored names keep the project's first name (telegram-sync): renaming them would lose the vault (D022).
VAULT_TARGET = "telegram-sync/vault/v1"
FORMAT_VERSION = 1


class KeyLost(Exception):
    """The Hello key is gone or changed: the vault (and TDLib's database) can no longer be opened (D007)."""


@dataclass(frozen=True)
class Secrets:
    database_key: bytes
    api_id: int
    api_hash: str
    _vault_key: bytes  # encrypts the API keys; kept so they can be replaced without another prompt
    proxy_secret: str = ""  # the proxy's password or MTProto secret (D058), if one was stored

    def __repr__(self) -> str:  # never print secrets by accident
        return f"Secrets(api_id={self.api_id}, api_hash=***, database_key=***, proxy_secret=***)"


def _derive(signature: bytes, salt: bytes) -> tuple[bytes, bytes, bytes]:
    database_key = secretbox.hkdf_sha256(signature, salt, b"tdlib-database-key")
    check = secretbox.hkdf_sha256(signature, salt, b"check-value", 16)
    vault_key = secretbox.hkdf_sha256(signature, salt, b"vault-key")
    return database_key, check, vault_key


def exists() -> bool:
    return wincred.read(VAULT_TARGET) is not None


def _write(salt: bytes, check: bytes, vault_key: bytes, api_id: int, api_hash: str, proxy_secret: str = "") -> None:
    api = json.dumps({"api_id": api_id, "api_hash": api_hash}).encode()
    record = {
        "version": FORMAT_VERSION,
        "hello_key_name": hello_key.KEY_NAME,
        "salt": base64.b64encode(salt).decode(),
        "check": base64.b64encode(check).decode(),
        "api": secretbox.seal(vault_key, api),
    }
    if proxy_secret:
        record["proxy"] = secretbox.seal(vault_key, proxy_secret.encode())
    wincred.write(VAULT_TARGET, json.dumps(record).encode(), comment="tg-sync: encrypted under Windows Hello")


def create(api_id: int, api_hash: str) -> Secrets:
    """First setup: new salt, Hello key created if missing (prompts), API keys sealed into Credential Manager."""
    salt = secrets.token_bytes(32)
    signature = hello_key.sign_salted(salt, create=True)
    database_key, check, vault_key = _derive(signature, salt)
    _write(salt, check, vault_key, api_id, api_hash)
    return Secrets(database_key, api_id, api_hash, vault_key)


def unlock() -> Secrets:
    """Every start: one Windows Hello prompt rebuilds the keys and opens the API keys."""
    raw = wincred.read(VAULT_TARGET)
    if raw is None:
        raise KeyLost("no vault in Windows Credential Manager")
    record = json.loads(raw)
    if record.get("version") != FORMAT_VERSION:
        raise KeyLost(f"unknown vault version {record.get('version')}")
    salt = base64.b64decode(record["salt"])
    try:
        signature = hello_key.sign_salted(salt, name=record["hello_key_name"])
    except hello_key.HelloError as e:
        if e.code == hello_key.NOT_FOUND:
            raise KeyLost("the Windows Hello key no longer exists (new PC, Hello reset or cleared TPM?)") from e
        raise
    database_key, check, vault_key = _derive(signature, salt)
    if not hmac.compare_digest(check, base64.b64decode(record["check"])):
        raise KeyLost("the Windows Hello key changed: its signature no longer matches")
    api = json.loads(secretbox.open_box(vault_key, record["api"]))
    proxy_secret = secretbox.open_box(vault_key, record["proxy"]).decode() if record.get("proxy") else ""
    return Secrets(database_key, int(api["api_id"]), api["api_hash"], vault_key, proxy_secret)


def replace_api_keys(current: Secrets, api_id: int, api_hash: str) -> Secrets:
    """Store new API keys under the same salt (no extra prompt: `current` is already unlocked)."""
    record = json.loads(wincred.read(VAULT_TARGET))
    salt, check = base64.b64decode(record["salt"]), base64.b64decode(record["check"])
    _write(salt, check, current._vault_key, api_id, api_hash, current.proxy_secret)
    return Secrets(current.database_key, api_id, api_hash, current._vault_key, current.proxy_secret)


def replace_proxy_secret(current: Secrets, proxy_secret: str) -> Secrets:
    """Store (or, empty, remove) the proxy's password or MTProto secret, under the same salt (no extra prompt)."""
    record = json.loads(wincred.read(VAULT_TARGET))
    salt, check = base64.b64decode(record["salt"]), base64.b64decode(record["check"])
    _write(salt, check, current._vault_key, current.api_id, current.api_hash, proxy_secret)
    return Secrets(current.database_key, current.api_id, current.api_hash, current._vault_key, proxy_secret)


def delete() -> None:
    """Remove the vault record (the Hello key itself stays; it is harmless without the salt)."""
    wincred.delete(VAULT_TARGET)
