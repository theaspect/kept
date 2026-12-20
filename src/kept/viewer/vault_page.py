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


def open_json() -> dict[str, bool]:
    """The header's padlock (D142): whether a store exists, whether it is open, whether Windows Hello opens it."""
    try:
        status = vault.VAULT.status()
    except Exception:  # the agent gone, the store unreadable: no padlock rather than a wrong one
        return {"exists": False, "open": False, "hello": False}
    return {
        "exists": bool(status.get("exists")),
        "open": bool(status.get("open")),
        "hello": any(u.get("kind") == "hello" for u in status.get("unlockers") or []),
    }


def page_html() -> str:
    """The page: one component (web/components/secret-store.js, 60-FRONTEND) that reads /api/vault/status and posts
    to /api/vault/<action>."""
    return (
        "<h1>Accounts and secrets</h1><kept-secret-store></kept-secret-store>"
        '<script type="module" src="/static/components/secret-store.js"></script>'
    )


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
        store.unlock(
            request.get("passphrase") or None,
            prf=base64.b64decode(prf) if prf else None,
            unlocker=request.get("unlocker") or None,
        )
    elif action == "add-passkey":
        store.add_unlocker(
            "webauthn",
            label=str(request.get("label") or "passkey"),
            passkey={k: request.get(k) for k in ("credential_id", "rp_id", "salt", "prf")},
        )
    elif action == "add-unlock":
        store.add_unlocker(
            str(request.get("unlock") or "passphrase"),
            request.get("passphrase") or None,
            str(request.get("label") or ""),
        )
    elif action == "remove-unlock":
        store.remove_unlocker(str(request.get("id") or ""))
    elif action == "lock":
        store.lock()
    elif action == "put":
        store.put(
            str(request.get("name") or ""),
            str(request.get("value") or ""),
            str(request.get("kind") or "other"),
            str(request.get("account") or ""),
        )
    elif action == "remove":
        if not store.remove(str(request.get("name") or "")):
            raise vault.VaultError("no such secret")
    else:
        raise vault.VaultError(f"unknown action {action!r}")
    return {"ok": True}
