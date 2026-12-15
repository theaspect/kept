"""The "Accounts and secrets" page (D063): the secret store's names, kinds and accounts (never a value), create, unlock,
lock, add or replace, remove. A value is posted once to this PC's viewer with the write token, sealed at once, and
never sent back."""

import base64
import sys
from typing import Any

from kept.keys import vault


def status_json() -> dict[str, Any]:
    """What the page's component draws: the store's state, its ways in and its secrets' names (never a value), and
    what this PC offers (Windows Hello), the kinds of secret, whether Telegram's secrets are in it already."""
    try:
        status = vault.VAULT.status()
    except vault.VaultError as e:
        return {"error": str(e)}
    status["hello"] = sys.platform == "win32"
    status["kinds"] = vault.KINDS
    from kept.core import settings
    status["viewer"] = settings.load().viewer.url()  # the address passkeys work at (Q83, D070)
    return status


def telegram_json() -> dict[str, Any]:
    """Telegram on the Secrets page: whether its API keys are in the store (the id only, never the hash), whether a
    login is stored, and the web login's state (D078)."""
    from kept.core import config
    from kept.sources.telegram import weblogin
    store = vault.VAULT
    found: dict[str, Any] = {"open": False, "keys": False, "api_id": None,
                             "login_stored": (config.TDLIB_DIR / "td.binlog").exists(),
                             "login": weblogin.LOGIN.status()}
    try:
        found["open"] = vault.Vault.exists() and store.is_open()
        if found["open"] and vault.has_telegram_keys(store):
            found["keys"], found["api_id"] = True, vault.telegram_secrets(store).api_id
    except vault.VaultError:
        pass
    return found


def put_telegram_keys(request: dict[str, Any]) -> None:
    """Telegram's API keys from the page into the store (it must be open): api_id a number, api_hash 32 characters."""
    api_id, api_hash = str(request.get("api_id") or "").strip(), str(request.get("api_hash") or "").strip()
    if not api_id.isdigit():
        raise vault.VaultError("api_id is a number (my.telegram.org, API development tools)")
    if len(api_hash) != 32 or not all(c in "0123456789abcdef" for c in api_hash.lower()):
        raise vault.VaultError("api_hash is 32 letters and digits (my.telegram.org, API development tools)")
    vault.put_telegram_keys(vault.VAULT, int(api_id), api_hash)


def page_html() -> str:
    """The page: one component (web/components/secret-store.js, 60-FRONTEND) that reads /api/vault/status and posts
    to /api/vault/<action>."""
    return ('<h1>Accounts and secrets</h1><kept-secret-store></kept-secret-store>'
            '<script type="module" src="/static/components/secret-store.js"></script>')


def handle(action: str, request: dict[str, Any]) -> dict[str, Any]:
    """One change from the page; raises vault.VaultError with a plain reason."""
    store = vault.VAULT
    if action == "create":
        if not request.get("saved"):
            raise vault.VaultError("save the key somewhere safe first, and tick the box")
        unlock = str(request.get("unlock") or "passphrase")
        key = request.get("passphrase") or None
        if unlock == "hello":  # Windows Hello first, the saved key as the recovery key
            store.create("hello", recovery=key)
        else:
            store.create("passphrase", key)
    elif action == "unlock":
        prf = request.get("prf")
        store.unlock(request.get("passphrase") or None, prf=base64.b64decode(prf) if prf else None,
                     unlocker=request.get("unlocker") or None)
    elif action == "add-passkey":
        store.add_unlocker("webauthn", label=str(request.get("label") or "passkey"),
                           passkey={k: request.get(k) for k in ("credential_id", "rp_id", "salt", "prf")})
    elif action == "add-unlock":
        store.add_unlocker(str(request.get("unlock") or "passphrase"), request.get("passphrase") or None,
                           str(request.get("label") or ""))
    elif action == "remove-unlock":
        store.remove_unlocker(str(request.get("id") or ""))
    elif action == "lock":
        store.lock()
    elif action == "put":
        store.put(str(request.get("name") or ""), str(request.get("value") or ""), str(request.get("kind") or "other"),
                  str(request.get("account") or ""))
    elif action == "remove":
        if not store.remove(str(request.get("name") or "")):
            raise vault.VaultError("no such secret")
    else:
        raise vault.VaultError(f"unknown action {action!r}")
    return {"ok": True}
